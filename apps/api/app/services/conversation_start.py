"""Opens the customer conversation for a lead (idempotent)."""

import logging
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Business, BusinessSettings, Conversation, Customer, Lead, Message
from app.services.ai import templates
from app.services.messaging.outbound import delivery_fields

logger = logging.getLogger(__name__)


async def ensure_conversation(
    session: AsyncSession,
    business: Business,
    settings: BusinessSettings,
    lead: Lead,
    *,
    send_opening: bool = True,
    customer_phone: str | None = None,
) -> tuple[Conversation, bool]:
    """Get or create the lead's conversation.

    On creation, and when the assistant is enabled and ``send_opening`` is set (not when the customer
    wrote first), adds the business-initiated opening message (a
    fixed template, never LLM-written) and marks the lead ``contacted``.
    Returns ``(conversation, created)``. The caller commits.
    """
    existing = await session.scalar(select(Conversation).where(Conversation.lead_id == lead.id))
    if existing is not None:
        return existing, False

    now = datetime.now(UTC)
    conversation = Conversation(
        business_id=business.id,
        lead_id=lead.id,
        customer_id=lead.customer_id,
        channel="whatsapp",
        ai_enabled=settings.ai_enabled,
        created_at=now,
    )
    session.add(conversation)
    await session.flush()

    opening = settings.ai_enabled and send_opening
    if opening:
        phone = customer_phone
        if phone is None:
            # Callers that don't pass customer_phone (e.g. tests or other paths) fall back to a
            # session.get so we never hit the lazy-load in an async context.
            customer = await session.get(Customer, lead.customer_id)
            phone = customer.phone if customer is not None else ""
        delivery = delivery_fields(now, phone)
        body = templates.opening_message(business.name)
        session.add(
            Message(
                business_id=business.id,
                conversation_id=conversation.id,
                direction="outbound",
                sender_type="ai",
                message_type="template",
                template_name=templates.OPENING_TEMPLATE_NAME,
                body=body,
                created_at=now,
                **delivery,  # "sent" only on the simulated channel; otherwise queued for the dispatcher
            )
        )
        conversation.last_outbound_at = now
        conversation.last_message_at = now
        conversation.last_message_preview = body[:200]
        if (
            delivery["status"] == "sent"
        ):  # a queued message marks the lead contacted once it is sent
            if lead.status == "new":
                lead.status = "contacted"
            lead.first_response_at = lead.first_response_at or now
    await session.flush()
    logger.info(
        "conversation_started",
        extra={
            "business_id": str(business.id),
            "lead_id": str(lead.id),
            "conversation_id": str(conversation.id),
            "opening_sent": opening,
        },
    )
    return conversation, True
