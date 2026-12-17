"""Delivers queued outbound messages through the configured provider.

Guarantees:
  * A message is claimed with ``FOR UPDATE SKIP LOCKED`` and the row lock is held until the result
    is committed, so two workers can never send the same message concurrently.
  * Retryable failures (rate limits, provider/network errors, rejected credentials) are retried with
    exponential backoff up to ``messaging_max_attempts``; everything else fails at once with a
    reason the owner can read. Nothing here calls a message ``sent`` before the provider accepted it.
  * A crash between "provider accepted" and "row committed" can make a retry send the message twice
    (at-least-once): that is the deliberate trade against silently losing a customer's reply.
  * Free-form text is only sent inside the 24-hour customer-service window; outside it a configured
    template is used, otherwise the message fails as ``window_closed`` without calling Meta.
  * Logs contain identifiers and error codes only: never phone numbers or message text.
"""

import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.db.models import Business, Conversation, Customer, Lead, Message, MessagingChannel
from app.integrations.messaging.base import MessagingError, MessagingProvider

logger = logging.getLogger(__name__)

SERVICE_WINDOW = timedelta(hours=24)
BACKOFF_SECONDS = (30, 120, 600, 1800, 7200)
TEMPLATE_PARAM_NAMES = frozenset({"business_name", "customer_name", "message_text"})
PER_RECIPIENT_LIMIT = "131056"  # "too many messages to this recipient": only that chat must wait
FALLBACK_TEMPLATE = "reengagement"  # channel.templates key used when the window is closed
MAX_PARAM_CHARS = 1000


@dataclass
class DispatchStats:
    sent: int = 0
    retried: int = 0
    failed: int = 0
    rate_limited: bool = False


def backoff_delay(attempts: int, error: MessagingError) -> timedelta:
    seconds: float = BACKOFF_SECONDS[min(max(attempts, 1), len(BACKOFF_SECONDS)) - 1]
    if error.kind == "rate_limited":
        seconds *= 2
    if error.retry_after is not None:
        seconds = max(seconds, error.retry_after)
    return timedelta(seconds=seconds)


async def dispatch_due(
    maker: async_sessionmaker[AsyncSession],
    provider: MessagingProvider,
    settings: Settings,
    *,
    limit: int = 25,
    now: datetime | None = None,
) -> DispatchStats:
    stats = DispatchStats()
    for _ in range(limit):
        async with maker() as session:
            moment = now or datetime.now(UTC)
            message = await session.scalar(
                select(Message)
                .where(
                    Message.direction == "outbound",
                    Message.status == "queued",
                    Message.next_attempt_at <= moment,
                )
                .order_by(Message.next_attempt_at, Message.created_at)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            if message is None:
                break
            outcome = await _deliver(session, provider, settings, message, moment)
            if outcome == "rate_limited" and message.error_code != PER_RECIPIENT_LIMIT:
                await _cool_down(session, message)
            await session.commit()
        if outcome == "sent":
            stats.sent += 1
        elif outcome == "retry":
            stats.retried += 1
        elif outcome == "rate_limited":
            stats.retried += 1
            stats.rate_limited = True
            break  # the provider asked us to slow down: leave the rest of the batch for later
        else:
            stats.failed += 1
    return stats


async def _cool_down(session: AsyncSession, limited: Message) -> None:
    """A throughput/account rate limit applies to the whole sender, so the business's other queued
    messages wait as long as the one that was refused (instead of each hitting the limit in turn)."""
    if limited.next_attempt_at is None:
        return
    await session.execute(
        update(Message)
        .where(
            Message.business_id == limited.business_id,
            Message.direction == "outbound",
            Message.status == "queued",
            Message.id != limited.id,
            Message.next_attempt_at < limited.next_attempt_at,
        )
        .values(next_attempt_at=limited.next_attempt_at)
    )


async def requeue_failed(session: AsyncSession, message: Message, *, now: datetime) -> None:
    """Owner-triggered retry of a failed message. The caller commits."""
    message.status = "queued"
    message.attempts = 0
    message.next_attempt_at = now
    message.failed_at = None
    message.error_code = None
    message.error_message = None


# ------------------------------------------------------------------------------ internals


async def _channel(
    session: AsyncSession, conversation: Conversation, provider_name: str
) -> MessagingChannel | None:
    if conversation.messaging_channel_id is not None:
        channel = await session.get(MessagingChannel, conversation.messaging_channel_id)
        if channel is not None:
            return channel
    found: MessagingChannel | None = await session.scalar(
        select(MessagingChannel)
        .where(
            MessagingChannel.business_id == conversation.business_id,
            MessagingChannel.provider == provider_name,
            MessagingChannel.status.in_(("active", "error")),
        )
        .order_by(MessagingChannel.created_at)
        .limit(1)
    )
    return found


def _abandon(message: Message, now: datetime) -> str:
    message.status = "failed"
    message.failed_at = now
    message.next_attempt_at = None
    message.error_message = "The conversation no longer exists"
    return "failed"


def _template_config(channel: MessagingChannel, key: str) -> dict[str, Any] | None:
    cfg = channel.templates.get(key) if isinstance(channel.templates, dict) else None
    if (
        isinstance(cfg, dict)
        and isinstance(cfg.get("name"), str)
        and isinstance(cfg.get("language"), str)
    ):
        return cfg
    return None


def _param_values(
    cfg: dict[str, Any], *, business: Business, lead: Lead, customer: Customer, body: str
) -> list[str]:
    values = {
        "business_name": business.name,
        "customer_name": lead.customer_name or customer.name or "there",
        # Templates take single-line values, so whitespace (including newlines) is collapsed.
        "message_text": re.sub(r"\s+", " ", body).strip()[:MAX_PARAM_CHARS],
    }
    names = cfg.get("params") or []
    return [values.get(str(n)) or "there" for n in names if n in TEMPLATE_PARAM_NAMES]


async def _deliver(
    session: AsyncSession,
    provider: MessagingProvider,
    settings: Settings,
    message: Message,
    now: datetime,
) -> str:
    """Returns "sent", "retry", "rate_limited" or "failed". The caller commits."""
    conversation = await session.get(Conversation, message.conversation_id)
    business = await session.get(Business, message.business_id)
    if (
        conversation is None or business is None
    ):  # cannot happen (rows cascade), but never crash the loop
        return _abandon(message, now)
    customer = await session.get(Customer, conversation.customer_id)
    lead = await session.get(Lead, conversation.lead_id)
    if customer is None or lead is None:
        return _abandon(message, now)
    channel = await _channel(session, conversation, message.provider or settings.messaging_provider)

    try:
        if channel is None:
            raise MessagingError(
                "No WhatsApp number is connected for this business", kind="invalid_request"
            )
        if channel.status == "disabled":
            raise MessagingError("The WhatsApp number is disabled", kind="invalid_request")
        if channel.status == "pending":
            raise MessagingError(
                "The WhatsApp number is waiting for approval and cannot send yet",
                kind="invalid_request",
            )
        if customer.opted_out_at is not None:
            raise MessagingError("The customer opted out of messages", kind="opted_out")

        window_open = (
            conversation.last_inbound_at is not None
            and now - conversation.last_inbound_at < SERVICE_WINDOW
        )
        template_key: str | None = None
        if message.message_type == "template":
            template_key = message.template_name
        elif not window_open:
            template_key = FALLBACK_TEMPLATE
        to = customer.phone

        if template_key is None:
            result = await provider.send_text(sender_id=channel.sender_id, to=to, body=message.body)
        else:
            cfg = _template_config(channel, template_key)
            if cfg is None:
                if message.message_type == "template":
                    raise MessagingError(
                        f"Template '{template_key}' is not configured for this WhatsApp number",
                        kind="template",
                    )
                raise MessagingError(
                    "The customer's 24-hour reply window is closed and no re-engagement template is configured",
                    kind="window_closed",
                )
            result = await provider.send_template(
                sender_id=channel.sender_id,
                to=to,
                name=cfg["name"],
                language=cfg["language"],
                body_params=_param_values(
                    cfg, business=business, lead=lead, customer=customer, body=message.body
                ),
            )
            if message.message_type != "template":  # sent as the fallback template, not as text
                message.message_type = "template"
                message.template_name = template_key
                message.ai_metadata = {
                    **(message.ai_metadata or {}),
                    "sent_as_template": template_key,
                }
    except MessagingError as exc:
        return _on_error(message, conversation, channel, exc, settings, now)
    except Exception as exc:  # a bug must not make one message spin forever
        logger.exception("dispatch_unexpected_error", extra={"message_id": str(message.id)})
        return _on_error(
            message,
            conversation,
            channel,
            MessagingError(f"Unexpected error ({type(exc).__name__})", kind="transient"),
            settings,
            now,
        )

    message.status = "sent"
    message.provider_message_id = result.provider_message_id
    message.sent_at = now
    message.attempts += 1
    message.next_attempt_at = None
    message.error_code = None
    message.error_message = None
    if channel is not None and channel.status == "error":
        channel.status, channel.last_error, channel.last_error_at = "active", None, None
    if lead.status == "new":  # the first message that actually went out marks the lead contacted
        lead.status = "contacted"
    lead.first_response_at = lead.first_response_at or now
    logger.info(
        "message_sent",
        extra={
            "message_id": str(message.id),
            "conversation_id": str(message.conversation_id),
            "business_id": str(message.business_id),
            "provider_message_id": result.provider_message_id,
            "attempts": message.attempts,
        },
    )
    return "sent"


def _on_error(
    message: Message,
    conversation: Conversation,
    channel: MessagingChannel | None,
    error: MessagingError,
    settings: Settings,
    now: datetime,
) -> str:
    message.attempts += 1
    message.error_code = str(error.code) if error.code is not None else error.kind
    message.error_message = str(error)[:2000]
    if error.kind == "auth" and channel is not None:
        channel.status = "error"
        channel.last_error = str(error)[:500]
        channel.last_error_at = now
    log = {
        "message_id": str(message.id),
        "business_id": str(message.business_id),
        "kind": error.kind,
        "code": error.code,
        "attempts": message.attempts,
    }
    if error.retryable and message.attempts < settings.messaging_max_attempts:
        message.next_attempt_at = now + backoff_delay(message.attempts, error)
        logger.warning("message_retry_scheduled", extra=log)
        return "rate_limited" if error.kind == "rate_limited" else "retry"

    message.status = "failed"
    message.failed_at = now
    message.next_attempt_at = None
    if (
        error.kind != "opted_out" and not conversation.needs_human
    ):  # a customer who never got our reply needs a person
        conversation.needs_human = True
        conversation.handoff_reason = "message_delivery_failed"
        conversation.handoff_at = now
    logger.error("message_failed", extra=log)
    return "failed"
