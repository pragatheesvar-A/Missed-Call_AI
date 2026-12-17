"""The verified Razorpay webhook is the only thing that changes payment/subscription status.

Covers: successful payment, failed payment, cancellation, duplicate webhooks, expiry, plan upgrade,
plan downgrade, out-of-order delivery, signature failures, history and privacy."""

import asyncio
import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.billing.plans import PLANS
from tests.billing_helpers import (
    API,
    DAY,
    KEY_SECRET,
    PLAN_IDS,
    UPI_REFUSAL,
    WEBHOOK_SECRET,
    event_body,
    invoice_entity,
    payment_entity,
    post_event,
    subscription_entity,
)


async def state(bill) -> dict:  # type: ignore[no-untyped-def]
    resp = await bill.client.get(f"{API}/billing/subscription", headers=bill.headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


# ------------------------------------------------------------------------ signature


async def test_an_unsigned_or_wrongly_signed_webhook_changes_nothing(bill) -> None:  # type: ignore[no-untyped-def]
    sub_id = await bill.subscribe("growth")
    sub = await bill.sub()
    body = event_body(
        "subscription.activated",
        sub=subscription_entity(sub_id, "active", notes={"local_subscription_id": str(sub.id)}),
    )
    for kwargs in (
        {"secret": None},
        {"secret": "wrong-secret"},
        {"secret": KEY_SECRET},
        {"signature": "0" * 64},
        {"signature": "garbage"},
    ):
        resp = await post_event(bill.client, body, **kwargs)
        assert resp.status_code == 401 and resp.json()["error"]["code"] == "invalid_signature"
    after = await bill.sub()
    assert (
        after.status == "trialing" and after.provider_subscription_id == sub_id
    )  # the trial, untouched
    assert await bill.ledger() == [] and await bill.payments() == []


async def test_a_tampered_body_fails_verification(bill) -> None:  # type: ignore[no-untyped-def]
    import json

    from app.integrations.billing.razorpay import sign_webhook

    sub_id = await bill.subscribe("growth")
    body = event_body(
        "subscription.charged",
        sub=subscription_entity(sub_id, "active"),
        payment=payment_entity("pay_1", amount=100),
    )
    raw = json.dumps(body).encode()
    signature = sign_webhook(WEBHOOK_SECRET, raw)
    tampered = raw.replace(b'"amount": 100', b'"amount": 1')
    assert tampered != raw
    assert (
        await post_event(bill.client, None, raw=tampered, signature=signature)
    ).status_code == 401
    assert await bill.payments() == []


async def test_the_webhook_secret_is_distinct_from_the_api_key_secret(bill) -> None:  # type: ignore[no-untyped-def]
    body = event_body("subscription.activated", sub=subscription_entity("sub_X", "active"))
    assert (await post_event(bill.client, body, secret=KEY_SECRET)).status_code == 401


async def test_the_receiver_fails_closed_without_a_webhook_secret(bill, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "razorpay_webhook_secret", None)
    assert (
        await post_event(bill.client, event_body("subscription.activated"), secret=None)
    ).status_code == 503


async def test_signed_but_unusable_bodies(bill) -> None:  # type: ignore[no-untyped-def]
    assert (await post_event(bill.client, None, raw=b"{not json")).status_code == 400
    assert (await post_event(bill.client, {"hello": "world"})).json() == {
        "status": "ignored"
    }  # authentic, not an event
    assert (
        await post_event(bill.client, None, raw=b" " * 1_000_001, secret=None)
    ).status_code == 413


async def test_unknown_or_irrelevant_events_are_acknowledged_without_effect(bill) -> None:  # type: ignore[no-untyped-def]
    resp = await post_event(
        bill.client,
        event_body("subscription.activated", sub=subscription_entity("sub_NOBODY", "active")),
    )
    assert resp.status_code == 200
    resp = await post_event(bill.client, event_body("order.paid"))
    assert resp.status_code == 200
    assert (await bill.sub()).status == "trialing"


# ------------------------------------------------------------------- successful payment


async def test_a_successful_first_payment_activates_the_subscription_only_via_webhooks(
    bill,
) -> None:  # type: ignore[no-untyped-def]
    await bill.set_sub(trial_ends_at=datetime.now(UTC) - DAY)  # the trial is over
    sub_id = await bill.subscribe("growth")
    assert (await state(bill))["allowed"] is False  # created a subscription: still no access

    await bill.send("subscription.authenticated", sub_id, "authenticated")
    assert (await state(bill))["allowed"] is False  # authenticated is not paid

    await bill.send("subscription.activated", sub_id, "active")
    pay = payment_entity("pay_OK1", amount=599_900, invoice_id="inv_OK1")
    await bill.send("subscription.charged", sub_id, "active", payment=pay)

    data = await state(bill)
    assert (data["status"], data["state"], data["allowed"], data["plan_code"]) == (
        "active",
        "active",
        True,
        "growth",
    )
    assert data["current_period_end"] is not None and data["pending_plan_code"] is None
    (payment,) = await bill.payments()
    assert (
        payment.provider_payment_id,
        payment.amount,
        payment.status,
        payment.currency,
        payment.method,
    ) == ("pay_OK1", 599_900, "captured", "INR", "card")
    assert payment.provider_invoice_id == "inv_OK1" and payment.subscription_id is not None


async def test_a_payment_during_a_trial_keeps_the_trial_until_the_first_charge(bill) -> None:  # type: ignore[no-untyped-def]
    sub_id = await bill.subscribe("pro")
    assert bill.fake.calls("POST")[0]["body"]["start_at"] == int(
        (await bill.sub()).trial_ends_at.timestamp()
    )  # type: ignore[union-attr]
    await bill.send("subscription.authenticated", sub_id, "authenticated", plan="pro")
    data = await state(bill)
    assert (data["status"], data["allowed"]) == (
        "trialing",
        True,
    )  # mandate registered, nothing charged yet
    assert data["trial_days_left"] is not None
    await bill.send("subscription.activated", sub_id, "active", plan="pro")
    assert (await state(bill))["status"] == "active"


async def test_the_plan_comes_from_the_providers_plan_id_not_from_the_request(bill) -> None:  # type: ignore[no-untyped-def]
    await bill.set_sub(trial_ends_at=datetime.now(UTC) - DAY)
    sub_id = await bill.subscribe("starter")
    await bill.send(
        "subscription.activated", sub_id, "active", plan="pro"
    )  # Razorpay says they are on Pro
    assert (await state(bill))["plan_code"] == "pro"


async def test_invoices_are_recorded_and_listed(bill) -> None:  # type: ignore[no-untyped-def]
    sub_id = await bill.go_live("growth")
    inv = invoice_entity("inv_1", sub_id=sub_id, number="RZP-2026-0001")
    await bill.send(
        "subscription.charged",
        sub_id,
        "active",
        payment=payment_entity("pay_INV", invoice_id="inv_1"),
    )
    resp = await post_event(bill.client, event_body("invoice.paid", invoice=inv))
    assert resp.json() == {"status": "processed"}
    listed = (await bill.client.get(f"{API}/billing/invoices", headers=bill.headers)).json()
    assert listed["total"] == 1
    item = listed["items"][0]
    assert (item["invoice_number"], item["amount"], item["tax_amount"], item["status"]) == (
        "RZP-2026-0001",
        599_900,
        38_115,
        "paid",
    )
    assert item["hosted_url"] == "https://rzp.io/i/inv_1"


async def test_an_invoice_that_arrives_before_its_payment_is_attached_when_the_payment_is_recorded(
    bill,
) -> None:  # type: ignore[no-untyped-def]
    sub_id = await bill.go_live("growth")
    early = await post_event(
        bill.client,
        event_body("invoice.paid", invoice=invoice_entity("inv_EARLY", payment_id="pay_LATE")),
    )
    assert early.json()["status"] == "ignored" and await bill.invoices() == []  # parked, not lost
    await bill.send(
        "subscription.charged",
        sub_id,
        "active",
        payment=payment_entity("pay_LATE", invoice_id="inv_EARLY"),
    )
    (invoice,) = await bill.invoices()
    assert invoice.provider_invoice_id == "inv_EARLY" and invoice.business_id == bill.business_id


# ---------------------------------------------------------------------- failed payment


async def test_a_failed_renewal_moves_to_past_due_keeps_access_for_the_grace_then_locks(
    bill,
) -> None:  # type: ignore[no-untyped-def]
    sub_id = await bill.go_live("growth")
    await bill.send("subscription.pending", sub_id, "pending")
    data = await state(bill)
    assert (data["status"], data["state"], data["allowed"]) == (
        "past_due",
        "past_due",
        True,
    )  # grace: not cut off at once
    assert (await bill.sub()).past_due_since is not None

    await bill.set_sub(
        past_due_since=datetime.now(UTC) - timedelta(days=30)
    )  # the grace period has run out
    data = await state(bill)
    assert (data["state"], data["allowed"], data["reason"]) == ("locked", False, "payment_failed")


async def test_a_failed_payment_attempt_is_recorded_in_the_history_with_its_reason(bill) -> None:  # type: ignore[no-untyped-def]
    sub = await bill.sub()
    await bill.go_live("growth")
    failed = payment_entity(
        "pay_FAIL1",
        status="failed",
        error_code="BAD_REQUEST_ERROR",
        error_description="Payment failed because of insufficient funds",
        notes={"local_subscription_id": str(sub.id)},
    )
    resp = await post_event(bill.client, event_body("payment.failed", payment=failed))
    assert resp.json() == {"status": "processed"}
    history = (await bill.client.get(f"{API}/billing/payments", headers=bill.headers)).json()
    by_id = {p["id"]: p for p in history["items"]}
    failed_row = next(p for p in history["items"] if p["status"] == "failed")
    assert (
        failed_row["failure_reason"] == "Payment failed because of insufficient funds"
        and failed_row["method"] == "card"
    )
    assert (
        history["total"] == 2 and len(by_id) == 2
    )  # the successful first charge and the failed attempt
    assert "email" not in str(history) and "customer@example.com" not in str(history)


async def test_a_failed_payment_that_cannot_be_matched_to_a_tenant_is_ignored(bill) -> None:  # type: ignore[no-untyped-def]
    resp = await post_event(
        bill.client,
        event_body("payment.failed", payment=payment_entity("pay_STRAY", status="failed")),
    )
    assert resp.json() == {"status": "ignored"} and await bill.payments() == []


async def test_when_retries_are_exhausted_the_subscription_is_unpaid_and_locked(bill) -> None:  # type: ignore[no-untyped-def]
    sub_id = await bill.go_live("growth")
    await bill.send("subscription.pending", sub_id, "pending")
    await bill.send("subscription.halted", sub_id, "halted")
    data = await state(bill)
    assert (data["status"], data["allowed"], data["reason"]) == ("unpaid", False, "payment_failed")


async def test_the_owner_is_told_once_about_a_failed_payment_a_hold_and_a_cancellation(
    bill,
) -> None:  # type: ignore[no-untyped-def]
    from app.db.models import Notification

    async def kinds() -> list[str]:
        async with bill.maker() as s:
            rows = await s.scalars(
                select(Notification)
                .where(Notification.business_id == bill.business_id)
                .order_by(Notification.created_at)
            )
            return [n.type for n in rows]

    sub_id = await bill.go_live("growth")
    assert await kinds() == []  # a successful activation is not an alert
    await bill.send("subscription.pending", sub_id, "pending")
    assert await kinds() == ["billing.payment_failed"]
    await bill.send(
        "subscription.pending", sub_id, "pending"
    )  # the same state again: no second alert
    assert await kinds() == ["billing.payment_failed"]
    await bill.send("subscription.halted", sub_id, "halted")
    await bill.send("subscription.cancelled", sub_id, "cancelled")
    assert await kinds() == ["billing.payment_failed", "billing.locked", "billing.cancelled"]
    async with bill.maker() as s:
        rows = (await s.scalars(select(Notification))).all()
    assert all(
        "@" not in (n.body or "") and "+91" not in (n.body or "") for n in rows
    )  # no contact details


async def test_a_successful_retry_recovers_a_past_due_subscription(bill) -> None:  # type: ignore[no-untyped-def]
    sub_id = await bill.go_live("growth")
    await bill.send("subscription.pending", sub_id, "pending")
    await bill.send(
        "subscription.charged", sub_id, "active", payment=payment_entity("pay_RETRY_OK")
    )
    data = await state(bill)
    assert (data["status"], data["allowed"]) == ("active", True)
    assert (await bill.sub()).past_due_since is None


# ---------------------------------------------------------------------- cancellation


async def test_cancelling_asks_razorpay_and_keeps_paid_access_until_the_period_end(bill) -> None:  # type: ignore[no-untyped-def]
    sub_id = await bill.go_live("growth")
    resp = await bill.client.post(f"{API}/billing/cancel", headers=bill.headers)
    assert resp.status_code == 200 and resp.json()["mode"] == "provider"
    cancel = bill.fake.calls("POST")[-1]
    assert cancel["path"] == f"/v1/subscriptions/{sub_id}/cancel" and cancel["body"] == {
        "cancel_at_cycle_end": 1
    }

    data = await state(bill)
    assert (
        data["cancel_at_period_end"] is True and data["status"] == "active" and data["allowed"]
    )  # still paid up

    end = datetime.now(UTC) + 20 * DAY
    await bill.send(
        "subscription.cancelled", sub_id, "cancelled", end=end, ended_at=end
    )  # Razorpay confirms
    data = await state(bill)
    assert (data["status"], data["state"], data["allowed"]) == (
        "cancelled",
        "cancelling",
        True,
    )  # runs to the period end

    await bill.set_sub(current_period_end=datetime.now(UTC) - DAY)  # the paid period is over
    data = await state(bill)
    assert (data["state"], data["allowed"], data["reason"]) == ("locked", False, "cancelled")


async def test_a_cancelled_subscription_cannot_be_revived_by_a_late_event(bill) -> None:  # type: ignore[no-untyped-def]
    sub_id = await bill.go_live("growth")
    await bill.send("subscription.cancelled", sub_id, "cancelled")
    await bill.send("subscription.charged", sub_id, "active", payment=payment_entity("pay_AFTER"))
    await bill.send("subscription.activated", sub_id, "active")
    assert (await bill.sub()).status == "cancelled"
    assert any(
        p.provider_payment_id == "pay_AFTER" for p in await bill.payments()
    )  # the money is still on record


async def test_an_ended_subscription_no_longer_shows_a_pending_plan_change(bill) -> None:  # type: ignore[no-untyped-def]
    sub_id = await bill.go_live("growth")
    resp = await bill.client.post(
        f"{API}/billing/change-plan", headers=bill.headers, json={"plan": "starter"}
    )
    assert resp.status_code == 200
    assert (await state(bill))["pending_plan_code"] == "starter"  # asked for, not yet confirmed

    await bill.send("subscription.cancelled", sub_id, "cancelled")
    data = await state(bill)
    assert data["status"] == "cancelled" and data["pending_plan_code"] is None


async def test_cancelling_a_trial_ends_it_immediately_without_calling_razorpay(bill) -> None:  # type: ignore[no-untyped-def]
    resp = await bill.client.post(f"{API}/billing/cancel", headers=bill.headers)
    assert resp.status_code == 200 and resp.json()["mode"] == "trial"
    assert bill.fake.requests == []
    data = await state(bill)
    assert (data["status"], data["allowed"]) == ("cancelled", False)


async def test_cancelling_twice_or_with_nothing_to_cancel_is_refused(bill) -> None:  # type: ignore[no-untyped-def]
    await bill.go_live("growth")
    assert (
        await bill.client.post(f"{API}/billing/cancel", headers=bill.headers)
    ).status_code == 200
    again = await bill.client.post(f"{API}/billing/cancel", headers=bill.headers)
    assert again.status_code == 409 and again.json()["error"]["code"] == "already_cancelling"


async def test_a_razorpay_failure_while_cancelling_changes_nothing(bill) -> None:  # type: ignore[no-untyped-def]
    await bill.go_live("growth")
    bill.fake.refuse["POST cancel"] = (500, {"error": {"description": "boom"}})
    resp = await bill.client.post(f"{API}/billing/cancel", headers=bill.headers)
    assert resp.status_code == 502 and resp.json()["error"]["code"] == "billing_provider_error"
    assert (await bill.sub()).cancel_at_period_end is False


# ------------------------------------------------------------------ duplicate webhooks


async def test_a_redelivered_webhook_is_applied_once(bill) -> None:  # type: ignore[no-untyped-def]
    sub_id = await bill.go_live("growth")
    pay = payment_entity("pay_DUP", amount=599_900)
    first = await bill.send(
        "subscription.charged", sub_id, "active", payment=pay, event_id="evt_same"
    )
    again = await bill.send(
        "subscription.charged", sub_id, "active", payment=pay, event_id="evt_same"
    )
    third = await bill.send(
        "subscription.charged", sub_id, "active", payment=pay, event_id="evt_same"
    )
    assert [r.json()["status"] for r in (first, again, third)] == [
        "processed",
        "duplicate",
        "duplicate",
    ]
    assert len([p for p in await bill.payments() if p.provider_payment_id == "pay_DUP"]) == 1
    assert len([e for e in await bill.ledger() if e.external_id == "evt_same"]) == 1


async def test_simultaneous_deliveries_of_one_event_are_applied_once(bill) -> None:  # type: ignore[no-untyped-def]
    sub_id = await bill.go_live("growth")
    sub = await bill.sub()
    body = event_body(
        "subscription.charged",
        sub=subscription_entity(sub_id, "active", notes={"local_subscription_id": str(sub.id)}),
        payment=payment_entity("pay_RACE"),
    )
    responses = await asyncio.gather(
        *(post_event(bill.client, body, event_id="evt_race") for _ in range(6))
    )
    assert sorted(r.json()["status"] for r in responses) == ["duplicate"] * 5 + ["processed"]
    assert len([p for p in await bill.payments() if p.provider_payment_id == "pay_RACE"]) == 1


async def test_a_duplicate_does_not_undo_a_later_state_change(bill) -> None:  # type: ignore[no-untyped-def]
    sub_id = await bill.go_live("growth")
    await bill.send("subscription.pending", sub_id, "pending", event_id="evt_pend")
    await bill.send("subscription.charged", sub_id, "active", payment=payment_entity("pay_R"))
    replay = await bill.send(
        "subscription.pending", sub_id, "pending", event_id="evt_pend"
    )  # Razorpay retries an old one
    assert replay.json()["status"] == "duplicate" and (await bill.sub()).status == "active"


async def test_without_an_event_id_header_an_identical_body_is_still_recognised(bill) -> None:  # type: ignore[no-untyped-def]
    sub_id = await bill.go_live("growth")
    sub = await bill.sub()
    body = event_body(
        "subscription.charged",
        sub=subscription_entity(sub_id, "active", notes={"local_subscription_id": str(sub.id)}),
        payment=payment_entity("pay_NOHDR"),
        created_at=1_900_000_000,
    )
    first = await post_event(bill.client, body, with_event_id=False)
    second = await post_event(bill.client, body, with_event_id=False)
    assert [first.json()["status"], second.json()["status"]] == ["processed", "duplicate"]


# ------------------------------------------------------------------ ordering


async def test_an_older_event_arriving_late_cannot_move_the_status_backwards(bill) -> None:  # type: ignore[no-untyped-def]
    sub_id = await bill.go_live("growth")
    newer = bill.tick() + 100
    await bill.send(
        "subscription.charged",
        sub_id,
        "active",
        payment=payment_entity("pay_NEW"),
        created_at=newer,
    )
    late = await bill.send(
        "subscription.pending", sub_id, "pending", created_at=newer - 50
    )  # happened before, delivered after
    assert late.status_code == 200 and (await bill.sub()).status == "active"
    assert (await bill.ledger())[-1].error == "stale_event"


async def test_within_the_same_second_a_lower_state_does_not_override_a_higher_one(bill) -> None:  # type: ignore[no-untyped-def]
    sub_id = await bill.go_live("growth")
    t = bill.tick() + 500
    await bill.send("subscription.pending", sub_id, "pending", created_at=t)
    await bill.send(
        "subscription.activated", sub_id, "active", created_at=t
    )  # same second, "less severe": ignored
    assert (await bill.sub()).status == "past_due"


async def test_authenticated_arriving_after_activation_changes_nothing(bill) -> None:  # type: ignore[no-untyped-def]
    sub_id = await bill.go_live("growth")
    await bill.send(
        "subscription.authenticated", sub_id, "authenticated", created_at=bill.tick() + 5
    )
    assert (await bill.sub()).status == "active"


async def test_events_for_a_superseded_subscription_never_change_the_tenants_status(bill) -> None:  # type: ignore[no-untyped-def]
    await bill.set_sub(trial_ends_at=datetime.now(UTC) - DAY)
    old = await bill.subscribe("growth")  # abandoned checkout
    new = await bill.subscribe("pro")  # the owner tried again
    assert old != new
    await bill.send("subscription.activated", old, "active", plan="growth")
    assert (
        await bill.sub()
    ).status == "incomplete"  # the tenant is not activated by the abandoned one
    await bill.send(
        "subscription.charged", old, "active", payment=payment_entity("pay_ORPHAN")
    )  # ...but the money is recorded
    assert any(p.provider_payment_id == "pay_ORPHAN" for p in await bill.payments())
    await bill.send("subscription.activated", new, "active", plan="pro")
    assert ((await bill.sub()).status, (await bill.sub()).plan_code) == ("active", "pro")


# -------------------------------------------------------------------------- expiry


async def test_a_trial_that_runs_out_locks_the_business_without_any_webhook(bill) -> None:  # type: ignore[no-untyped-def]
    assert (await state(bill))["state"] == "trialing"
    await bill.set_sub(trial_ends_at=datetime.now(UTC) - timedelta(hours=1))
    data = await state(bill)
    assert (data["state"], data["allowed"], data["reason"], data["status"]) == (
        "locked",
        False,
        "trial_expired",
        "trialing",
    )


async def test_expiry_reported_by_razorpay_locks_the_business(bill) -> None:  # type: ignore[no-untyped-def]
    await bill.set_sub(trial_ends_at=datetime.now(UTC) - DAY)
    sub_id = await bill.subscribe("growth")
    await bill.send("subscription.authenticated", sub_id, "authenticated")
    await bill.send(
        "subscription.updated", sub_id, "expired"
    )  # authentication never completed by start_at
    data = await state(bill)
    assert (data["status"], data["allowed"], data["reason"]) == ("expired", False, "expired")


async def test_a_paid_period_that_lapses_without_a_renewal_locks_after_the_grace(bill) -> None:  # type: ignore[no-untyped-def]
    await bill.go_live("growth")
    await bill.set_sub(current_period_end=datetime.now(UTC) - timedelta(days=1))
    assert (await state(bill))["allowed"] is True  # a late renewal webhook is tolerated briefly
    await bill.set_sub(current_period_end=datetime.now(UTC) - timedelta(days=30))
    data = await state(bill)
    assert (data["state"], data["allowed"], data["reason"]) == ("locked", False, "period_ended")


async def test_an_expired_business_can_subscribe_again_and_become_active_only_via_webhooks(
    bill,
) -> None:  # type: ignore[no-untyped-def]
    await bill.set_sub(trial_ends_at=datetime.now(UTC) - DAY)
    assert (await state(bill))["allowed"] is False
    sub_id = await bill.subscribe("starter")
    assert (await bill.sub()).status == "incomplete" and (await state(bill))["allowed"] is False
    await bill.send("subscription.activated", sub_id, "active", plan="starter")
    assert ((await state(bill))["allowed"], (await state(bill))["plan_code"]) == (True, "starter")


# --------------------------------------------------------------------- plan upgrade


async def test_an_upgrade_is_requested_now_and_takes_effect_only_when_razorpay_confirms(
    bill,
) -> None:  # type: ignore[no-untyped-def]
    sub_id = await bill.go_live("starter")
    before = await state(bill)
    assert (before["plan_code"], before["features"]) == ("starter", [])

    resp = await bill.client.post(
        f"{API}/billing/change-plan", json={"plan": "pro"}, headers=bill.headers
    )
    assert resp.status_code == 200 and resp.json()["applies"] == "now"
    patch = bill.fake.calls("PATCH")[0]
    assert (
        patch["path"] == f"/v1/subscriptions/{sub_id}"
        and patch["body"]["plan_id"] == PLAN_IDS["pro"]
        and patch["body"]["schedule_change_at"] == "now"
    )

    pending = await state(bill)
    assert (pending["plan_code"], pending["pending_plan_code"], pending["features"]) == (
        "starter",
        "pro",
        [],
    )  # still Starter: nothing confirmed

    await bill.send("subscription.updated", sub_id, "active", plan="pro")  # Razorpay confirms
    after = await state(bill)
    assert (after["plan_code"], after["pending_plan_code"]) == ("pro", None)
    assert set(after["features"]) == {"calendar_booking", "custom_ai_persona"}
    limits = {u["metric"]: u["limit"] for u in after["usage"]}
    assert limits == {
        "leads": PLANS[after_code(after)].limits.leads_per_month,
        "ai_replies": PLANS[after_code(after)].limits.ai_replies_per_month,
    }


def after_code(data: dict) -> "object":  # noqa: ANN401
    from app.billing.plans import PlanCode

    return PlanCode(data["plan_code"])


async def test_a_plan_change_the_provider_refuses_is_reported_and_changes_nothing(bill) -> None:  # type: ignore[no-untyped-def]
    await bill.go_live("starter")
    bill.fake.refuse["PATCH"] = UPI_REFUSAL  # Razorpay: UPI subscriptions cannot be updated
    resp = await bill.client.post(
        f"{API}/billing/change-plan", json={"plan": "growth"}, headers=bill.headers
    )
    assert resp.status_code == 409 and resp.json()["error"]["code"] == "plan_change_not_supported"
    assert "UPI" in resp.json()["error"]["message"]
    assert (await bill.sub()).pending_plan_code is None and (
        await bill.sub()
    ).plan_code == "starter"


# ------------------------------------------------------------------- plan downgrade


async def test_a_downgrade_is_scheduled_for_the_cycle_end_and_keeps_the_current_plan_until_confirmed(
    bill,
) -> None:  # type: ignore[no-untyped-def]
    sub_id = await bill.go_live("pro")
    resp = await bill.client.post(
        f"{API}/billing/change-plan", json={"plan": "starter"}, headers=bill.headers
    )
    assert resp.status_code == 200 and resp.json()["applies"] == "cycle_end"
    assert bill.fake.calls("PATCH")[0]["body"]["schedule_change_at"] == "cycle_end"
    data = await state(bill)
    assert (data["plan_code"], data["pending_plan_code"]) == (
        "pro",
        "starter",
    )  # they paid for Pro this cycle
    assert "custom_ai_persona" in data["features"]

    await bill.send(
        "subscription.updated", sub_id, "active", plan="starter", created_at=bill.tick() + 5
    )  # the new cycle starts
    data = await state(bill)
    assert (data["plan_code"], data["pending_plan_code"], data["features"]) == ("starter", None, [])
    assert {u["metric"]: u["limit"] for u in data["usage"]}["leads"] == PLANS[
        after_code(data)
    ].limits.leads_per_month


async def test_plan_change_rules(bill) -> None:  # type: ignore[no-untyped-def]
    nothing = await bill.client.post(
        f"{API}/billing/change-plan", json={"plan": "pro"}, headers=bill.headers
    )
    assert (
        nothing.status_code == 409 and nothing.json()["error"]["code"] == "no_subscription"
    )  # a trial has nothing to change
    await bill.go_live("growth")
    same = await bill.client.post(
        f"{API}/billing/change-plan", json={"plan": "growth"}, headers=bill.headers
    )
    assert same.status_code == 409 and same.json()["error"]["code"] == "same_plan"
    assert (
        await bill.client.post(
            f"{API}/billing/change-plan", json={"plan": "platinum"}, headers=bill.headers
        )
    ).status_code == 422
    assert bill.fake.calls("PATCH") == []


# ---------------------------------------------------------------- privacy and isolation


async def test_the_ledger_stores_ids_only_and_logs_hold_no_secrets(bill, caplog) -> None:  # type: ignore[no-untyped-def]
    caplog.set_level(logging.DEBUG)
    sub_id = await bill.go_live("growth")
    await bill.send("subscription.charged", sub_id, "active", payment=payment_entity("pay_PRIV"))
    await post_event(
        bill.client,
        event_body("subscription.activated", sub=subscription_entity(sub_id, "active")),
        secret="wrong",
    )
    for event in await bill.ledger():
        blob = str(event.payload)
        assert "customer@example.com" not in blob and "9876543210" not in blob
    assert caplog.records
    for record in caplog.records:
        rendered = " ".join([record.getMessage(), *(str(v) for v in record.__dict__.values())])
        for forbidden in (WEBHOOK_SECRET, KEY_SECRET, "customer@example.com", "9876543210"):
            assert forbidden not in rendered, (forbidden, record.getMessage())


async def test_one_businesss_webhooks_never_touch_anothers_subscription(
    bill, make_user, onboard
) -> None:  # type: ignore[no-untyped-def]
    sub_id = await bill.go_live("growth")
    rival_owner = await make_user("rival")
    rival = await onboard(rival_owner, "Rival Repairs")
    await bill.send("subscription.cancelled", sub_id, "cancelled")
    rival_state = (
        await bill.client.get(f"{API}/billing/subscription", headers=rival_owner.headers)
    ).json()
    assert rival_state["status"] == "trialing" and rival_state["allowed"]
    assert (await bill.client.get(f"{API}/billing/payments", headers=rival_owner.headers)).json()[
        "total"
    ] == 0
    assert (await bill.client.get(f"{API}/billing/invoices", headers=rival_owner.headers)).json()[
        "total"
    ] == 0
    assert uuid.UUID(rival["id"]) != bill.business_id


async def test_payment_history_is_paged_newest_first(bill) -> None:  # type: ignore[no-untyped-def]
    sub_id = await bill.go_live("growth")
    for n in range(4):
        await bill.send(
            "subscription.charged",
            sub_id,
            "active",
            payment=payment_entity(f"pay_H{n}", amount=1000 + n),
        )
    page = (
        await bill.client.get(
            f"{API}/billing/payments", params={"limit": 2, "offset": 1}, headers=bill.headers
        )
    ).json()
    assert page["total"] == 5 and len(page["items"]) == 2
    assert (
        await bill.client.get(f"{API}/billing/payments", params={"limit": 0}, headers=bill.headers)
    ).status_code == 422
    rows = (await bill.client.get(f"{API}/billing/payments", headers=bill.headers)).json()["items"]
    assert [r["occurred_at"] for r in rows] == sorted(
        (r["occurred_at"] for r in rows), reverse=True
    )


async def test_only_owners_and_admins_can_change_billing_but_members_can_view(
    bill, db, make_user
) -> None:  # type: ignore[no-untyped-def]
    from tests.factories import add_member

    agent = await make_user("agent")
    await add_member(db, bill.business_id, agent.id, "agent")
    for path, body in (
        ("subscribe", {"plan": "growth"}),
        ("change-plan", {"plan": "pro"}),
        ("cancel", None),
    ):
        resp = await bill.client.post(f"{API}/billing/{path}", json=body, headers=agent.headers)
        assert resp.status_code == 403, path
    for path in ("subscription", "plans", "payments", "invoices"):
        assert (
            await bill.client.get(f"{API}/billing/{path}", headers=agent.headers)
        ).status_code == 200
    assert bill.fake.requests == []
    assert (await bill.client.get(f"{API}/billing/subscription")).status_code == 401
    assert select  # keeps the import used for type checkers
