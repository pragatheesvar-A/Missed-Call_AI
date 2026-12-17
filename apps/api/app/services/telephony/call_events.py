"""Turns a vendor-neutral :class:`CallEvent` into a call record, and, for a missed call, a lead and
(if allowed) a queued WhatsApp opening message.

Nothing here knows which telephony vendor produced the event.

Idempotency and duplicate protection, at three levels:
  1. ``webhook_events`` (unique provider + event type + event id): the same callback redelivered
     is recognised and skipped.
  2. ``calls`` (unique provider + call id) is locked FOR UPDATE while an event is applied, so two
     different callbacks for one call are applied one at a time, and a call yields at most one lead.
  3. A call that already produced a lead never produces another, whatever later callbacks say.
Everything for one event happens in one transaction: a failure rolls back the ledger claim too, so
the provider's retry is processed normally.

Status handling: ``unknown < ringing < answered < terminal``. A status only moves forward, and once
a call is terminal (completed, missed, no_answer, busy, failed) it stays that way, so a late
"completed" cannot un-miss a call and a late "ringing" cannot resurrect one.

The WhatsApp follow-up is gated (:func:`make_followup_gate`): the owner must have confirmed that
callers were told/consented, the customer must not have opted out, the number must be able to
receive WhatsApp, and the customer must not have been messaged in the last 24 hours. Whatever the
outcome, the reason is stored on the call so the owner can see it.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.phone import Phone, mask_phone, normalize_phone
from app.db.models import (
    Business,
    BusinessPhoneNumber,
    BusinessSettings,
    Call,
    Conversation,
    Customer,
    Message,
    WebhookEvent,
)
from app.integrations.telephony.base import TERMINAL_STATUSES, CallEvent, CallStatus
from app.services.missed_calls import FollowupGate, open_lead_for_missed_call

logger = logging.getLogger(__name__)

EVENT_TYPE = "call_event"
FOLLOWUP_COOLDOWN = timedelta(hours=24)
_RANK = {CallStatus.UNKNOWN: 0, CallStatus.RINGING: 1, CallStatus.ANSWERED: 2}

# followup_status codes stored on the call (the dashboard turns these into plain language).
FOLLOWUP_CODES = (
    "queued",
    "existing_conversation",
    "skipped_consent_not_confirmed",
    "skipped_assistant_disabled",
    "skipped_not_whatsapp_capable",
    "skipped_opted_out",
    "skipped_recent_followup",
    "skipped_no_caller_id",
)


@dataclass
class CallOutcome:
    status: Literal["processed", "duplicate", "ignored"]
    reason: str | None = None
    call_id: UUID | None = None
    lead_id: UUID | None = None
    lead_created: bool = False
    followup: str | None = None
    business_id: UUID | None = None


def _rank(status: CallStatus) -> int:
    return 3 if status in TERMINAL_STATUSES else _RANK[status]


def make_followup_gate(biz_settings: BusinessSettings, phone: Phone) -> FollowupGate:
    async def gate(session: AsyncSession, customer_id: UUID) -> tuple[bool, str]:
        if biz_settings.followup_consent_confirmed_at is None:
            return False, "skipped_consent_not_confirmed"
        if not biz_settings.ai_enabled:
            return False, "skipped_assistant_disabled"
        if not phone.whatsapp_capable:
            return False, "skipped_not_whatsapp_capable"
        customer = await session.get(Customer, customer_id)
        if customer is not None and customer.opted_out_at is not None:
            return False, "skipped_opted_out"
        recent = await session.scalar(
            select(Message.id)
            .join(Conversation, Conversation.id == Message.conversation_id)
            .where(
                Conversation.customer_id == customer_id,
                Message.direction == "outbound",
                Message.created_at > datetime.now(UTC) - FOLLOWUP_COOLDOWN,
            )
            .limit(1)
        )
        if recent is not None:
            return False, "skipped_recent_followup"
        return True, "queued"

    return gate


async def handle_call_event(
    session: AsyncSession, event: CallEvent, app_settings: Settings
) -> CallOutcome:
    """Apply one event. Commits (or raises, leaving nothing behind)."""
    region = app_settings.telephony_default_region
    caller = normalize_phone(event.caller, default_region=region)
    called = normalize_phone(event.called, default_region=region)
    log = {
        "provider": event.provider,
        "status": event.status.value,
        "direction": event.direction,
        "caller": mask_phone(caller.e164 if caller else None),
    }

    # 1. Claim the callback. Only ids and words go into the ledger: no phone numbers.
    ledger_id = await session.scalar(
        pg_insert(WebhookEvent)
        .values(
            provider=event.provider,
            event_type=EVENT_TYPE,
            external_id=event.event_id,
            payload={
                "call_id": event.call_id,
                "status": event.raw_status,
                "direction": event.direction,
            },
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
    if ledger_id is None:
        logger.info("call_event_duplicate", extra=log)
        return CallOutcome("duplicate")

    async def finish(status: str, reason: str | None, **kw: object) -> None:
        values: dict[str, object] = {
            "status": status,
            "error": reason,
            "processed_at": datetime.now(UTC),
        }
        values.update(kw)
        await session.execute(
            update(WebhookEvent).where(WebhookEvent.id == ledger_id).values(**values)
        )
        await session.commit()

    # 2. Which business was called?
    if called is None:
        await finish("ignored", "invalid_called_number")
        logger.warning("call_event_ignored", extra={**log, "reason": "invalid_called_number"})
        return CallOutcome("ignored", "invalid_called_number")
    number = await session.scalar(
        select(BusinessPhoneNumber).where(
            BusinessPhoneNumber.phone == called.e164,
            BusinessPhoneNumber.provider == event.provider,
            BusinessPhoneNumber.status == "active",
        )
    )
    if number is None:
        await finish("ignored", "unknown_number")
        logger.warning("call_event_ignored", extra={**log, "reason": "unknown_number"})
        return CallOutcome("ignored", "unknown_number")
    business = await session.get(Business, number.business_id)
    biz_settings = await session.get(BusinessSettings, number.business_id)
    if business is None or business.status != "active":
        await finish("ignored", "inactive_business", business_id=number.business_id)
        return CallOutcome("ignored", "inactive_business")
    log["business_id"] = str(business.id)

    # 3. The call row: insert if new, then lock it so concurrent callbacks for the call queue up.
    await session.execute(
        pg_insert(Call)
        .values(
            business_id=business.id,
            provider=event.provider,
            provider_call_id=event.call_id,
            direction=event.direction,
            from_phone=caller.e164 if caller else None,
            to_phone=called.e164,
            status=CallStatus.UNKNOWN.value,
        )
        .on_conflict_do_nothing(index_elements=[Call.provider, Call.provider_call_id])
    )
    call = await session.scalar(
        select(Call)
        .where(Call.provider == event.provider, Call.provider_call_id == event.call_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if call is None or call.business_id != business.id:
        # The provider's call id already belongs to another business: never touch it.
        await finish("ignored", "call_id_conflict", business_id=business.id)
        logger.warning("call_event_ignored", extra={**log, "reason": "call_id_conflict"})
        return CallOutcome("ignored", "call_id_conflict")
    log["call"] = str(call.id)

    # 4. Status handling: forward only; terminal is final.
    previous = CallStatus(call.status)
    adopted = _rank(event.status) > _rank(previous)
    if adopted:
        call.status = event.status.value
        call.raw_status = event.raw_status or None
    elif call.raw_status is None and event.raw_status:
        call.raw_status = event.raw_status  # keep an unrecognised word for support
    if call.direction == "unknown" and event.direction != "unknown":
        call.direction = event.direction
    if caller is not None and call.from_phone is None:
        call.from_phone = caller.e164
    if event.duration_seconds is not None:
        call.duration_seconds = max(call.duration_seconds or 0, event.duration_seconds)
    call.last_event_at = datetime.now(UTC)

    # 5. Missed-call detection: an inbound call that ended unanswered, seen for the first time.
    outcome = CallOutcome("processed", "recorded", call_id=call.id, business_id=business.id)
    if event.is_missed and adopted and call.direction == "inbound" and not call.is_missed:
        call.is_missed = True
        own_numbers = set(
            (
                await session.scalars(
                    select(BusinessPhoneNumber.phone).where(
                        BusinessPhoneNumber.business_id == business.id
                    )
                )
            ).all()
        )
        if caller is None:
            call.followup_status = "skipped_no_caller_id"  # nobody to follow up with
            outcome.reason, outcome.followup = "no_caller_id", call.followup_status
        elif caller.e164 in own_numbers:
            outcome.reason = "own_number"
        elif call.lead_id is None:
            opened = await open_lead_for_missed_call(
                session,
                business,
                biz_settings,
                phone=caller.e164,
                call_id=event.call_id,
                occurred_at=datetime.now(UTC),  # the provider's clock/timezone is not relied on
                followup_gate=make_followup_gate(biz_settings, caller) if biz_settings else None,
            )
            call.lead_id = opened.lead.id
            call.followup_status = opened.followup
            outcome.lead_id, outcome.lead_created = opened.lead.id, opened.created
            outcome.followup, outcome.reason = opened.followup, "missed_call"
    elif event.is_missed and call.direction != "inbound":
        outcome.reason = "not_inbound"
    elif event.is_missed and call.lead_id is not None:
        outcome.reason = "already_handled"
    elif not adopted:
        outcome.reason = "status_not_newer"

    await finish("processed", outcome.reason, business_id=business.id, lead_id=call.lead_id)
    logger.info(
        "call_event_processed",
        extra={
            **log,
            "reason": outcome.reason,
            "followup": outcome.followup,
            "lead_created": outcome.lead_created,
        },
    )
    return outcome
