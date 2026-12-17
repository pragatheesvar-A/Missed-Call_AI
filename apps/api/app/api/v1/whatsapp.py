"""WhatsApp channel management. Credentials are environment variables, never accepted or returned here."""

import logging
from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.deps import ADMIN_TENANT, SessionDep, SettingsDep, TenantDep
from app.core.errors import Conflict, NotFound
from app.db.models import Message, MessagingChannel
from app.schemas.conversations import MessageOut
from app.schemas.whatsapp import ChannelIn, ChannelOut, WhatsAppStatusOut
from app.services import audit
from app.services.messaging.dispatcher import requeue_failed

logger = logging.getLogger(__name__)
router = APIRouter(tags=["whatsapp"])

PROVIDER = "whatsapp_cloud"


async def _channel(session: SessionDep, business_id: UUID) -> MessagingChannel | None:
    result: MessagingChannel | None = await session.scalar(
        select(MessagingChannel).where(
            MessagingChannel.business_id == business_id, MessagingChannel.provider == PROVIDER
        )
    )
    return result


def _out(channel: MessagingChannel | None) -> ChannelOut | None:
    if channel is None:
        return None
    return ChannelOut(
        id=channel.id,
        phone_number_id=channel.sender_id,
        display_phone=channel.display_phone,
        status=channel.status,
        last_error=channel.last_error,
        last_error_at=channel.last_error_at,
        templates=channel.templates,
    )


@router.get("/integrations/whatsapp", response_model=WhatsAppStatusOut)
async def whatsapp_status(
    tenant: TenantDep, session: SessionDep, settings: SettingsDep
) -> WhatsAppStatusOut:
    return WhatsAppStatusOut(
        provider=settings.messaging_provider,
        enabled=settings.messaging_provider == PROVIDER,
        credentials_configured=settings.whatsapp_configured,
        api_version=settings.whatsapp_api_version,
        webhook_path="/api/webhooks/whatsapp",
        channel=_out(await _channel(session, tenant.business_id)),
    )


@router.put("/integrations/whatsapp/channel", response_model=ChannelOut)
async def save_channel(
    payload: ChannelIn, tenant: ADMIN_TENANT, session: SessionDep, settings: SettingsDep
) -> ChannelOut:
    """Connect (or update) this business's WhatsApp number by its Meta phone number ID."""
    taken = await session.scalar(
        select(MessagingChannel).where(
            MessagingChannel.provider == PROVIDER,
            MessagingChannel.sender_id == payload.phone_number_id,
            MessagingChannel.business_id != tenant.business_id,
        )
    )
    if (
        taken is not None
    ):  # one number can only belong to one business, or messages would cross tenants
        raise Conflict(
            "This WhatsApp number is already connected to another business", code="number_in_use"
        )

    templates = payload.templates.model_dump(exclude_none=True)
    channel = await _channel(session, tenant.business_id)
    changed_number = channel is None or channel.sender_id != payload.phone_number_id
    if channel is None:
        channel = MessagingChannel(
            business_id=tenant.business_id, provider=PROVIDER, channel="whatsapp"
        )
        session.add(channel)
    channel.sender_id = payload.phone_number_id
    channel.display_phone = payload.display_phone
    channel.templates = templates
    if settings.whatsapp_channel_approval_required:
        # A new or different number carries no traffic until the operator has checked it belongs to this
        # business. Editing the templates of an approved number does not take it offline.
        if changed_number:
            channel.status = "pending"
    else:
        channel.status = "active"
    if channel.status != "error":
        channel.last_error = None
        channel.last_error_at = None
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise Conflict(
            "This WhatsApp number is already connected to another business", code="number_in_use"
        ) from None
    await session.refresh(channel)
    logger.info("whatsapp_channel_saved", extra={"business_id": str(tenant.business_id)})
    await audit.record(
        session,
        tenant,
        "whatsapp.channel_saved",
        target_type="messaging_channel",
        target_id=channel.id,
        metadata={"status": channel.status},
    )
    return ChannelOut(
        id=channel.id,
        phone_number_id=channel.sender_id,
        display_phone=channel.display_phone,
        status=channel.status,
        last_error=channel.last_error,
        last_error_at=channel.last_error_at,
        templates=channel.templates,
    )


@router.delete("/integrations/whatsapp/channel", status_code=204)
async def delete_channel(tenant: ADMIN_TENANT, session: SessionDep) -> None:
    channel = await _channel(session, tenant.business_id)
    if channel is not None:
        channel_id = channel.id
        await session.delete(channel)
        await session.commit()
        await audit.record(
            session,
            tenant,
            "whatsapp.channel_removed",
            target_type="messaging_channel",
            target_id=channel_id,
        )


@router.post("/messages/{message_id}/retry", response_model=MessageOut)
async def retry_message(message_id: UUID, tenant: TenantDep, session: SessionDep) -> MessageOut:
    """Re-queue a message that failed to send (e.g. after fixing the token or connecting a number)."""
    message = await session.scalar(
        select(Message).where(
            Message.id == message_id,
            Message.business_id == tenant.business_id,
            Message.direction == "outbound",
        )
    )
    if message is None:
        raise NotFound("Message not found")
    if message.status != "failed" or message.provider == "simulated":
        raise Conflict("Only a failed WhatsApp message can be retried", code="not_retryable")
    await requeue_failed(session, message, now=datetime.now(UTC))
    await session.commit()
    await session.refresh(message)
    return MessageOut.model_validate(message)
