"""Conversation state: what is known, what is missing, and how a model proposal is merged.

The model proposes; this module decides. Nothing the model returns reaches the database without
passing through :func:`apply_lead_info`.
"""

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

from app.db.models import Customer, Lead
from app.domain import CLOSED_LEAD_STATUSES
from app.services.ai.schemas import REQUIRED_FIELDS, LeadInfo

_STATUS_RANK = {"new": 0, "contacted": 1, "engaged": 2, "qualified": 3, "booked": 4}
MAX_DATE_HORIZON = timedelta(days=365)

# assistant field -> Lead column
_LEAD_COLUMN = {
    "customer_name": "customer_name",
    "service_requested": "service_type",
    "location": "location",
    "preferred_date": "preferred_date",
    "preferred_time": "preferred_time",
}


def known_fields(lead: Lead) -> dict[str, Any]:
    """Current values, in assistant vocabulary; unknowns are None."""
    return {
        "customer_name": lead.customer_name,
        "service_requested": lead.service_type,
        "location": lead.location,
        "preferred_date": lead.preferred_date.isoformat() if lead.preferred_date else None,
        "preferred_time": lead.preferred_time,
    }


def missing_fields(lead: Lead) -> list[str]:
    known = known_fields(lead)
    return [name for name in REQUIRED_FIELDS if not known[name]]


@dataclass
class MergeResult:
    changed: dict[str, Any] = field(default_factory=dict)
    ignored: dict[str, str] = field(default_factory=dict)  # field -> reason (for logs only)
    status_before: str = ""
    status_after: str = ""


def resolve_status(current: str, proposed: str) -> str:
    """The assistant can only move a lead forward to engaged, or mark it lost. Qualified/booked and
    every other status are decided elsewhere, so a proposal of anything else is ignored."""
    if current in CLOSED_LEAD_STATUSES:
        return current
    if proposed == "lost":
        return "lost"
    if _STATUS_RANK.get(current, 0) >= _STATUS_RANK["engaged"]:
        return current  # never move backwards (qualified/booked stay as they are)
    return "engaged"


def apply_lead_info(
    lead: Lead,
    customer: Customer,
    info: LeadInfo,
    *,
    today: date,
    force_urgency: str | None = None,
) -> MergeResult:
    """Merge one turn's structured output into the lead (mutates ORM objects; caller commits)."""
    result = MergeResult(status_before=lead.status)

    for name, column in _LEAD_COLUMN.items():
        value = getattr(info, name)
        if value is None:
            continue
        if name == "preferred_date":
            if isinstance(value, date) and value < today:
                result.ignored[name] = "in_the_past"
                continue
            if isinstance(value, date) and value - today > MAX_DATE_HORIZON:
                result.ignored[name] = "too_far_ahead"
                continue
        if getattr(lead, column) != value:
            setattr(lead, column, value)
            result.changed[name] = value

    if info.customer_name and not customer.name:
        customer.name = info.customer_name

    # Urgency: raise freely; "emergency" is sticky so an earlier alarm is never quietly cleared.
    proposed_urgency = force_urgency or info.urgency
    current_urgency = lead.urgency or "normal"
    if current_urgency == "emergency":
        proposed_urgency = "emergency"
    if proposed_urgency != lead.urgency:
        lead.urgency = proposed_urgency
        result.changed["urgency"] = proposed_urgency

    if info.customer_intent != "unclear" and info.customer_intent != lead.customer_intent:
        lead.customer_intent = info.customer_intent  # "unclear" never erases a known intent
        result.changed["customer_intent"] = info.customer_intent

    new_status = resolve_status(lead.status, info.lead_status)
    if new_status != lead.status:
        lead.status = new_status
        result.changed["lead_status"] = new_status
        if new_status in CLOSED_LEAD_STATUSES:
            lead.closed_at = datetime.now(UTC)
    result.status_after = lead.status
    return result
