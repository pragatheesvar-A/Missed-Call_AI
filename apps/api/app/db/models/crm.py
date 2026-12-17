import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import ForeignKey, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models.base import Base, Timestamps, UUIDPrimaryKey


def _fk(target: str, *, nullable: bool = False) -> Mapped[Any]:
    return mapped_column(
        PG_UUID(as_uuid=True), ForeignKey(target, ondelete="CASCADE"), nullable=nullable, index=True
    )


class Customer(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "customers"

    business_id: Mapped[uuid.UUID] = _fk("businesses.id")
    phone: Mapped[str]
    name: Mapped[str | None]
    opted_out_at: Mapped[datetime | None]


class Lead(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "leads"

    business_id: Mapped[uuid.UUID] = _fk("businesses.id")
    customer_id: Mapped[uuid.UUID] = _fk("customers.id")
    source: Mapped[str] = mapped_column(server_default="missed_call")
    status: Mapped[str] = mapped_column(server_default="new")

    customer_name: Mapped[str | None]
    service_type: Mapped[str | None]
    location: Mapped[str | None]
    preferred_date: Mapped[date | None]
    preferred_time: Mapped[str | None]

    qualification_status: Mapped[str] = mapped_column(server_default="pending")
    qualification_score: Mapped[int | None]
    urgency: Mapped[str | None]
    ai_summary: Mapped[str | None]
    customer_intent: Mapped[str | None]
    qualification_state: Mapped[str] = mapped_column(server_default="NEW")
    qualification_reasons: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb")
    )
    qualification_rules_version: Mapped[str | None]
    qualification_evaluated_at: Mapped[datetime | None]

    assigned_to: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    missed_call_at: Mapped[datetime | None]
    source_call_id: Mapped[str | None]
    first_response_at: Mapped[datetime | None]
    qualified_at: Mapped[datetime | None]
    closed_at: Mapped[datetime | None]

    customer: Mapped[Customer] = relationship()
    conversation: Mapped["Conversation | None"] = relationship(back_populates="lead", uselist=False)

    @property
    def conversation_id(self) -> uuid.UUID | None:
        """Requires ``conversation`` to be eagerly loaded (all lead queries do)."""
        return self.conversation.id if self.conversation else None


class Conversation(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "conversations"

    business_id: Mapped[uuid.UUID] = _fk("businesses.id")
    lead_id: Mapped[uuid.UUID] = _fk("leads.id")
    customer_id: Mapped[uuid.UUID] = _fk("customers.id")
    channel: Mapped[str] = mapped_column(server_default="whatsapp")
    messaging_channel_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    status: Mapped[str] = mapped_column(server_default="open")
    ai_enabled: Mapped[bool] = mapped_column(server_default=text("true"))
    handoff_reason: Mapped[str | None]
    last_inbound_at: Mapped[datetime | None]
    last_outbound_at: Mapped[datetime | None]
    last_message_at: Mapped[datetime | None]
    last_message_preview: Mapped[str | None]
    unread_count: Mapped[int] = mapped_column(server_default=text("0"))
    needs_human: Mapped[bool] = mapped_column(server_default=text("false"))
    handoff_at: Mapped[datetime | None]
    state: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))

    lead: Mapped[Lead] = relationship(back_populates="conversation")
    customer: Mapped[Customer] = relationship()


class Message(UUIDPrimaryKey, Base):
    __tablename__ = "messages"

    business_id: Mapped[uuid.UUID] = _fk("businesses.id")
    conversation_id: Mapped[uuid.UUID] = _fk("conversations.id")
    direction: Mapped[str]
    sender_type: Mapped[str]
    message_type: Mapped[str] = mapped_column(server_default="text")
    body: Mapped[str]
    template_name: Mapped[str | None]
    provider: Mapped[str | None]
    provider_message_id: Mapped[str | None]
    status: Mapped[str] = mapped_column(server_default="queued")
    error_code: Mapped[str | None]
    error_message: Mapped[str | None]
    ai_metadata: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    sent_at: Mapped[datetime | None]
    attempts: Mapped[int] = mapped_column(server_default=text("0"))
    next_attempt_at: Mapped[datetime | None]
    delivered_at: Mapped[datetime | None]
    read_at: Mapped[datetime | None]
    failed_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=text("now()"))
