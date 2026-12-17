from typing import Any

from fastapi import APIRouter

from app.api.deps import ADMIN_TENANT, SessionDep, TenantDep
from app.services import qualification as rules
from app.services.qualification_service import requalify_business

router = APIRouter(prefix="/qualification", tags=["qualification"])


@router.get("/rules")
async def get_rules(_: TenantDep) -> dict[str, Any]:
    """The exact scoring table, so owners can see how every score is produced."""
    return rules.describe_rules()


@router.post("/recompute")
async def recompute(tenant: ADMIN_TENANT, session: SessionDep) -> dict[str, int]:
    """Recalculate every lead of the business with the current rules and settings."""
    count = await requalify_business(session, tenant.business_id)
    await session.commit()
    return {"recomputed": count}
