"""Route guards for plan-gated features.

A gated endpoint answers 402 with a machine-readable code (``plan_upgrade_required`` or
``subscription_inactive``) that the UI turns into an upgrade prompt.
"""

from collections.abc import Awaitable, Callable

from app.api.deps import SessionDep, TenantDep
from app.billing.plans import Feature
from app.services.billing.entitlements import require_feature


def requires_feature(feature: Feature) -> Callable[..., Awaitable[None]]:
    async def guard(tenant: TenantDep, session: SessionDep) -> None:
        await require_feature(session, tenant.business_id, feature)

    return guard
