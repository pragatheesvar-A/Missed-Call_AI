import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models.base import Base, Timestamps, UUIDPrimaryKey


class Business(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "businesses"

    name: Mapped[str]
    industry: Mapped[str]
    owner_phone: Mapped[str | None]
    owner_email: Mapped[str | None]
    country: Mapped[str | None]
    status: Mapped[str] = mapped_column(server_default="active")

    settings: Mapped["BusinessSettings"] = relationship(back_populates="business", uselist=False)


class BusinessMember(Base):
    __tablename__ = "business_members"

    business_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    role: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=text("now()"))

    business: Mapped[Business] = relationship()


class BusinessSettings(Timestamps, Base):
    __tablename__ = "business_settings"

    business_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), primary_key=True
    )
    timezone: Mapped[str] = mapped_column(server_default="UTC")
    language: Mapped[str] = mapped_column(server_default="en")
    working_hours: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    services: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb")
    )
    service_area: Mapped[str | None]
    ai_enabled: Mapped[bool] = mapped_column(server_default=text("true"))
    ai_persona: Mapped[str | None]
    appointment_duration_minutes: Mapped[int] = mapped_column(server_default=text("60"))
    auto_confirm_appointments: Mapped[bool] = mapped_column(server_default=text("false"))
    average_job_value_paise: Mapped[int | None]  # owner's estimate of one job; null = not set
    # Set when an owner/admin confirms callers were told/consented to an automatic WhatsApp follow-up.
    followup_consent_confirmed_at: Mapped[datetime | None]
    followup_consent_confirmed_by: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    followup_consent_basis: Mapped[str | None]

    business: Mapped[Business] = relationship(back_populates="settings")
