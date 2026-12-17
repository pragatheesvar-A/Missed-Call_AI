import uuid
from datetime import datetime

from sqlalchemy import ForeignKey, text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.models.base import Base, Timestamps, UUIDPrimaryKey


class BusinessPhoneNumber(UUIDPrimaryKey, Timestamps, Base):
    """A number the telephony provider reports calls on (e.g. an Exotel ExoPhone)."""

    __tablename__ = "business_phone_numbers"

    business_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE")
    )
    phone: Mapped[str]  # E.164, unique across all businesses
    label: Mapped[str | None]
    provider: Mapped[str]  # "exotel", ...
    provider_ref: Mapped[str | None]
    is_primary: Mapped[bool] = mapped_column(server_default=text("false"))
    status: Mapped[str] = mapped_column(server_default="active")


class Call(UUIDPrimaryKey, Timestamps, Base):
    """One provider call. The provider may send several callbacks for it; they all update this row."""

    __tablename__ = "calls"

    business_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE")
    )
    provider: Mapped[str]
    provider_call_id: Mapped[str]
    direction: Mapped[str] = mapped_column(server_default="inbound")
    from_phone: Mapped[str | None]
    to_phone: Mapped[str | None]
    status: Mapped[str] = mapped_column(server_default="unknown")
    raw_status: Mapped[str | None]
    is_missed: Mapped[bool] = mapped_column(server_default=text("false"))
    duration_seconds: Mapped[int | None]
    lead_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("leads.id", ondelete="SET NULL")
    )
    followup_status: Mapped[str | None]
    first_event_at: Mapped[datetime] = mapped_column(server_default=text("now()"))
    last_event_at: Mapped[datetime] = mapped_column(server_default=text("now()"))
