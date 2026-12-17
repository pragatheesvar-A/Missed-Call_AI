import logging
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import Select, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import contains_eager, selectinload

from app.core.errors import Conflict, NotFound
from app.db.models import BusinessMember, Customer, Lead
from app.domain import CLOSED_LEAD_STATUSES, RELEASING_LEAD_STATUSES
from app.integrations.calendar.factory import CalendarProviderFactory
from app.schemas.leads import LeadUpdate
from app.services.qualification_service import requalify_lead
from app.services.scheduling.booking import notify_released, release_appointments_for_lead

logger = logging.getLogger(__name__)


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")


def _filtered(
    stmt: Select,  # type: ignore[type-arg]
    business_id: UUID,
    status: str | None,
    qualification_status: str | None,
    q: str | None,
    stage: str | None = None,
) -> Select:  # type: ignore[type-arg]
    stmt = stmt.join(Customer, Customer.id == Lead.customer_id).where(
        Lead.business_id == business_id
    )
    if status:
        stmt = stmt.where(Lead.status == status)
    if qualification_status:
        stmt = stmt.where(Lead.qualification_status == qualification_status)
    if stage:
        stmt = stmt.where(Lead.qualification_state == stage)
    if q:
        pattern = f"%{_escape_like(q)}%"
        stmt = stmt.where(
            or_(
                Lead.customer_name.ilike(pattern),
                Lead.service_type.ilike(pattern),
                Lead.location.ilike(pattern),
                Customer.name.ilike(pattern),
                Customer.phone.ilike(pattern),
            )
        )
    return stmt


async def list_leads(
    session: AsyncSession,
    business_id: UUID,
    *,
    status: str | None,
    qualification_status: str | None,
    q: str | None,
    limit: int,
    offset: int,
    stage: str | None = None,
) -> tuple[list[Lead], int]:
    total = await session.scalar(
        _filtered(select(func.count(Lead.id)), business_id, status, qualification_status, q, stage)
    )
    stmt = (
        _filtered(select(Lead), business_id, status, qualification_status, q, stage)
        .options(contains_eager(Lead.customer), selectinload(Lead.conversation))
        .order_by(Lead.created_at.desc(), Lead.id)
        .limit(limit)
        .offset(offset)
    )
    leads = (await session.scalars(stmt)).all()
    return list(leads), total or 0


async def get_lead(session: AsyncSession, business_id: UUID, lead_id: UUID) -> Lead:
    # Scoping by business_id makes another tenant's id indistinguishable from a missing one.
    stmt = (
        select(Lead)
        .where(Lead.id == lead_id, Lead.business_id == business_id)
        .options(selectinload(Lead.customer), selectinload(Lead.conversation))
        .execution_options(populate_existing=True)
    )
    lead = await session.scalar(stmt)
    if lead is None:
        raise NotFound("Lead not found")
    return lead


async def update_lead(
    session: AsyncSession,
    business_id: UUID,
    lead_id: UUID,
    payload: LeadUpdate,
    calendar_factory: CalendarProviderFactory | None = None,
) -> Lead:
    lead = await get_lead(session, business_id, lead_id)
    data = payload.model_dump(exclude_unset=True)

    assignee = data.get("assigned_to")
    if assignee is not None:
        is_member = await session.scalar(
            select(func.count()).where(
                BusinessMember.business_id == business_id, BusinessMember.user_id == assignee
            )
        )
        if not is_member:
            raise Conflict("Assignee is not a member of this business", code="invalid_assignee")

    new_status = data.get("status")
    if new_status is not None and new_status != lead.status:
        now = datetime.now(UTC)
        lead.closed_at = now if new_status in CLOSED_LEAD_STATUSES else None
        if new_status == "qualified":
            lead.qualified_at = lead.qualified_at or now
            if lead.qualification_status == "pending":
                lead.qualification_status = "qualified"

    for key, value in data.items():
        setattr(lead, key, value)

    try:
        await session.flush()
        # An owner's edit can change the score/stage; their manual status choice is left alone.
        await requalify_lead(session, business_id, lead_id, sync_status=False)
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        if "leads_one_open_per_customer" in str(exc.orig):
            raise Conflict(
                "This customer already has another open lead", code="open_lead_exists"
            ) from exc
        raise
    if new_status in RELEASING_LEAD_STATUSES and lead.status == new_status:
        released, stuck = await release_appointments_for_lead(
            session, calendar_factory, lead, reason="The lead was closed by the team"
        )
        if released:
            await notify_released(session, released)
            await session.commit()
        if (
            stuck
        ):  # the calendar could not delete the event now: it stays active for the owner to handle
            logger.warning("lead_closed_appointment_still_active", extra={"lead_id": str(lead_id)})
    logger.info("lead_updated", extra={"lead_id": str(lead_id), "fields": sorted(data)})
    return await get_lead(session, business_id, lead_id)


async def requalify(session: AsyncSession, business_id: UUID, lead_id: UUID) -> Lead:
    """Recalculate one lead on demand (e.g. after the owner changed settings)."""
    await get_lead(session, business_id, lead_id)  # 404 for other tenants' ids
    await requalify_lead(session, business_id, lead_id, sync_status=False)
    await session.commit()
    return await get_lead(session, business_id, lead_id)
