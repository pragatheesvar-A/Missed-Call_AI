"""Business manages its own public listing."""

import re
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, StringConstraints, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import ADMIN_TENANT, SessionDep, TenantDep
from app.db.models.public_listing import PublicListing
from app.db.models.tenancy import Business

router = APIRouter(prefix="/listing", tags=["listing"])

_SLUG_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


class ListingOut(BaseModel):
    id: UUID
    listing_status: str
    listing_enabled: bool
    display_name: str | None
    description: str | None
    address: str | None
    area: str | None
    city: str | None
    pincode: str | None
    latitude: float | None
    longitude: float | None
    public_phone: str | None
    public_whatsapp: str | None
    slug: str | None

    model_config = {"from_attributes": True}


class ListingUpsert(BaseModel):
    listing_enabled: bool | None = None
    display_name: Annotated[str, StringConstraints(max_length=200)] | None = None
    description: Annotated[str, StringConstraints(max_length=2000)] | None = None
    address: Annotated[str, StringConstraints(max_length=500)] | None = None
    area: Annotated[str, StringConstraints(max_length=200)] | None = None
    city: Annotated[str, StringConstraints(max_length=100)] | None = None
    pincode: Annotated[str, StringConstraints(max_length=20)] | None = None
    latitude: float | None = None
    longitude: float | None = None
    public_phone: Annotated[str, StringConstraints(max_length=30)] | None = None
    public_whatsapp: Annotated[str, StringConstraints(max_length=30)] | None = None
    slug: Annotated[str, StringConstraints(min_length=2, max_length=100)] | None = None

    @field_validator("slug")
    @classmethod
    def _slug_format(cls, v: str | None) -> str | None:
        if v is not None and not _SLUG_RE.match(v):
            raise ValueError("Slug must be lowercase letters, numbers, and hyphens only")
        return v

    @field_validator("latitude")
    @classmethod
    def _lat_range(cls, v: float | None) -> float | None:
        if v is not None and not (-90 <= v <= 90):
            raise ValueError("Latitude must be between -90 and 90")
        return v

    @field_validator("longitude")
    @classmethod
    def _lon_range(cls, v: float | None) -> float | None:
        if v is not None and not (-180 <= v <= 180):
            raise ValueError("Longitude must be between -180 and 180")
        return v


async def _unique_slug(session: AsyncSession, base: str, listing_id: UUID) -> str:
    """A URL-safe slug from the business name, made unique with a numeric suffix when taken."""
    stem = re.sub(r"[^a-z0-9]+", "-", base.lower()).strip("-")[:80].strip("-") or "business"
    if len(stem) < 2:
        stem = f"{stem}-biz"
    candidate = stem
    for n in range(2, 200):
        taken = (
            await session.execute(
                select(PublicListing.id).where(
                    PublicListing.slug == candidate, PublicListing.id != listing_id
                )
            )
        ).first()
        if taken is None:
            return candidate
        candidate = f"{stem}-{n}"
    return f"{stem}-{listing_id.hex[:8]}"


async def _get_or_create_listing(session: AsyncSession, business_id: UUID) -> PublicListing:
    row = (
        await session.execute(select(PublicListing).where(PublicListing.business_id == business_id))
    ).scalar_one_or_none()
    if row is None:
        row = PublicListing(business_id=business_id)
        session.add(row)
        await session.flush()
        await session.refresh(row)
    return row


@router.get("", response_model=ListingOut)
async def get_listing(tenant: TenantDep, session: SessionDep) -> ListingOut:
    listing = await _get_or_create_listing(session, tenant.business_id)
    await session.commit()
    await session.refresh(listing)
    return ListingOut.model_validate(listing)


@router.patch("", response_model=ListingOut)
async def update_listing(
    payload: ListingUpsert, tenant: ADMIN_TENANT, session: SessionDep
) -> ListingOut:
    listing = await _get_or_create_listing(session, tenant.business_id)

    update_data = payload.model_dump(exclude_unset=True)
    for key, value in update_data.items():
        setattr(listing, key, value)

    # When a business enables their listing for the first time in dev, auto-approve.
    # In production this would stay 'pending' until admin approves.
    if listing.listing_status == "pending" and listing.listing_enabled:
        listing.listing_status = "approved"

    # A public profile page needs a slug: derive one from the name when first enabled.
    if listing.listing_enabled and not listing.slug:
        name = listing.display_name or await session.scalar(
            select(Business.name).where(Business.id == tenant.business_id)
        )
        listing.slug = await _unique_slug(session, name or "business", listing.id)

    # Commit explicitly: get_session rolls back anything uncommitted.
    await session.commit()
    await session.refresh(listing)
    return ListingOut.model_validate(listing)
