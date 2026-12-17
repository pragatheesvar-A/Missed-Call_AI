"""Structured output of one assistant turn.

Two deliberately separate parts:
  A. ``reply``  - natural language shown to the customer
  B. ``lead``   - structured facts the backend validates, merges into the lead, and acts on
The model never writes to the database; the backend decides what to accept.
"""

import re
from datetime import date
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, StrictBool, StringConstraints, field_validator

Urgency = Literal["low", "normal", "high", "emergency"]
# What the model may propose. Qualification, booking and every other status are decided by the
# backend (services/qualification.py); the model can only report facts and say "lost".
AssistantLeadStatus = Literal["engaged", "lost"]
Intent = Literal[
    "book_visit", "ask_price", "ask_info", "complaint", "not_interested", "other", "unclear"
]

_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def clean_text(value: str) -> str:
    """Strip control characters and surrounding whitespace."""
    return _CONTROL_CHARS.sub("", value).strip()


Text100 = Annotated[str, StringConstraints(max_length=100)] | None
Text200 = Annotated[str, StringConstraints(max_length=200)] | None
Text500 = Annotated[str, StringConstraints(max_length=500)] | None


class LeadInfo(BaseModel):
    """Facts learned *this turn* (null = nothing new). Values overwrite what the lead has."""

    model_config = ConfigDict(extra="forbid")

    customer_name: Text200 = None
    service_requested: Text200 = None
    location: Text500 = None
    preferred_date: date | None = None
    preferred_time: Text100 = None
    urgency: Urgency = "normal"
    lead_status: AssistantLeadStatus = "engaged"
    customer_intent: Intent = "unclear"
    needs_human: StrictBool = False  # no "yes"/1 coercion on a safety-critical flag
    handoff_reason: Text500 = None

    @field_validator(
        "customer_name", "service_requested", "location", "preferred_time", "handoff_reason"
    )
    @classmethod
    def _normalise(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = clean_text(value)
        return cleaned or None


class AssistantTurn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reply: Annotated[str, StringConstraints(min_length=1, max_length=1000)]
    lead: LeadInfo

    @field_validator("reply")
    @classmethod
    def _reply_text(cls, value: str) -> str:
        cleaned = clean_text(value)
        if not cleaned:
            raise ValueError("reply is empty")
        return cleaned


def _nullable(schema: dict[str, Any]) -> dict[str, Any]:
    return {"anyOf": [schema, {"type": "null"}]}


# Hand-written (not generated) so the descriptions steer the model and the schema stays within what
# structured outputs support. tests/unit/test_ai_schemas.py keeps it in sync with the models above.
TURN_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "reply": {
            "type": "string",
            "description": "The message to send to the customer. Plain text, no markdown.",
        },
        "lead": {
            "type": "object",
            "description": "Structured facts learned in THIS turn. Use null for anything not stated.",
            "properties": {
                "customer_name": _nullable(
                    {"type": "string", "description": "Customer's name, if they gave it."}
                ),
                "service_requested": _nullable(
                    {
                        "type": "string",
                        "description": "The service/problem the customer wants help with.",
                    }
                ),
                "location": _nullable(
                    {"type": "string", "description": "Address or area where service is needed."}
                ),
                "preferred_date": _nullable(
                    {"type": "string", "description": "Preferred visit date as YYYY-MM-DD."}
                ),
                "preferred_time": _nullable(
                    {
                        "type": "string",
                        "description": "Preferred time or window, e.g. 'morning', '14:30'.",
                    }
                ),
                "urgency": {
                    "type": "string",
                    "enum": ["low", "normal", "high", "emergency"],
                    "description": "Urgency of the request as it stands after this message.",
                },
                "lead_status": {
                    "type": "string",
                    "enum": ["engaged", "lost"],
                    "description": "engaged normally; lost only if the customer clearly says they no "
                    "longer want the service. Never judge whether the lead is qualified.",
                },
                "customer_intent": {
                    "type": "string",
                    "enum": [
                        "book_visit",
                        "ask_price",
                        "ask_info",
                        "complaint",
                        "not_interested",
                        "other",
                        "unclear",
                    ],
                    "description": "What the customer's latest message is mainly about: book_visit "
                    "(wants a technician to come), ask_price, ask_info, complaint, not_interested "
                    "(no longer wants service), other (unrelated) or unclear.",
                },
                "needs_human": {
                    "type": "boolean",
                    "description": "True if a person on the team should take over.",
                },
                "handoff_reason": _nullable(
                    {
                        "type": "string",
                        "description": "Short reason, required when needs_human is true.",
                    }
                ),
            },
            "required": [
                "customer_name",
                "service_requested",
                "location",
                "preferred_date",
                "preferred_time",
                "urgency",
                "lead_status",
                "customer_intent",
                "needs_human",
                "handoff_reason",
            ],
            "additionalProperties": False,
        },
    },
    "required": ["reply", "lead"],
    "additionalProperties": False,
}

# Required-information fields, in the order the assistant should ask for them.
REQUIRED_FIELDS: tuple[str, ...] = (
    "customer_name",
    "service_requested",
    "location",
    "preferred_date",
    "preferred_time",
)

__all__ = [
    "REQUIRED_FIELDS",
    "TURN_JSON_SCHEMA",
    "AssistantLeadStatus",
    "AssistantTurn",
    "LeadInfo",
    "Urgency",
    "clean_text",
]
