import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.models.base import Base, UUIDPrimaryKey


class WebhookEvent(UUIDPrimaryKey, Base):
    """Inbound webhook ledger: audit trail + idempotency key (provider, event_type, external_id)."""

    __tablename__ = "webhook_events"

    provider: Mapped[str]
    event_type: Mapped[str]
    external_id: Mapped[str | None]
    business_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    lead_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    signature_valid: Mapped[bool]
    status: Mapped[str] = mapped_column(server_default="received")
    error: Mapped[str | None]
    received_at: Mapped[datetime] = mapped_column(server_default=text("now()"))
    processed_at: Mapped[datetime | None]


class Notification(UUIDPrimaryKey, Base):
    """An in-app alert for the business team (a new lead, a customer needing a person, an appointment...).

    ``user_id`` null means every member sees it, and ``read_at`` is then shared: one person marking it read
    clears it for the team. No provider is involved: sending to WhatsApp/e-mail is a separate, later step."""

    __tablename__ = "notifications"

    business_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True))
    user_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    type: Mapped[str]
    title: Mapped[str]
    body: Mapped[str | None]
    data: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    read_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=text("now()"))


class AuditEvent(UUIDPrimaryKey, Base):
    """Who did what to which thing, inside one business. Append-only; ids and short words only."""

    __tablename__ = "audit_events"

    business_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True))
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    actor_role: Mapped[str | None]
    action: Mapped[str]
    target_type: Mapped[str | None]
    target_id: Mapped[str | None]
    metadata_: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, server_default=text("'{}'::jsonb")
    )
    request_id: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=text("now()"))
