from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import SessionDep, TenantDep
from app.schemas.insights import ActionsOut, BusinessSummary, MissedHoursOut, RevenueOut
from app.services import insights as svc
from app.services import summary as summary_svc

router = APIRouter(prefix="/insights", tags=["insights"])

Days = Annotated[int, Query(ge=1, le=365)]


@router.get("/revenue", response_model=RevenueOut)
async def revenue(tenant: TenantDep, session: SessionDep, days: Days = 30) -> RevenueOut:
    return await svc.revenue(session, tenant.business_id, days, datetime.now(UTC))


@router.get("/missed-hours", response_model=MissedHoursOut)
async def missed_hours(tenant: TenantDep, session: SessionDep, days: Days = 30) -> MissedHoursOut:
    return await svc.missed_hours(session, tenant.business_id, days, datetime.now(UTC))


@router.get("/actions", response_model=ActionsOut)
async def actions(tenant: TenantDep, session: SessionDep) -> ActionsOut:
    return await svc.actions(session, tenant.business_id, datetime.now(UTC))


@router.get("/summary", response_model=BusinessSummary)
async def summary(tenant: TenantDep, session: SessionDep, days: Days = 7) -> BusinessSummary:
    """Measured numbers from your own records, plus a rule-based reading of them."""
    return await summary_svc.business_summary(session, tenant.business_id, days, datetime.now(UTC))
