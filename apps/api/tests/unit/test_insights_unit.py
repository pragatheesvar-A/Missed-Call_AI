"""The pure rules behind the owner insights: opening hours, the busiest window, the advice text and the
ranking of the do-this-now list."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.schemas.insights import ActionItem
from app.services.insights import PRIORITY, advice, busiest_window, is_open, rank

HOURS = {"mon": [{"start": "09:00", "end": "13:00"}, {"start": "14:00", "end": "18:30"}]}


def empty() -> list[list[int]]:
    return [[0] * 24 for _ in range(7)]


def test_is_open_uses_the_clock_hour_and_every_range() -> None:
    assert is_open(HOURS, 0, 9) is True
    assert is_open(HOURS, 0, 12) is True
    assert is_open(HOURS, 0, 13) is False  # the 13:00-14:00 lunch gap
    assert is_open(HOURS, 0, 18) is True  # open until 18:30, so the 18:00 hour is partly open
    assert is_open(HOURS, 0, 19) is False
    assert is_open(HOURS, 1, 10) is False  # Tuesday is not listed: closed
    assert is_open({}, 0, 10) is None  # no hours at all: unknown, never "closed"
    assert is_open({"mon": [{"start": "bad"}]}, 0, 10) is False  # a malformed range is ignored


def test_the_busiest_window_is_two_hours_on_one_day_and_the_earlier_wins_a_tie() -> None:
    grid = empty()
    grid[5][10], grid[5][11] = 3, 2  # Saturday 10-12: 5
    grid[2][9], grid[2][10] = 4, 1  # Wednesday 09-11: 5 too, but earlier in the week
    assert busiest_window(empty()) is None
    best = busiest_window(grid)
    assert best is not None and (best.day, best.start_hour, best.count) == ("Wednesday", 9, 5)
    grid[5][23] = 9  # the last hour of a day cannot start a window, and never wraps to the next day
    grid[6][0] = 9
    best = busiest_window(grid)
    assert best is not None and best.count == 9 and best.day == "Saturday"


def test_no_advice_without_enough_calls_and_it_says_when_you_are_closed() -> None:
    grid = empty()
    grid[5][10] = 2
    assert advice(grid, 4, 4, HOURS)[1] is None  # 4 calls is noise, not a pattern

    grid[5][10], grid[5][11] = 4, 1
    busiest, text = advice(grid, 6, 2, HOURS)
    assert busiest is not None and text is not None
    assert "Saturday 10:00-12:00" in text and "83%" in text and "You are closed then" in text

    grid = empty()
    grid[0][10] = 6
    _, text = advice(grid, 6, 0, HOURS)
    assert text is not None and "You are open then" in text and "outside your hours" not in text

    _, text = advice(grid, 6, 4, HOURS)  # more than half outside the hours
    assert text is not None and "Over half of all missed calls (4 of 6)" in text

    _, text = advice(grid, 6, None, {})  # no hours set: nothing is claimed about open or closed
    assert text is not None and "closed" not in text and "open" not in text


def item(kind: str, minutes_ago: int, lead=None, **extra) -> ActionItem:  # type: ignore[no-untyped-def]
    return ActionItem(
        kind=kind,  # type: ignore[arg-type]
        priority=PRIORITY[kind],
        title=kind,
        detail="",
        since=datetime.now(UTC) - timedelta(minutes=minutes_ago),
        lead_id=lead,
        **extra,
    )


def test_ranking_puts_urgent_first_then_the_longest_waiting() -> None:
    a, b, c = uuid4(), uuid4(), uuid4()
    ranked = rank(
        [
            item("gone_quiet", 3000, a),
            item("needs_person", 10, b),
            item("needs_person", 90, c),
            item("urgent", 5, uuid4()),
        ]
    )
    assert [(r.kind, r.lead_id) for r in ranked][:3] == [
        ("urgent", ranked[0].lead_id),
        ("needs_person", c),  # waited longer than b
        ("needs_person", b),
    ]
    assert ranked[-1].kind == "gone_quiet"


def test_one_person_is_one_task_but_an_approval_is_always_its_own() -> None:
    lead = uuid4()
    appointment = uuid4()
    ranked = rank(
        [
            item("needs_person", 30, lead),
            item("urgent", 20, lead),  # the same customer: only the more important one is kept
            item("approve_booking", 60, lead, appointment_id=appointment),
        ]
    )
    assert [r.kind for r in ranked] == ["urgent", "approve_booking"]
