from datetime import datetime
from typing import Annotated, ClassVar
from uuid import UUID

from pydantic import EmailStr, StringConstraints

from app.domain import Industry, Role
from app.schemas.common import E164, ApiModel, NonNullableFieldsMixin, OutModel, Timezone

BusinessName = Annotated[str, StringConstraints(min_length=1, max_length=200)]


class BusinessCreate(ApiModel):
    name: BusinessName
    industry: Industry
    owner_phone: E164 | None = None
    owner_email: EmailStr | None = None
    country: Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")] | None = None
    timezone: Timezone = "UTC"


class BusinessUpdate(NonNullableFieldsMixin):
    non_nullable: ClassVar[tuple[str, ...]] = ("name", "industry")

    name: BusinessName | None = None
    industry: Industry | None = None
    owner_phone: E164 | None = None
    owner_email: EmailStr | None = None
    country: Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")] | None = None


class BusinessOut(OutModel):
    id: UUID
    name: str
    industry: str
    owner_phone: str | None
    owner_email: str | None
    country: str | None
    status: str
    created_at: datetime


class MembershipOut(OutModel):
    business_id: UUID
    business_name: str
    role: Role


class UserOut(OutModel):
    id: UUID
    email: str | None


class MeOut(OutModel):
    user: UserOut
    memberships: list[MembershipOut]
