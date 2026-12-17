"""Actions a tenant can ask for: start a subscription, change plan, cancel.

None of these grants access. Each asks Razorpay to do something and records the request; the
resulting *state* (active, cancelled, the new plan) arrives only through the verified webhook.
The one exception is a trial with no Razorpay subscription behind it: ending it is a local decision
with no payment involved.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.billing.plans import (
    MIN_FUTURE_START_SECONDS,
    PLANS,
    SUBSCRIPTION_TOTAL_COUNT,
    PlanCode,
    is_upgrade,
)
from app.core.config import Settings
from app.core.errors import AppError, Conflict
from app.db.models import Subscription
from app.integrations.billing.razorpay import BillingProviderError, RazorpayClient
from app.services.billing.entitlements import ensure_subscription, evaluate

logger = logging.getLogger(__name__)


class BillingNotConfigured(AppError):
    def __init__(self) -> None:
        super().__init__(503, "billing_not_configured", "Payments are not configured on the server")


class ProviderUnavailable(AppError):
    def __init__(self) -> None:
        super().__init__(
            502,
            "billing_provider_error",
            "The payment provider could not be reached. Please try again.",
        )


def make_client(settings: Settings, http: httpx.AsyncClient | None = None) -> RazorpayClient:
    if settings.razorpay_key_id is None or settings.razorpay_key_secret is None:
        raise BillingNotConfigured()
    return RazorpayClient(
        key_id=settings.razorpay_key_id,
        key_secret=settings.razorpay_key_secret.get_secret_value(),
        api_base=settings.razorpay_api_base,
        timeout=settings.razorpay_timeout_seconds,
        http=http,
    )


def _plan_id(settings: Settings, code: PlanCode) -> str:
    value = settings.razorpay_plan_id(PLANS[code].razorpay_plan_env)
    if value is None:
        raise AppError(503, "plan_not_configured", "This plan is not available for purchase yet")
    return value


async def _locked(session: AsyncSession, business_id: UUID) -> Subscription:
    await ensure_subscription(session, business_id)
    sub = await session.scalar(
        select(Subscription)
        .where(Subscription.business_id == business_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if sub is None:  # pragma: no cover
        raise RuntimeError("subscription missing")
    return sub


@dataclass
class Checkout:
    provider_subscription_id: str
    short_url: str | None
    key_id: str
    trial_ends_at: datetime | None


async def start_subscription(
    session: AsyncSession,
    client: RazorpayClient,
    settings: Settings,
    business_id: UUID,
    plan: PlanCode,
    *,
    now: datetime | None = None,
) -> Checkout:
    """Create the Razorpay subscription the customer will authorise. While a trial is running the
    first charge is scheduled for the trial's end (Razorpay expresses a trial as a future start_at)."""
    now = now or datetime.now(UTC)
    plan_id = _plan_id(settings, plan)
    sub = await _locked(session, business_id)
    access = evaluate(sub, now)
    if access.state in ("active", "past_due"):
        raise Conflict(
            "You already have a subscription. Change plan instead.", code="already_subscribed"
        )
    if access.state == "cancelling":
        raise Conflict(
            "Your current subscription runs until the end of its paid period.",
            code="subscription_ending",
        )

    start_at: int | None = None
    if (
        sub.status == "trialing"
        and sub.trial_ends_at
        and (sub.trial_ends_at - now).total_seconds() >= MIN_FUTURE_START_SECONDS
    ):
        start_at = int(sub.trial_ends_at.timestamp())
    try:
        data = await client.create_subscription(
            plan_id=plan_id,
            total_count=SUBSCRIPTION_TOTAL_COUNT,
            start_at=start_at,
            notes={
                "business_id": str(business_id),
                "local_subscription_id": str(sub.id),
                "plan": plan.value,
            },
        )
    except BillingProviderError as exc:
        logger.error(
            "billing_create_subscription_failed",
            extra={"kind": exc.kind, "business_id": str(business_id)},
        )
        raise (
            AppError(422, "billing_rejected", "The payment provider rejected this request.")
            if exc.kind == "bad_request"
            else ProviderUnavailable()
        ) from None

    sub.provider_subscription_id = data["id"]
    sub.requested_plan_code = plan.value
    if start_at is None:  # no trial left to run: nothing is granted until Razorpay reports payment
        sub.status = "incomplete"
        sub.cancel_at_period_end = False
    await session.commit()
    short_url = data.get("short_url")
    return Checkout(
        data["id"],
        short_url if isinstance(short_url, str) else None,
        settings.razorpay_key_id or "",
        sub.trial_ends_at,
    )


async def change_plan(
    session: AsyncSession,
    client: RazorpayClient,
    settings: Settings,
    business_id: UUID,
    target: PlanCode,
    *,
    now: datetime | None = None,
) -> Literal["now", "cycle_end"]:
    """Ask Razorpay to move the subscription to another plan: upgrades now, downgrades at the end of
    the cycle. The entitled plan changes only when the webhook confirms it. Razorpay documents that
    UPI and eMandate subscriptions cannot be updated; a refusal is reported as such."""
    now = now or datetime.now(UTC)
    plan_id = _plan_id(settings, target)
    sub = await _locked(session, business_id)
    if not sub.provider_subscription_id or sub.status not in ("active", "trialing"):
        raise Conflict(
            "There is no active subscription to change. Subscribe to a plan first.",
            code="no_subscription",
        )
    current = PlanCode(sub.plan_code)
    if target == current and sub.pending_plan_code is None:
        raise Conflict("You are already on this plan.", code="same_plan")
    when: Literal["now", "cycle_end"] = "now" if is_upgrade(current, target) else "cycle_end"
    try:
        await client.update_subscription(
            sub.provider_subscription_id, plan_id=plan_id, schedule_change_at=when
        )
    except BillingProviderError as exc:
        if exc.kind == "bad_request":
            raise Conflict(
                "This subscription cannot be changed in place (Razorpay does not allow plan changes on "
                "UPI or eMandate subscriptions). Cancel at the end of the period and subscribe to the new plan.",
                code="plan_change_not_supported",
            ) from None
        raise ProviderUnavailable() from None
    sub.pending_plan_code = target.value
    await session.commit()
    return when


async def cancel(
    session: AsyncSession,
    client: RazorpayClient | None,
    business_id: UUID,
    *,
    now: datetime | None = None,
) -> Literal["provider", "trial"]:
    """Cancel at the end of the paid period (never mid-period: nothing is refunded). Ending a trial
    that has no payment behind it is a local decision."""
    now = now or datetime.now(UTC)
    sub = await _locked(session, business_id)
    if sub.status in ("cancelled", "expired"):
        raise Conflict("There is nothing to cancel.", code="nothing_to_cancel")
    if sub.cancel_at_period_end:
        raise Conflict("Cancellation is already scheduled.", code="already_cancelling")
    if not sub.provider_subscription_id:
        sub.status, sub.trial_ends_at, sub.cancelled_at = (
            "cancelled",
            now,
            now,
        )  # a trial ends now: no money involved
        await session.commit()
        return "trial"
    if client is None:
        raise BillingNotConfigured()
    try:
        # Before the first charge there is no paid period to keep, so cancel outright.
        await client.cancel_subscription(
            sub.provider_subscription_id, cancel_at_cycle_end=sub.status == "active"
        )
    except BillingProviderError as exc:
        if exc.kind == "bad_request":
            raise Conflict(
                "This subscription cannot be cancelled right now.", code="cancel_not_allowed"
            ) from None
        raise ProviderUnavailable() from None
    sub.cancel_at_period_end = True  # the intent; the state change itself arrives by webhook
    await session.commit()
    return "provider"
