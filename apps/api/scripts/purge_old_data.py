"""Retention: delete data that is no longer needed.

    python -m scripts.purge_old_data --dry-run
    python -m scripts.purge_old_data --events-days 90 --calls-days 730

* webhook_events: the idempotency/audit ledger. Keep it longer than your providers' retry windows
  (Meta retries for days); 90 days is a safe default.
* calls: the call log stores callers' phone numbers. Keep as long as you need them for the business
  (default 2 years), then delete.
Customer conversations are NOT purged automatically: the owner decides (or a customer asks: see
DELETE /api/v1/privacy/customers/{id}). Run daily from a scheduler (Render cron job). Uses DATABASE_URL.
"""

import argparse
import asyncio
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select

from app.db.models import Call, Notification, WebhookEvent
from app.db.session import get_sessionmaker


async def run(events_days: int, calls_days: int, dry_run: bool) -> int:
    now = datetime.now(UTC)
    async with get_sessionmaker()() as session:
        for label, model, column, days in (
            ("webhook_events", WebhookEvent, WebhookEvent.received_at, events_days),
            ("calls", Call, Call.created_at, calls_days),
            ("notifications", Notification, Notification.created_at, events_days),
        ):
            cutoff = now - timedelta(days=days)
            n = await session.scalar(select(func.count()).select_from(model).where(column < cutoff))
            if dry_run:
                print(f"{label}: {n} row(s) older than {days} days would be deleted")
            else:
                await session.execute(delete(model).where(column < cutoff))
                print(f"{label}: deleted {n} row(s) older than {days} days")
        if not dry_run:
            await session.commit()
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--events-days", type=int, default=90)
    parser.add_argument("--calls-days", type=int, default=730)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    raise SystemExit(asyncio.run(run(args.events_days, args.calls_days, args.dry_run)))
