"""Booking inside the customer conversation.

Flow: once the qualification rules say BOOKING_REQUESTED, the backend reads the calendar and posts
the open times (``maybe_offer_slots``). The customer's next message is interpreted
deterministically (``handle_offer_reply``); a valid choice is booked through ``booking`` and only
that module's success path produces a confirmation. Claude writes none of this text.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.billing.plans import Feature
from app.core.errors import AppError
from app.db.models import (
    Appointment,
    Business,
    BusinessSettings,
    Conversation,
    Customer,
    Lead,
    Message,
)
from app.db.models.scheduling import ACTIVE_APPOINTMENT_STATUSES
from app.integrations.calendar.base import CalendarError
from app.integrations.calendar.factory import CalendarProviderFactory
from app.services.billing.entitlements import get_access
from app.services.notifications import notify_lead
from app.services.qualification import QualificationResult
from app.services.scheduling import messages
from app.services.scheduling.availability import find_slots, zone
from app.services.scheduling.booking import SlotUnavailable, book_appointment, get_connection
from app.services.scheduling.selection import parse_selection
from app.services.scheduling.slots import Slot

logger = logging.getLogger(__name__)

STATE_KEY = "booking"


@dataclass
class BookingReply:
    message: Message
    outcome: str  # chosen -> confirmed/requested | declined | ambiguous | slot_taken | failed


def booking_phase(conversation: Conversation) -> str | None:
    state = conversation.state.get(STATE_KEY)
    return state.get("phase") if isinstance(state, dict) else None


def _set_offer(conversation: Conversation, slots: list[Slot]) -> None:
    conversation.state = {
        **conversation.state,
        STATE_KEY: {
            "phase": "offered",
            "slots": [s.start.isoformat() for s in slots],
            "offered_at": datetime.now(UTC).isoformat(),
        },
    }


def _clear_offer(conversation: Conversation) -> None:
    conversation.state = {k: v for k, v in conversation.state.items() if k != STATE_KEY}


def _stored_slots(conversation: Conversation, duration_minutes: int) -> list[Slot]:
    from datetime import timedelta

    raw = conversation.state.get(STATE_KEY, {}).get("slots", [])
    return [
        Slot(s := datetime.fromisoformat(item), s + timedelta(minutes=duration_minutes))
        for item in raw
    ]


def _hand_off(conversation: Conversation, reason: str) -> None:
    conversation.needs_human = True
    conversation.handoff_reason = reason
    conversation.handoff_at = datetime.now(UTC)
    conversation.ai_enabled = False


async def _has_active_appointment(session: AsyncSession, lead_id: Any) -> bool:
    found = await session.scalar(
        select(Appointment.id).where(
            Appointment.lead_id == lead_id, Appointment.status.in_(ACTIVE_APPOINTMENT_STATUSES)
        )
    )
    return found is not None


async def maybe_offer_slots(
    session: AsyncSession,
    factory: CalendarProviderFactory,
    *,
    conversation: Conversation,
    lead: Lead,
    business: Business,
    settings: BusinessSettings | None,
    qualification: QualificationResult,
) -> Message | None:
    """After an AI turn: if the customer is ready to book, post the open times."""
    if settings is None or qualification.stage != "BOOKING_REQUESTED":
        return None
    if not (await get_access(session, business.id)).has_feature(Feature.CALENDAR_BOOKING):
        return None  # booking is a plan feature: the team arranges the visit instead
    if booking_phase(conversation) == "offered":
        return None
    if not conversation.ai_enabled or conversation.needs_human:
        return None
    if await _has_active_appointment(session, lead.id):
        return None
    connection = await get_connection(session, business.id)
    if connection is None:
        return None  # no calendar: the team arranges the visit manually
    tz = zone(settings.timezone)
    try:
        slots = await find_slots(
            session, factory(connection), connection, settings, business.id, lead=lead
        )
    except CalendarError as exc:
        logger.warning(
            "offer_skipped_calendar_error", extra={"kind": exc.kind, "lead_id": str(lead.id)}
        )
        return None
    except Exception as exc:  # an adapter bug must never cost the customer their reply
        logger.error(
            "offer_skipped_unexpected_error",
            extra={"type": type(exc).__name__, "lead_id": str(lead.id)},
        )
        return None
    if not slots:
        _hand_off(conversation, "no_availability")
        return await messages.post_to_conversation(
            session,
            conversation,
            messages.no_availability(),
            {"booking": {"event": "no_availability"}},
        )
    _set_offer(conversation, slots)
    return await messages.post_to_conversation(
        session,
        conversation,
        messages.offer(slots, tz),
        {"booking": {"event": "offer", "slots": [s.start.isoformat() for s in slots]}},
    )


async def handle_offer_reply(
    session: AsyncSession,
    factory: CalendarProviderFactory,
    *,
    conversation: Conversation,
    lead: Lead,
    customer: Customer,
    business: Business,
    settings: BusinessSettings,
    text: str,
) -> BookingReply | None:
    """Interpret a reply to an offer. Returns None if the message is not about the offer, so the
    normal assistant handles it (the offer stays open)."""
    tz = zone(settings.timezone)
    options = _stored_slots(conversation, settings.appointment_duration_minutes)
    selection = parse_selection(text, options, tz)

    async def reply(body: str, outcome: str, **meta: Any) -> BookingReply:
        message = await messages.post_to_conversation(
            session, conversation, body, {"booking": {"event": outcome, **meta}}
        )
        return BookingReply(message, outcome)

    if selection.kind == "none":
        return None
    if selection.kind == "decline":
        _clear_offer(conversation)
        _hand_off(conversation, "no_suitable_slot")
        return await reply(messages.declined(), "declined")
    if selection.kind == "ambiguous":
        return await reply(messages.which_one(options, tz), "ambiguous")

    chosen = options[selection.index or 0]
    try:
        appointment = await book_appointment(
            session,
            factory,
            business=business,
            settings=settings,
            lead=lead,
            customer=customer,
            starts_at=chosen.start,
            source="ai",
            notify_customer=False,  # this reply below IS the customer message
        )
    except SlotUnavailable:
        fresh = await _fresh_slots(session, factory, business, settings, lead)
        if not fresh:
            _clear_offer(conversation)
            _hand_off(conversation, "no_availability")
            return await reply(messages.no_availability(), "no_availability")
        _set_offer(conversation, fresh)
        return await reply(messages.slot_taken(fresh, tz), "slot_taken")
    except AppError as exc:  # calendar down, not connected, already booked...
        logger.warning("booking_failed", extra={"code": exc.code, "lead_id": str(lead.id)})
        _clear_offer(conversation)
        if exc.code == "already_booked":
            return await reply(messages.already_has_appointment(), "already_booked")
        _hand_off(conversation, "booking_failed")
        return await reply(messages.failed(), "failed", code=exc.code)

    _clear_offer(conversation)
    when = appointment.starts_at.astimezone(tz).strftime("%a %d %b, %H:%M")
    await notify_lead(
        session,
        lead,
        "appointment.confirmed" if appointment.status == "confirmed" else "appointment.requested",
        "Appointment "
        + ("booked" if appointment.status == "confirmed" else "requested")
        + " by {who}",
        f"{when} ({settings.timezone})"
        + ("" if appointment.status == "confirmed" else ". Approve it to confirm."),
        conversation_id=conversation.id,
        extra={"appointment_id": str(appointment.id)},
        dedupe=f"appointment:{appointment.id}",
    )
    if appointment.status == "confirmed":
        body = messages.confirmed(appointment.starts_at, tz, business.name)
    else:  # owner approval mode: honest about it not being booked yet
        body = messages.requested(appointment.starts_at, tz)
    return await reply(body, appointment.status, appointment_id=str(appointment.id))


async def _fresh_slots(
    session: AsyncSession,
    factory: CalendarProviderFactory,
    business: Business,
    settings: BusinessSettings,
    lead: Lead,
) -> list[Slot]:
    connection = await get_connection(session, business.id)
    if connection is None:
        return []
    try:
        return await find_slots(
            session, factory(connection), connection, settings, business.id, lead=lead
        )
    except CalendarError:
        return []
    except (
        Exception
    ) as exc:  # same rule as maybe_offer_slots: fail closed, keep the conversation alive
        logger.error("slots_unexpected_error", extra={"type": type(exc).__name__})
        return []
