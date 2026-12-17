"""Customer-portal profile endpoints.

Authenticated by the same Supabase JWT used across the rest of the API.
Authorization is scoped to the requesting user's own row — never another
customer's row — enforced by filtering on `user_id == current_user.id`.
"""

from typing import Any
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.api.deps import CurrentUser, SessionDep
from app.core.errors import NotFound
from app.db.models.customer_profile import CustomerProfile

router = APIRouter(prefix="/customer", tags=["customer"])

_DISPLAY_NAME_MAX = 200
_CITY_MAX = 100
_AREA_MAX = 100


class CustomerProfileOut(BaseModel):
    id: UUID
    user_id: UUID
    display_name: str | None
    location_city: str | None
    location_area: str | None

    model_config = {"from_attributes": True}


class CustomerProfilePatch(BaseModel):
    display_name: str | None = Field(default=None, max_length=_DISPLAY_NAME_MAX)
    location_city: str | None = Field(default=None, max_length=_CITY_MAX)
    location_area: str | None = Field(default=None, max_length=_AREA_MAX)


@router.get("/profile", response_model=CustomerProfileOut)
async def get_customer_profile(user: CurrentUser, session: SessionDep) -> Any:
    """Return the calling customer's profile. 404 if none exists yet."""
    row = (
        await session.execute(select(CustomerProfile).where(CustomerProfile.user_id == user.id))
    ).scalar_one_or_none()
    if row is None:
        raise NotFound("Profile not found")
    return row


@router.patch("/profile", response_model=CustomerProfileOut)
async def patch_customer_profile(
    payload: CustomerProfilePatch,
    user: CurrentUser,
    session: SessionDep,
) -> Any:
    """Create or update the calling customer's profile (upsert).

    Only `display_name`, `location_city`, and `location_area` may be set.
    The `user_id` is taken from the verified token — never from the request body.
    """
    # Build the dict of values to set, excluding unset fields on PATCH.
    # On upsert (insert), all columns receive a value; on conflict we only
    # update fields that were explicitly provided.
    updates: dict[str, Any] = {"user_id": user.id}
    submitted = payload.model_dump(exclude_unset=True)
    updates.update(submitted)

    # ON CONFLICT requires a non-empty set_ dict. When no profile fields
    # were submitted (empty body), use a no-op update (user_id = user_id)
    # so the INSERT still returns the existing row via .returning().
    conflict_set = submitted if submitted else {"user_id": user.id}

    stmt = (
        pg_insert(CustomerProfile)
        .values(**updates)
        .on_conflict_do_update(
            index_elements=["user_id"],
            set_=conflict_set,
        )
        .returning(CustomerProfile)
    )

    result = (await session.execute(stmt)).scalar_one()
    await session.commit()
    return result
