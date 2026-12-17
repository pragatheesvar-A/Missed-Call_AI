"""Request dependencies: authentication, tenant resolution and role checks."""

from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Header
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.errors import Forbidden, Unauthorized
from app.core.security import AuthUser, TokenVerifier
from app.db.models import Business, BusinessMember
from app.db.session import get_session
from app.domain import ADMIN_ROLES

SessionDep = Annotated[AsyncSession, Depends(get_session)]
SettingsDep = Annotated[Settings, Depends(get_settings)]

_bearer = HTTPBearer(auto_error=False)


@lru_cache
def _verifier() -> TokenVerifier:
    return TokenVerifier(get_settings())


def get_verifier() -> TokenVerifier:
    return _verifier()


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    verifier: Annotated[TokenVerifier, Depends(get_verifier)],
) -> AuthUser:
    # Sync dependency on purpose: JWKS fetching is blocking I/O, so FastAPI runs it in a thread.
    if credentials is None:
        raise Unauthorized()
    return verifier.verify(credentials.credentials)


CurrentUser = Annotated[AuthUser, Depends(get_current_user)]


@dataclass(frozen=True)
class Tenant:
    """The authenticated user acting within one business. Every tenant query filters on this."""

    user: AuthUser
    business_id: UUID
    role: str


async def get_tenant(
    user: CurrentUser,
    session: SessionDep,
    x_business_id: Annotated[UUID | None, Header()] = None,
) -> Tenant:
    stmt = (
        select(BusinessMember.business_id, BusinessMember.role)
        .join(Business, Business.id == BusinessMember.business_id)
        .where(BusinessMember.user_id == user.id, Business.status == "active")
        .order_by(BusinessMember.created_at)
    )
    if x_business_id is not None:
        stmt = stmt.where(BusinessMember.business_id == x_business_id)
    row = (await session.execute(stmt.limit(1))).first()
    if row is None:
        if x_business_id is not None:
            raise Forbidden("You are not a member of this business", code="forbidden_business")
        raise Forbidden("Create a business to continue", code="no_business")
    return Tenant(user=user, business_id=row.business_id, role=row.role)


TenantDep = Annotated[Tenant, Depends(get_tenant)]


def require_roles(*roles: str) -> Callable[[Tenant], Tenant]:
    def checker(tenant: TenantDep) -> Tenant:
        if tenant.role not in roles:
            raise Forbidden("Your role does not allow this action", code="insufficient_role")
        return tenant

    return checker


# Owners and admins only (settings, business profile).
ADMIN_TENANT = Annotated[Tenant, Depends(require_roles(*ADMIN_ROLES))]
