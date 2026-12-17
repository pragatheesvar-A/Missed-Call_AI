from fastapi import APIRouter, Response

from app.api.deps import ADMIN_TENANT, SessionDep, TenantDep
from app.billing.plans import Feature
from app.schemas.settings import SettingsOut, SettingsUpdate
from app.services import audit
from app.services import businesses as svc
from app.services.billing.entitlements import require_feature

router = APIRouter(prefix="/settings", tags=["settings"])


@router.get("", response_model=SettingsOut)
async def get_settings(tenant: TenantDep, session: SessionDep, response: Response) -> SettingsOut:
    response.headers["Cache-Control"] = "private, max-age=30"
    return SettingsOut.model_validate(await svc.get_settings_row(session, tenant.business_id))


@router.patch("", response_model=SettingsOut)
async def update_settings(
    payload: SettingsUpdate, tenant: ADMIN_TENANT, session: SessionDep
) -> SettingsOut:
    if payload.ai_persona:  # a custom persona is a plan feature (clearing it is always allowed)
        await require_feature(session, tenant.business_id, Feature.CUSTOM_AI_PERSONA)
    row = await svc.update_settings(session, tenant.business_id, payload)
    await audit.record(
        session,
        tenant,
        "settings.updated",
        target_type="settings",
        metadata={
            "fields": sorted(payload.model_dump(exclude_unset=True))
        },  # names only, never values
    )
    return SettingsOut.model_validate(row)
