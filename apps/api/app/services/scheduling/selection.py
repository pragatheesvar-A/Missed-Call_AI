"""Deterministically reads which offered time a customer picked. No AI involved: a booking must
never hinge on a model's interpretation."""

import re
from dataclasses import dataclass
from typing import Literal
from zoneinfo import ZoneInfo

from app.services.scheduling.slots import Slot

Kind = Literal["chosen", "ambiguous", "decline", "none"]


@dataclass(frozen=True)
class Selection:
    kind: Kind
    index: int | None = None  # 0-based into the offered list when chosen


_ORDINALS = {
    "first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3,
    "fourth": 4, "4th": 4, "fifth": 5, "5th": 5,
}  # fmt: skip
_DECLINE = re.compile(
    r"\b(none of (these|them|those)|none|neither|other times?|different times?|another (time|day)|"
    r"any other|not any of|can'?t make (any|it)|doesn'?t work|dont work|don'?t work)\b",
    re.IGNORECASE,
)
_NUMBER = re.compile(
    r"^\W*(?:option|number|no\.?|#|the)?\s*(\d)\s*(?:st|nd|rd|th)?\W*$", re.IGNORECASE
)
_OPTION = re.compile(r"\b(?:option|number|no\.?|#)\s*(\d)\b", re.IGNORECASE)
_TIME = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)", re.IGNORECASE)
_CLOCK24 = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b")
_WEEKDAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}


def _weekday_mentions(text: str) -> set[int]:
    return {num for name, num in _WEEKDAYS.items() if re.search(rf"\b{name}[a-z]*\b", text)}


def parse_selection(text: str, options: list[Slot], tz: ZoneInfo) -> Selection:
    lowered = text.lower().strip()
    if not options or not lowered:
        return Selection("none")

    if _DECLINE.search(lowered):
        return Selection("decline")

    # 1. an option number: "2", "option 2", "#2", "the second one"
    number = _NUMBER.match(lowered) or _OPTION.search(lowered)
    if number:
        index = int(number.group(1))
        return (
            Selection("chosen", index - 1) if 1 <= index <= len(options) else Selection("ambiguous")
        )
    for word, index in _ORDINALS.items():
        if re.search(rf"\b{word}\b", lowered):
            return (
                Selection("chosen", index - 1) if index <= len(options) else Selection("ambiguous")
            )

    # 2. a clock time, optionally with a weekday: "10am", "Tuesday 14:00"
    days = _weekday_mentions(lowered)
    wanted: tuple[int, int] | None = None
    m12 = _TIME.search(lowered)
    if m12:
        hour = int(m12.group(1)) % 12 + (12 if m12.group(3).replace(".", "") == "pm" else 0)
        wanted = (hour, int(m12.group(2) or 0))
    else:
        m24 = _CLOCK24.search(lowered)
        if m24:
            wanted = (int(m24.group(1)), int(m24.group(2)))
    if wanted is None and not days:
        return Selection("none")

    matches: list[int] = []
    for i, slot in enumerate(options):
        local = slot.start.astimezone(tz)
        if wanted is not None and (local.hour, local.minute) != wanted:
            continue
        if days and local.weekday() not in days:
            continue
        matches.append(i)
    if len(matches) == 1:
        return Selection("chosen", matches[0])
    return Selection("ambiguous") if matches else Selection("none")
