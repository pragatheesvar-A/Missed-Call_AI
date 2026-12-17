from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import StringConstraints

from app.schemas.common import ApiModel, OutModel
from app.schemas.leads import CustomerOut


class LeadSummaryOut(OutModel):
    id: UUID
    status: str
    customer_name: str | None
    service_type: str | None
    qualification_status: str
    urgency: str | None


class ConversationOut(OutModel):
    id: UUID
    lead_id: UUID
    status: str
    channel: str
    ai_enabled: bool
    needs_human: bool
    handoff_reason: str | None
    handoff_at: datetime | None
    unread_count: int
    last_message_at: datetime | None
    last_message_preview: str | None
    last_inbound_at: datetime | None
    customer: CustomerOut
    lead: LeadSummaryOut


class MessageOut(OutModel):
    id: UUID
    conversation_id: UUID
    direction: str
    sender_type: str
    message_type: str
    body: str
    status: str
    error_message: str | None = None  # why a message failed to send
    delivered_at: datetime | None = None
    read_at: datetime | None = None
    created_at: datetime


class ReplyIn(ApiModel):
    body: Annotated[str, StringConstraints(min_length=1, max_length=1000)]


class DraftOut(OutModel):
    draft: str  # a suggestion for the owner to edit: it has NOT been sent
    sent: bool = False
