"""Per-call transcript and analytics, computed entirely from the existing tables - Call,
Conversation, Message, Lead, Appointment - never a new one.

The transcript itself needs no new code: it is just the existing ``Message`` rows on the call's
``Conversation`` (``channel="voice"``), already fully populated by Phases C-G. This module's job is
the "analytics" half - turning those same rows, plus ``Call``/``Lead``/``Appointment``, into the
small set of derived facts a call-detail view needs (duration, status, turn counts, outcome) -
exactly the way ``app.services.priority.describe`` derives HOT/WARM/COLD from already-validated
score/urgency/stage: a pure function over real, already-measured data. Nothing here is written by
the model, stored anywhere new, or invented - it is either a stored column read back, or a count of
stored rows, or a small deterministic classifier over both.

Scoping note: a Lead's ``Conversation`` can span more than one ``Call`` (a customer who calls back -
see the "duplicate customer" tests). A per-call transcript must not double-count another call's
turns, so turn counts here are scoped to messages created within THIS call's own
``[first_event_at, last_event_at]`` window, not "every message this lead's conversation has ever
had" - Phase C already tracks both timestamps on every ``Call`` for exactly this reason.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFound
from app.db.models import Appointment, Call, Conversation, Lead, Message

AiOutcome = Literal[
    "qualified", "not_qualified", "human_handoff", "appointment", "follow_up_required"
]


@dataclass(frozen=True)
class VoiceCallSummary:
    call_id: UUID
    business_id: UUID
    lead_id: UUID | None
    conversation_id: UUID | None

    # -- call --------------------------------------------------------------------------------
    status: str  # a VoiceCallStatus value, as recorded on the Call row (Phase C/G)
    direction: str
    duration_seconds: int
    started_at: datetime
    ended_at: datetime | None  # None while the call has not yet reached a terminal status

    # -- conversation, scoped to this call's own time window --------------------------------
    customer_turns: int
    ai_turns: int
    human_transfer: bool  # this specific call's own status is "transferred" (Phase G)

    # -- lead / appointment, current state (never a fabricated historical snapshot) ---------
    qualified_lead: bool | None  # None: no lead is linked to this call at all
    appointment_outcome: str | None  # an Appointment.status made during this call's window, or
    # "none" if the lead has none from this window, or None if there is no lead to check

    ai_outcome: AiOutcome | None  # None only when this call has no lead attached


async def call_summary(session: AsyncSession, business_id: UUID, call_id: UUID) -> VoiceCallSummary:
    """Tenant-scoped: raises :class:`NotFound` for a call id that does not belong to this
    business, exactly like every other single-resource lookup in this codebase."""
    call = await session.scalar(
        select(Call).where(Call.id == call_id, Call.business_id == business_id)
    )
    if call is None:
        raise NotFound("Call not found")

    window_end = call.last_event_at
    customer_turns = 0
    ai_turns = 0
    lead: Lead | None = None
    conversation: Conversation | None = None
    qualified_lead: bool | None = None
    appointment_outcome: str | None = None
    ai_outcome: AiOutcome | None = None

    if call.lead_id is not None:
        lead = await session.get(Lead, call.lead_id)
        conversation = await session.scalar(
            select(Conversation).where(Conversation.lead_id == call.lead_id)
        )
        if conversation is not None:
            customer_turns, ai_turns = await _turn_counts(
                session, conversation.id, call.first_event_at, window_end
            )
        if lead is not None:
            qualified_lead = lead.qualification_status == "qualified"
            appointment_outcome = await _appointment_outcome(
                session, lead.id, call.first_event_at, window_end
            )
            ai_outcome = _ai_outcome(
                transferred=call.status == "transferred",
                needs_human=bool(conversation and conversation.needs_human),
                appointment_outcome=appointment_outcome,
                qualification_status=lead.qualification_status,
            )

    return VoiceCallSummary(
        call_id=call.id,
        business_id=call.business_id,
        lead_id=call.lead_id,
        conversation_id=conversation.id if conversation is not None else None,
        status=call.status,
        direction=call.direction,
        duration_seconds=call.duration_seconds or 0,
        started_at=call.first_event_at,
        ended_at=call.last_event_at if _is_terminal(call.status) else None,
        customer_turns=customer_turns,
        ai_turns=ai_turns,
        human_transfer=call.status == "transferred",
        qualified_lead=qualified_lead,
        appointment_outcome=appointment_outcome,
        ai_outcome=ai_outcome,
    )


_TERMINAL = frozenset({"completed", "no_answer", "busy", "failed", "transferred"})


def _is_terminal(status: str) -> bool:
    return status in _TERMINAL


async def _turn_counts(
    session: AsyncSession, conversation_id: UUID, start: datetime, end: datetime
) -> tuple[int, int]:
    rows = await session.execute(
        select(Message.direction, func.count(Message.id))
        .where(
            Message.conversation_id == conversation_id,
            Message.created_at >= start,
            Message.created_at <= end,
        )
        .group_by(Message.direction)
    )
    counts: dict[str, int] = {direction: count for direction, count in rows.all()}
    return counts.get("inbound", 0), counts.get("outbound", 0)


async def _appointment_outcome(
    session: AsyncSession, lead_id: UUID, start: datetime, end: datetime
) -> str:
    appointment = await session.scalar(
        select(Appointment)
        .where(
            Appointment.lead_id == lead_id,
            Appointment.created_at >= start,
            Appointment.created_at <= end,
        )
        .order_by(Appointment.created_at.desc())
        .limit(1)
    )
    return appointment.status if appointment is not None else "none"


def _ai_outcome(
    *, transferred: bool, needs_human: bool, appointment_outcome: str, qualification_status: str
) -> AiOutcome:
    """Matches the five outcomes the call-detail view names: Qualified / Not Qualified / Human
    Handoff / Appointment / Follow-up Required - each derived from fields already produced by the
    existing, unmodified engine, booking and handoff systems; nothing here decides anything new.

    A "pending" lead (the qualification rules' own in-progress state - still missing a required
    detail, not yet scored high enough) is reported as needing follow-up, not as disqualified:
    only the rules' own "disqualified" outcome (a blocker - an invalid phone, opted out, or the
    customer said they no longer want the service) is ever called Not Qualified.
    """
    if appointment_outcome in ("confirmed", "requested", "pending"):
        return "appointment"
    if transferred or needs_human:
        return "human_handoff"
    if qualification_status == "qualified":
        return "qualified"
    if qualification_status == "disqualified":
        return "not_qualified"
    return "follow_up_required"
