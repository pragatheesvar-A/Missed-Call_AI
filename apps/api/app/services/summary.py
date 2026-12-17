"""The business summary: what actually happened in the last N days, and a plain reading of it.

Two parts, never mixed:

* ``measured``: counted from the business own records (calls, leads, messages, appointments).
  No estimate, no model.
* ``interpretation``: sentences produced by fixed rules from those numbers. Each one names the
  measured fields it is computed from, and none introduces a number that is not in ``measured``.

No language model writes any figure here. (A model may later be asked to phrase the
interpretation; it would be given only the measured block and never trusted to add facts.)
"""

from collections import Counter
from datetime import datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Appointment, BusinessSettings, Conversation, Lead, Message
from app.domain import OPEN_LEAD_STATUSES
from app.schemas.insights import BusinessSummary, Measured, Observation, PeakWindow
from app.services.insights import MAX_ROWS, _clock, _zone, missed_hours
from app.services.priority import describe

MIN_FOR_A_RATE = 3  # below this many a percentage would mislead


async def _peak_window(
    session: AsyncSession, business_id: UUID, since: datetime, zone: ZoneInfo
) -> PeakWindow | None:
    """The three consecutive local hours with the most customer messages."""
    times = (
        await session.scalars(
            select(Message.created_at)
            .where(
                Message.business_id == business_id,
                Message.direction == "inbound",
                Message.created_at >= since,
            )
            .limit(MAX_ROWS)
        )
    ).all()
    per_hour = [0] * 24
    for moment in times:
        per_hour[moment.astimezone(zone).hour] += 1
    best: PeakWindow | None = None
    for start in range(22):
        total = sum(per_hour[start : start + 3])
        if total and (best is None or total > best.messages):
            best = PeakWindow(start_hour=start, messages=total)
    return best


def interpret(m: Measured) -> list[Observation]:
    """Plain-language readings of the measured numbers. Every sentence names its basis."""
    out: list[Observation] = []
    if m.missed_calls >= MIN_FOR_A_RATE:
        rate = round(100 * m.replied / m.missed_calls)
        out.append(
            Observation(
                text=f"{m.replied} of {m.missed_calls} missed-call customers wrote back ({rate}%).",
                basis=["replied", "missed_calls"],
            )
        )
    if m.replied >= MIN_FOR_A_RATE and m.appointments:
        out.append(
            Observation(
                text=(
                    f"{m.appointments} appointment(s) were created while "
                    f"{m.replied} customers replied."
                ),
                basis=["appointments", "replied"],
            )
        )
    if m.open_hot_without_appointment:
        out.append(
            Observation(
                text=(
                    f"{m.open_hot_without_appointment} hot lead(s) have no appointment yet. "
                    "They are your best chance to win work."
                ),
                basis=["open_hot_without_appointment"],
            )
        )
    if m.top_service and m.top_service_count >= 2:
        out.append(
            Observation(
                text=f"Most requested service: {m.top_service} ({m.top_service_count} leads).",
                basis=["top_service", "top_service_count"],
            )
        )
    if m.peak_customer_window and m.peak_customer_window.messages >= MIN_FOR_A_RATE:
        w = m.peak_customer_window
        out.append(
            Observation(
                text=(
                    f"Customers write most between {_clock(w.start_hour)} and "
                    f"{_clock(w.start_hour + 3)} ({w.messages} messages)."
                ),
                basis=["peak_customer_window"],
            )
        )
    if m.avg_first_response_seconds is not None and m.followed_up >= 2:
        out.append(
            Observation(
                text=(
                    "The first message goes out about "
                    f"{m.avg_first_response_seconds} s after the call."
                ),
                basis=["avg_first_response_seconds"],
            )
        )
    return out


async def business_summary(
    session: AsyncSession, business_id: UUID, days: int, now: datetime
) -> BusinessSummary:
    since = now - timedelta(days=days)
    settings = await session.get(BusinessSettings, business_id)
    zone = _zone(settings.timezone if settings else None)
    hours = await missed_hours(session, business_id, days, now)

    leads = (
        await session.scalars(
            select(Lead)
            .where(
                Lead.business_id == business_id,
                Lead.source == "missed_call",
                Lead.created_at >= since,
            )
            .limit(MAX_ROWS)
        )
    ).all()
    ids = [lead.id for lead in leads]
    replied = 0
    if ids:
        replied = int(
            await session.scalar(
                select(func.count(Conversation.id)).where(
                    Conversation.lead_id.in_(ids), Conversation.last_inbound_at.is_not(None)
                )
            )
            or 0
        )
    top = Counter(lead.service_type for lead in leads if lead.service_type).most_common(1)
    gaps = [
        int((lead.first_response_at - lead.missed_call_at).total_seconds())
        for lead in leads
        if lead.first_response_at
        and lead.missed_call_at
        and lead.first_response_at >= lead.missed_call_at
    ]
    appointments = int(
        await session.scalar(
            select(func.count(Appointment.id)).where(
                Appointment.business_id == business_id,
                Appointment.created_at >= since,
                Appointment.status.in_(("requested", "pending", "confirmed", "completed")),
            )
        )
        or 0
    )
    open_rows = (
        await session.execute(
            select(
                Lead.id,
                Lead.status,
                Lead.urgency,
                Lead.qualification_score,
                Lead.qualification_state,
            )
            .where(Lead.business_id == business_id, Lead.status.in_(OPEN_LEAD_STATUSES))
            .limit(MAX_ROWS)
        )
    ).all()
    hot = [
        r.id
        for r in open_rows
        if describe(r.status, r.urgency, r.qualification_score, r.qualification_state).level
        == "HOT"
    ]
    booked: set[UUID] = set()
    if hot:
        booked = set(
            (
                await session.scalars(
                    select(Appointment.lead_id).where(
                        Appointment.lead_id.in_(hot),
                        Appointment.status.in_(("requested", "pending", "confirmed")),
                    )
                )
            ).all()
        )
    measured = Measured(
        missed_calls=hours.total,
        followed_up=sum(1 for lead in leads if lead.first_response_at),
        replied=replied,
        qualified=sum(1 for lead in leads if lead.qualification_status == "qualified"),
        appointments=appointments,
        open_hot_without_appointment=len([i for i in hot if i not in booked]),
        top_service=top[0][0] if top else None,
        top_service_count=top[0][1] if top else 0,
        peak_customer_window=await _peak_window(session, business_id, since, zone),
        avg_first_response_seconds=round(sum(gaps) / len(gaps)) if gaps else None,
    )
    return BusinessSummary(
        days=days,
        timezone=str(zone),
        measured=measured,
        interpretation=interpret(measured),
        interpretation_source="rules",
    )
