"""Availability maths (time zones, DST, busy time, ranking) and reading a customer's choice."""

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.services.scheduling.selection import parse_selection
from app.services.scheduling.slots import (
    Slot,
    day_ranges,
    format_slot,
    generate_slots,
    parse_time_hint,
    pick_offers,
)

UTC_NOW = datetime(2026, 9, 21, 0, 0, tzinfo=UTC)  # a Monday
KOLKATA = ZoneInfo("Asia/Kolkata")
NEW_YORK = ZoneInfo("America/New_York")
HOURS = {
    d: [{"start": "09:00", "end": "18:00"}] for d in ("mon", "tue", "wed", "thu", "fri", "sat")
}


def slots(**over):  # type: ignore[no-untyped-def]
    args = dict(
        now=UTC_NOW,
        tz=KOLKATA,
        working_hours=HOURS,
        duration_minutes=60,
        busy=[],
        min_notice_minutes=0,
    )
    args.update(over)
    return generate_slots(**args)


def local(slot: Slot, tz: ZoneInfo = KOLKATA) -> datetime:
    return slot.start.astimezone(tz)


# ------------------------------------------------------------------ working hours & time zones


def test_working_hours_are_interpreted_in_the_business_time_zone() -> None:
    result = slots(only_date=date(2026, 9, 22))  # Tuesday
    assert local(result[0]).strftime("%H:%M") == "09:00"
    assert result[0].start == datetime(2026, 9, 22, 3, 30, tzinfo=UTC)  # 09:00 IST = 03:30 UTC
    assert (
        local(result[-1]).strftime("%H:%M") == "17:00"
    )  # last 60-minute slot that fits before 18:00
    assert len(result) == 17  # every 30 minutes from 09:00 to 17:00


def test_closed_days_have_no_slots() -> None:
    assert slots(only_date=date(2026, 9, 27)) == []  # Sunday not in the hours


def test_the_same_local_hours_are_different_utc_instants_in_different_zones() -> None:
    ist = slots(only_date=date(2026, 9, 22))[0]
    ny = slots(tz=NEW_YORK, only_date=date(2026, 9, 22))[0]
    assert local(ny, NEW_YORK).strftime("%H:%M") == "09:00" and ny.start == datetime(
        2026, 9, 22, 13, 0, tzinfo=UTC
    )
    assert ist.start != ny.start


def test_duration_must_fit_inside_the_working_range() -> None:
    result = slots(only_date=date(2026, 9, 22), duration_minutes=120)
    assert local(result[-1]).strftime("%H:%M") == "16:00"  # 16:00-18:00


def test_split_shifts_and_multiple_ranges() -> None:
    hours = {"tue": [{"start": "09:00", "end": "11:00"}, {"start": "14:00", "end": "16:00"}]}
    result = slots(working_hours=hours, only_date=date(2026, 9, 22))
    assert [local(s).strftime("%H:%M") for s in result] == [
        "09:00",
        "09:30",
        "10:00",
        "14:00",
        "14:30",
        "15:00",
    ]


def test_minimum_notice_hides_soon_slots() -> None:
    now = datetime(2026, 9, 22, 4, 0, tzinfo=UTC)  # 09:30 IST on Tuesday
    result = slots(now=now, min_notice_minutes=120, only_date=date(2026, 9, 22))
    assert local(result[0]).strftime("%H:%M") == "11:30"


def test_horizon_limits_how_far_ahead_slots_are_offered() -> None:
    result = slots(horizon_days=3)
    assert max(local(s).date() for s in result) <= date(2026, 9, 24)


# ------------------------------------------------------------------ busy time


def test_busy_intervals_remove_every_overlapping_slot() -> None:
    busy = [
        (datetime(2026, 9, 22, 5, 0, tzinfo=UTC), datetime(2026, 9, 22, 6, 0, tzinfo=UTC))
    ]  # 10:30-11:30 IST
    labels = [local(s).strftime("%H:%M") for s in slots(busy=busy, only_date=date(2026, 9, 22))]
    assert (
        "10:00" not in labels and "10:30" not in labels and "11:00" not in labels
    )  # 10:00-11:00 overlaps too
    assert "09:30" in labels and "11:30" in labels


def test_back_to_back_is_not_a_conflict() -> None:
    busy = [
        (datetime(2026, 9, 22, 4, 30, tzinfo=UTC), datetime(2026, 9, 22, 5, 30, tzinfo=UTC))
    ]  # 10:00-11:00 IST
    labels = [local(s).strftime("%H:%M") for s in slots(busy=busy, only_date=date(2026, 9, 22))]
    assert (
        "09:00" in labels and "11:00" in labels
    )  # ends exactly when busy starts / starts when it ends
    assert "09:30" not in labels and "10:00" not in labels and "10:30" not in labels


# ------------------------------------------------------------------ DST


def test_spring_forward_skips_the_hour_that_does_not_exist() -> None:
    hours = {"sun": [{"start": "01:00", "end": "05:00"}]}
    result = slots(
        tz=NEW_YORK,
        working_hours=hours,
        only_date=date(2026, 3, 8),
        now=datetime(2026, 3, 1, tzinfo=UTC),
    )
    assert 2 not in {local(s, NEW_YORK).hour for s in result}
    assert [local(s, NEW_YORK).strftime("%H:%M") for s in result] == [
        "01:00",
        "01:30",
        "03:00",
        "03:30",
        "04:00",
    ]
    assert all(
        b.start - a.start == timedelta(minutes=30) for a, b in zip(result, result[1:], strict=False)
    )


def test_a_working_range_starting_in_the_dst_gap_is_dropped_not_guessed() -> None:
    assert (
        day_ranges(date(2026, 3, 8), NEW_YORK, {"sun": [{"start": "02:30", "end": "05:00"}]}) == []
    )


def test_fall_back_day_has_real_elapsed_time_not_wall_clock_time() -> None:
    hours = {"sun": [{"start": "00:00", "end": "04:00"}]}
    result = slots(
        tz=NEW_YORK,
        working_hours=hours,
        only_date=date(2026, 11, 1),
        now=datetime(2026, 10, 25, tzinfo=UTC),
    )
    assert (
        len(result) == 9
    )  # 5 real hours (00:00 EDT to 04:00 EST) of 60-minute slots every 30 minutes


def test_offsets_change_across_dst_for_the_same_local_time() -> None:
    winter = slots(tz=NEW_YORK, only_date=date(2026, 1, 6), now=datetime(2026, 1, 1, tzinfo=UTC))[0]
    summer = slots(tz=NEW_YORK, only_date=date(2026, 7, 7), now=datetime(2026, 7, 1, tzinfo=UTC))[0]
    assert winter.start.hour == 14 and summer.start.hour == 13  # 09:00 local is 14:00Z / 13:00Z


# ------------------------------------------------------------------ ranking


def test_offers_favour_the_preferred_date_and_time() -> None:
    all_slots = slots(horizon_days=5)
    offers = pick_offers(
        all_slots, KOLKATA, preferred_date=date(2026, 9, 24), preferred_time="4pm", max_slots=3
    )
    on_day = [s for s in offers if local(s).date() == date(2026, 9, 24)]
    assert len(on_day) == 2  # the closest day, capped at 2 per day; the rest spill to nearby days
    assert {local(s).strftime("%H:%M") for s in on_day} <= {"15:30", "16:00", "16:30"}


def test_offers_are_spread_over_days_and_sorted() -> None:
    offers = pick_offers(
        slots(horizon_days=5), KOLKATA, preferred_date=None, preferred_time=None, max_slots=5
    )
    days = [local(s).date() for s in offers]
    assert offers == sorted(offers) and max(days.count(d) for d in set(days)) <= 2


def test_morning_window_is_respected() -> None:
    offers = pick_offers(
        slots(horizon_days=2),
        KOLKATA,
        preferred_date=date(2026, 9, 22),
        preferred_time="morning",
        max_slots=2,
    )
    assert all(local(s).hour < 12 for s in offers)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("4pm", (960, None)),
        ("16:30", (990, None)),
        ("10 am", (600, None)),
        ("12am", (0, None)),
        ("morning", (None, (360, 720))),
        ("late afternoon", (None, (720, 1020))),
        ("whenever", (None, None)),
        (None, (None, None)),
    ],
)
def test_time_hints(text: str | None, expected: tuple) -> None:  # type: ignore[type-arg]
    assert parse_time_hint(text) == expected


def test_slot_labels_use_the_local_zone() -> None:
    slot = Slot(datetime(2026, 9, 22, 3, 30, tzinfo=UTC), datetime(2026, 9, 22, 4, 30, tzinfo=UTC))
    assert format_slot(slot, KOLKATA) == "Tue 22 Sep, 09:00"
    assert format_slot(slot, NEW_YORK) == "Mon 21 Sep, 23:30"


# ------------------------------------------------------------------ reading a customer's choice


def offered() -> list[Slot]:
    base = slots(only_date=date(2026, 9, 22))
    tue_10 = next(s for s in base if local(s).strftime("%H:%M") == "10:00")
    tue_14 = next(s for s in base if local(s).strftime("%H:%M") == "14:00")
    wed = slots(only_date=date(2026, 9, 23))
    wed_10 = next(s for s in wed if local(s).strftime("%H:%M") == "10:00")
    return [tue_10, tue_14, wed_10]  # Tue 10:00, Tue 14:00, Wed 10:00


@pytest.mark.parametrize(
    ("text", "index"),
    [
        ("1", 0),
        ("2", 1),
        (" 3 ", 2),
        ("option 2", 1),
        ("Option 3.", 2),
        ("#1", 0),
        ("number 2 please", 1),
        ("the first one", 0),
        ("second", 1),
        ("I'll take the third", 2),
        ("2nd", 1),
        ("14:00", 1),
        ("2pm", 1),
        ("2 pm please", 1),
        ("tuesday 10am", 0),
        ("wed 10am", 2),
        ("Wednesday", 2),
    ],
)
def test_choices_that_are_recognised(text: str, index: int) -> None:
    result = parse_selection(text, offered(), KOLKATA)
    assert (result.kind, result.index) == ("chosen", index), text


@pytest.mark.parametrize("text", ["10am", "tuesday", "10:00"])
def test_ambiguous_choices_are_not_guessed(text: str) -> None:
    assert parse_selection(text, offered(), KOLKATA).kind == "ambiguous"


@pytest.mark.parametrize("text", ["9", "option 4", "0", "fifth"])
def test_out_of_range_numbers_are_ambiguous(text: str) -> None:
    assert parse_selection(text, offered(), KOLKATA).kind == "ambiguous"


@pytest.mark.parametrize(
    "text",
    [
        "none",
        "none of these",
        "neither works",
        "can you do another day?",
        "different time please",
        "those don't work",
    ],
)
def test_declines(text: str) -> None:
    assert parse_selection(text, offered(), KOLKATA).kind == "decline"


@pytest.mark.parametrize(
    "text", ["how much will it cost?", "what's the weather", "ok thanks", "3pm", "friday", "", "  "]
)
def test_messages_that_are_not_a_choice_fall_through(text: str) -> None:
    assert parse_selection(text, offered(), KOLKATA).kind == "none"


def test_no_options_means_nothing_to_choose() -> None:
    assert parse_selection("1", [], KOLKATA).kind == "none"
