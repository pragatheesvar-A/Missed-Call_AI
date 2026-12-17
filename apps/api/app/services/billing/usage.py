"""Per-business monthly usage counters (calendar month, UTC). Increments are atomic upserts, so two
requests counting at once never lose an update."""

from datetime import UTC, date, datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.billing.plans import Metric
from app.db.models import UsageCounter


def period_start(now: datetime | None = None) -> date:
    moment = (now or datetime.now(UTC)).astimezone(UTC)
    return date(moment.year, moment.month, 1)


async def record(
    session: AsyncSession,
    business_id: UUID,
    metric: Metric,
    *,
    by: int = 1,
    now: datetime | None = None,
) -> None:
    """Add ``by`` to this month's count. The caller commits with its own work."""
    stmt = pg_insert(UsageCounter).values(
        business_id=business_id, metric=metric.value, period_start=period_start(now), count=by
    )
    await session.execute(
        stmt.on_conflict_do_update(
            index_elements=[
                UsageCounter.business_id,
                UsageCounter.metric,
                UsageCounter.period_start,
            ],
            set_={"count": UsageCounter.count + by, "updated_at": func.now()},
        )
    )


async def used(
    session: AsyncSession, business_id: UUID, metric: Metric, now: datetime | None = None
) -> int:
    value = await session.scalar(
        select(UsageCounter.count).where(
            UsageCounter.business_id == business_id,
            UsageCounter.metric == metric.value,
            UsageCounter.period_start == period_start(now),
        )
    )
    return int(value or 0)
