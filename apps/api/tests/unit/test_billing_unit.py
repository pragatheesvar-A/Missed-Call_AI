"""Plan configuration, the entitlement state machine, webhook signatures and the Razorpay client."""

import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from app.billing import plans
from app.billing.plans import PLANS, Feature, Metric, PlanCode
from app.core.config import Settings
from app.db.models import Subscription
from app.integrations.billing import razorpay as rz
from app.services.billing.entitlements import evaluate
from app.services.billing.webhooks import plan_code_for, target_status

NOW = datetime(2026, 9, 20, 10, 0, tzinfo=UTC)
DAY = timedelta(days=1)
ROOT = Path(__file__).resolve().parents[4]


def sub(status: str, **kw) -> Subscription:  # type: ignore[no-untyped-def]
    base = {
        "plan_code": "growth",
        "status": status,
        "trial_ends_at": None,
        "current_period_start": None,
        "current_period_end": None,
        "past_due_since": None,
        "provider_subscription_id": None,
        "last_event_at": None,
    }
    base.update(kw)
    return Subscription(**base)


# --------------------------------------------------------------------------- plan config


def test_there_are_exactly_the_three_required_plans() -> None:
    assert set(PLANS) == {PlanCode.STARTER, PlanCode.GROWTH, PlanCode.PRO}
    assert {p.name for p in PLANS.values()} == {"Starter", "Growth", "Pro"}


def test_plans_are_ordered_and_each_is_a_superset_of_the_one_below() -> None:
    ordered = sorted(PLANS.values(), key=lambda p: p.tier)
    assert [p.tier for p in ordered] == sorted({p.tier for p in ordered})  # unique tiers
    for lower, higher in zip(ordered, ordered[1:], strict=False):
        assert higher.price_paise > lower.price_paise > 0
        assert higher.features >= lower.features
        assert higher.limits.leads_per_month > lower.limits.leads_per_month
        assert higher.limits.ai_replies_per_month > lower.limits.ai_replies_per_month
        assert higher.limits.phone_numbers >= lower.limits.phone_numbers


def test_every_plan_env_var_exists_on_settings_and_is_unique() -> None:
    names = [p.razorpay_plan_env for p in PLANS.values()]
    assert len(set(names)) == 3
    settings = Settings(
        _env_file=None,
        database_url="postgresql://u:p@h/d",
        supabase_jwt_secret="x" * 32,
        **{n.lower(): f"plan_{n}" for n in names},
    )  # type: ignore[arg-type]
    assert [settings.razorpay_plan_id(n) for n in names] == [f"plan_{n}" for n in names]
    assert (
        Settings(
            _env_file=None, database_url="postgresql://u:p@h/d", supabase_jwt_secret="x" * 32
        ).razorpay_plan_id(names[0])
        is None
    )


def test_every_feature_is_offered_by_some_plan_and_the_cheapest_is_found() -> None:
    for feature in Feature:
        assert any(feature in p.features for p in PLANS.values())
    assert plans.cheapest_plan_with(Feature.CALENDAR_BOOKING).code is PlanCode.GROWTH
    assert plans.cheapest_plan_with(Feature.CUSTOM_AI_PERSONA).code is PlanCode.PRO


def test_upgrade_and_downgrade_are_decided_by_tier() -> None:
    assert plans.is_upgrade(PlanCode.STARTER, PlanCode.PRO) and plans.is_upgrade(
        PlanCode.GROWTH, PlanCode.PRO
    )
    assert not plans.is_upgrade(PlanCode.PRO, PlanCode.STARTER) and not plans.is_upgrade(
        PlanCode.GROWTH, PlanCode.GROWTH
    )


def test_prices_are_defined_in_exactly_one_place() -> None:
    """No other source file (backend or frontend) may state a plan's price."""
    prices = [str(p.price_paise) for p in PLANS.values()]
    grouped = [f"{p.price_paise:,}".replace(",", "_") for p in PLANS.values()]  # 99_900 style
    rupees = {f"{p.price_paise // 100:,}" for p in PLANS.values()} | {
        str(p.price_paise // 100) for p in PLANS.values()
    }
    offenders: list[str] = []
    for base, exts in (
        (ROOT / "apps" / "api" / "app", {".py"}),
        (ROOT / "apps" / "web" / "src", {".ts", ".tsx"}),
    ):
        for path in base.rglob("*"):
            if path.suffix not in exts or path.name == "plans.py" or ".venv" in path.parts:
                continue
            text = path.read_text(encoding="utf-8")
            for token in prices + grouped:
                if re.search(rf"(?<![\d_]){re.escape(token)}(?![\d_])", text):
                    offenders.append(f"{path.relative_to(ROOT)}: {token}")
            for r in rupees:
                if re.search(rf"₹\s*{re.escape(r)}(?!\d)", text):
                    offenders.append(f"{path.relative_to(ROOT)}: ₹{r}")
    assert offenders == []


# ----------------------------------------------------------------------- entitlements


def test_a_running_trial_has_full_access_on_the_trial_plan() -> None:
    a = evaluate(sub("trialing", trial_ends_at=NOW + 3 * DAY), NOW)
    assert (a.state, a.allowed, a.plan.code) == ("trialing", True, plans.TRIAL_PLAN)  # type: ignore[union-attr]
    assert a.has_feature(Feature.CUSTOM_AI_PERSONA)  # every feature of the trial plan...
    assert (
        a.limit(Metric.LEADS) == plans.TRIAL_LIMITS.leads_per_month
    )  # ...but its own small allowances
    assert a.limit(Metric.AI_REPLIES) == plans.TRIAL_LIMITS.ai_replies_per_month
    assert a.limits.phone_numbers == plans.TRIAL_LIMITS.phone_numbers


def test_a_trial_cannot_spend_more_than_the_smallest_paid_plan_allows() -> None:
    """Trials need no card, so they must never be a cheaper way to use more than a paying customer gets."""
    starter = plans.PLANS[PlanCode.STARTER].limits
    trial = plans.TRIAL_LIMITS
    assert 0 < trial.ai_replies_per_month <= starter.ai_replies_per_month
    assert 0 < trial.leads_per_month <= starter.leads_per_month
    assert 0 < trial.phone_numbers <= starter.phone_numbers


def test_a_customer_who_authorised_payment_gets_their_plans_limits_not_the_trials() -> None:
    """After the trial, while the first charge is on its way, the customer is on the plan they chose."""
    row = sub(
        "trialing",
        plan_code="growth",
        trial_ends_at=NOW - DAY,
        provider_subscription_id="sub_1",
        last_event_at=NOW - DAY,
    )
    a = evaluate(row, NOW)
    assert a.state == "trialing" and a.allowed
    assert a.limit(Metric.AI_REPLIES) == plans.PLANS[PlanCode.GROWTH].limits.ai_replies_per_month


def test_an_expired_trial_is_locked() -> None:
    a = evaluate(sub("trialing", trial_ends_at=NOW - DAY), NOW)
    assert (a.state, a.allowed, a.reason, a.plan) == ("locked", False, "trial_expired", None)
    assert not a.has_feature(Feature.CALENDAR_BOOKING) and a.limit(Metric.LEADS) == 0


def test_a_trial_whose_subscription_was_authorised_gets_a_short_grace_for_the_first_charge() -> (
    None
):
    ended = NOW - DAY
    authorised = {"provider_subscription_id": "sub_1", "last_event_at": NOW - DAY}
    assert evaluate(sub("trialing", trial_ends_at=ended, **authorised), NOW).allowed
    late = NOW + timedelta(days=plans.PERIOD_GRACE_DAYS + 1)
    assert not evaluate(sub("trialing", trial_ends_at=ended, **authorised), late).allowed
    # a checkout that was only created (Razorpay reported nothing) earns no grace
    assert not evaluate(
        sub("trialing", trial_ends_at=ended, provider_subscription_id="sub_1"), NOW
    ).allowed
    assert not evaluate(
        sub("trialing", trial_ends_at=ended), NOW
    ).allowed  # no subscription: no grace


def test_an_active_subscription_is_honoured_briefly_past_its_period_if_a_renewal_is_late() -> None:
    end = NOW + 10 * DAY
    assert evaluate(sub("active", current_period_end=end), NOW).state == "active"
    late = NOW + 10 * DAY + timedelta(days=plans.PERIOD_GRACE_DAYS - 1)
    assert evaluate(sub("active", current_period_end=end), late).allowed
    gone = evaluate(
        sub("active", current_period_end=end),
        NOW + 10 * DAY + timedelta(days=plans.PERIOD_GRACE_DAYS + 1),
    )
    assert (gone.allowed, gone.reason) == (False, "period_ended")


def test_an_active_subscription_with_no_reported_period_is_never_paid_forever() -> None:
    """If a period end was never reported, trust the last verified event for a month (plus the grace), not forever."""
    row = sub("active", last_event_at=NOW)
    assert evaluate(row, NOW + 20 * DAY).allowed
    assert evaluate(
        row, NOW + timedelta(days=plans.NO_PERIOD_FALLBACK_DAYS + plans.PERIOD_GRACE_DAYS)
    ).allowed
    lapsed = evaluate(
        row, NOW + timedelta(days=plans.NO_PERIOD_FALLBACK_DAYS + plans.PERIOD_GRACE_DAYS + 1)
    )
    assert (lapsed.allowed, lapsed.reason) == (False, "period_ended")
    # a real period end always wins over the fallback
    assert evaluate(
        sub("active", last_event_at=NOW, current_period_end=NOW + 5 * DAY), NOW + 3 * DAY
    ).allowed
    # the newest thing we know (updated_at) is used when there was no event time either
    stamped = sub("active")
    stamped.updated_at = NOW
    assert not evaluate(
        stamped, NOW + timedelta(days=plans.NO_PERIOD_FALLBACK_DAYS + plans.PERIOD_GRACE_DAYS + 1)
    ).allowed


def test_past_due_keeps_access_for_the_grace_period_then_locks() -> None:
    row = sub("past_due", past_due_since=NOW, current_period_end=NOW + DAY)
    assert evaluate(row, NOW + timedelta(days=plans.PAST_DUE_GRACE_DAYS - 1)).state == "past_due"
    locked = evaluate(row, NOW + timedelta(days=plans.PAST_DUE_GRACE_DAYS + 1))
    assert (locked.allowed, locked.reason) == (False, "payment_failed")


def test_cancelled_keeps_paid_access_to_the_period_end_only() -> None:
    row = sub("cancelled", current_period_end=NOW + 5 * DAY)
    assert evaluate(row, NOW).state == "cancelling" and evaluate(row, NOW).allowed
    assert not evaluate(row, NOW + 6 * DAY).allowed
    before_first_charge = sub(
        "cancelled", trial_ends_at=NOW + 2 * DAY
    )  # cancelled during the trial
    assert (
        evaluate(before_first_charge, NOW).allowed
        and not evaluate(before_first_charge, NOW + 3 * DAY).allowed
    )


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        ("unpaid", "payment_failed"),
        ("paused", "paused"),
        ("expired", "expired"),
        ("incomplete", "not_subscribed"),
    ],
)
def test_other_states_are_locked(status: str, reason: str) -> None:
    a = evaluate(sub(status, current_period_end=NOW + 30 * DAY), NOW)
    assert (a.state, a.allowed, a.reason) == ("locked", False, reason)


def test_a_locked_business_has_no_features_and_no_allowances() -> None:
    a = evaluate(sub("expired"), NOW)
    assert all(not a.has_feature(f) for f in Feature) and all(a.limit(m) == 0 for m in Metric)


# --------------------------------------------------------------------- status mapping


@pytest.mark.parametrize(
    ("provider", "expected"),
    [
        ("active", "active"),
        ("pending", "past_due"),
        ("halted", "unpaid"),
        ("paused", "paused"),
        ("cancelled", "cancelled"),
        ("completed", "expired"),
        ("expired", "expired"),
        ("created", None),
        ("weird", None),
        (None, None),
    ],
)
def test_provider_statuses_map_to_tenant_statuses(provider, expected) -> None:  # type: ignore[no-untyped-def]
    assert target_status(provider, sub("incomplete"), NOW) == expected


def test_authenticated_never_moves_a_subscription_backwards() -> None:
    assert (
        target_status("authenticated", sub("trialing", trial_ends_at=NOW + DAY), NOW) == "trialing"
    )
    assert (
        target_status("authenticated", sub("trialing", trial_ends_at=NOW - DAY), NOW)
        == "incomplete"
    )
    assert target_status("authenticated", sub("incomplete"), NOW) == "incomplete"
    for further in ("active", "past_due", "cancelled", "expired"):
        assert target_status("authenticated", sub(further), NOW) is None


def test_provider_plan_ids_map_back_to_plan_codes() -> None:
    s = Settings(
        _env_file=None,
        database_url="postgresql://u:p@h/d",
        supabase_jwt_secret="x" * 32,
        razorpay_plan_id_growth="plan_g",
    )
    assert plan_code_for(s, "plan_g") is PlanCode.GROWTH
    assert (
        plan_code_for(s, "plan_other") is None
        and plan_code_for(s, None) is None
        and plan_code_for(s, 5) is None
    )


# ------------------------------------------------------------------------- signatures


def test_webhook_signature_is_hmac_sha256_of_the_raw_body() -> None:
    body = b'{"event":"subscription.charged","payload":{}}'
    sig = rz.sign_webhook("s3cret", body)
    assert re.fullmatch(r"[0-9a-f]{64}", sig)
    assert rz.verify_webhook_signature("s3cret", body, sig)
    assert rz.verify_webhook_signature("s3cret", body, sig.upper())  # hex case does not matter
    assert not rz.verify_webhook_signature("s3cret", body + b" ", sig)  # one byte changed
    assert not rz.verify_webhook_signature("other", body, sig)
    assert not rz.verify_webhook_signature(
        "s3cret", body, None
    ) and not rz.verify_webhook_signature("s3cret", body, "")
    assert not rz.verify_webhook_signature(
        "s3cret", body, "sha256=" + sig
    )  # Razorpay sends bare hex


def test_the_signature_covers_bytes_not_parsed_json() -> None:
    a, b = b'{"a": 1, "b": 2}', b'{"b":2,"a":1}'
    assert json.loads(a) == json.loads(b) and rz.sign_webhook("k", a) != rz.sign_webhook("k", b)


def test_parse_webhook_event() -> None:
    ev = rz.parse_webhook_event(
        {
            "event": "subscription.charged",
            "created_at": 1_780_000_000,
            "payload": {
                "subscription": {"entity": {"id": "sub_1"}},
                "payment": {"entity": {"id": "pay_1"}},
            },
        }
    )
    assert ev and ev.name == "subscription.charged" and ev.created_at == 1_780_000_000
    assert (
        ev.subscription == {"id": "sub_1"} and ev.payment == {"id": "pay_1"} and ev.invoice is None
    )
    for bad in (None, [], "x", {}, {"event": 5}, {"payload": {}}):
        assert rz.parse_webhook_event(bad) is None
    odd = rz.parse_webhook_event(
        {"event": "x", "payload": {"subscription": "not-a-dict"}, "created_at": "yesterday"}
    )
    assert odd and odd.subscription is None and odd.created_at is None


# ---------------------------------------------------------------------------- client


def client(handler) -> rz.RazorpayClient:  # type: ignore[no-untyped-def]
    return rz.RazorpayClient(
        key_id="rzp_test_k",
        key_secret="sec",
        api_base="https://api.razorpay.com",
        http=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )


async def test_create_subscription_request_shape_and_basic_auth() -> None:
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(
            method=request.method,
            url=str(request.url),
            auth=request.headers["authorization"],
            body=json.loads(request.content),
        )
        return httpx.Response(
            200, json={"id": "sub_ABC", "status": "created", "short_url": "https://rzp.io/x"}
        )

    data = await client(handler).create_subscription(
        plan_id="plan_1", total_count=120, notes={"business_id": "b"}, start_at=1_800_000_000
    )
    assert (
        data["id"] == "sub_ABC"
        and seen["method"] == "POST"
        and seen["url"] == "https://api.razorpay.com/v1/subscriptions"
    )
    import base64

    assert seen["auth"] == "Basic " + base64.b64encode(b"rzp_test_k:sec").decode()
    assert seen["body"] == {
        "plan_id": "plan_1",
        "total_count": 120,
        "customer_notify": True,
        "notes": {"business_id": "b"},
        "start_at": 1_800_000_000,
    }


async def test_start_at_is_omitted_when_there_is_no_trial() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert "start_at" not in json.loads(request.content)
        return httpx.Response(200, json={"id": "sub_1"})

    await client(handler).create_subscription(plan_id="p", total_count=1, notes={})


async def test_update_cancel_and_plan_requests() -> None:
    bodies: list[tuple[str, str, dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append((request.method, request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={"id": "sub_1"})

    c = client(handler)
    await c.update_subscription("sub_1", plan_id="plan_2", schedule_change_at="cycle_end")
    await c.cancel_subscription("sub_1", cancel_at_cycle_end=True)
    await c.cancel_subscription("sub_1", cancel_at_cycle_end=False)
    await c.create_plan(
        name="Growth",
        amount=599_900,
        currency="INR",
        period="monthly",
        interval=1,
        description="d",
        notes={"code": "growth"},
    )
    assert bodies[0] == (
        "PATCH",
        "/v1/subscriptions/sub_1",
        {"plan_id": "plan_2", "schedule_change_at": "cycle_end", "customer_notify": True},
    )
    assert bodies[1] == ("POST", "/v1/subscriptions/sub_1/cancel", {"cancel_at_cycle_end": 1})
    assert bodies[2][2] == {"cancel_at_cycle_end": 0}
    assert bodies[3][1] == "/v1/plans" and bodies[3][2]["item"] == {
        "name": "Growth",
        "amount": 599_900,
        "currency": "INR",
        "description": "d",
    }


@pytest.mark.parametrize(
    ("status", "kind"),
    [
        (400, "bad_request"),
        (401, "auth"),
        (403, "auth"),
        (404, "not_found"),
        (429, "rate_limited"),
        (500, "unavailable"),
        (503, "unavailable"),
    ],
)
async def test_errors_are_classified_and_never_leak_credentials(status: int, kind: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status,
            json={"error": {"code": "BAD_REQUEST_ERROR", "description": "Plan is not active"}},
        )

    with pytest.raises(rz.BillingProviderError) as caught:
        await client(handler).create_subscription(plan_id="p", total_count=1, notes={})
    assert caught.value.kind == kind and "sec" not in str(caught.value).replace("Razorpay", "")


async def test_network_failure_and_garbage_responses() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timed out https://rzp_test_k:sec@api.razorpay.com")

    with pytest.raises(rz.BillingProviderError) as caught:
        await client(boom).cancel_subscription("sub_1")
    assert caught.value.kind == "unavailable" and "rzp_test_k" not in str(caught.value)

    def html(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>")

    with pytest.raises(rz.BillingProviderError):
        await client(html).cancel_subscription("sub_1")

    def no_id(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"status": "created"})

    with pytest.raises(rz.BillingProviderError, match="subscription id"):
        await client(no_id).create_subscription(plan_id="p", total_count=1, notes={})


# ---------------------------------------------------------------------------- settings


def _settings(**over):  # type: ignore[no-untyped-def]
    return Settings(
        _env_file=None, database_url="postgresql://u:p@h/d", supabase_jwt_secret="x" * 32, **over
    )


def test_production_billing_rules() -> None:
    with pytest.raises(ValueError, match="RAZORPAY_WEBHOOK_SECRET"):
        _settings(app_env="production", razorpay_key_id="k", razorpay_key_secret="s")
    with pytest.raises(ValueError, match="https"):
        _settings(
            app_env="production",
            razorpay_key_id="k",
            razorpay_key_secret="s",
            razorpay_webhook_secret="w",
            razorpay_api_base="http://localhost:9",
        )
    with pytest.raises(ValueError, match="BILLING_ENFORCED"):
        _settings(app_env="production", billing_enforced=False)
    ok = _settings(
        app_env="production",
        razorpay_key_id="k",
        razorpay_key_secret="s",
        razorpay_webhook_secret="w",
    )
    assert ok.razorpay_configured and ok.billing_enforced
    assert (
        not _settings().razorpay_configured
        and _settings(billing_enforced=False).billing_enforced is False
    )


def test_blank_billing_secrets_count_as_unset() -> None:
    s = _settings(razorpay_key_secret=" ", razorpay_webhook_secret="")
    assert s.razorpay_key_secret is None and s.razorpay_webhook_secret is None
