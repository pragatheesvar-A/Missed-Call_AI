"""Domain vocabularies. Must stay in sync with the CHECK constraints in supabase/migrations."""

from typing import Literal

Industry = Literal["ac_service", "plumbing", "electrical", "appliance_repair", "other"]
Role = Literal["owner", "admin", "agent"]

LeadStatus = Literal[
    "new",
    "contacted",
    "engaged",
    "qualified",
    "booked",
    "completed",
    "lost",
    "unresponsive",
    "spam",
]
QualificationStatus = Literal["pending", "qualified", "disqualified"]
Urgency = Literal["low", "normal", "high", "emergency"]
LeadSource = Literal["missed_call", "inbound_message", "manual"]

# A customer may have at most one lead in these states (partial unique index in the DB).
OPEN_LEAD_STATUSES: tuple[str, ...] = ("new", "contacted", "engaged", "qualified", "booked")
CLOSED_LEAD_STATUSES: tuple[str, ...] = ("completed", "lost", "unresponsive", "spam")
# A lead ending in one of these will never be visited, so it must not keep a calendar slot reserved.
# ("completed" is different: the visit happened.)
RELEASING_LEAD_STATUSES: tuple[str, ...] = ("lost", "unresponsive", "spam")

ADMIN_ROLES: tuple[str, ...] = ("owner", "admin")

Stage = Literal[
    "NEW",
    "CONTACTED",
    "QUALIFIED",
    "UNQUALIFIED",
    "URGENT",
    "NEEDS_HUMAN",
    "BOOKING_REQUESTED",
    "BOOKED",
    "CLOSED",
]
