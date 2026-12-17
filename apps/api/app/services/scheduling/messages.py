"""Customer-facing booking messages. Written by the backend, never by the model.

Only :func:`confirmed` may say an appointment is booked, and it is only called after the calendar
has confirmed the event.
"""

from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Appointment, Conversation, Message
from app.services.messaging.outbound import delivery_fields
from app.services.scheduling.slots import Slot, format_slot


def _when(start: datetime, tz: ZoneInfo) -> str:
    return f"{format_slot(Slot(start, start), tz)} ({tz.key})"


def offer(slots: list[Slot], tz: ZoneInfo) -> str:
    lines = "\n".join(f"{i}) {format_slot(s, tz)}" for i, s in enumerate(slots, 1))
    return (
        f"These times are open (times shown in {tz.key}):\n{lines}\n"
        'Reply with the number of the one you\'d like, or say "none" if none of them work.'
    )


def which_one(slots: list[Slot], tz: ZoneInfo) -> str:
    return "Sorry, I wasn't sure which one you meant.\n" + offer(slots, tz)


def slot_taken(slots: list[Slot], tz: ZoneInfo) -> str:
    return "Sorry, that time was just taken. " + offer(slots, tz)


def declined() -> str:
    return "No problem. I've asked the team to contact you to arrange a time that suits you."


def no_availability() -> str:
    return "I couldn't find an open time in the next two weeks, so I've asked the team to contact you to arrange one."


def failed() -> str:
    return (
        "I'm sorry, I couldn't complete that booking just now, so nothing has been booked. "
        "I've asked the team to contact you to sort it out."
    )


def requested(start: datetime, tz: ZoneInfo) -> str:
    return (
        f"Thanks! I've noted {_when(start, tz)} and asked the team to confirm it. "
        "It is not booked until they do; we'll message you as soon as it is."
    )


def confirmed(start: datetime, tz: ZoneInfo, business_name: str) -> str:
    return (
        f"You're booked with {business_name} for {_when(start, tz)}. "
        "Your appointment is confirmed. Reply here if you need to change it."
    )


def rescheduled(start: datetime, tz: ZoneInfo) -> str:
    return (
        f"Your appointment has been moved to {_when(start, tz)}. It is confirmed in our calendar."
    )


def cancelled(start: datetime, tz: ZoneInfo) -> str:
    return f"Your appointment on {_when(start, tz)} has been cancelled. Reply here if you'd like to book another time."


def already_has_appointment() -> str:
    return "You already have an appointment with us; the team will be in touch about any changes."


async def post_to_conversation(
    session: AsyncSession, conversation: Conversation, body: str, meta: dict[str, Any]
) -> Message:
    at = datetime.now(UTC)
    message = Message(
        business_id=conversation.business_id,
        conversation_id=conversation.id,
        direction="outbound",
        sender_type="ai",
        message_type="text",
        body=body,
        ai_metadata=meta,
        created_at=at,
        **delivery_fields(at, conversation.customer.phone),
    )
    session.add(message)
    conversation.last_outbound_at = at
    conversation.last_message_at = at
    conversation.last_message_preview = body[:200]
    return message


async def notify_customer(
    session: AsyncSession, appointment: Appointment, event: str, body: str
) -> Message | None:
    """Tell the customer about an appointment change, in the lead's conversation (if any)."""
    conversation = await session.scalar(
        select(Conversation).where(Conversation.lead_id == appointment.lead_id)
    )
    if conversation is None:
        return None
    return await post_to_conversation(
        session, conversation, body, {"appointment": {"id": str(appointment.id), "event": event}}
    )
