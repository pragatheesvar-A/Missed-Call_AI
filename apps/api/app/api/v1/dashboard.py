from fastapi import APIRouter

from app.api.deps import SessionDep, TenantDep
from app.schemas.dashboard import DashboardSummary
from app.services import dashboard as svc

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/summary", response_model=DashboardSummary)
async def summary(tenant: TenantDep, session: SessionDep) -> DashboardSummary:
    return await svc.build_summary(session, tenant.business_id)
