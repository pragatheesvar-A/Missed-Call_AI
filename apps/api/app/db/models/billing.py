import uuid
from datetime import date, datetime

from sqlalchemy import ForeignKey, text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.models.base import Base, Timestamps, UUIDPrimaryKey


def _business_fk() -> Mapped[uuid.UUID]:
    return mapped_column(PG_UUID(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"))


class Subscription(UUIDPrimaryKey, Timestamps, Base):
    """A business's subscription. Its status is written only by the billing service, from a
    verified provider webhook (or, for the local trial, from the clock)."""

    __tablename__ = "subscriptions"

    business_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), unique=True
    )
    plan_code: Mapped[str]
    status: Mapped[str] = mapped_column(server_default="trialing")
    provider: Mapped[str] = mapped_column(server_default="razorpay")
    provider_subscription_id: Mapped[str | None]
    requested_plan_code: Mapped[str | None]
    pending_plan_code: Mapped[str | None]
    trial_ends_at: Mapped[datetime | None]
    current_period_start: Mapped[datetime | None]
    current_period_end: Mapped[datetime | None]
    cancel_at_period_end: Mapped[bool] = mapped_column(server_default=text("false"))
    cancelled_at: Mapped[datetime | None]
    past_due_since: Mapped[datetime | None]
    last_event_at: Mapped[datetime | None]


class Payment(UUIDPrimaryKey, Base):
    __tablename__ = "payments"

    business_id: Mapped[uuid.UUID] = _business_fk()
    subscription_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("subscriptions.id", ondelete="SET NULL")
    )
    provider: Mapped[str]
    provider_payment_id: Mapped[str]
    provider_invoice_id: Mapped[str | None]
    amount: Mapped[int]
    currency: Mapped[str] = mapped_column(server_default="INR")
    status: Mapped[str]
    method: Mapped[str | None]
    failure_code: Mapped[str | None]
    failure_reason: Mapped[str | None]
    occurred_at: Mapped[datetime] = mapped_column(server_default=text("now()"))
    created_at: Mapped[datetime] = mapped_column(server_default=text("now()"))


class Invoice(UUIDPrimaryKey, Base):
    __tablename__ = "invoices"

    business_id: Mapped[uuid.UUID] = _business_fk()
    subscription_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("subscriptions.id", ondelete="SET NULL")
    )
    provider: Mapped[str]
    provider_invoice_id: Mapped[str]
    provider_payment_id: Mapped[str | None]
    invoice_number: Mapped[str | None]
    status: Mapped[str]
    amount: Mapped[int]
    tax_amount: Mapped[int | None]
    currency: Mapped[str] = mapped_column(server_default="INR")
    billing_start: Mapped[datetime | None]
    billing_end: Mapped[datetime | None]
    hosted_url: Mapped[str | None]
    issued_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=text("now()"))


class UsageCounter(Base):
    __tablename__ = "usage_counters"

    business_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), primary_key=True
    )
    metric: Mapped[str] = mapped_column(primary_key=True)
    period_start: Mapped[date] = mapped_column(primary_key=True)
    count: Mapped[int] = mapped_column(server_default=text("0"))
    updated_at: Mapped[datetime] = mapped_column(server_default=text("now()"))
