import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.models.base import Base, Timestamps, UUIDPrimaryKey


class MessagingChannel(UUIDPrimaryKey, Timestamps, Base):
    """A business's WhatsApp sender. Holds identifiers only: credentials live in the environment."""

    __tablename__ = "messaging_channels"

    business_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE")
    )
    channel: Mapped[str] = mapped_column(server_default="whatsapp")
    provider: Mapped[str]
    sender_id: Mapped[str]  # Meta's phone_number_id
    display_phone: Mapped[str | None]
    credentials_encrypted: Mapped[str | None]  # unused: credentials are environment variables
    # {"missed_call_greeting": {"name": "...", "language": "en", "params": ["business_name"]}, ...}
    templates: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    status: Mapped[str] = mapped_column(server_default="pending")
    last_error: Mapped[str | None]
    last_error_at: Mapped[datetime | None]
