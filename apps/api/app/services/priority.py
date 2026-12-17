"""Lead priority (HOT / WARM / COLD) and the recommended next action.

Deterministic on purpose. The inputs are values the qualification engine has already produced
and validated (the 0-100 score, the urgency, the stage). The language model can influence them
only through that validated path and can never write a priority directly. The same lead always
gets the same answer, and it can be explained: ``describe`` returns the rule that decided it.
"""

from dataclasses import dataclass

from app.domain import CLOSED_LEAD_STATUSES

HOT_MIN_SCORE = 80
WARM_MIN_SCORE = 40
URGENT_LEVELS = ("high", "emergency")

ACTIONS = {
    "URGENT": "call_now",
    "NEEDS_HUMAN": "reply_now",
    "BOOKING_REQUESTED": "approve_booking",
    "QUALIFIED": "book_appointment",
    "BOOKED": "prepare_visit",
    "UNQUALIFIED": "review_or_close",
    "CONTACTED": "await_reply",
    "NEW": "send_follow_up",
}


@dataclass(frozen=True)
class Priority:
    level: str | None  # "HOT" | "WARM" | "COLD"; None for a lead that is already closed
    action: str | None
    reason: str


def describe(status: str, urgency: str | None, score: int | None, stage: str) -> Priority:
    if status in CLOSED_LEAD_STATUSES:
        return Priority(None, None, "The lead is closed.")
    action = ACTIONS.get(stage, "follow_up")
    points = score or 0
    if stage == "UNQUALIFIED":
        return Priority("COLD", action, "The lead cannot proceed (a required detail is a blocker).")
    if urgency in URGENT_LEVELS or stage == "URGENT":
        return Priority("HOT", action, f"The request is marked {urgency or 'urgent'}.")
    if stage == "BOOKING_REQUESTED":
        return Priority("HOT", action, "The customer asked for a time and is waiting for approval.")
    if points >= HOT_MIN_SCORE:
        return Priority("HOT", action, f"Score {points}/100 is at least {HOT_MIN_SCORE}.")
    if stage in ("QUALIFIED", "NEEDS_HUMAN", "BOOKED") or points >= WARM_MIN_SCORE:
        why = (
            "Qualified"
            if stage == "QUALIFIED"
            else f"Score {points}/100"
            if points
            else "Needs attention"
        )
        return Priority("WARM", action, f"{why}: worth a prompt follow-up.")
    return Priority("COLD", action, "Not enough interest or detail yet.")
