"""Turns a vendor-neutral :class:`VoiceEvent` into a call record and, on an inbound call's first
turn, a customer + lead + conversation - reusing the same models and idempotency pattern as
``app.services.telephony.call_events`` (missed-call detection) and the lead-opening shape of
``app.services.missed_calls.open_lead_for_missed_call``, without pulling in either module's
WhatsApp-specific opening-message logic: a voice call's "opening" is the AI speaking on the call
itself (Phase D), never a queued WhatsApp template.

Idempotency, two levels (identical shape to ``app.services.telephony.call_events``):
  1. ``webhook_events`` (unique provider + event_type + event id), with ``event_type="voice_event"``
     so a redelivered callback is recognised and skipped, in its own namespace from telephony's
     ``event_type="call_event"``.
  2. ``calls`` (unique provider + call id) is locked FOR UPDATE while an event is applied, so two
     different callbacks for one call are applied one at a time, and a call opens at most one lead.

Tenant lookup reuses ``BusinessPhoneNumber`` exactly as telephony does. Stored rows (on ``calls``
and ``business_phone_numbers``) are namespaced ``"voice:{provider}"`` (e.g. ``"voice:mock"``) so a
business's AI-voice-enabled number is a distinct registration from any telephony number it may also
have - the schema does not force uniqueness on ``phone`` alone, so this needs no migration, and it
avoids ambiguity between the two integration families' mock adapters, which happen to share the
literal name "mock".

Status handling: ``unknown < ringing < in_progress < terminal`` (completed, no_answer, busy, failed,
transferred). A status only moves forward, and once a call is terminal it stays that way - the same
rule telephony uses, so a late "in_progress" cannot resurrect a call that already ended.

Nothing here calls the AI engine: a SPEECH event only updates call bookkeeping (duration, status,
last-event time) and resolves the conversation id. The webhook route (app.api.webhooks.voice)
calls app.services.voice.turns.run_voice_turn separately, after this function returns, for any
event that carries customer speech (Phase D) - that AI turn already runs the existing deterministic
qualification rules on every turn it handles (app.services.ai.engine._finish calls
app.services.qualification.evaluate/apply_result unconditionally). The one gap that leaves: a call
that rings and opens a lead but ends before any speech is captured would never be qualified at all.
This module closes it the same way every other lead-opening path in the codebase does - by calling
app.services.qualification_service.requalify_lead right after a *new* lead is created (Phase E),
reusing the existing qualification engine, never a new one.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.billing.plans import Metric
from app.core.config import Settings
from app.core.errors import AppError
from app.core.phone import mask_phone, normalize_phone
from app.db.models import (
    Business,
    BusinessPhoneNumber,
    Call,
    Conversation,
    Customer,
    Lead,
    WebhookEvent,
)
from app.domain import OPEN_LEAD_STATUSES
from app.integrations.voice.base import TERMINAL_CALL_STATUSES, VoiceCallStatus, VoiceEvent
from app.services.billing import usage
from app.services.notifications import notify_lead
from app.services.qualification_service import requalify_lead

logger = logging.getLogger(__name__)

# Its own webhook_events namespace, separate from telephony's event_type="call_event".
EVENT_TYPE = "voice_event"
PROVIDER_PREFIX = "voice:"  # namespaces calls/numbers so "mock" never collides with telephony's own
_RANK = {VoiceCallStatus.UNKNOWN: 0, VoiceCallStatus.RINGING: 1, VoiceCallStatus.IN_PROGRESS: 2}


@dataclass
class VoiceCallOutcome:
    status: Literal["processed", "duplicate", "ignored"]
    reason: str | None = None
    call_id: UUID | None = None
    lead_id: UUID | None = None
    lead_created: bool = False
    conversation_id: UUID | None = None
    business_id: UUID | None = None


def _rank(status: VoiceCallStatus) -> int:
    return 3 if status in TERMINAL_CALL_STATUSES else _RANK[status]


def namespaced_provider(event_provider: str) -> str:
    """The value stored in ``calls.provider`` / ``business_phone_numbers.provider`` for this
    voice provider - see the module docstring for why this is namespaced."""
    return f"{PROVIDER_PREFIX}{event_provider}"


async def handle_voice_event(
    session: AsyncSession, event: VoiceEvent, app_settings: Settings
) -> VoiceCallOutcome:
    """Apply one event. Commits (or raises, leaving nothing behind)."""
    region = app_settings.telephony_default_region
    caller = normalize_phone(event.caller, default_region=region)
    called = normalize_phone(event.called, default_region=region)
    provider_key = namespaced_provider(event.provider)
    log = {
        "provider": event.provider,
        "event_type": event.event_type.value,
        "status": event.status.value,
        "caller": mask_phone(caller.e164 if caller else None),
    }

    # 1. Claim the callback. Only ids and words go into the ledger: no phone numbers, no speech.
    ledger_id = await session.scalar(
        pg_insert(WebhookEvent)
        .values(
            provider=event.provider,
            event_type=EVENT_TYPE,
            external_id=event.event_id,
            payload={
                "call_id": event.call_id,
                "event_type": event.event_type.value,
                "status": event.raw_status,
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
        logger.info("voice_event_duplicate", extra=log)
        return VoiceCallOutcome("duplicate")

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
        logger.warning("voice_event_ignored", extra={**log, "reason": "invalid_called_number"})
        return VoiceCallOutcome("ignored", "invalid_called_number")
    number = await session.scalar(
        select(BusinessPhoneNumber).where(
            BusinessPhoneNumber.phone == called.e164,
            BusinessPhoneNumber.provider == provider_key,
            BusinessPhoneNumber.status == "active",
        )
    )
    if number is None:
        await finish("ignored", "unknown_number")
        logger.warning("voice_event_ignored", extra={**log, "reason": "unknown_number"})
        return VoiceCallOutcome("ignored", "unknown_number")
    business = await session.get(Business, number.business_id)
    if business is None or business.status != "active":
        await finish("ignored", "inactive_business", business_id=number.business_id)
        return VoiceCallOutcome("ignored", "inactive_business")
    log["business_id"] = str(business.id)

    # 3. The call row: insert if new, then lock it so concurrent callbacks for the call queue up.
    # RETURNING tells us whether this event is the one that created the call (None on conflict),
    # the same pattern used for the webhook_events ledger claim above - so VOICE_CALLS usage
    # (Phase H) is counted exactly once per call, however many events it goes on to produce.
    new_call_id = await session.scalar(
        pg_insert(Call)
        .values(
            business_id=business.id,
            provider=provider_key,
            provider_call_id=event.call_id,
            direction=event.direction,
            from_phone=caller.e164 if caller else None,
            to_phone=called.e164,
            status=VoiceCallStatus.UNKNOWN.value,
        )
        .on_conflict_do_nothing(index_elements=[Call.provider, Call.provider_call_id])
        .returning(Call.id)
    )
    if new_call_id is not None:
        await usage.record(session, business.id, Metric.VOICE_CALLS)
    call = await session.scalar(
        select(Call)
        .where(Call.provider == provider_key, Call.provider_call_id == event.call_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if call is None or call.business_id != business.id:
        # The provider's call id already belongs to another business: never touch it.
        await finish("ignored", "call_id_conflict", business_id=business.id)
        logger.warning("voice_event_ignored", extra={**log, "reason": "call_id_conflict"})
        return VoiceCallOutcome("ignored", "call_id_conflict")
    log["call"] = str(call.id)

    # 4. Status handling: forward only; terminal is final.
    previous = VoiceCallStatus(call.status)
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

    # VOICE_MINUTES (Phase H): recorded once, the moment the call first becomes terminal (never on
    # a later, already-terminal event - status only moves forward, so this can only fire once per
    # call), using the final duration seen for it. Rounded up, matching the usual telephony
    # convention of billing a part-minute as a whole one.
    newly_terminal = (
        event.status in TERMINAL_CALL_STATUSES and previous not in TERMINAL_CALL_STATUSES
    )
    if adopted and newly_terminal:
        minutes = -(-(call.duration_seconds or 0) // 60)  # ceil division, no float rounding
        if minutes > 0:
            await usage.record(session, business.id, Metric.VOICE_MINUTES, by=minutes)

    # 5. On an inbound call's first turn, open (once) the customer/lead/conversation. No AI engine
    #    call, no speech-to-text, no message is stored here - see the module docstring.
    outcome = VoiceCallOutcome("processed", "recorded", call_id=call.id, business_id=business.id)
    if call.direction == "inbound" and call.lead_id is None:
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
            outcome.reason = "no_caller_id"
        elif caller.e164 in own_numbers:
            outcome.reason = "own_number"
        else:
            opened = await _open_lead_for_voice_call(session, business, caller.e164, event.call_id)
            call.lead_id = opened.lead.id
            outcome.lead_id, outcome.lead_created = opened.lead.id, opened.created
            outcome.conversation_id = opened.conversation.id
            outcome.reason = "voice_call"
    elif call.direction != "inbound":
        outcome.reason = "not_inbound"
    else:  # inbound, lead already open for this call
        outcome.lead_id = call.lead_id
        outcome.reason = "existing_lead" if adopted else "status_not_newer"
        # Phase D needs the conversation id for every event on an already-open call (not just the
        # first), so a later turn (e.g. a SPEECH event) can be handed to the AI engine.
        outcome.conversation_id = await session.scalar(
            select(Conversation.id).where(Conversation.lead_id == call.lead_id)
        )

    await finish("processed", outcome.reason, business_id=business.id, lead_id=call.lead_id)
    logger.info(
        "voice_event_processed",
        extra={
            **log,
            "reason": outcome.reason,
            "lead_created": outcome.lead_created,
        },
    )
    return outcome


@dataclass
class OpenedVoiceLead:
    lead: Lead
    created: bool
    conversation: Conversation


async def _open_lead_for_voice_call(
    session: AsyncSession, business: Business, phone: str, call_id: str
) -> OpenedVoiceLead:
    """Customer + lead + conversation for an inbound AI voice call. Same underlying models and
    upsert/lookup pattern as ``app.services.missed_calls.open_lead_for_missed_call`` - deliberately
    not that function itself, since it queues a WhatsApp template opening message, which is wrong
    here: the AI's greeting happens live on the call (Phase D)."""
    # Customer: single-statement upsert; also takes a row lock, serialising concurrent calls from
    # the same number through the steps below (identical pattern to the missed-call path).
    customer_id = await session.scalar(
        pg_insert(Customer)
        .values(business_id=business.id, phone=phone)
        .on_conflict_do_update(
            index_elements=[Customer.business_id, Customer.phone],
            set_={"updated_at": func.now()},
        )
        .returning(Customer.id)
    )
    if customer_id is None:  # an upsert always returns its row; never proceed without one
        raise AppError(503, "retry_later", "Please retry")

    # Lead: reuse the customer's open lead if there is one, otherwise create one.
    lead = await session.scalar(
        select(Lead)
        .where(Lead.customer_id == customer_id, Lead.status.in_(OPEN_LEAD_STATUSES))
        .order_by(Lead.created_at.desc())
        .limit(1)
    )
    created = lead is None
    if lead is None:
        lead = Lead(
            business_id=business.id,
            customer_id=customer_id,
            source="voice_call",
            status="new",
            source_call_id=call_id,
        )
        session.add(lead)
        await session.flush()
        await usage.record(session, business.id, Metric.LEADS)
        await notify_lead(
            session,
            lead,
            "lead.new",
            "New AI voice call from {who}",
            dedupe=f"lead:{lead.id}:new",
        )

    # Conversation (idempotent: a second event for the same call never opens a second one).
    conversation = await session.scalar(select(Conversation).where(Conversation.lead_id == lead.id))
    if conversation is None:
        conversation = Conversation(
            business_id=business.id,
            lead_id=lead.id,
            customer_id=customer_id,
            channel="voice",
        )
        session.add(conversation)
        await session.flush()
        logger.info(
            "voice_conversation_started",
            extra={
                "business_id": str(business.id),
                "lead_id": str(lead.id),
                "conversation_id": str(conversation.id),
            },
        )

    # Same deterministic rules, same call shape as open_lead_for_missed_call's own final line
    # (Phase E): so a lead is never left unqualified just because the call ended before any speech
    # was captured. A later AI turn (Phase D) re-runs this anyway with richer, validated facts.
    await requalify_lead(session, business.id, lead.id, sync_status=True)
    return OpenedVoiceLead(lead, created, conversation)
