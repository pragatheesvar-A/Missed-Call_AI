"""Combines working hours, the connected calendar and our own appointments into open slots."""

import logging
from datetime import UTC, date, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Appointment, BusinessSettings, CalendarConnection, Lead
from app.db.models.scheduling import ACTIVE_APPOINTMENT_STATUSES
from app.integrations.calendar.base import CalendarProvider
from app.integrations.calendar.factory import persist_rotated_refresh
from app.services.scheduling import slots as slot_maths
from app.services.scheduling.slots import HORIZON_DAYS, MAX_OFFERED, Slot

logger = logging.getLogger(__name__)

PENDING_TTL = timedelta(minutes=5)


def zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return ZoneInfo("UTC")


async def expire_stale_pending(
    session: AsyncSession, business_id: UUID, now: datetime | None = None
) -> int:
    """A 'pending' appointment holds a slot only while its calendar call is in flight. If the
    process died mid-call the hold would leak, so old ones are failed. (The calendar event id is
    derived from the appointment id, so a retry can never create a duplicate.)"""
    cutoff = (now or datetime.now(UTC)) - PENDING_TTL
    result = await session.execute(
        update(Appointment)
        .where(
            Appointment.business_id == business_id,
            Appointment.status == "pending",
            Appointment.created_at < cutoff,
        )
        .values(status="failed", calendar_error="stale_pending")
    )
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


async def busy_intervals(
    session: AsyncSession,
    provider: CalendarProvider,
    connection: CalendarConnection,
    business_id: UUID,
    *,
    start: datetime,
    end: datetime,
    tz: str,
    exclude: Appointment | None = None,
) -> list[tuple[datetime, datetime]]:
    """Busy time from the calendar (Google) plus our active appointments. ``exclude`` skips one
    appointment's own event/row, so it can be moved without conflicting with itself."""
    busy: list[tuple[datetime, datetime]] = []
    own_event = exclude.google_event_id if exclude else None
    for interval in await provider.list_busy(
        calendar_id=connection.calendar_id, start=start, end=end, tz=tz
    ):
        if own_event and interval.event_id == own_event:
            continue
        busy.append((interval.start, interval.end))
    persist_rotated_refresh(connection, provider)

    rows = await session.scalars(
        select(Appointment).where(
            Appointment.business_id == business_id,
            Appointment.status.in_(ACTIVE_APPOINTMENT_STATUSES),
            Appointment.starts_at < end,
            Appointment.ends_at > start,
        )
    )
    for appointment in rows:
        if exclude is None or appointment.id != exclude.id:
            busy.append((appointment.starts_at, appointment.ends_at))
    return busy


async def find_slots(
    session: AsyncSession,
    provider: CalendarProvider,
    connection: CalendarConnection,
    settings: BusinessSettings,
    business_id: UUID,
    *,
    lead: Lead | None = None,
    now: datetime | None = None,
    from_date: date | None = None,
    only_date: date | None = None,
    max_slots: int | None = MAX_OFFERED,
    exclude: Appointment | None = None,
) -> list[Slot]:
    """Open slots, best matches for the lead's preference first. ``max_slots=None`` returns them all."""
    now = now or datetime.now(UTC)
    tz = zone(settings.timezone)
    await expire_stale_pending(session, business_id, now)
    first = from_date or now.astimezone(tz).date()
    window_start = now
    window_end = datetime.combine(
        only_date or first + timedelta(days=HORIZON_DAYS + 1), datetime.min.time(), tzinfo=tz
    ).astimezone(UTC)
    if only_date:
        window_end += timedelta(days=1)
        window_start = min(
            now, datetime.combine(only_date, datetime.min.time(), tzinfo=tz).astimezone(UTC)
        )
    busy = await busy_intervals(
        session,
        provider,
        connection,
        business_id,
        start=window_start,
        end=window_end,
        tz=settings.timezone,
        exclude=exclude,
    )
    slots = slot_maths.generate_slots(
        now=now,
        tz=tz,
        working_hours=settings.working_hours,
        duration_minutes=settings.appointment_duration_minutes,
        busy=busy,
        from_date=from_date,
        only_date=only_date,
    )
    if max_slots is None:
        return slots
    return slot_maths.pick_offers(
        slots,
        tz,
        preferred_date=lead.preferred_date if lead else None,
        preferred_time=lead.preferred_time if lead else None,
        max_slots=max_slots,
    )
