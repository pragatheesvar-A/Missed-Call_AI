"""Tenant billing. Read endpoints for any member; changes for owners/admins.

Nothing here can grant access or mark a payment as made: the subscribe/change/cancel endpoints only
ask Razorpay to act and record the request. The subscription's status and plan are written by the
verified webhook (``/api/webhooks/razorpay``), never by anything the browser reports.
"""

import logging
from datetime import UTC, datetime
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select

from app.api.deps import ADMIN_TENANT, SessionDep, SettingsDep, TenantDep
from app.billing.plans import (
    BILLING_PERIOD,
    CURRENCY,
    PLAN_LIMITED_METRICS,
    PLANS,
    TRIAL_DAYS,
    TRIAL_LIMITS,
    TRIAL_PLAN,
)
from app.core.config import Settings
from app.db.models import Invoice, Payment
from app.integrations.billing.factory import get_billing_http_client
from app.schemas.billing import (
    CancelOut,
    CatalogOut,
    ChangePlanIn,
    ChangePlanOut,
    InvoiceOut,
    PaymentOut,
    PlanLimitsOut,
    PlanOut,
    SubscribeIn,
    SubscribeOut,
    SubscriptionOut,
    UsageOut,
)
from app.schemas.common import Page
from app.services import audit
from app.services.billing import subscriptions
from app.services.billing import usage as usage_svc
from app.services.billing.entitlements import UNENFORCED, ensure_subscription, evaluate

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/billing", tags=["billing"])
HttpDep = Annotated[httpx.AsyncClient | None, Depends(get_billing_http_client)]


def build_catalog(settings: Settings | None) -> CatalogOut:
    """The plan catalogue, straight from app/billing/plans.py: the only place prices live.
    ``purchasable`` says whether the server can actually sell a plan (its Razorpay plan id is set); the
    public copy (``settings=None``) reports False, because it is only for showing prices."""
    return CatalogOut(
        plans=[
            PlanOut(
                code=p.code.value,
                name=p.name,
                tagline=p.tagline,
                price_paise=p.price_paise,
                currency=CURRENCY,
                period=BILLING_PERIOD,
                limits=PlanLimitsOut(
                    leads_per_month=p.limits.leads_per_month,
                    ai_replies_per_month=p.limits.ai_replies_per_month,
                    phone_numbers=p.limits.phone_numbers,
                ),
                features=sorted(f.value for f in p.features),
                purchasable=settings is not None
                and settings.razorpay_plan_id(p.razorpay_plan_env) is not None,
            )
            for p in sorted(PLANS.values(), key=lambda p: p.tier)
        ],
        trial_days=TRIAL_DAYS,
        trial_plan=TRIAL_PLAN.value,
        trial_limits=PlanLimitsOut(
            leads_per_month=TRIAL_LIMITS.leads_per_month,
            ai_replies_per_month=TRIAL_LIMITS.ai_replies_per_month,
            phone_numbers=TRIAL_LIMITS.phone_numbers,
        ),
    )


@router.get("/plans", response_model=CatalogOut)
async def catalog(tenant: TenantDep, settings: SettingsDep) -> CatalogOut:
    return build_catalog(settings)


@router.get("/subscription", response_model=SubscriptionOut)
async def current_subscription(
    tenant: TenantDep, session: SessionDep, settings: SettingsDep
) -> SubscriptionOut:
    now = datetime.now(UTC)
    sub = await ensure_subscription(session, tenant.business_id, now)
    access = evaluate(sub, now) if settings.billing_enforced else UNENFORCED
    usage = [
        UsageOut(
            metric=m.value,
            used=await usage_svc.used(session, tenant.business_id, m, now),
            limit=access.limit(m),
        )
        for m in PLAN_LIMITED_METRICS
    ]
    days_left = None
    if sub.status == "trialing" and sub.trial_ends_at:
        days_left = max(0, -(-int((sub.trial_ends_at - now).total_seconds()) // 86_400))
    return SubscriptionOut(
        plan_code=sub.plan_code,
        status=sub.status,
        state=access.state,
        allowed=access.allowed,
        reason=access.reason,
        trial_ends_at=sub.trial_ends_at,
        trial_days_left=days_left,
        current_period_end=sub.current_period_end,
        cancel_at_period_end=sub.cancel_at_period_end,
        pending_plan_code=sub.pending_plan_code,
        has_provider_subscription=sub.provider_subscription_id is not None,
        usage=usage,
        features=sorted(f.value for f in access.plan.features)
        if access.plan and access.allowed
        else [],
        billing_configured=settings.razorpay_configured,
    )


@router.post("/subscribe", response_model=SubscribeOut)
async def subscribe(
    payload: SubscribeIn,
    tenant: ADMIN_TENANT,
    session: SessionDep,
    settings: SettingsDep,
    http: HttpDep,
) -> SubscribeOut:
    """Create the Razorpay subscription for the customer to authorise. Status stays as it is until
    the verified webhook says payment happened."""
    client = subscriptions.make_client(settings, http)
    checkout = await subscriptions.start_subscription(
        session, client, settings, tenant.business_id, payload.plan
    )
    logger.info(
        "billing_checkout_created",
        extra={"business_id": str(tenant.business_id), "plan": payload.plan.value},
    )
    await audit.record(
        session,
        tenant,
        "billing.checkout_started",
        target_type="subscription",
        metadata={"plan": payload.plan.value},
    )
    return SubscribeOut(
        provider_subscription_id=checkout.provider_subscription_id,
        short_url=checkout.short_url,
        key_id=checkout.key_id,
    )


@router.post("/change-plan", response_model=ChangePlanOut)
async def change_plan(
    payload: ChangePlanIn,
    tenant: ADMIN_TENANT,
    session: SessionDep,
    settings: SettingsDep,
    http: HttpDep,
) -> ChangePlanOut:
    client = subscriptions.make_client(settings, http)
    applies = await subscriptions.change_plan(
        session, client, settings, tenant.business_id, payload.plan
    )
    message = (
        "Upgrade requested. It takes effect as soon as Razorpay confirms it."
        if applies == "now"
        else "Downgrade scheduled for the end of your current billing period."
    )
    await audit.record(
        session,
        tenant,
        "billing.plan_change_requested",
        target_type="subscription",
        metadata={"plan": payload.plan.value, "applies": applies},
    )
    return ChangePlanOut(applies=applies, pending_plan_code=payload.plan.value, message=message)


@router.post("/cancel", response_model=CancelOut)
async def cancel_subscription(
    tenant: ADMIN_TENANT, session: SessionDep, settings: SettingsDep, http: HttpDep
) -> CancelOut:
    sub = await ensure_subscription(session, tenant.business_id)
    client = subscriptions.make_client(settings, http) if sub.provider_subscription_id else None
    mode = await subscriptions.cancel(session, client, tenant.business_id)
    message = (
        "Your trial has ended."
        if mode == "trial"
        else "Cancellation scheduled. You keep access until the end of the period you have paid for."
    )
    await audit.record(
        session,
        tenant,
        "billing.cancellation_requested",
        target_type="subscription",
        metadata={"mode": mode},
    )
    return CancelOut(mode=mode, message=message)


@router.get("/payments", response_model=Page[PaymentOut])
async def payments(
    tenant: TenantDep,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[PaymentOut]:
    total = await session.scalar(
        select(func.count(Payment.id)).where(Payment.business_id == tenant.business_id)
    )
    rows = await session.scalars(
        select(Payment)
        .where(Payment.business_id == tenant.business_id)
        .order_by(Payment.occurred_at.desc(), Payment.id)
        .limit(limit)
        .offset(offset)
    )
    return Page[PaymentOut](
        items=[PaymentOut.model_validate(r) for r in rows],
        total=total or 0,
        limit=limit,
        offset=offset,
    )


@router.get("/invoices", response_model=Page[InvoiceOut])
async def invoices(
    tenant: TenantDep,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[InvoiceOut]:
    total = await session.scalar(
        select(func.count(Invoice.id)).where(Invoice.business_id == tenant.business_id)
    )
    rows = await session.scalars(
        select(Invoice)
        .where(Invoice.business_id == tenant.business_id)
        .order_by(Invoice.created_at.desc(), Invoice.id)
        .limit(limit)
        .offset(offset)
    )
    return Page[InvoiceOut](
        items=[InvoiceOut.model_validate(r) for r in rows],
        total=total or 0,
        limit=limit,
        offset=offset,
    )
