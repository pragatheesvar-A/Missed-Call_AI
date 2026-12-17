"""Loads what the rules need, runs them, stores the result."""

import logging
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.errors import NotFound
from app.db.models import Business, BusinessSettings, Conversation, Lead, Message
from app.services import qualification as rules

logger = logging.getLogger(__name__)


async def _replied_lead_ids(session: AsyncSession, lead_ids: list[UUID]) -> set[UUID]:
    if not lead_ids:
        return set()
    rows = await session.execute(
        select(Conversation.lead_id)
        .join(Message, Message.conversation_id == Conversation.id)
        .where(Conversation.lead_id.in_(lead_ids), Message.direction == "inbound")
        .group_by(Conversation.lead_id)
    )
    return {r[0] for r in rows.all()}


async def _load_context(
    session: AsyncSession, business_id: UUID
) -> tuple[Business, BusinessSettings | None]:
    business = await session.get(Business, business_id)
    if business is None:
        raise NotFound("Business not found")
    return business, await session.get(BusinessSettings, business_id)


async def requalify_lead(
    session: AsyncSession, business_id: UUID, lead_id: UUID, *, sync_status: bool = False
) -> dict[str, Any]:
    """Recalculate one lead from its current data and business settings. The caller commits."""
    lead = await session.scalar(
        select(Lead)
        .where(Lead.id == lead_id, Lead.business_id == business_id)
        .options(selectinload(Lead.customer), selectinload(Lead.conversation))
        .execution_options(populate_existing=True)  # edits were auto-flushed before this SELECT
    )
    if lead is None:
        raise NotFound("Lead not found")
    business, settings = await _load_context(session, business_id)
    replied = lead.id in await _replied_lead_ids(session, [lead.id])
    result = rules.evaluate(
        rules.build_input(
            lead,
            lead.customer,
            lead.conversation,
            customer_replied=replied,
            business=business,
            settings=settings,
        )
    )
    return rules.apply_result(lead, result, sync_status=sync_status)


async def requalify_business(
    session: AsyncSession, business_id: UUID, *, sync_status: bool = False
) -> int:
    """Recalculate every lead of a business (used after settings change). The caller commits."""
    business, settings = await _load_context(session, business_id)
    leads = list(
        (
            await session.scalars(
                select(Lead)
                .where(Lead.business_id == business_id)
                .options(selectinload(Lead.customer), selectinload(Lead.conversation))
            )
        ).all()
    )
    replied = await _replied_lead_ids(session, [lead.id for lead in leads])
    for lead in leads:
        result = rules.evaluate(
            rules.build_input(
                lead,
                lead.customer,
                lead.conversation,
                customer_replied=lead.id in replied,
                business=business,
                settings=settings,
            )
        )
        rules.apply_result(lead, result, sync_status=sync_status)
    logger.info(
        "qualification_recomputed", extra={"business_id": str(business_id), "leads": len(leads)}
    )
    return len(leads)


async def count_unevaluated(session: AsyncSession, business_id: UUID) -> int:
    return (
        await session.scalar(
            select(func.count(Lead.id)).where(
                Lead.business_id == business_id, Lead.qualification_evaluated_at.is_(None)
            )
        )
    ) or 0
