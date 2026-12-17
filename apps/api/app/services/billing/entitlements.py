"""What a business may do right now, decided from its subscription and the clock.

The stored subscription status is only ever written from a verified provider webhook (or by the
local trial being created). *This* module turns it into an effective state at read time, so a trial
that ran out or a paid period that lapsed is handled without any job or any trust in the browser.

  trialing    -> access until ``trial_ends_at`` (on the trial plan); a short grace after that if a
                 subscription was started and its first charge has not been reported yet
  active      -> access; if a renewal webhook is late the paid period is honoured for a few days
  past_due    -> a charge failed: access continues for PAST_DUE_GRACE_DAYS, then locks
  cancelled   -> the owner cancelled: paid access runs to the end of the period, then locks
  unpaid, paused, expired, incomplete -> locked

"Locked" never deletes or hides data and never drops a customer: missed calls still create leads.
What stops is everything that costs money or is a premium feature (AI replies, automatic WhatsApp
follow-up, calendar booking).
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.billing.plans import (
    NO_PERIOD_FALLBACK_DAYS,
    PAST_DUE_GRACE_DAYS,
    PERIOD_GRACE_DAYS,
    PLANS,
    TRIAL_DAYS,
    TRIAL_LIMITS,
    TRIAL_PLAN,
    Feature,
    Limits,
    Metric,
    Plan,
    PlanCode,
    cheapest_plan_with,
)
from app.core.config import get_settings
from app.core.errors import PaymentRequired
from app.db.models import Subscription
from app.services.billing import usage

logger = logging.getLogger(__name__)

State = Literal["trialing", "active", "past_due", "cancelling", "locked", "unenforced"]


@dataclass(frozen=True)
class Access:
    state: State
    allowed: bool
    plan: Plan | None
    reason: str | None  # why locked: trial_expired, payment_failed, cancelled, ...
    trial_ends_at: datetime | None
    period_end: datetime | None
    limits_override: Limits | None = None  # a trial's own small allowances (see TRIAL_LIMITS)

    @property
    def limits(self) -> Limits:
        """The allowances in force now (all zero when locked)."""
        if not self.allowed or self.plan is None:
            return Limits(0, 0, 0)
        return self.limits_override or self.plan.limits

    def has_feature(self, feature: Feature) -> bool:
        return self.allowed and self.plan is not None and feature in self.plan.features

    def limit(self, metric: Metric) -> int:
        return self.limits.for_metric(metric)


def _plan(code: str) -> Plan:
    return PLANS[PlanCode(code)]


def evaluate(sub: Subscription, now: datetime) -> Access:
    """Pure: the effective access for a subscription row at ``now``."""
    plan = _plan(sub.plan_code)

    def locked(reason: str) -> Access:
        return Access("locked", False, None, reason, sub.trial_ends_at, sub.current_period_end)

    if sub.status == "trialing":
        ends = sub.trial_ends_at
        if ends is not None and now < ends:
            return Access("trialing", True, _plan(TRIAL_PLAN.value), None, ends, None, TRIAL_LIMITS)
        # Grace only once Razorpay has reported something for our subscription (its mandate was
        # authorised): merely creating a checkout, with nothing paid or authorised, earns nothing.
        if (
            ends is not None
            and sub.provider_subscription_id
            and sub.last_event_at is not None
            and now <= ends + timedelta(days=PERIOD_GRACE_DAYS)
        ):
            return Access("trialing", True, plan, None, ends, None)  # first charge not reported yet
        return locked("trial_expired")
    if sub.status == "active":
        end = sub.current_period_end
        anchor = sub.last_event_at or sub.updated_at
        if end is None and anchor is not None:
            # No period end was ever reported. Never let that mean "paid forever": trust the last
            # verified change for one billing month (the longest period we sell) plus the usual grace.
            end = anchor + timedelta(days=NO_PERIOD_FALLBACK_DAYS)
        if end is None or now <= end + timedelta(days=PERIOD_GRACE_DAYS):
            return Access("active", True, plan, None, sub.trial_ends_at, sub.current_period_end)
        return locked("period_ended")
    if sub.status == "past_due":
        since = sub.past_due_since or now
        if now <= since + timedelta(days=PAST_DUE_GRACE_DAYS):
            return Access("past_due", True, plan, None, sub.trial_ends_at, sub.current_period_end)
        return locked("payment_failed")
    if sub.status == "cancelled":
        # Paid access runs to the period end; cancelled before any charge, the trial simply runs out.
        end = sub.current_period_end or sub.trial_ends_at
        if end is not None and now <= end:
            return Access("cancelling", True, plan, None, sub.trial_ends_at, end)
        return locked("cancelled")
    return locked(
        {"unpaid": "payment_failed", "expired": "expired", "paused": "paused"}.get(
            sub.status, "not_subscribed"
        )
    )


UNENFORCED = Access("unenforced", True, PLANS[PlanCode.PRO], None, None, None)


async def ensure_subscription(
    session: AsyncSession, business_id: UUID, now: datetime | None = None
) -> Subscription:
    """The business's subscription row, creating its trial if it has none (businesses created
    before billing existed). Creation runs in its own short transaction so the trial clock is stored
    even when the caller is a read-only request or a turn that later rolls back."""
    found = await session.scalar(
        select(Subscription)
        .where(Subscription.business_id == business_id)
        .execution_options(populate_existing=True)
    )
    if found is not None:
        return found
    moment = now or datetime.now(UTC)
    bind = session.bind
    if bind is not None:
        async with AsyncSession(bind=bind, expire_on_commit=False) as own:
            await own.execute(_insert_trial(business_id, moment))
            await own.commit()
    else:  # no engine to open a second transaction on: fall back to the caller's own
        await session.execute(_insert_trial(business_id, moment))
        await session.flush()
    created = await session.scalar(
        select(Subscription)
        .where(Subscription.business_id == business_id)
        .execution_options(populate_existing=True)
    )
    if created is None:  # pragma: no cover - the insert above just succeeded or another writer won
        raise RuntimeError("subscription row missing after creation")
    return created


def _insert_trial(business_id: UUID, now: datetime):  # type: ignore[no-untyped-def]
    return (
        pg_insert(Subscription)
        .values(
            business_id=business_id,
            plan_code=TRIAL_PLAN.value,
            status="trialing",
            trial_ends_at=now + timedelta(days=TRIAL_DAYS),
        )
        .on_conflict_do_nothing(index_elements=[Subscription.business_id])
    )


async def get_access(
    session: AsyncSession, business_id: UUID, now: datetime | None = None
) -> Access:
    if not get_settings().billing_enforced:
        return UNENFORCED
    sub = await ensure_subscription(session, business_id, now)
    return evaluate(sub, now or datetime.now(UTC))


# ------------------------------------------------------------------------------ enforcement


def _locked_error(access: Access) -> PaymentRequired:
    return PaymentRequired(
        "Your subscription is not active. Choose a plan to continue.",
        code="subscription_inactive",
        details={"reason": access.reason},
    )


async def require_feature(session: AsyncSession, business_id: UUID, feature: Feature) -> Access:
    """Raise 402 unless the business's plan includes ``feature`` (and its subscription is live)."""
    access = await get_access(session, business_id)
    if not access.allowed:
        raise _locked_error(access)
    if not access.has_feature(feature):
        needed = cheapest_plan_with(feature)
        raise PaymentRequired(
            f"This feature is available on the {needed.name} plan and above.",
            code="plan_upgrade_required",
            details={"feature": feature.value, "required_plan": needed.code.value},
        )
    return access


@dataclass(frozen=True)
class Quota:
    allowed: bool
    used: int
    limit: int
    reason: str | None  # None, "subscription_inactive" or "plan_limit_reached"


async def check_quota(session: AsyncSession, business_id: UUID, metric: Metric) -> Quota:
    """Whether one more of ``metric`` may be used this month. Never raises: callers decide what to
    do (leads are still recorded; AI replies stop)."""
    access = await get_access(session, business_id)
    if not access.allowed:
        return Quota(False, 0, 0, "subscription_inactive")
    count = await usage.used(session, business_id, metric)
    if access.state == "unenforced":
        return Quota(
            True, count, access.limit(metric), None
        )  # local development: count, never block
    limit = access.limit(metric)
    return Quota(count < limit, count, limit, None if count < limit else "plan_limit_reached")
