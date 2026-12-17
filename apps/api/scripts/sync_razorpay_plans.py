"""Create the Razorpay plans from the central plan config and print the env lines to set.

    python -m scripts.sync_razorpay_plans            # dry run: shows what would be created
    python -m scripts.sync_razorpay_plans --create   # creates them at Razorpay (test or live, per your key)

Prices, names and the billing period come ONLY from app/billing/plans.py. Razorpay plans are created
once per price, so run this again after changing a price, then update the RAZORPAY_PLAN_ID_* values.
Uses RAZORPAY_KEY_ID / RAZORPAY_KEY_SECRET (and RAZORPAY_API_BASE) from the environment or .env.
"""

import argparse
import asyncio
import sys

from app.billing.plans import BILLING_INTERVAL, BILLING_PERIOD, CURRENCY, PLANS
from app.core.config import get_settings
from app.integrations.billing.razorpay import BillingProviderError, RazorpayClient


async def run(create: bool) -> int:
    settings = get_settings()
    if create and (settings.razorpay_key_id is None or settings.razorpay_key_secret is None):
        print("RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET are not set", file=sys.stderr)
        return 2
    client = None
    if create and settings.razorpay_key_id and settings.razorpay_key_secret:
        client = RazorpayClient(
            key_id=settings.razorpay_key_id,
            key_secret=settings.razorpay_key_secret.get_secret_value(),
            api_base=settings.razorpay_api_base,
            timeout=settings.razorpay_timeout_seconds,
        )
    lines = []
    for plan in sorted(PLANS.values(), key=lambda p: p.tier):
        rupees = plan.price_paise / 100
        print(
            f"{plan.name:8} {CURRENCY} {rupees:,.2f} / {BILLING_PERIOD}  -> {plan.razorpay_plan_env}"
        )
        if client is None:
            continue
        try:
            data = await client.create_plan(
                name=f"MissedCall AI {plan.name}",
                amount=plan.price_paise,
                currency=CURRENCY,
                period=BILLING_PERIOD,
                interval=BILLING_INTERVAL,
                description=plan.tagline,
                notes={"plan_code": plan.code.value},
            )
        except BillingProviderError as exc:
            print(f"  FAILED: {exc}", file=sys.stderr)
            return 1
        lines.append(f"{plan.razorpay_plan_env}={data['id']}")
    if lines:
        print("\nAdd to apps/api/.env:\n" + "\n".join(lines))
    elif not create:
        print("\nDry run. Re-run with --create to create these plans at Razorpay.")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--create", action="store_true")
    raise SystemExit(asyncio.run(run(parser.parse_args().create)))
