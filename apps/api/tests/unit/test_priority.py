"""HOT / WARM / COLD and the recommended action: deterministic rules over validated qualification output."""

import pytest

from app.services.priority import describe

CASES = [
    # status, urgency, score, stage, expected level, expected action
    ("new", "emergency", 30, "URGENT", "HOT", "call_now"),
    ("new", "high", 10, "NEW", "HOT", "send_follow_up"),  # urgency alone makes it hot
    ("engaged", "normal", 92, "QUALIFIED", "HOT", "book_appointment"),
    ("engaged", "normal", 80, "QUALIFIED", "HOT", "book_appointment"),  # the boundary is inclusive
    ("engaged", "normal", 79, "QUALIFIED", "WARM", "book_appointment"),
    ("engaged", "normal", 55, "CONTACTED", "WARM", "await_reply"),
    ("engaged", "normal", 40, "CONTACTED", "WARM", "await_reply"),
    ("contacted", "low", 39, "CONTACTED", "COLD", "await_reply"),
    ("new", None, None, "NEW", "COLD", "send_follow_up"),
    ("engaged", "normal", 20, "NEEDS_HUMAN", "WARM", "reply_now"),
    ("qualified", "normal", 75, "BOOKING_REQUESTED", "HOT", "approve_booking"),
    ("booked", "normal", 90, "BOOKED", "HOT", "prepare_visit"),
    ("booked", "normal", 60, "BOOKED", "WARM", "prepare_visit"),
    (
        "engaged",
        "normal",
        95,
        "UNQUALIFIED",
        "COLD",
        "review_or_close",
    ),  # a blocker beats a high score
    ("engaged", "emergency", 95, "UNQUALIFIED", "COLD", "review_or_close"),  # ...even an urgent one
]


@pytest.mark.parametrize(("status", "urgency", "score", "stage", "level", "action"), CASES)
def test_the_rules(status, urgency, score, stage, level, action) -> None:  # type: ignore[no-untyped-def]
    result = describe(status, urgency, score, stage)
    assert (result.level, result.action) == (level, action)
    assert result.reason  # every answer can say why


@pytest.mark.parametrize("status", ["completed", "lost", "unresponsive", "spam"])
def test_a_closed_lead_has_no_priority_and_no_action(status: str) -> None:
    result = describe(status, "emergency", 99, "URGENT")
    assert (result.level, result.action) == (None, None)


def test_an_unknown_stage_never_crashes_and_gets_a_generic_action() -> None:
    assert describe("new", None, 50, "SOMETHING_NEW").action == "follow_up"


def test_the_same_input_always_gives_the_same_answer() -> None:
    first = describe("engaged", "normal", 82, "QUALIFIED")
    assert all(describe("engaged", "normal", 82, "QUALIFIED") == first for _ in range(20))
