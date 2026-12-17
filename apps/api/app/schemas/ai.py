from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints

from app.schemas.common import ApiModel, OutModel
from app.schemas.conversations import ConversationOut, MessageOut
from app.schemas.leads import LeadOut


class SimulateInboundMessage(ApiModel):
    conversation_id: UUID
    text: Annotated[str, StringConstraints(min_length=1, max_length=2000)]


class ExtractedOut(BaseModel):
    """The structured half of the turn (what the model reported), exposed for debugging."""

    customer_name: str | None
    service_requested: str | None
    location: str | None
    preferred_date: str | None
    preferred_time: str | None
    urgency: str
    lead_status: str
    needs_human: bool
    handoff_reason: str | None


class TurnOut(OutModel):
    handled_by: Literal["assistant", "fallback", "human", "closed", "booking"]
    customer_message: MessageOut
    assistant_message: MessageOut | None
    extra_messages: list[MessageOut] = Field(default_factory=list)  # e.g. the offered times
    lead: LeadOut
    conversation: ConversationOut
    missing_fields: list[str]
    changes: dict[str, object] = Field(default_factory=dict)
    extracted: ExtractedOut | None = None
    guardrail_violations: list[str] = Field(default_factory=list)
    needs_human: bool
    handoff_reason: str | None
