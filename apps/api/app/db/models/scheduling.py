import uuid
from datetime import datetime

from sqlalchemy import ForeignKey, text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models.base import Base, Timestamps, UUIDPrimaryKey
from app.db.models.crm import Customer, Lead

ACTIVE_APPOINTMENT_STATUSES: tuple[str, ...] = ("requested", "pending", "confirmed")


class CalendarConnection(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "calendar_connections"

    business_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), unique=True
    )
    provider: Mapped[str] = mapped_column(server_default="google")
    account_email: Mapped[str | None]
    calendar_id: Mapped[str] = mapped_column(server_default="primary")
    refresh_token_encrypted: Mapped[str | None]
    status: Mapped[str] = mapped_column(server_default="active")
    last_error: Mapped[str | None]


class Appointment(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "appointments"

    business_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE")
    )
    lead_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("leads.id", ondelete="CASCADE")
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("customers.id", ondelete="CASCADE")
    )
    service_type: Mapped[str | None]
    address: Mapped[str | None]
    starts_at: Mapped[datetime]
    ends_at: Mapped[datetime]
    status: Mapped[str] = mapped_column(server_default="pending")
    source: Mapped[str] = mapped_column(server_default="ai")
    notes: Mapped[str | None]
    cancelled_reason: Mapped[str | None]
    calendar_connection_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    google_event_id: Mapped[str | None]
    created_by: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    timezone: Mapped[str] = mapped_column(server_default="UTC")
    confirmed_at: Mapped[datetime | None]
    cancelled_at: Mapped[datetime | None]
    calendar_error: Mapped[str | None]
    rescheduled_count: Mapped[int] = mapped_column(server_default=text("0"))

    lead: Mapped[Lead] = relationship()
    customer: Mapped[Customer] = relationship()

    @property
    def is_active(self) -> bool:
        return self.status in ACTIVE_APPOINTMENT_STATUSES
