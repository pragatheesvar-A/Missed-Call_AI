from datetime import datetime
from typing import Literal
from uuid import UUID

from app.billing.plans import PlanCode
from app.schemas.common import ApiModel, OutModel


class PlanLimitsOut(OutModel):
    leads_per_month: int
    ai_replies_per_month: int
    phone_numbers: int


class PlanOut(OutModel):
    code: str
    name: str
    tagline: str
    price_paise: int
    currency: str
    period: str
    limits: PlanLimitsOut
    features: list[str]
    purchasable: bool  # its Razorpay plan id is configured on the server


class CatalogOut(OutModel):
    plans: list[PlanOut]
    trial_days: int
    trial_plan: str
    trial_limits: PlanLimitsOut  # what a trial may use: its own small allowances


class UsageOut(OutModel):
    metric: str
    used: int
    limit: int


class SubscriptionOut(OutModel):
    plan_code: str  # the plan the business is entitled to right now (set only by verified webhooks)
    status: str  # stored status
    state: str  # effective: trialing | active | past_due | cancelling | locked | unenforced
    allowed: bool
    reason: str | None
    trial_ends_at: datetime | None
    trial_days_left: int | None
    current_period_end: datetime | None
    cancel_at_period_end: bool
    pending_plan_code: str | None  # a change asked for but not yet confirmed by the provider
    has_provider_subscription: bool
    usage: list[UsageOut]
    features: list[str]
    billing_configured: bool  # the server can take payments


class SubscribeIn(ApiModel):
    plan: PlanCode


class ChangePlanIn(ApiModel):
    plan: PlanCode


class SubscribeOut(OutModel):
    provider_subscription_id: str
    short_url: str | None  # Razorpay's hosted authorisation page
    key_id: str  # public identifier the browser needs to open Razorpay Checkout


class ChangePlanOut(OutModel):
    applies: Literal["now", "cycle_end"]
    pending_plan_code: str
    message: str


class CancelOut(OutModel):
    mode: Literal["provider", "trial"]
    message: str


class PaymentOut(OutModel):
    id: UUID
    amount: int
    currency: str
    status: str
    method: str | None
    failure_reason: str | None
    occurred_at: datetime


class InvoiceOut(OutModel):
    id: UUID
    invoice_number: str | None
    status: str
    amount: int
    tax_amount: int | None
    currency: str
    billing_start: datetime | None
    billing_end: datetime | None
    hosted_url: str | None
    issued_at: datetime | None
