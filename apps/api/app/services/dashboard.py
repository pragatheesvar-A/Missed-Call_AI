from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import Conversation, Lead
from app.domain import OPEN_LEAD_STATUSES
from app.schemas.dashboard import DashboardSummary
from app.schemas.leads import LeadOut
from app.services.priority import describe


async def build_summary(session: AsyncSession, business_id: UUID) -> DashboardSummary:
    week_ago = datetime.now(UTC) - timedelta(days=7)

    # ── Single SQL GROUP BY instead of fetching all rows into Python ──────────
    # One AsyncSession cannot run concurrent statements, so these run in sequence.
    agg_rows = await session.execute(
        select(
            Lead.status,
            Lead.qualification_state,
            Lead.qualification_status,
            Lead.urgency,
            Lead.qualification_score,
            func.count(Lead.id).label("cnt"),
            func.count(case((Lead.created_at >= week_ago, 1))).label("new_7d"),
        )
        .where(Lead.business_id == business_id)
        .group_by(
            Lead.status,
            Lead.qualification_state,
            Lead.qualification_status,
            Lead.urgency,
            Lead.qualification_score,
        )
    )
    unread = await session.scalar(
        select(func.count(Conversation.id)).where(
            Conversation.business_id == business_id,
            Conversation.unread_count > 0,
        )
    )
    recent_rows = await session.scalars(
        select(Lead)
        .where(Lead.business_id == business_id)
        .options(selectinload(Lead.customer), selectinload(Lead.conversation))
        .order_by(Lead.created_at.desc(), Lead.id)
        .limit(5)
    )

    leads_by_status: dict[str, int] = {}
    leads_by_stage: dict[str, int] = {}
    leads_by_priority: dict[str, int] = {"HOT": 0, "WARM": 0, "COLD": 0}
    new_7d = 0
    qualified = 0

    for status, stage, qual_status, urgency, score, cnt, cnt_new in agg_rows:
        leads_by_status[status] = leads_by_status.get(status, 0) + cnt
        leads_by_stage[stage] = leads_by_stage.get(stage, 0) + cnt
        new_7d += cnt_new
        if qual_status == "qualified":
            qualified += cnt
        if status in OPEN_LEAD_STATUSES:
            level = describe(status, urgency, score, stage).level
            if level:
                leads_by_priority[level] += cnt

    return DashboardSummary(
        total_leads=sum(leads_by_status.values()),
        new_leads_7d=new_7d,
        qualified_leads=qualified,
        unread_conversations=unread or 0,
        leads_by_status=leads_by_status,
        leads_by_stage=leads_by_stage,
        leads_by_priority=leads_by_priority,
        recent_leads=[LeadOut.model_validate(lead) for lead in recent_rows.all()],
    )
