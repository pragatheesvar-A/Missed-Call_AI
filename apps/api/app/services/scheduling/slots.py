"""Pure availability maths: no database, no calendar, no clock (``now`` is passed in).

All storage and comparison is in UTC; working hours are interpreted in the business's IANA time
zone, so DST changes are handled by the zone rules rather than by adding 24 hours.
"""

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

DAY_KEYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")  # date.weekday() order
SLOT_STEP_MINUTES = 30
MIN_NOTICE_MINUTES = 120
HORIZON_DAYS = 14
MAX_OFFERED = 5
MAX_PER_DAY = 2


@dataclass(frozen=True, order=True)
class Slot:
    start: datetime  # aware, UTC
    end: datetime


def _parse_hhmm(value: str) -> time:
    hour, minute = value.split(":")
    return time(int(hour), int(minute))


def _to_utc(day: date, at: time, tz: ZoneInfo) -> datetime | None:
    """Local wall-clock -> UTC, or None if that wall-clock time does not exist (DST gap)."""
    naive = datetime.combine(day, at)
    utc = naive.replace(tzinfo=tz).astimezone(UTC)
    if utc.astimezone(tz).replace(tzinfo=None) != naive:
        return None
    return utc


def day_ranges(
    day: date, tz: ZoneInfo, working_hours: dict[str, Any]
) -> list[tuple[datetime, datetime]]:
    ranges: list[tuple[datetime, datetime]] = []
    for item in working_hours.get(DAY_KEYS[day.weekday()], []) or []:
        start = _to_utc(day, _parse_hhmm(item["start"]), tz)
        end = _to_utc(day, _parse_hhmm(item["end"]), tz)
        if start is not None and end is not None and end > start:
            ranges.append((start, end))
    return ranges


def generate_slots(
    *,
    now: datetime,
    tz: ZoneInfo,
    working_hours: dict[str, Any],
    duration_minutes: int,
    busy: list[tuple[datetime, datetime]],
    horizon_days: int = HORIZON_DAYS,
    min_notice_minutes: int = MIN_NOTICE_MINUTES,
    step_minutes: int = SLOT_STEP_MINUTES,
    from_date: date | None = None,
    only_date: date | None = None,
) -> list[Slot]:
    """Every bookable slot: inside working hours, after the minimum notice, and not overlapping
    anything in ``busy``. Chronological."""
    earliest = now + timedelta(minutes=min_notice_minutes)
    first_day = from_date or now.astimezone(tz).date()
    days = (
        [only_date]
        if only_date
        else [first_day + timedelta(days=i) for i in range(horizon_days + 1)]
    )
    duration = timedelta(minutes=duration_minutes)
    step = timedelta(minutes=step_minutes)
    slots: list[Slot] = []
    for day in days:
        for range_start, range_end in day_ranges(day, tz, working_hours):
            start = range_start
            while start + duration <= range_end:
                end = start + duration
                if start >= earliest and not any(b0 < end and b1 > start for b0, b1 in busy):
                    slots.append(Slot(start, end))
                start += step
    return sorted(slots)


# ---------------------------------------------------------------------------------------------
# ranking by the customer's stated preference
# ---------------------------------------------------------------------------------------------

_WINDOWS = {
    "morning": (6 * 60, 12 * 60),
    "afternoon": (12 * 60, 17 * 60),
    "evening": (17 * 60, 21 * 60),
}
_CLOCK = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?", re.IGNORECASE)


def parse_time_hint(text: str | None) -> tuple[int | None, tuple[int, int] | None]:
    """Free text like "morning", "4pm", "16:30" -> (target minutes, window). Best effort."""
    if not text:
        return None, None
    lowered = text.lower()
    for name, window in _WINDOWS.items():
        if name in lowered:
            return None, window
    match = _CLOCK.search(lowered)
    if match and (match.group(3) or match.group(2)):
        hour = int(match.group(1))
        minute = int(match.group(2) or 0)
        meridiem = (match.group(3) or "").replace(".", "")
        if meridiem == "pm" and hour < 12:
            hour += 12
        if meridiem == "am" and hour == 12:
            hour = 0
        if 0 <= hour < 24 and 0 <= minute < 60:
            return hour * 60 + minute, None
    return None, None


def _time_distance(
    slot: Slot, tz: ZoneInfo, target: int | None, window: tuple[int, int] | None
) -> int:
    local = slot.start.astimezone(tz)
    minutes = local.hour * 60 + local.minute
    if target is not None:
        return abs(minutes - target)
    if window is not None:
        low, high = window
        return 0 if low <= minutes < high else min(abs(minutes - low), abs(minutes - high))
    return 0


def pick_offers(
    slots: list[Slot],
    tz: ZoneInfo,
    *,
    preferred_date: date | None,
    preferred_time: str | None,
    max_slots: int = MAX_OFFERED,
    per_day: int = MAX_PER_DAY,
) -> list[Slot]:
    """Choose a few slots close to what the customer asked for, spread over days, in time order."""
    target, window = parse_time_hint(preferred_time)

    def key(slot: Slot) -> tuple[int, int, datetime]:
        local_day = slot.start.astimezone(tz).date()
        day_key = (
            abs((local_day - preferred_date).days) if preferred_date else local_day.toordinal()
        )
        return day_key, _time_distance(slot, tz, target, window), slot.start

    chosen: list[Slot] = []
    per_day_count: dict[date, int] = {}
    for slot in sorted(slots, key=key):
        day = slot.start.astimezone(tz).date()
        if per_day_count.get(day, 0) >= per_day:
            continue
        chosen.append(slot)
        per_day_count[day] = per_day_count.get(day, 0) + 1
        if len(chosen) == max_slots:
            break
    return sorted(chosen)


def format_slot(slot: Slot, tz: ZoneInfo) -> str:
    local = slot.start.astimezone(tz)
    return f"{local.strftime('%a')} {local.day} {local.strftime('%b')}, {local.strftime('%H:%M')}"
