"""Billing API, trial, and plan enforcement (usage tracking, limits, protected premium features)."""

import re
import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.billing.plans import PLANS, TRIAL_DAYS, TRIAL_LIMITS, Limits, Metric, PlanCode
from app.core.config import get_settings
from app.db.models import Conversation, Lead, Subscription
from app.services.billing import usage
from tests.billing_helpers import API, DAY, KEY_SECRET, PLAN_IDS, WEBHOOK_SECRET
from tests.fakes import turn
from tests.telephony_helpers import CALLER, EXOPHONE, missed_call_form, post_exotel

NUMBER = f"{API}/integrations/telephony/number"


@pytest.fixture
def env(bill, engine):  # type: ignore[no-untyped-def]
    """A scenario driver for the SAME business as ``bill`` (the shared fixture makes its own)."""
    from tests.ai_helpers import Env
    from tests.fakes import FakeLLM

    return Env(
        engine=engine, business_id=bill.business_id, business_name="CoolAir Services", llm=FakeLLM()
    )


@pytest.fixture
async def other_env(engine, make_user, onboard):  # type: ignore[no-untyped-def]
    """A second, unrelated business (on its trial)."""
    from tests.ai_helpers import Env
    from tests.fakes import FakeLLM

    owner = await make_user("other")
    business = await onboard(owner, "Other Repairs")
    return Env(
        engine=engine,
        business_id=uuid.UUID(business["id"]),
        business_name="Other Repairs",
        llm=FakeLLM(),
    )


async def sub_state(bill) -> dict:  # type: ignore[no-untyped-def]
    return (await bill.client.get(f"{API}/billing/subscription", headers=bill.headers)).json()


async def put_on(bill, plan: str) -> None:  # type: ignore[no-untyped-def]
    """Activate a plan the only legitimate way: through verified webhooks."""
    await bill.go_live(plan)


# ------------------------------------------------------------------ catalogue and trial


async def test_the_catalogue_is_served_from_the_central_config(bill) -> None:  # type: ignore[no-untyped-def]
    data = (await bill.client.get(f"{API}/billing/plans", headers=bill.headers)).json()
    assert [p["code"] for p in data["plans"]] == ["starter", "growth", "pro"]
    for item in data["plans"]:
        plan = PLANS[PlanCode(item["code"])]
        assert (
            item["price_paise"] == plan.price_paise
            and item["currency"] == "INR"
            and item["purchasable"]
        )
        assert item["limits"]["leads_per_month"] == plan.limits.leads_per_month
        assert set(item["features"]) == {f.value for f in plan.features}
    assert data["trial_days"] == TRIAL_DAYS
    assert (await bill.client.get(f"{API}/billing/plans")).status_code == 401


async def test_a_plan_without_a_razorpay_plan_id_is_not_purchasable(bill, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(get_settings(), "razorpay_plan_id_pro", None)
    plans = {
        p["code"]: p
        for p in (await bill.client.get(f"{API}/billing/plans", headers=bill.headers)).json()[
            "plans"
        ]
    }
    assert plans["pro"]["purchasable"] is False and plans["growth"]["purchasable"] is True
    resp = await bill.client.post(
        f"{API}/billing/subscribe", json={"plan": "pro"}, headers=bill.headers
    )
    assert resp.status_code == 503 and resp.json()["error"]["code"] == "plan_not_configured"


async def test_every_new_business_starts_a_trial_with_no_card(bill) -> None:  # type: ignore[no-untyped-def]
    data = await sub_state(bill)
    assert (data["status"], data["state"], data["allowed"], data["has_provider_subscription"]) == (
        "trialing",
        "trialing",
        True,
        False,
    )
    assert (
        data["trial_days_left"] in (TRIAL_DAYS, TRIAL_DAYS - 1)
        and data["cancel_at_period_end"] is False
    )
    assert bill.fake.requests == []  # nothing was sent to Razorpay


async def test_a_business_without_a_subscription_row_gets_its_trial_on_first_use(bill, db) -> None:  # type: ignore[no-untyped-def]
    await db.execute(
        __import__("sqlalchemy")
        .delete(Subscription)
        .where(Subscription.business_id == bill.business_id)
    )
    await db.commit()
    data = await sub_state(bill)
    assert data["status"] == "trialing" and data["allowed"]
    first = (await bill.sub()).trial_ends_at
    await sub_state(bill)
    assert (
        await bill.sub()
    ).trial_ends_at == first  # the trial clock is stored, not reset by reading


# ------------------------------------------------------------------- subscribe


async def test_subscribing_creates_a_razorpay_subscription_and_returns_only_public_data(
    bill,
) -> None:  # type: ignore[no-untyped-def]
    resp = await bill.client.post(
        f"{API}/billing/subscribe", json={"plan": "growth"}, headers=bill.headers
    )
    assert resp.status_code == 200
    out = resp.json()
    assert (
        out["provider_subscription_id"] == "sub_TEST0001"
        and out["short_url"].startswith("https://rzp.io/")
        and out["key_id"].startswith("rzp_test_")
    )
    for secret in (KEY_SECRET, WEBHOOK_SECRET):
        assert secret not in resp.text
    (call,) = bill.fake.calls("POST")
    assert call["body"]["plan_id"] == PLAN_IDS["growth"] and call["body"]["total_count"] == 120
    assert call["body"]["notes"]["business_id"] == str(bill.business_id) and call[
        "auth"
    ].startswith("Basic ")


async def test_subscribing_never_grants_access_or_changes_the_status(bill) -> None:  # type: ignore[no-untyped-def]
    await bill.set_sub(trial_ends_at=datetime.now(UTC) - DAY)
    await bill.subscribe("pro")
    data = await sub_state(bill)
    assert (data["status"], data["allowed"], data["plan_code"]) == (
        "incomplete",
        False,
        "pro",
    )  # plan_code is the trial's, not a purchase
    assert data["pending_plan_code"] is None and data["state"] == "locked"


async def test_the_browser_cannot_mark_anything_paid(bill) -> None:  # type: ignore[no-untyped-def]
    """There is no endpoint, field or header a client can use to set status, plan or payment."""
    await bill.set_sub(trial_ends_at=datetime.now(UTC) - DAY)
    sub_id = await bill.subscribe("growth")
    # 1) extra fields on the API that exist are rejected
    for body in (
        {"plan": "pro", "status": "active"},
        {"plan": "pro", "paid": True},
        {"plan": "pro", "razorpay_payment_id": "pay_1", "razorpay_signature": "x"},
    ):
        assert (
            await bill.client.post(f"{API}/billing/subscribe", json=body, headers=bill.headers)
        ).status_code == 422
    # 2) there is no "payment succeeded" endpoint to call
    for path in ("confirm", "verify", "success", "activate", "callback", "payment"):
        for method in ("post", "put", "patch"):
            resp = await getattr(bill.client, method)(
                f"{API}/billing/{path}",
                json={"status": "active", "subscription_id": sub_id},
                headers=bill.headers,
            )
            assert resp.status_code in (404, 405), (method, path)
    # 3) the settings/business endpoints cannot touch it either
    assert (
        await bill.client.patch(
            f"{API}/settings", json={"status": "active", "plan_code": "pro"}, headers=bill.headers
        )
    ).status_code == 422
    # 4) the webhook without a valid signature cannot
    from tests.billing_helpers import event_body, post_event, subscription_entity

    forged = event_body(
        "subscription.charged", sub=subscription_entity(sub_id, "active", plan="pro")
    )
    assert (await post_event(bill.client, forged, secret="guess")).status_code == 401
    sub = await bill.sub()
    assert (sub.status, sub.plan_code) == (
        "incomplete",
        "pro",
    )  # unchanged from the trial's plan; nothing paid
    assert (await sub_state(bill))["allowed"] is False


async def test_subscribing_needs_configuration_an_admin_and_a_valid_state(
    bill, db, make_user, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    from tests.factories import add_member

    agent = await make_user("agent")
    await add_member(db, bill.business_id, agent.id, "agent")
    assert (
        await bill.client.post(
            f"{API}/billing/subscribe", json={"plan": "growth"}, headers=agent.headers
        )
    ).status_code == 403
    assert (
        await bill.client.post(
            f"{API}/billing/subscribe", json={"plan": "gold"}, headers=bill.headers
        )
    ).status_code == 422
    await bill.go_live("growth")
    again = await bill.client.post(
        f"{API}/billing/subscribe", json={"plan": "pro"}, headers=bill.headers
    )
    assert again.status_code == 409 and again.json()["error"]["code"] == "already_subscribed"
    monkeypatch.setattr(get_settings(), "razorpay_key_secret", None)
    assert (
        await bill.client.post(
            f"{API}/billing/subscribe", json={"plan": "growth"}, headers=bill.headers
        )
    ).json()["error"]["code"] == "billing_not_configured"


async def test_razorpay_errors_while_subscribing_leave_the_business_untouched(bill) -> None:  # type: ignore[no-untyped-def]
    bill.fake.refuse["POST"] = (500, {"error": {"description": "down"}})
    resp = await bill.client.post(
        f"{API}/billing/subscribe", json={"plan": "growth"}, headers=bill.headers
    )
    assert resp.status_code == 502 and resp.json()["error"]["code"] == "billing_provider_error"
    assert (await bill.sub()).provider_subscription_id is None
    bill.fake.refuse["POST"] = (400, {"error": {"description": "bad plan"}})
    assert (
        await bill.client.post(
            f"{API}/billing/subscribe", json={"plan": "growth"}, headers=bill.headers
        )
    ).status_code == 422


# ---------------------------------------------------------------- premium features


async def _calendar_status(bill) -> int:  # type: ignore[no-untyped-def]
    return (await bill.client.get(f"{API}/availability", headers=bill.headers)).status_code


async def test_calendar_booking_is_a_growth_feature(bill) -> None:  # type: ignore[no-untyped-def]
    assert (
        await _calendar_status(bill) != 402
    )  # the trial includes everything (503/409 here: no calendar connected)
    await bill.go_live("starter")
    resp = await bill.client.get(f"{API}/availability", headers=bill.headers)
    assert resp.status_code == 402
    err = resp.json()["error"]
    assert err["code"] == "plan_upgrade_required" and err["details"] == {
        "feature": "calendar_booking",
        "required_plan": "growth",
    }
    for method, path in (
        ("post", f"{API}/integrations/google/connect"),
        ("post", f"{API}/integrations/calendar/connect-mock"),
        ("post", f"{API}/appointments"),
    ):
        r = await getattr(bill.client, method)(
            path,
            json={"lead_id": str(uuid.uuid4()), "starts_at": "2030-01-01T10:00:00Z"},
            headers=bill.headers,
        )
        assert r.status_code == 402, path
    await bill.send(
        "subscription.updated", "sub_TEST0001", "active", plan="growth", created_at=bill.tick() + 10
    )
    assert await _calendar_status(bill) != 402  # upgraded: unlocked


async def test_an_expired_business_loses_premium_features_but_keeps_its_data(bill) -> None:  # type: ignore[no-untyped-def]
    await bill.set_sub(trial_ends_at=datetime.now(UTC) - DAY)
    resp = await bill.client.get(f"{API}/availability", headers=bill.headers)
    assert resp.status_code == 402 and resp.json()["error"]["code"] == "subscription_inactive"
    assert resp.json()["error"]["details"] == {"reason": "trial_expired"}
    for path in (
        "leads",
        "conversations",
        "appointments",
        "calls",
        "billing/subscription",
        "billing/payments",
    ):
        assert (await bill.client.get(f"{API}/{path}", headers=bill.headers)).status_code == 200, (
            path
        )  # still readable


async def test_a_custom_ai_persona_is_a_pro_feature(bill) -> None:  # type: ignore[no-untyped-def]
    ok = await bill.client.patch(
        f"{API}/settings", json={"ai_persona": "Friendly and brief"}, headers=bill.headers
    )
    assert ok.status_code == 200  # the trial is Pro
    sub_id = await bill.go_live("growth")
    denied = await bill.client.patch(
        f"{API}/settings", json={"ai_persona": "Formal"}, headers=bill.headers
    )
    assert denied.status_code == 402 and denied.json()["error"]["details"]["required_plan"] == "pro"
    assert (
        await bill.client.patch(f"{API}/settings", json={"ai_persona": None}, headers=bill.headers)
    ).status_code == 200  # clearing is fine
    assert (
        await bill.client.patch(
            f"{API}/settings", json={"timezone": "Asia/Kolkata"}, headers=bill.headers
        )
    ).status_code == 200
    await bill.send(
        "subscription.updated", sub_id, "active", plan="pro", created_at=bill.tick() + 10
    )
    assert (
        await bill.client.patch(
            f"{API}/settings", json={"ai_persona": "Formal"}, headers=bill.headers
        )
    ).status_code == 200


async def test_the_persona_stops_applying_after_a_downgrade(bill, env, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """The prompt only includes the persona while the plan includes the feature."""
    from tests.billing_helpers import enable_billing

    enable_billing(monkeypatch)
    async with env.maker() as s:
        from app.db.models import BusinessSettings

        (await s.get(BusinessSettings, env.business_id)).ai_persona = "PERSONA-MARKER-XYZ"
        await s.commit()
    await env.open()
    env.llm.queue(turn("hello"), turn("hello again"))
    await env.say("hi")
    assert "PERSONA-MARKER-XYZ" in env.llm.calls[-1].system_text  # the trial is Pro
    async with env.maker() as s:
        sub = await s.scalar(
            select(Subscription).where(Subscription.business_id == env.business_id)
        )
        sub.status, sub.plan_code, sub.current_period_end = (
            "active",
            "starter",
            datetime.now(UTC) + 5 * DAY,
        )
        await s.commit()
    await env.say("again")
    assert "PERSONA-MARKER-XYZ" not in env.llm.calls[-1].system_text


# --------------------------------------------------------- usage tracking and quotas


async def test_leads_and_ai_replies_are_counted_per_month(bill, env) -> None:  # type: ignore[no-untyped-def]
    await env.open("+919811100001")
    env.llm.queue(turn("hi"), turn("more"))
    await env.say("hello")
    await env.say("still there?")
    async with env.maker() as s:
        assert await usage.used(s, env.business_id, Metric.LEADS) == 1
        assert await usage.used(s, env.business_id, Metric.AI_REPLIES) == 2
        next_month = datetime.now(UTC).replace(day=28) + timedelta(days=10)
        assert (
            await usage.used(s, env.business_id, Metric.LEADS, next_month) == 0
        )  # a new month starts at zero
        await usage.record(s, env.business_id, Metric.LEADS, now=next_month)
        await s.commit()
        assert (
            await usage.used(s, env.business_id, Metric.LEADS) == 1
            and await usage.used(s, env.business_id, Metric.LEADS, next_month) == 1
        )


async def test_usage_is_reported_against_the_plan_limits(bill, env) -> None:  # type: ignore[no-untyped-def]
    await env.open("+919811100002")
    resp = await bill.client.get(f"{API}/billing/subscription", headers=bill.headers)
    usage_rows = {u["metric"]: u for u in resp.json()["usage"]}
    trial = TRIAL_LIMITS  # a running trial has its own small allowances
    assert (
        usage_rows["leads"]["limit"] == trial.leads_per_month
        and usage_rows["ai_replies"]["limit"] == trial.ai_replies_per_month
    )
    assert usage_rows["leads"]["used"] == (await bill.usage("leads"))


@pytest.fixture
def tiny_starter(monkeypatch):  # type: ignore[no-untyped-def]
    limits = Limits(leads_per_month=1, ai_replies_per_month=1, phone_numbers=1)
    monkeypatch.setitem(PLANS, PlanCode.STARTER, replace(PLANS[PlanCode.STARTER], limits=limits))


async def test_the_monthly_ai_reply_allowance_stops_replies_and_flags_a_person(
    bill, env, tiny_starter
) -> None:  # type: ignore[no-untyped-def]
    await bill.go_live("starter")
    await env.open("+919811100003")
    env.llm.queue(turn("first reply"), turn("must never be generated"))
    first = await env.say("hello")
    assert first.assistant_message is not None and first.assistant_message.body == "first reply"
    second = await env.say("hello again")
    assert (
        second.assistant_message is None and len(env.llm.calls) == 1
    )  # the model was not even called
    async with env.maker() as s:
        conv = await s.scalar(select(Conversation).execution_options(populate_existing=True))
        assert conv.needs_human and conv.handoff_reason == "plan_limit_reached"
    assert (await bill.usage("ai_replies")) == 1


async def test_after_an_upgrade_the_assistant_resumes(bill, env, tiny_starter) -> None:  # type: ignore[no-untyped-def]
    sub_id = await bill.go_live("starter")
    await env.open("+919811100004")
    env.llm.queue(turn("one"), turn("two"))
    await env.say("a")
    await env.say("b")  # withheld
    await bill.send(
        "subscription.updated", sub_id, "active", plan="growth", created_at=bill.tick() + 10
    )
    third = await env.say("c")
    assert third.assistant_message is not None and third.assistant_message.body == "two"


async def test_a_lapsed_subscription_withholds_ai_replies_but_never_loses_the_message(
    bill, env
) -> None:  # type: ignore[no-untyped-def]
    await env.open("+919811100005")
    await bill.set_sub(trial_ends_at=datetime.now(UTC) - DAY)
    result = await env.say("my AC is broken")
    assert result.assistant_message is None and env.llm.calls == []
    assert result.customer_message.body == "my AC is broken"  # kept for the owner
    async with env.maker() as s:
        conv = await s.scalar(select(Conversation).execution_options(populate_existing=True))
        assert conv.needs_human and conv.handoff_reason == "subscription_inactive"


async def test_a_lapsed_subscription_still_records_the_lead_but_sends_no_follow_up(
    bill, client, engine
) -> None:  # type: ignore[no-untyped-def]
    await client.put(NUMBER, json={"phone": EXOPHONE}, headers=bill.headers)
    await client.put(
        f"{API}/integrations/telephony/consent",
        json={"basis": "Callers hear a WhatsApp notice"},
        headers=bill.headers,
    )
    await bill.set_sub(trial_ends_at=datetime.now(UTC) - DAY)
    await post_exotel(client, missed_call_form("sid-lapsed"))
    calls = (await client.get(f"{API}/calls", headers=bill.headers)).json()["items"]
    assert calls[0]["lead_id"] and calls[0]["followup_status"] == "skipped_subscription_inactive"


async def test_over_the_lead_allowance_the_lead_is_kept_and_the_follow_up_is_skipped(
    bill, client, tiny_starter
) -> None:  # type: ignore[no-untyped-def]
    await client.put(NUMBER, json={"phone": EXOPHONE}, headers=bill.headers)
    await client.put(
        f"{API}/integrations/telephony/consent",
        json={"basis": "Callers hear a WhatsApp notice"},
        headers=bill.headers,
    )
    await bill.go_live("starter")
    await post_exotel(client, missed_call_form("sid-1"))
    await post_exotel(
        client, missed_call_form("sid-2", caller="+919811100006")
    )  # the 2nd lead this month on a 1-lead plan
    items = (await client.get(f"{API}/calls", headers=bill.headers)).json()["items"]
    by_sid = {c["followup_status"] for c in items}
    assert by_sid == {"queued", "skipped_plan_limit"} and all(c["lead_id"] for c in items)
    assert (await bill.usage("leads")) == 2  # usage keeps counting past the limit


async def test_the_phone_number_limit_follows_the_plan(
    bill, client, monkeypatch, tiny_starter
) -> None:  # type: ignore[no-untyped-def]
    from pydantic import SecretStr

    monkeypatch.setattr(get_settings(), "telephony_mock_secret", SecretStr("m"))
    await bill.go_live("starter")
    assert (
        await client.put(NUMBER, json={"phone": EXOPHONE}, headers=bill.headers)
    ).status_code == 200
    second = await client.put(
        NUMBER, json={"phone": "+918043333333", "provider": "mock"}, headers=bill.headers
    )
    assert second.status_code == 402 and second.json()["error"]["code"] == "plan_limit_reached"
    assert second.json()["error"]["details"] == {"limit": "phone_numbers", "allowed": 1}
    assert (
        await client.put(NUMBER, json={"phone": "+918042222222"}, headers=bill.headers)
    ).status_code == 200  # replacing is fine


# ------------------------------------------------------------ isolation, dev switch


async def test_one_tenants_plan_and_usage_never_affect_another(bill, other_env) -> None:  # type: ignore[no-untyped-def]
    await bill.go_live("starter")
    await other_env.open("+919811100007")  # the other business is on its trial
    other_env.llm.queue(turn("hi"))
    result = await other_env.say("hello")
    assert result.assistant_message is not None
    assert (
        await bill.usage("ai_replies")
    ) == 0  # counted on the tenant that had the conversation only


async def test_with_enforcement_off_everything_is_available_for_local_development(
    bill, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(get_settings(), "billing_enforced", False)
    await bill.set_sub(trial_ends_at=datetime.now(UTC) - DAY)
    data = await sub_state(bill)
    assert (data["state"], data["allowed"]) == ("unenforced", True)
    assert await _calendar_status(bill) != 402
    assert (
        await bill.client.patch(f"{API}/settings", json={"ai_persona": "x"}, headers=bill.headers)
    ).status_code == 200


async def test_lead_records_are_never_deleted_by_a_lapse(bill, env) -> None:  # type: ignore[no-untyped-def]
    await env.open("+919811100008")
    await bill.set_sub(trial_ends_at=datetime.now(UTC) - 30 * DAY)
    async with env.maker() as s:
        assert len((await s.scalars(select(Lead))).all()) == 1
    assert (await bill.client.get(f"{API}/leads", headers=bill.headers)).json()["total"] == 1
    assert CALLER


async def test_the_public_plan_catalogue_matches_what_customers_are_charged(client, bill) -> None:  # type: ignore[no-untyped-def]
    """The signed-out pricing page reads /api/public/plans. It must equal the signed-in catalogue."""
    public = await client.get("/api/public/plans")  # note: no Authorization header
    assert public.status_code == 200
    assert (
        "max-age" in public.headers["cache-control"]
        and "no-store" not in public.headers["cache-control"]
    )
    signed_in = await client.get("/api/v1/billing/plans", headers=bill.headers)
    assert signed_in.status_code == 200
    a, b = public.json(), signed_in.json()
    assert a["trial_days"] == b["trial_days"] and a["trial_plan"] == b["trial_plan"]
    assert (
        a["trial_limits"]
        == b["trial_limits"]
        == {
            "leads_per_month": TRIAL_LIMITS.leads_per_month,
            "ai_replies_per_month": TRIAL_LIMITS.ai_replies_per_month,
            "phone_numbers": TRIAL_LIMITS.phone_numbers,
        }
    )
    for pub, mine in zip(a["plans"], b["plans"], strict=True):
        assert {k: v for k, v in pub.items() if k != "purchasable"} == {
            k: v for k, v in mine.items() if k != "purchasable"
        }
        assert pub["purchasable"] is False  # the public copy never claims a plan can be bought
    assert [p["code"] for p in a["plans"]] == ["starter", "growth", "pro"]
    # nothing internal leaks: no provider plan ids, keys or environment names
    assert not re.search(r"plan_|rzp_|RAZORPAY|secret", public.text, re.I)


async def test_a_trial_stops_at_its_own_small_reply_allowance(bill, env) -> None:  # type: ignore[no-untyped-def]
    """No card, so no unlimited AI: at the trial's allowance the assistant stops and a person is asked to step in."""
    from app.services.billing import usage
    from app.services.billing.entitlements import check_quota

    async with env.maker() as s:
        assert (await check_quota(s, env.business_id, Metric.AI_REPLIES)).allowed
        await usage.record(
            s, env.business_id, Metric.AI_REPLIES, by=TRIAL_LIMITS.ai_replies_per_month - 1
        )
        await s.commit()
        last = await check_quota(s, env.business_id, Metric.AI_REPLIES)
        assert last.allowed and last.limit == TRIAL_LIMITS.ai_replies_per_month  # exactly one left
        await usage.record(s, env.business_id, Metric.AI_REPLIES)
        await s.commit()
        over = await check_quota(s, env.business_id, Metric.AI_REPLIES)
        assert (over.allowed, over.reason) == (False, "plan_limit_reached")
