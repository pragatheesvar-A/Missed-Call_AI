"""Backend <-> frontend agreement for billing.

The UI can only show what it has words for. These tests read the backend's real value sets (the database
CHECK constraints, the access rules, the plan catalogue) and the frontend's label tables, and fail if a
value can be produced that the screen cannot describe: a new lock reason, payment status, feature or
metric added on one side only.
"""

import re
from datetime import UTC, datetime, timedelta
from itertools import product
from pathlib import Path

from app.billing.plans import PLANS, Feature, Metric, PlanCode, is_upgrade
from app.db.models import Subscription
from app.services.billing.entitlements import evaluate

ROOT = Path(__file__).resolve().parents[4]
MIGRATION = (ROOT / "supabase" / "migrations" / "20260920000012_billing.sql").read_text(
    encoding="utf-8"
)
PANEL = (ROOT / "apps" / "web" / "src" / "components" / "billing" / "billing-panel.tsx").read_text(
    encoding="utf-8"
)
FORMAT = (ROOT / "apps" / "web" / "src" / "lib" / "format.ts").read_text(encoding="utf-8")
TYPES = (ROOT / "apps" / "web" / "src" / "lib" / "api" / "types.ts").read_text(encoding="utf-8")


def ts_table_keys(source: str, name: str) -> set[str]:
    """Keys of ``const NAME: Record<...> = { key: "...", ... };`` (one line or many) in a TypeScript file."""
    match = re.search(rf"const {name}[^=]*=\s*\{{(.*?)\}};", source, re.S)
    assert match, f"{name} not found in the frontend"
    return set(re.findall(r"(?:^|[{,\s])([a-z_]+):\s*\"", match.group(1)))


def sql_values(table: str, column: str) -> set[str]:
    start = MIGRATION.index(f"create table public.{table} (")
    block = MIGRATION[start : MIGRATION.index("\n);", start)]  # this table only
    match = re.search(
        rf"{column}\s+text[^,]*?check\s*\(\s*{column}\s+in\s*\(([^)]*)\)", block, re.S
    )
    assert match, f"{table}.{column} constraint not found"
    return set(re.findall(r"'([a-z_]+)'", match.group(1)))


def reasons_the_backend_can_give() -> set[str]:
    now = datetime.now(UTC)
    far_past, near_past, future = (
        now - timedelta(days=90),
        now - timedelta(days=2),
        now + timedelta(days=10),
    )
    reasons: set[str] = set()
    statuses = sql_values("subscriptions", "status")
    for status, ends, period, provider in product(
        statuses, (far_past, near_past, future, None), (far_past, future, None), (None, "sub_1")
    ):
        sub = Subscription(
            plan_code="growth",
            status=status,
            trial_ends_at=ends,
            current_period_end=period,
            past_due_since=far_past,
            provider_subscription_id=provider,
            last_event_at=near_past if provider else None,
        )
        access = evaluate(sub, now)
        if access.reason:
            reasons.add(access.reason)
    return reasons


def test_every_reason_an_account_can_be_locked_for_has_wording_in_the_ui() -> None:
    reasons = reasons_the_backend_can_give()
    assert {
        "trial_expired",
        "payment_failed",
        "cancelled",
    } <= reasons  # the matrix really exercises the rules
    assert reasons <= ts_table_keys(PANEL, "REASON_LABEL"), reasons - ts_table_keys(
        PANEL, "REASON_LABEL"
    )


def test_every_subscription_state_has_a_label_and_the_type_lists_them_all() -> None:
    now = datetime.now(UTC)
    states = {
        evaluate(
            Subscription(
                plan_code="pro",
                status=s,
                trial_ends_at=t,
                current_period_end=p,
                past_due_since=now,
                provider_subscription_id=None,
                last_event_at=None,
            ),
            now,
        ).state
        for s in sql_values("subscriptions", "status")
        for t in (now - timedelta(days=30), now + timedelta(days=5))
        for p in (now - timedelta(days=30), now + timedelta(days=5))
    }
    assert {"trialing", "active", "past_due", "cancelling", "locked"} <= states
    labelled = ts_table_keys(PANEL, "STATE_LABEL")
    assert states <= labelled
    for state in labelled:  # the TypeScript union names every state too
        assert f'"{state}"' in TYPES


def test_every_payment_status_the_database_allows_has_a_label() -> None:
    statuses = sql_values("payments", "status")
    assert statuses == {"captured", "failed", "refunded", "pending"}
    labelled = ts_table_keys(PANEL, "PAYMENT_STATUS_LABEL")
    assert statuses <= labelled, statuses - labelled


def test_every_documented_razorpay_invoice_status_has_a_label() -> None:
    """Invoice status is stored as reported by Razorpay (no database constraint), so the contract is the
    provider's documented set; anything else the UI shows as-is instead of hiding it."""
    documented = {"draft", "issued", "partially_paid", "paid", "cancelled", "expired", "deleted"}
    assert documented <= ts_table_keys(PANEL, "INVOICE_STATUS_LABEL")


def test_every_metric_and_feature_has_a_label() -> None:
    assert {m.value for m in Metric} <= ts_table_keys(PANEL, "METRIC_LABEL")
    assert {f.value for f in Feature} <= ts_table_keys(FORMAT, "FEATURE_LABELS")


def test_plan_codes_and_their_order_agree() -> None:
    assert sql_values("subscriptions", "plan_code") == {p.value for p in PlanCode}
    tiers = dict(
        re.findall(r"(\w+):\s*(\d+)", re.search(r"const TIER[^=]*=\s*\{([^}]*)\}", PANEL).group(1))
    )  # type: ignore[union-attr]
    assert {k: int(v) for k, v in tiers.items()} == {p.code.value: p.tier for p in PLANS.values()}
    for a, b in product(PlanCode, PlanCode):
        assert is_upgrade(a, b) == (PLANS[b].tier > PLANS[a].tier)


def test_every_plan_is_priced_and_only_by_the_catalogue() -> None:
    """The launch prices: one integer per plan, in paise, increasing with the tier. Nothing else states them."""
    prices = {p.code.value: p.price_paise for p in PLANS.values()}
    assert all(v > 0 and v % 100 == 0 for v in prices.values())  # whole rupees, in paise
    assert prices["starter"] < prices["growth"] < prices["pro"]
