from fastapi import APIRouter, Response, status

from app.api.deps import ADMIN_TENANT, CurrentUser, SessionDep, TenantDep
from app.schemas.businesses import (
    BusinessCreate,
    BusinessOut,
    BusinessUpdate,
    MembershipOut,
    MeOut,
    UserOut,
)
from app.services import audit
from app.services import businesses as svc

router = APIRouter(tags=["identity"])


@router.get("/me", response_model=MeOut)
async def me(user: CurrentUser, session: SessionDep, response: Response) -> MeOut:
    """Identity plus memberships. Works before onboarding (empty ``memberships``)."""
    response.headers["Cache-Control"] = "private, max-age=30"
    memberships = await svc.list_memberships(session, user.id)
    return MeOut(
        user=UserOut(id=user.id, email=user.email),
        memberships=[
            MembershipOut(business_id=b.id, business_name=b.name, role=m.role)
            for m, b in memberships
        ],
    )


@router.post("/businesses", response_model=BusinessOut, status_code=status.HTTP_201_CREATED)
async def create_business(
    payload: BusinessCreate, user: CurrentUser, session: SessionDep
) -> BusinessOut:
    business = await svc.create_business(session, user, payload)
    return BusinessOut.model_validate(business)


@router.get("/businesses/current", response_model=BusinessOut)
async def current_business(
    tenant: TenantDep, session: SessionDep, response: Response
) -> BusinessOut:
    response.headers["Cache-Control"] = "private, max-age=30"
    return BusinessOut.model_validate(await svc.get_business(session, tenant.business_id))


@router.patch("/businesses/current", response_model=BusinessOut)
async def update_current_business(
    payload: BusinessUpdate, tenant: ADMIN_TENANT, session: SessionDep
) -> BusinessOut:
    business = await svc.update_business(session, tenant.business_id, payload)
    await audit.record(
        session,
        tenant,
        "business.updated",
        target_type="business",
        target_id=tenant.business_id,
        metadata={"fields": sorted(payload.model_dump(exclude_unset=True))},
    )
    return BusinessOut.model_validate(business)
