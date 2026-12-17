"""Turns verified WhatsApp webhook payloads into stored messages, AI turns and delivery statuses.

Idempotency: every inbound message and every status change claims a row in ``webhook_events``
(unique on provider + event type + external id) before doing anything, and messages carry a unique
``(provider, provider_message_id)``. Meta re-delivers webhooks (for up to 7 days when we do not
answer 200), so a repeat is recognised and skipped.

Privacy: ``webhook_events.payload`` keeps only ids, types and timestamps: never the message text,
the sender's name or phone number. The text lives in ``messages`` (which the product needs).
"""

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.billing.plans import Metric
from app.core.config import Settings
from app.db.models import (
    Business,
    BusinessSettings,
    Conversation,
    Customer,
    Lead,
    Message,
    MessagingChannel,
    WebhookEvent,
)
from app.domain import OPEN_LEAD_STATUSES
from app.integrations.calendar.factory import CalendarProviderFactory
from app.integrations.llm.base import LLMClient
from app.integrations.messaging.whatsapp_cloud import (
    InboundMessage,
    ParsedWebhook,
    StatusUpdate,
)
from app.services.ai.engine import MAX_CUSTOMER_MESSAGE_CHARS, handle_customer_message
from app.services.ai.schemas import clean_text
from app.services.billing import usage
from app.services.conversation_start import ensure_conversation
from app.services.messaging.opt_out import apply_opt_out, is_opt_in_request, is_opt_out_request
from app.services.messaging.outbound import delivery_fields
from app.services.notifications import notify_lead
from app.services.qualification_service import requalify_lead

logger = logging.getLogger(__name__)

EVENT_PROVIDER = "whatsapp"
CHANNEL_PROVIDER = "whatsapp_cloud"
_E164 = re.compile(r"^\+[1-9]\d{6,14}$")
MEDIA_TYPES = frozenset({"image", "audio", "video", "document", "sticker"})
IGNORED_TYPES = frozenset(
    {"reaction", "system"}
)  # nothing for the assistant or the owner to act on
UNSUPPORTED_NOTICE = (
    "Thanks for your message. I can only read text messages here, so please type your request "
    "and I'll pass it to the team."
)
UNSUPPORTED_NOTICE_EVERY = timedelta(hours=1)
_RANK = {"queued": 0, "sent": 1, "delivered": 2, "read": 3}


@dataclass(frozen=True)
class TurnWork:
    event_id: UUID
    business_id: UUID
    conversation_id: UUID
    message_id: UUID
    text: str


@dataclass
class Recorded:
    work: list[TurnWork] = field(default_factory=list)
    messages_new: int = 0
    duplicates: int = 0
    ignored: int = 0
    statuses_applied: int = 0
    statuses_parked: int = 0


# ------------------------------------------------------------------------------- recording


async def record_webhook(
    maker: async_sessionmaker[AsyncSession], parsed: ParsedWebhook
) -> Recorded:
    """Persist everything in the payload quickly (no AI, no provider calls) so the webhook can
    answer 200 at once. Each item is its own transaction; an exception aborts the request with a
    5xx so Meta re-delivers, and the items already stored are then skipped as duplicates."""
    result = Recorded()
    for message in parsed.messages:
        async with maker() as session:
            outcome = await _record_message(session, message)
            await session.commit()
        if isinstance(outcome, TurnWork):
            result.work.append(outcome)
            result.messages_new += 1
        elif outcome == "duplicate":
            result.duplicates += 1
        elif outcome == "recorded":
            result.messages_new += 1
        else:
            result.ignored += 1
    for status in parsed.statuses:
        async with maker() as session:
            outcome = await _record_status(session, status)
            await session.commit()
        if outcome == "applied":
            result.statuses_applied += 1
        elif outcome == "parked":
            result.statuses_parked += 1
        else:
            result.duplicates += 1
    return result


async def _claim(
    session: AsyncSession, event_type: str, external_id: str, payload: dict[str, object]
) -> UUID | None:
    return await session.scalar(
        pg_insert(WebhookEvent)
        .values(
            provider=EVENT_PROVIDER,
            event_type=event_type,
            external_id=external_id,
            payload=payload,
            signature_valid=True,
        )
        .on_conflict_do_nothing(
            index_elements=[
                WebhookEvent.provider,
                WebhookEvent.event_type,
                WebhookEvent.external_id,
            ],
            index_where=WebhookEvent.external_id.is_not(None),
        )
        .returning(WebhookEvent.id)
    )


async def _finish_event(
    session: AsyncSession,
    event_id: UUID,
    status: str,
    *,
    error: str | None = None,
    business_id: UUID | None = None,
    lead_id: UUID | None = None,
) -> None:
    values: dict[str, object] = {
        "status": status,
        "error": error,
        "processed_at": datetime.now(UTC),
    }
    if business_id is not None:
        values["business_id"] = business_id
    if lead_id is not None:
        values["lead_id"] = lead_id
    await session.execute(update(WebhookEvent).where(WebhookEvent.id == event_id).values(**values))


async def _record_message(session: AsyncSession, msg: InboundMessage) -> TurnWork | str:
    """Returns TurnWork (needs an AI turn), or "recorded" | "duplicate" | "ignored"."""
    event_id = await _claim(
        session,
        "message",
        msg.id,
        {"type": msg.type, "phone_number_id": msg.phone_number_id, "timestamp": msg.timestamp},
    )
    if event_id is None:
        return "duplicate"

    if msg.type in IGNORED_TYPES:
        await _finish_event(session, event_id, "ignored", error=f"type_{msg.type}")
        return "ignored"

    channel = await session.scalar(
        select(MessagingChannel).where(
            MessagingChannel.provider == CHANNEL_PROVIDER,
            MessagingChannel.sender_id == msg.phone_number_id,
            MessagingChannel.status.in_(("active", "error")),
        )
    )
    phone = f"+{msg.from_wa_id}"
    if channel is None or not _E164.match(phone):
        reason = "unknown_channel" if channel is None else "invalid_sender"
        await _finish_event(session, event_id, "ignored", error=reason)
        logger.warning("whatsapp_message_ignored", extra={"reason": reason})
        return "ignored"

    business_settings = await session.get(BusinessSettings, channel.business_id)
    business = await session.get(Business, channel.business_id)
    if business is None or business.status != "active" or business_settings is None:
        await _finish_event(session, event_id, "ignored", error="inactive_business")
        return "ignored"

    is_text = msg.type == "text"
    body = clean_text(msg.text or "")[:MAX_CUSTOMER_MESSAGE_CHARS] if is_text else ""
    if is_text and not body:
        await _finish_event(session, event_id, "ignored", error="empty_text")
        return "ignored"
    if not is_text:
        body = f"[{msg.type} message received; not readable by the assistant]"

    # Customer (upsert also row-locks it, serialising two messages from one person) and lead.
    customer_id = await session.scalar(
        pg_insert(Customer)
        .values(business_id=business.id, phone=phone)
        .on_conflict_do_update(
            index_elements=[Customer.business_id, Customer.phone], set_={"updated_at": func.now()}
        )
        .returning(Customer.id)
    )
    lead = await session.scalar(
        select(Lead)
        .where(Lead.customer_id == customer_id, Lead.status.in_(OPEN_LEAD_STATUSES))
        .order_by(Lead.created_at.desc())
        .limit(1)
    )
    if lead is None:
        lead = Lead(
            business_id=business.id, customer_id=customer_id, source="inbound_message", status="new"
        )
        session.add(lead)
        await session.flush()
        await usage.record(session, business.id, Metric.LEADS)
        await notify_lead(
            session, lead, "lead.new", "New message from {who}", dedupe=f"lead:{lead.id}:new"
        )
    conversation, _ = await ensure_conversation(
        session, business, business_settings, lead, send_opening=False, customer_phone=phone
    )
    if conversation.messaging_channel_id is None:
        conversation.messaging_channel_id = channel.id

    now = datetime.now(UTC)
    stored = Message(
        business_id=business.id,
        conversation_id=conversation.id,
        direction="inbound",
        sender_type="customer",
        message_type="text" if msg.type not in MEDIA_TYPES else "media",
        body=body,
        status="received",
        provider=CHANNEL_PROVIDER,
        provider_message_id=msg.id,
        created_at=now,
    )
    session.add(stored)
    conversation.unread_count += 1
    conversation.last_inbound_at = now
    conversation.last_message_at = now
    conversation.last_message_preview = body[:200]
    await session.flush()

    if not is_text:
        await _maybe_send_unsupported_notice(session, conversation, now, customer_phone=phone)
        await _finish_event(
            session, event_id, "processed", business_id=business.id, lead_id=lead.id
        )
        await requalify_lead(session, business.id, lead.id, sync_status=False)
        return "recorded"

    customer = await session.get(Customer, customer_id)
    if customer is not None:
        if is_opt_out_request(body):
            cancelled = await apply_opt_out(session, customer, at=now)
            await requalify_lead(session, business.id, lead.id, sync_status=False)
            await _finish_event(
                session,
                event_id,
                "processed",
                error="opt_out",
                business_id=business.id,
                lead_id=lead.id,
            )
            logger.info(
                "customer_opted_out",
                extra={"business_id": str(business.id), "cancelled": cancelled},
            )
            return "recorded"  # no AI reply, and nothing further is sent to them
        if is_opt_in_request(body) and customer.opted_out_at is not None:
            customer.opted_out_at = None
            logger.info("customer_opted_in", extra={"business_id": str(business.id)})
        elif customer.opted_out_at is not None:
            # They opted out of automated messages but wrote again: a person decides what to do.
            conversation.needs_human = True
            conversation.handoff_reason = "customer_opted_out_messaged"
            conversation.handoff_at = now
            await _finish_event(
                session,
                event_id,
                "processed",
                error="opted_out_customer",
                business_id=business.id,
                lead_id=lead.id,
            )
            return "recorded"

    await session.execute(
        update(WebhookEvent)
        .where(WebhookEvent.id == event_id)
        .values(business_id=business.id, lead_id=lead.id)
    )
    logger.info(
        "whatsapp_message_recorded",
        extra={
            "business_id": str(business.id),
            "conversation_id": str(conversation.id),
            "message_id": str(stored.id),
            "type": msg.type,
        },
    )
    return TurnWork(event_id, business.id, conversation.id, stored.id, body)


async def _maybe_send_unsupported_notice(
    session: AsyncSession, conversation: Conversation, now: datetime, *, customer_phone: str
) -> None:
    """One short "please type" reply, at most once an hour per conversation, and never while a
    person has taken over."""
    if not conversation.ai_enabled:
        return
    last = conversation.state.get("unsupported_notice_at")
    if isinstance(last, str):
        try:
            if now - datetime.fromisoformat(last) < UNSUPPORTED_NOTICE_EVERY:
                return
        except ValueError:
            pass
    session.add(
        Message(
            business_id=conversation.business_id,
            conversation_id=conversation.id,
            direction="outbound",
            sender_type="system",
            message_type="text",
            body=UNSUPPORTED_NOTICE,
            created_at=now,
            **delivery_fields(now, customer_phone),
        )
    )
    conversation.state = {**conversation.state, "unsupported_notice_at": now.isoformat()}
    conversation.last_outbound_at = now
    conversation.last_message_at = now
    conversation.last_message_preview = UNSUPPORTED_NOTICE[:200]


# --------------------------------------------------------------------------------- statuses


async def _record_status(session: AsyncSession, status: StatusUpdate) -> str:
    event_id = await _claim(
        session,
        "status",
        f"{status.id}:{status.status}",
        {
            "id": status.id,
            "status": status.status,
            "timestamp": status.timestamp,
            "error_code": status.error_code,
            "error_title": status.error_title,
        },
    )
    if event_id is None:
        return "duplicate"
    return await apply_status(session, event_id, status)


async def apply_status(session: AsyncSession, event_id: UUID, status: StatusUpdate) -> str:
    """Move the message forward. Returns "applied", or "parked" when we do not (yet) know the
    message: a status can arrive before we have committed the id Meta returned for the send, so the
    event stays 'received' and the sweeper re-applies it."""
    message = await session.scalar(
        select(Message)
        .where(Message.provider == CHANNEL_PROVIDER, Message.provider_message_id == status.id)
        .with_for_update()
    )
    if message is None:
        return "parked"

    at = datetime.fromtimestamp(status.timestamp, UTC)
    new = "read" if status.status == "played" else status.status
    current = message.status
    if new == "failed":
        if current not in ("delivered", "read", "failed"):
            message.status = "failed"
            message.failed_at = at
            message.error_code = (
                str(status.error_code) if status.error_code is not None else "failed"
            )
            message.error_message = (status.error_title or "WhatsApp reported a delivery failure")[
                :2000
            ]
            conversation = await session.get(Conversation, message.conversation_id)
            if conversation is not None and not conversation.needs_human:
                conversation.needs_human = True
                conversation.handoff_reason = "message_delivery_failed"
                conversation.handoff_at = at
    elif new in _RANK and current in _RANK and _RANK[new] > _RANK[current]:
        message.status = new
        if _RANK[new] >= _RANK["delivered"]:
            message.delivered_at = message.delivered_at or at
        if new == "read":
            message.read_at = message.read_at or at
    # else: an older or repeated status arriving late: nothing to change

    await _finish_event(session, event_id, "processed", business_id=message.business_id)
    logger.info(
        "whatsapp_status_applied",
        extra={"message_id": str(message.id), "status": status.status, "code": status.error_code},
    )
    return "applied"


# ------------------------------------------------------------------------- the AI turn


async def run_turn(
    maker: async_sessionmaker[AsyncSession],
    settings: Settings,
    llm: LLMClient | None,
    calendar_factory: CalendarProviderFactory | None,
    work: TurnWork,
) -> None:
    """Run the assistant on a stored inbound message. Never raises: failures are recorded on the
    event and the conversation is flagged for a person, so the customer is not left unanswered."""
    async with maker() as session:
        try:
            if llm is None:
                raise _AiUnavailable("ai_not_configured")
            await handle_customer_message(
                session,
                llm,
                settings,
                business_id=work.business_id,
                conversation_id=work.conversation_id,
                text=work.text,
                calendar_factory=calendar_factory,
                inbound_message_id=work.message_id,
            )
            await _finish_event(session, work.event_id, "processed")
            await session.commit()
            return
        except Exception as exc:
            await session.rollback()
            reason = exc.reason if isinstance(exc, _AiUnavailable) else type(exc).__name__
            if not isinstance(exc, _AiUnavailable):
                logger.exception("whatsapp_turn_failed", extra={"message_id": str(work.message_id)})
            else:
                logger.warning("whatsapp_turn_skipped", extra={"reason": reason})
            await _finish_event(session, work.event_id, "failed", error=reason)
            conversation = await session.get(Conversation, work.conversation_id)
            if conversation is not None and not conversation.needs_human:
                conversation.needs_human = True
                conversation.handoff_reason = f"assistant_unavailable:{reason}"[:500]
                conversation.handoff_at = datetime.now(UTC)
            await session.commit()


class _AiUnavailable(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


# ------------------------------------------------------------------------------ recovery


async def recover(
    maker: async_sessionmaker[AsyncSession],
    settings: Settings,
    llm_resolver: Callable[[], LLMClient] | None,
    calendar_factory: CalendarProviderFactory | None,
    *,
    now: datetime | None = None,
    min_age: timedelta = timedelta(seconds=90),
    give_up_after: timedelta = timedelta(minutes=30),
) -> dict[str, int]:
    """Finish work a crash or a race interrupted. Safe to run from several workers."""
    now = now or datetime.now(UTC)
    counts = {"statuses": 0, "turns": 0, "abandoned": 0}

    # 1) statuses that arrived before we knew the message
    async with maker() as session:
        pending = (
            await session.scalars(
                select(WebhookEvent)
                .where(
                    WebhookEvent.provider == EVENT_PROVIDER,
                    WebhookEvent.event_type == "status",
                    WebhookEvent.status == "received",
                    WebhookEvent.received_at < now - timedelta(seconds=5),
                )
                .order_by(WebhookEvent.received_at)
                .limit(100)
                .with_for_update(skip_locked=True)
            )
        ).all()
        for event in pending:
            payload = event.payload
            status = StatusUpdate(
                id=str(payload["id"]),
                phone_number_id="",
                status=str(payload["status"]),
                timestamp=int(payload["timestamp"]),
                error_code=payload.get("error_code"),
                error_title=payload.get("error_title"),
            )
            if await apply_status(session, event.id, status) == "applied":
                counts["statuses"] += 1
            elif event.received_at < now - timedelta(hours=1):
                await _finish_event(session, event.id, "ignored", error="unknown_message")
        await session.commit()

    # 2) inbound messages that were stored but never answered
    async with maker() as session:
        stale = (
            await session.scalars(
                select(WebhookEvent)
                .where(
                    WebhookEvent.provider == EVENT_PROVIDER,
                    WebhookEvent.event_type == "message",
                    WebhookEvent.status == "received",
                    WebhookEvent.received_at < now - min_age,
                )
                .order_by(WebhookEvent.received_at)
                .limit(20)
                .with_for_update(skip_locked=True)
            )
        ).all()
        todo: list[TurnWork] = []
        for event in stale:
            inbound = await session.scalar(
                select(Message).where(
                    Message.provider == CHANNEL_PROVIDER,
                    Message.provider_message_id == event.external_id,
                )
            )
            if inbound is None:
                await _finish_event(session, event.id, "failed", error="message_missing")
                continue
            answered = await session.scalar(
                select(Message.id)
                .where(
                    Message.conversation_id == inbound.conversation_id,
                    Message.direction == "outbound",
                    Message.created_at > inbound.created_at,
                )
                .limit(1)
            )
            if answered is not None:  # the turn finished; only the bookkeeping was lost
                await _finish_event(session, event.id, "processed")
            elif event.received_at < now - give_up_after:
                await _finish_event(session, event.id, "failed", error="gave_up")
                counts["abandoned"] += 1
            else:
                todo.append(
                    TurnWork(
                        event.id,
                        inbound.business_id,
                        inbound.conversation_id,
                        inbound.id,
                        inbound.body,
                    )
                )
        await session.commit()

    for work in todo:
        llm = None
        if llm_resolver is not None:
            try:
                llm = llm_resolver()
            except Exception:  # e.g. AINotConfigured: run_turn records that and flags the chat
                llm = None
        await run_turn(maker, settings, llm, calendar_factory, work)
        counts["turns"] += 1
    return counts
