"""In-app notifications for the business team.

``notify`` is deliberately safe to call inside a customer conversation or a webhook: it runs in a
savepoint and swallows its own failures (logged), so an alert can never cost a customer their
reply or roll back the work that triggered it. It only adds rows; the caller's commit saves them.

Deduplication: every notification may carry a ``dedupe`` key. By default a key is used once, ever.
With ``repeat_after_read=True`` a new one is allowed once the previous with that key has been read
(used for "this customer needs a person", which can recur after a hand-back).
"""

import logging
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Customer, Lead, Notification

logger = logging.getLogger(__name__)


def _display(lead: Lead, customer: Customer | None) -> str:
    return (
        lead.customer_name
        or (customer.name if customer else None)
        or (customer.phone if customer else None)
        or "a customer"
    )


async def notify(
    session: AsyncSession,
    business_id: UUID,
    type_: str,
    title: str,
    body: str | None = None,
    *,
    data: dict[str, Any] | None = None,
    dedupe: str | None = None,
    repeat_after_read: bool = False,
) -> Notification | None:
    try:
        async with session.begin_nested():
            payload = {**(data or {})}
            if dedupe is not None:
                payload["dedupe"] = dedupe
                existing = select(func.count(Notification.id)).where(
                    Notification.business_id == business_id,
                    Notification.type == type_,
                    Notification.data["dedupe"].astext == dedupe,
                )
                if repeat_after_read:
                    existing = existing.where(Notification.read_at.is_(None))
                if await session.scalar(existing):
                    return None
            row = Notification(
                business_id=business_id,
                type=type_,
                title=title[:200],
                body=body[:1000] if body else None,
                data=payload,
            )
            session.add(row)
            await session.flush()
            return row
    except Exception as exc:  # an alert must never break the flow that raised it
        logger.error("notification_failed", extra={"type": type_, "error": type(exc).__name__})
        return None


async def notify_lead(
    session: AsyncSession,
    lead: Lead,
    type_: str,
    title_template: str,
    body: str | None = None,
    *,
    conversation_id: UUID | None = None,
    extra: dict[str, Any] | None = None,
    dedupe: str | None = None,
    repeat_after_read: bool = False,
) -> Notification | None:
    """``title_template`` may contain ``{who}``: the customer's name, or their number if unknown."""
    customer = await session.get(Customer, lead.customer_id)
    data: dict[str, Any] = {"lead_id": str(lead.id), **(extra or {})}
    if conversation_id is not None:
        data["conversation_id"] = str(conversation_id)
    return await notify(
        session,
        lead.business_id,
        type_,
        title_template.format(who=_display(lead, customer)),
        body,
        data=data,
        dedupe=dedupe,
        repeat_after_read=repeat_after_read,
    )


async def mark_read(session: AsyncSession, business_id: UUID, notification_id: UUID) -> bool:
    result = await session.execute(
        update(Notification)
        .where(
            Notification.id == notification_id,
            Notification.business_id == business_id,
            Notification.read_at.is_(None),
        )
        .values(read_at=datetime.now(UTC))
    )
    exists = await session.scalar(
        select(func.count(Notification.id)).where(
            Notification.id == notification_id, Notification.business_id == business_id
        )
    )
    await session.commit()
    return bool(exists) or bool(result.rowcount)  # type: ignore[attr-defined]


async def mark_all_read(session: AsyncSession, business_id: UUID) -> int:
    result = await session.execute(
        update(Notification)
        .where(Notification.business_id == business_id, Notification.read_at.is_(None))
        .values(read_at=datetime.now(UTC))
    )
    await session.commit()
    return int(result.rowcount or 0)  # type: ignore[attr-defined]
