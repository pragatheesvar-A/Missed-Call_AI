from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.api.deps import SessionDep, TenantDep
from app.domain import LeadStatus, QualificationStatus, Stage
from app.integrations.calendar.factory import CalendarProviderFactory, get_calendar_factory
from app.schemas.common import Page
from app.schemas.leads import LeadOut, LeadUpdate
from app.services import leads as svc

router = APIRouter(prefix="/leads", tags=["leads"])


@router.get("", response_model=Page[LeadOut])
async def list_leads(
    tenant: TenantDep,
    session: SessionDep,
    status: LeadStatus | None = None,
    qualification_status: QualificationStatus | None = None,
    stage: Stage | None = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[LeadOut]:
    leads, total = await svc.list_leads(
        session,
        tenant.business_id,
        status=status,
        qualification_status=qualification_status,
        stage=stage,
        q=q.strip() if q else None,
        limit=limit,
        offset=offset,
    )
    return Page[LeadOut](
        items=[LeadOut.model_validate(lead) for lead in leads],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{lead_id}", response_model=LeadOut)
async def get_lead(lead_id: UUID, tenant: TenantDep, session: SessionDep) -> LeadOut:
    return LeadOut.model_validate(await svc.get_lead(session, tenant.business_id, lead_id))


@router.patch("/{lead_id}", response_model=LeadOut)
async def update_lead(
    lead_id: UUID,
    payload: LeadUpdate,
    tenant: TenantDep,
    session: SessionDep,
    calendar: Annotated[CalendarProviderFactory, Depends(get_calendar_factory)],
) -> LeadOut:
    lead = await svc.update_lead(session, tenant.business_id, lead_id, payload, calendar)
    return LeadOut.model_validate(lead)


@router.post("/{lead_id}/requalify", response_model=LeadOut)
async def requalify_lead(lead_id: UUID, tenant: TenantDep, session: SessionDep) -> LeadOut:
    """Recalculate score, stage and reasons with the current rules and business settings."""
    return LeadOut.model_validate(await svc.requalify(session, tenant.business_id, lead_id))
