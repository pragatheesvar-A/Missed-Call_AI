"""Applies a *verified* Razorpay webhook to the tenant's subscription, payments and invoices.

This is the only code that changes payment-derived subscription status. It is reached only after
the route has verified ``X-Razorpay-Signature`` over the raw body, and nothing the browser sends
can get here.

Robust to the delivery properties Razorpay documents:
  * duplicates: ``x-razorpay-event-id`` is unique per event -> ``webhook_events`` (unique provider +
    event type + id) claims it once; a repeat changes nothing;
  * out-of-order delivery ("you may not always receive the webhooks in the order"): an event older
    than the newest one applied is *recorded* (payments/invoices) but never moves the status, and a
    cancelled/expired subscription cannot be restarted (Razorpay: "cannot be restarted");
  * events for a subscription we superseded (the owner started a second checkout) never change the
    tenant's status: their money is still recorded in the history and an error is logged.
Everything for one event happens in one transaction: a failure rolls back the ledger claim, so
Razorpay's retry is processed normally.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.billing.plans import PAST_DUE_GRACE_DAYS, PLANS, PlanCode
from app.core.config import Settings
from app.db.models import Invoice, Payment, Subscription, WebhookEvent
from app.integrations.billing.razorpay import WebhookEvent as ProviderEvent
from app.services.notifications import notify

logger = logging.getLogger(__name__)

PROVIDER = "razorpay"
_RANK = {
    "trialing": 0,
    "incomplete": 0,
    "active": 1,
    "past_due": 2,
    "unpaid": 3,
    "paused": 3,
    "cancelled": 4,
    "expired": 4,
}
_TERMINAL = frozenset({"cancelled", "expired"})
_PAYMENT_STATUS = {"captured": "captured", "failed": "failed", "refunded": "refunded"}


class _Finish(Protocol):
    async def __call__(
        self, status: str, reason: str | None, business_id: UUID | None = None
    ) -> "Outcome": ...


@dataclass
class Outcome:
    status: str  # processed | duplicate | ignored
    reason: str | None = None
    business_id: UUID | None = None


def _dt(value: Any) -> datetime | None:
    return datetime.fromtimestamp(value, UTC) if isinstance(value, int) and value > 0 else None


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _str(value: Any, limit: int) -> str | None:
    return value[:limit] if isinstance(value, str) and value else None


def plan_code_for(settings: Settings, provider_plan_id: Any) -> PlanCode | None:
    if not isinstance(provider_plan_id, str):
        return None
    for plan in PLANS.values():
        if settings.razorpay_plan_id(plan.razorpay_plan_env) == provider_plan_id:
            return plan.code
    return None


def target_status(provider_status: Any, sub: Subscription, now: datetime) -> str | None:
    """The tenant status a provider subscription status maps to (None = no change)."""
    if provider_status == "authenticated":
        if sub.status in ("trialing", "incomplete"):
            in_trial = sub.trial_ends_at is not None and now < sub.trial_ends_at
            return "trialing" if in_trial else "incomplete"
        return None  # already further along: an authenticated event never moves it back
    return {
        "active": "active",
        "pending": "past_due",
        "halted": "unpaid",
        "paused": "paused",
        "cancelled": "cancelled",
        "completed": "expired",
        "expired": "expired",
    }.get(provider_status if isinstance(provider_status, str) else "")


async def process_event(
    session: AsyncSession,
    settings: Settings,
    event_id: str,
    event: ProviderEvent,
    *,
    now: datetime | None = None,
) -> Outcome:
    """Apply one event and commit. Idempotent on ``event_id``."""
    now = now or datetime.now(UTC)
    sub_entity, pay_entity, inv_entity = event.subscription, event.payment, event.invoice
    ledger_id = await session.scalar(
        pg_insert(WebhookEvent)
        .values(
            provider=PROVIDER,
            event_type=event.name,
            external_id=event_id,
            # ids only: no customer contact details ever go into the ledger
            payload={
                "event": event.name,
                "subscription_id": _str((sub_entity or {}).get("id"), 100),
                "payment_id": _str((pay_entity or {}).get("id"), 100),
                "invoice_id": _str((inv_entity or {}).get("id"), 100),
            },
            signature_valid=True,
        )
        .on_conflict_do_nothing(
            index_elements=[
                WebhookEvent.provider,
                WebhookEvent.event_type,
                WebhookEvent.external_id,
            ],
            index_where=WebhookEvent.external_id.is_not(None),
        )
        .returning(WebhookEvent.id)
    )
    if ledger_id is None:
        logger.info("billing_webhook_duplicate", extra={"event": event.name})
        return Outcome("duplicate")

    async def finish(status: str, reason: str | None, business_id: UUID | None = None) -> Outcome:
        values: dict[str, Any] = {"status": status, "error": reason, "processed_at": now}
        if business_id is not None:
            values["business_id"] = business_id
        await session.execute(
            update(WebhookEvent).where(WebhookEvent.id == ledger_id).values(**values)
        )
        await session.commit()
        logger.info(
            "billing_webhook_processed",
            extra={"event": event.name, "status": status, "reason": reason},
        )
        return Outcome(status, reason, business_id)

    if event.name.startswith("subscription.") and sub_entity is not None:
        return await _subscription_event(
            session, settings, event, sub_entity, pay_entity, now, finish
        )
    if event.name == "invoice.paid" and inv_entity is not None:
        return await _invoice_paid(session, inv_entity, ledger_id, now, finish)
    if event.name == "payment.failed" and pay_entity is not None:
        return await _payment_failed(session, pay_entity, finish)
    return await finish("ignored", "unhandled_event")


# ------------------------------------------------------------------------------ subscription.*


async def _find_subscription(session: AsyncSession, entity: dict[str, Any]) -> Subscription | None:
    provider_id = _str(entity.get("id"), 100)
    if provider_id:
        found = await session.scalar(
            select(Subscription)
            .where(Subscription.provider_subscription_id == provider_id)
            .with_for_update()
        )
        if found is not None:
            return found
    notes = entity.get("notes")
    local = notes.get("local_subscription_id") if isinstance(notes, dict) else None
    try:
        local_id = UUID(local) if isinstance(local, str) else None
    except ValueError:
        local_id = None
    if local_id is not None:
        by_note: Subscription | None = await session.scalar(
            select(Subscription).where(Subscription.id == local_id).with_for_update()
        )
        return by_note
    return None


async def _subscription_event(
    session: AsyncSession,
    settings: Settings,
    event: ProviderEvent,
    entity: dict[str, Any],
    pay_entity: dict[str, Any] | None,
    now: datetime,
    finish: _Finish,
) -> Outcome:
    sub = await _find_subscription(session, entity)
    if sub is None:
        logger.warning("billing_webhook_unknown_subscription", extra={"event": event.name})
        return await finish("ignored", "unknown_subscription")

    provider_id = _str(entity.get("id"), 100)
    superseded = (
        sub.provider_subscription_id is not None and provider_id != sub.provider_subscription_id
    )
    if sub.provider_subscription_id is None and provider_id:
        sub.provider_subscription_id = (
            provider_id  # first sight of the id we created (matched by our note)
        )

    # Money is always recorded, whatever happens to the status below.
    if pay_entity is not None:
        await _record_payment(session, sub, pay_entity)
    if superseded:
        logger.error(
            "billing_webhook_superseded_subscription",
            extra={"event": event.name, "business_id": str(sub.business_id)},
        )
        return await finish("processed", "superseded_subscription", sub.business_id)

    event_time = _dt(event.created_at)
    last = sub.last_event_at
    stale = event_time is not None and last is not None and event_time < last
    new = target_status(entity.get("status"), sub, now)

    if stale:
        reason = "stale_event"
    elif new is None:
        reason = "no_status_change"
    elif sub.status in _TERMINAL and new not in _TERMINAL:
        reason = "already_ended"  # a cancelled/expired subscription cannot be restarted
    elif (
        event_time is not None
        and last is not None
        and event_time == last
        and _RANK[new] < _RANK[sub.status]
    ):
        reason = "older_state_same_second"
    else:
        before = sub.status
        _apply_state(sub, settings, entity, new, now)
        await _tell_the_team(session, sub, before, new)
        reason = None
    if event_time is not None and (last is None or event_time > last):
        sub.last_event_at = event_time
    return await finish("processed", reason, sub.business_id)


# What the owner is told when the status changes. Only what needs them: a failed payment, a lock, a cancellation.
_ALERTS: dict[str, tuple[str, str, str]] = {
    "past_due": (
        "billing.payment_failed",
        "Your last payment failed",
        "Update your payment method within {days} days to keep the assistant replying to customers.",
    ),
    "unpaid": (
        "billing.locked",
        "Your subscription is on hold",
        "Payment could not be collected after several attempts. Update your payment method to restart the assistant.",
    ),
    "cancelled": (
        "billing.cancelled",
        "Your subscription was cancelled",
        "You keep access until the end of the period you paid for. You can subscribe again from Billing.",
    ),
}


async def _tell_the_team(session: AsyncSession, sub: Subscription, before: str, new: str) -> None:
    alert = _ALERTS.get(new)
    if alert is None or before == new:
        return
    type_, title, body = alert
    await notify(
        session,
        sub.business_id,
        type_,
        title,
        body.format(days=PAST_DUE_GRACE_DAYS),
        data={"subscription_id": str(sub.id)},
        dedupe=f"{type_}:{sub.id}",
        repeat_after_read=True,  # a later failure alerts again once this one has been read
    )


def _apply_state(
    sub: Subscription, settings: Settings, entity: dict[str, Any], new: str, now: datetime
) -> None:
    sub.status = new
    start, end = _dt(entity.get("current_start")), _dt(entity.get("current_end"))
    if start and end:
        sub.current_period_start, sub.current_period_end = start, end
    mapped = plan_code_for(settings, entity.get("plan_id"))
    if new == "active":
        sub.past_due_since = None
        if mapped is not None:
            sub.plan_code = mapped.value
        elif sub.requested_plan_code and sub.pending_plan_code is None:
            sub.plan_code = (
                sub.requested_plan_code
            )  # plan ids not configured: trust our own request
        elif mapped is None:
            logger.error(
                "billing_unknown_provider_plan", extra={"business_id": str(sub.business_id)}
            )
    elif new == "past_due":
        sub.past_due_since = sub.past_due_since or now
    elif new == "cancelled":
        sub.cancelled_at = _dt(entity.get("ended_at")) or now
    if new in _TERMINAL:
        sub.pending_plan_code = None  # nothing left to change on a subscription that has ended
        sub.requested_plan_code = None
    if sub.pending_plan_code is not None and (
        sub.pending_plan_code == sub.plan_code
        or (mapped is not None and mapped.value == sub.pending_plan_code)
    ):
        sub.pending_plan_code = None


# --------------------------------------------------------------------------- payments / invoices


async def _record_payment(session: AsyncSession, sub: Subscription, entity: dict[str, Any]) -> None:
    payment_id = _str(entity.get("id"), 100)
    amount = _int(entity.get("amount"))
    if payment_id is None or amount is None:
        return
    invoice_id = _str(entity.get("invoice_id"), 100)
    values = {
        "business_id": sub.business_id,
        "subscription_id": sub.id,
        "provider": PROVIDER,
        "provider_payment_id": payment_id,
        "provider_invoice_id": invoice_id,
        "amount": amount,
        "currency": (_str(entity.get("currency"), 3) or "INR").upper(),
        "status": _PAYMENT_STATUS.get(str(entity.get("status")), "pending"),
        "method": _str(entity.get("method"), 30),
        "failure_code": _str(entity.get("error_code"), 100),
        "failure_reason": _str(entity.get("error_description"), 300),
        "occurred_at": _dt(entity.get("created_at")) or datetime.now(UTC),
    }
    await session.execute(
        pg_insert(Payment)
        .values(**values)
        .on_conflict_do_update(
            index_elements=[Payment.provider, Payment.provider_payment_id],
            set_={
                k: values[k]
                for k in (
                    "status",
                    "method",
                    "failure_code",
                    "failure_reason",
                    "provider_invoice_id",
                )
            },
        )
    )
    if invoice_id:
        await _apply_parked_invoices(session, sub, invoice_id, payment_id)


async def _upsert_invoice(
    session: AsyncSession, business_id: UUID, sub_id: UUID | None, entity: dict[str, Any]
) -> None:
    invoice_id = _str(entity.get("id"), 100)
    amount = _int(entity.get("amount"))
    if invoice_id is None or amount is None:
        return
    values = {
        "business_id": business_id,
        "subscription_id": sub_id,
        "provider": PROVIDER,
        "provider_invoice_id": invoice_id,
        "provider_payment_id": _str(entity.get("payment_id"), 100),
        "invoice_number": _str(entity.get("invoice_number"), 100),
        "status": _str(entity.get("status"), 30) or "paid",
        "amount": amount,
        "tax_amount": _int(entity.get("tax_amount")),
        "currency": (_str(entity.get("currency"), 3) or "INR").upper(),
        "billing_start": _dt(entity.get("billing_start")),
        "billing_end": _dt(entity.get("billing_end")),
        "hosted_url": _str(entity.get("short_url"), 500),
        "issued_at": _dt(entity.get("issued_at")),
    }
    await session.execute(
        pg_insert(Invoice)
        .values(**values)
        .on_conflict_do_update(
            index_elements=[Invoice.provider, Invoice.provider_invoice_id],
            set_={
                k: v
                for k, v in values.items()
                if k not in ("business_id", "provider", "provider_invoice_id")
            },
        )
    )


async def _invoice_paid(
    session: AsyncSession, entity: dict[str, Any], ledger_id: UUID, now: datetime, finish: _Finish
) -> Outcome:
    """Attach the invoice to a tenant through the subscription id (if Razorpay sends one on the
    invoice) or through the payment it was paid by. If neither is known yet the event is parked and
    applied when the matching ``subscription.charged`` records that payment."""
    sub: Subscription | None = None
    sub_ref = _str(entity.get("subscription_id"), 100)
    if sub_ref:
        sub = await session.scalar(
            select(Subscription).where(Subscription.provider_subscription_id == sub_ref)
        )
    if sub is None:
        payment = await session.scalar(
            select(Payment).where(
                Payment.provider == PROVIDER,
                (Payment.provider_payment_id == _str(entity.get("payment_id"), 100))
                | (Payment.provider_invoice_id == _str(entity.get("id"), 100)),
            )
        )
        if payment is not None and payment.subscription_id is not None:
            sub = await session.get(Subscription, payment.subscription_id)
    if sub is None:
        # Park: keep the ledger row 'received' with what is needed to apply it later.
        await session.execute(
            update(WebhookEvent)
            .where(WebhookEvent.id == ledger_id)
            .values(payload={"event": "invoice.paid", "invoice": _park_payload(entity)})
        )
        await session.commit()
        return Outcome("ignored", "invoice_parked")
    await _upsert_invoice(session, sub.business_id, sub.id, entity)
    return await finish("processed", None, sub.business_id)


def _park_payload(entity: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "id",
        "payment_id",
        "invoice_number",
        "status",
        "amount",
        "tax_amount",
        "currency",
        "billing_start",
        "billing_end",
        "short_url",
        "issued_at",
    )
    return {k: entity.get(k) for k in keys}


async def _apply_parked_invoices(
    session: AsyncSession, sub: Subscription, invoice_id: str, payment_id: str
) -> None:
    rows = (
        await session.scalars(
            select(WebhookEvent).where(
                WebhookEvent.provider == PROVIDER,
                WebhookEvent.event_type == "invoice.paid",
                WebhookEvent.status == "received",
                WebhookEvent.payload["invoice"]["id"].astext == invoice_id,
            )
        )
    ).all()
    for parked in rows:
        await _upsert_invoice(session, sub.business_id, sub.id, parked.payload.get("invoice", {}))
        parked.status, parked.processed_at, parked.business_id, parked.error = (
            "processed",
            datetime.now(UTC),
            sub.business_id,
            None,
        )


async def _payment_failed(
    session: AsyncSession, entity: dict[str, Any], finish: _Finish
) -> Outcome:
    """A failed payment attempt into the history, when it can be tied to a tenant (by our note on
    the payment, or by the invoice it was for). The status itself moves only via subscription.*."""
    sub: Subscription | None = None
    notes = entity.get("notes")
    local = notes.get("local_subscription_id") if isinstance(notes, dict) else None
    try:
        if isinstance(local, str):
            sub = await session.get(Subscription, UUID(local))
    except ValueError:
        sub = None
    invoice_id = _str(entity.get("invoice_id"), 100)
    if sub is None and invoice_id:
        known = await session.scalar(
            select(Payment).where(
                Payment.provider == PROVIDER, Payment.provider_invoice_id == invoice_id
            )
        )
        if known is None:
            inv = await session.scalar(
                select(Invoice).where(
                    Invoice.provider == PROVIDER, Invoice.provider_invoice_id == invoice_id
                )
            )
            known_sub = inv.subscription_id if inv else None
        else:
            known_sub = known.subscription_id
        sub = await session.get(Subscription, known_sub) if known_sub else None
    if sub is None:
        return await finish("ignored", "unmatched_payment")
    await _record_payment(session, sub, {**entity, "status": "failed"})
    return await finish("processed", None, sub.business_id)
