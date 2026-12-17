"""Owner insights, computed from data the app already stores. No AI model or provider is called.

* ``revenue``       what missed calls turned into (an *estimate*, once the owner set a job value)
* ``missed_hours``  when calls are missed, as a weekday x hour grid in the business's own time zone
* ``actions``       the short ranked list of things that need a person right now

All rules are deterministic so the screen can explain itself and tests can pin every one of them.
"""

from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import Appointment, BusinessSettings, Call, Conversation, Lead
from app.domain import OPEN_LEAD_STATUSES
from app.schemas.insights import (
    ActionItem,
    ActionsOut,
    Busiest,
    MissedHoursOut,
    RevenueOut,
)

DAY_KEYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MIN_CALLS_FOR_ADVICE = 5  # below this a pattern is noise, so no advice is given
MAX_ROWS = 20_000  # a hard ceiling so a huge account cannot make this endpoint slow
QUIET_AFTER = timedelta(hours=24)
QUALIFIED_WAIT = timedelta(hours=1)
ACTION_LIMIT = 8


# ----------------------------------------------------------------------------------- revenue


async def revenue(session: AsyncSession, business_id: UUID, days: int, now: datetime) -> RevenueOut:
    """Leads that came from a missed call in the last ``days``, and how many were booked / done.

    ``estimated`` counts booked and completed jobs (a booking can still fall through); ``confirmed``
    counts only completed ones. Both are ``None`` until the owner has set an average job value.
    """
    since = now - timedelta(days=days)
    rows = await session.execute(
        select(Lead.status, func.count(Lead.id))
        .where(
            Lead.business_id == business_id,
            Lead.source == "missed_call",
            Lead.created_at >= since,
        )
        .group_by(Lead.status)
    )
    by_status = {status: count for status, count in rows.all()}
    value = await session.scalar(
        select(BusinessSettings.average_job_value_paise).where(
            BusinessSettings.business_id == business_id
        )
    )
    booked, completed = by_status.get("booked", 0), by_status.get("completed", 0)
    return RevenueOut(
        days=days,
        currency="INR",
        average_job_value_paise=value,
        missed_call_leads=sum(by_status.values()),
        booked=booked,
        completed=completed,
        estimated_paise=(booked + completed) * value if value is not None else None,
        confirmed_paise=completed * value if value is not None else None,
    )


# ----------------------------------------------------------------------------- missed hours


def _zone(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name or "UTC")
    except Exception:
        import logging as _log

        _log.getLogger(__name__).warning(
            "invalid_timezone_fallback_to_utc", extra={"timezone": name}
        )
        return ZoneInfo("UTC")


def is_open(working_hours: dict[str, Any], weekday: int, hour: int) -> bool | None:
    """Open at any point during this clock hour? ``None`` when no hours are set at all."""
    if not any(working_hours.get(day) for day in DAY_KEYS):
        return None
    slot_start, slot_end = hour * 60, hour * 60 + 60
    for window in working_hours.get(DAY_KEYS[weekday]) or []:
        try:
            sh, sm = map(int, str(window["start"]).split(":"))
            eh, em = map(int, str(window["end"]).split(":"))
        except (KeyError, ValueError):
            continue
        if sh * 60 + sm < slot_end and eh * 60 + em > slot_start:
            return True
    return False


def _clock(hour: int) -> str:
    return f"{hour % 24:02d}:00"


def busiest_window(grid: list[list[int]]) -> Busiest | None:
    """The two consecutive hours (same day) with most missed calls; the earlier wins a tie."""
    best: Busiest | None = None
    for weekday, row in enumerate(grid):
        for hour in range(23):
            count = row[hour] + row[hour + 1]
            if count and (best is None or count > best.count):
                best = Busiest(
                    weekday=weekday, day=DAY_NAMES[weekday], start_hour=hour, count=count
                )
    return best


def advice(
    grid: list[list[int]], total: int, outside: int | None, working_hours: dict[str, Any]
) -> tuple[Busiest | None, str | None]:
    busiest = busiest_window(grid)
    if busiest is None or total < MIN_CALLS_FOR_ADVICE:
        return busiest, None
    window = f"{busiest.day} {_clock(busiest.start_hour)}-{_clock(busiest.start_hour + 2)}"
    share = round(100 * busiest.count / total)
    open_then = is_open(working_hours, busiest.weekday, busiest.start_hour)
    parts = [f"{share}% of your missed calls ({busiest.count} of {total}) come {window}."]
    if open_then is False:
        parts.append(
            "You are closed then. The assistant still replies, so consider offering call-backs "
            "or opening earlier or later that day."
        )
    elif open_then is True:
        parts.append("You are open then, so having someone free to pick up would win those calls.")
    if outside is not None and outside * 2 > total:
        parts.append(
            f"Over half of all missed calls ({outside} of {total}) are outside your hours."
        )
    return busiest, " ".join(parts)


async def missed_hours(
    session: AsyncSession, business_id: UUID, days: int, now: datetime
) -> MissedHoursOut:
    """Missed calls by weekday and hour. A call counts once, whether it came from the telephony
    provider (a ``calls`` row) or a webhook that only produced a lead."""
    settings = await session.get(BusinessSettings, business_id)
    zone = _zone(settings.timezone if settings else None)
    working_hours: dict[str, Any] = settings.working_hours if settings else {}
    since = now - timedelta(days=days)

    call_times = (
        await session.scalars(
            select(Call.first_event_at)
            .where(
                Call.business_id == business_id,
                Call.is_missed.is_(True),
                Call.first_event_at >= since,
            )
            .limit(MAX_ROWS)
        )
    ).all()
    lead_times = (
        await session.scalars(
            select(func.coalesce(Lead.missed_call_at, Lead.created_at))
            .where(
                Lead.business_id == business_id,
                Lead.source == "missed_call",
                func.coalesce(Lead.missed_call_at, Lead.created_at) >= since,
                ~select(Call.id).where(Call.lead_id == Lead.id, Call.is_missed.is_(True)).exists(),
            )
            .limit(MAX_ROWS)
        )
    ).all()

    grid = [[0] * 24 for _ in range(7)]
    outside = 0
    total = 0
    known_hours = any(working_hours.get(day) for day in DAY_KEYS)
    for moment in [*call_times, *lead_times]:
        local = moment.astimezone(zone)
        grid[local.weekday()][local.hour] += 1
        total += 1
        if known_hours and not is_open(working_hours, local.weekday(), local.hour):
            outside += 1
    outside_count = outside if known_hours else None
    busiest, suggestion = advice(grid, total, outside_count, working_hours)
    return MissedHoursOut(
        days=days,
        timezone=str(zone),
        total=total,
        outside_hours=outside_count,
        grid=grid,
        busiest=busiest,
        suggestion=suggestion,
    )


# ------------------------------------------------------------------------------------ actions

Kind = Literal["urgent", "needs_person", "approve_booking", "qualified_waiting", "gone_quiet"]
PRIORITY: dict[str, int] = {
    "urgent": 100,
    "needs_person": 80,
    "approve_booking": 70,
    "qualified_waiting": 50,
    "gone_quiet": 30,
}


def _who(lead: Lead) -> str:
    return lead.customer_name or lead.customer.name or lead.customer.phone


def _ago(since: datetime, now: datetime) -> str:
    minutes = max(0, int((now - since).total_seconds() // 60))
    if minutes < 60:
        return f"{minutes} min"
    hours = minutes // 60
    return f"{hours} h" if hours < 48 else f"{hours // 24} days"


def rank(candidates: list[ActionItem]) -> list[ActionItem]:
    """Highest priority first, then the longest-waiting. One item per lead: a person who is both
    urgent and waiting for a human is one task, shown as the more important of the two."""
    latest = datetime.max.replace(tzinfo=UTC)
    ordered = sorted(candidates, key=lambda a: (-a.priority, a.since or latest))
    seen: set[UUID] = set()
    kept: list[ActionItem] = []
    for item in ordered:
        if item.kind != "approve_booking" and item.lead_id is not None:
            if item.lead_id in seen:
                continue
            seen.add(item.lead_id)
        kept.append(item)
    return kept


async def actions(session: AsyncSession, business_id: UUID, now: datetime) -> ActionsOut:
    found: list[ActionItem] = []
    open_lead = Lead.status.in_(OPEN_LEAD_STATUSES)

    urgent = await session.scalars(
        select(Lead)
        .where(Lead.business_id == business_id, open_lead, Lead.qualification_state == "URGENT")
        .options(selectinload(Lead.customer), selectinload(Lead.conversation))
        .limit(50)
    )
    for lead in urgent:
        found.append(
            ActionItem(
                kind="urgent",
                priority=PRIORITY["urgent"],
                title=f"Urgent: {_who(lead)}",
                detail=lead.ai_summary
                or f"Possible emergency ({lead.service_type or 'service request'}).",
                since=lead.created_at,
                lead_id=lead.id,
                conversation_id=lead.conversation_id,
            )
        )

    waiting = await session.scalars(
        select(Conversation)
        .join(Lead, Lead.id == Conversation.lead_id)
        .where(
            Conversation.business_id == business_id,
            Conversation.needs_human.is_(True),
            Conversation.status == "open",
            open_lead,
        )
        .options(
            selectinload(Conversation.lead).selectinload(Lead.customer),
        )
        .limit(50)
    )
    for conv in waiting:
        since = conv.handoff_at or conv.last_message_at
        found.append(
            ActionItem(
                kind="needs_person",
                priority=PRIORITY["needs_person"],
                title=f"{_who(conv.lead)} is waiting for a person",
                detail=f"Waiting {_ago(since, now)}." if since else "Waiting for a reply.",
                since=since,
                lead_id=conv.lead_id,
                conversation_id=conv.id,
            )
        )

    requested = await session.scalars(
        select(Appointment)
        .where(
            Appointment.business_id == business_id,
            Appointment.status == "requested",
            Appointment.starts_at > now,
        )
        .options(
            selectinload(Appointment.lead).selectinload(Lead.customer),
            selectinload(Appointment.lead).selectinload(Lead.conversation),
        )
        .limit(50)
    )
    for appt in requested:
        local = appt.starts_at.astimezone(_zone(appt.timezone))
        found.append(
            ActionItem(
                kind="approve_booking",
                priority=PRIORITY["approve_booking"],
                title=f"Approve the visit for {_who(appt.lead)}",
                detail=f"Requested for {local:%a %d %b, %H:%M}.",
                since=appt.created_at,
                lead_id=appt.lead_id,
                conversation_id=appt.lead.conversation_id,
                appointment_id=appt.id,
            )
        )

    qualified = await session.scalars(
        select(Lead)
        .where(
            Lead.business_id == business_id,
            Lead.status == "qualified",
            or_(Lead.qualified_at.is_(None), Lead.qualified_at < now - QUALIFIED_WAIT),
            ~select(Appointment.id)
            .where(
                Appointment.lead_id == Lead.id,
                Appointment.status.in_(("requested", "pending", "confirmed")),
            )
            .exists(),
        )
        .options(selectinload(Lead.customer), selectinload(Lead.conversation))
        .limit(50)
    )
    for lead in qualified:
        found.append(
            ActionItem(
                kind="qualified_waiting",
                priority=PRIORITY["qualified_waiting"],
                title=f"{_who(lead)} is qualified but not booked",
                detail=(
                    f"{lead.service_type or 'Service request'} in {lead.location or 'their area'}."
                ),
                since=lead.qualified_at or lead.created_at,
                lead_id=lead.id,
                conversation_id=lead.conversation_id,
            )
        )

    quiet = await session.scalars(
        select(Conversation)
        .join(Lead, Lead.id == Conversation.lead_id)
        .where(
            Conversation.business_id == business_id,
            Conversation.status == "open",
            Lead.status.in_(("new", "contacted", "engaged")),
            Conversation.last_outbound_at.is_not(None),
            Conversation.last_outbound_at < now - QUIET_AFTER,
            or_(
                Conversation.last_inbound_at.is_(None),
                Conversation.last_inbound_at < Conversation.last_outbound_at,
            ),
        )
        .options(
            selectinload(Conversation.lead).selectinload(Lead.customer),
        )
        .limit(50)
    )
    for conv in quiet:
        last_out = conv.last_outbound_at
        if last_out is None:  # excluded by the query; keeps the type checker honest
            continue
        found.append(
            ActionItem(
                kind="gone_quiet",
                priority=PRIORITY["gone_quiet"],
                title=f"{_who(conv.lead)} has not replied",
                detail=f"No answer for {_ago(last_out, now)}. Follow up or close the lead.",
                since=last_out,
                lead_id=conv.lead_id,
                conversation_id=conv.id,
            )
        )

    ranked = rank(found)
    return ActionsOut(total=len(ranked), items=ranked[:ACTION_LIMIT])
