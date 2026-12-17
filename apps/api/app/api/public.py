"""Unauthenticated, read-only endpoints for the public website.

Plan catalogue, service directory, and public business profiles live here.
Only approved+enabled listings are ever exposed.
"""

import math
from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.billing import build_catalog
from app.db.models.business_review import BusinessReview
from app.db.models.public_listing import PublicListing
from app.db.models.tenancy import Business, BusinessSettings
from app.db.session import get_session
from app.schemas.billing import CatalogOut

router = APIRouter(prefix="/public", tags=["public"])

# Slug → DB industry value.
# NOTE: ro_service and carpentry require a DB migration (CHECK constraint on businesses.industry)
# before businesses can be created with those industry values.  The slug mappings are in place
# so these URLs return an honest empty result instead of 422 once the migration has run.
_SLUG_TO_INDUSTRY: dict[str, str] = {
    "ac-repair": "ac_service",
    "plumbing": "plumbing",
    "electrical": "electrical",
    "appliance-repair": "appliance_repair",
    "ro-service": "ro_service",
    "carpentry": "carpentry",
    "other": "other",
}

_INDUSTRY_LABEL: dict[str, str] = {
    "ac_service": "AC Repair & Service",
    "plumbing": "Plumbing",
    "electrical": "Electrical Work",
    "appliance_repair": "Appliance Repair",
    "ro_service": "RO & Water Purifier Service",
    "carpentry": "Carpentry & Woodwork",
    "other": "Other Services",
}

_INDUSTRY_TO_SLUG: dict[str, str] = {v: k for k, v in _SLUG_TO_INDUSTRY.items()}


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    R = 6371.0
    d_lat = math.radians(lat2 - lat1)
    d_lon = math.radians(lon2 - lon1)
    cos_lat1 = math.cos(math.radians(lat1))
    cos_lat2 = math.cos(math.radians(lat2))
    a = math.sin(d_lat / 2) ** 2 + cos_lat1 * cos_lat2 * math.sin(d_lon / 2) ** 2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


class ReviewOut(BaseModel):
    id: UUID
    reviewer_name: str | None
    rating: int
    review_text: str | None
    is_verified: bool
    created_at: datetime


class ReviewsOut(BaseModel):
    items: list[ReviewOut]
    avg_rating: float | None
    count: int


class PublicBusinessOut(BaseModel):
    id: UUID
    business_id: UUID
    slug: str | None
    display_name: str
    industry: str
    industry_label: str
    industry_slug: str
    description: str | None
    address: str | None
    area: str | None
    city: str | None
    latitude: float | None
    longitude: float | None
    public_phone: str | None
    public_whatsapp: str | None
    distance_km: float | None
    working_hours: dict[str, Any] | None
    services: list[dict[str, Any]] | None
    avg_rating: float | None = None
    review_count: int = 0


class DirectoryOut(BaseModel):
    items: list[PublicBusinessOut]
    total: int
    has_more: bool


@router.get("/plans", response_model=CatalogOut)
async def public_plans(response: Response) -> CatalogOut:
    response.headers["Cache-Control"] = "public, max-age=300"
    return build_catalog(None)


_VALID_SLUGS_STR = ", ".join(sorted(_SLUG_TO_INDUSTRY))


@router.get("/directory", response_model=DirectoryOut)
async def public_directory(
    response: Response,
    service: str | None = Query(
        None,
        description=(
            "Service category slug.  Accepted values: "
            "ac-repair, plumbing, electrical, appliance-repair, "
            "ro-service, carpentry, other"
        ),
    ),
    city: str | None = Query(None, description="City name (partial match, case-insensitive)"),
    lat: float | None = Query(None, description="Customer latitude for distance sort"),
    lon: float | None = Query(None, description="Customer longitude for distance sort"),
    limit: int = Query(20, ge=1, le=50),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_session),
) -> Any:
    """Return approved public business listings.  No auth required."""
    response.headers["Cache-Control"] = "public, max-age=60"

    # Resolve the service slug → industry DB value.
    # Reject slugs that are not in the known mapping so an unknown slug
    # does not silently drop the filter and return all businesses.
    industry: str | None = None
    if service:
        industry = _SLUG_TO_INDUSTRY.get(service.lower())
        if industry is None:
            raise HTTPException(
                status_code=422,
                detail=(f"Unknown service category {service!r}. Valid options: {_VALID_SLUGS_STR}"),
            )

    # Base conditions shared between the count and data queries
    base_conditions = [
        PublicListing.listing_status == "approved",
        PublicListing.listing_enabled.is_(True),
        Business.status == "active",
    ]
    if industry:
        base_conditions.append(Business.industry == industry)
    if city:
        base_conditions.append(PublicListing.city.ilike(f"%{city}%"))

    count_stmt = (
        select(func.count(PublicListing.id))
        .join(Business, Business.id == PublicListing.business_id)
        .where(*base_conditions)
    )

    data_stmt = (
        select(PublicListing, Business, BusinessSettings)
        .join(Business, Business.id == PublicListing.business_id)
        .join(
            BusinessSettings,
            BusinessSettings.business_id == PublicListing.business_id,
            isouter=True,
        )
        .where(*base_conditions)
    )

    # One AsyncSession cannot run concurrent statements, so these run in sequence.
    total = await db.scalar(count_stmt)
    data_result = await db.execute(data_stmt.offset(offset).limit(limit + 1))
    rows = data_result.all()
    has_more = len(rows) > limit
    rows = rows[:limit]

    items: list[PublicBusinessOut] = []
    for listing, biz, settings in rows:
        distance_km: float | None = None
        if lat is not None and lon is not None and listing.latitude and listing.longitude:
            distance_km = round(_haversine_km(lat, lon, listing.latitude, listing.longitude), 1)

        items.append(
            PublicBusinessOut(
                id=listing.id,
                business_id=listing.business_id,
                slug=listing.slug,
                display_name=listing.display_name or biz.name,
                industry=biz.industry,
                industry_label=_INDUSTRY_LABEL.get(biz.industry, biz.industry),
                industry_slug=_INDUSTRY_TO_SLUG.get(biz.industry, "other"),
                description=listing.description,
                address=listing.address,
                area=listing.area,
                city=listing.city,
                latitude=listing.latitude,
                longitude=listing.longitude,
                public_phone=listing.public_phone,
                public_whatsapp=listing.public_whatsapp,
                distance_km=distance_km,
                working_hours=settings.working_hours if settings else None,
                services=settings.services if settings else None,
            )
        )

    if lat is not None and lon is not None:
        items.sort(key=lambda x: x.distance_km if x.distance_km is not None else 9999)

    return DirectoryOut(items=items, total=total or 0, has_more=has_more)


@router.get("/business/{slug}", response_model=PublicBusinessOut)
async def public_business_profile(
    slug: str,
    response: Response,
    db: AsyncSession = Depends(get_session),
) -> Any:
    """Return a single approved business profile by slug."""
    response.headers["Cache-Control"] = "public, max-age=60"

    row = (
        await db.execute(
            select(PublicListing, Business, BusinessSettings)
            .join(Business, Business.id == PublicListing.business_id)
            .join(
                BusinessSettings,
                BusinessSettings.business_id == PublicListing.business_id,
                isouter=True,
            )
            .where(PublicListing.slug == slug)
            .where(PublicListing.listing_status == "approved")
            .where(PublicListing.listing_enabled.is_(True))
            .where(Business.status == "active")
        )
    ).first()

    if row is None:
        raise HTTPException(status_code=404, detail="Business not found")

    listing, biz, settings = row
    avg_rating, review_count = await _rating_summary(db, listing.id)
    return PublicBusinessOut(
        id=listing.id,
        business_id=listing.business_id,
        slug=listing.slug,
        display_name=listing.display_name or biz.name,
        industry=biz.industry,
        industry_label=_INDUSTRY_LABEL.get(biz.industry, biz.industry),
        industry_slug=_INDUSTRY_TO_SLUG.get(biz.industry, "other"),
        description=listing.description,
        address=listing.address,
        area=listing.area,
        city=listing.city,
        latitude=listing.latitude,
        longitude=listing.longitude,
        public_phone=listing.public_phone,
        public_whatsapp=listing.public_whatsapp,
        distance_km=None,
        working_hours=settings.working_hours if settings else None,
        services=settings.services if settings else None,
        avg_rating=avg_rating,
        review_count=review_count,
    )


@router.get("/business/{slug}/reviews", response_model=ReviewsOut)
async def public_business_reviews(
    slug: str,
    response: Response,
    limit: int = Query(20, ge=1, le=50),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_session),
) -> Any:
    """Return genuine reviews for an approved public business."""
    response.headers["Cache-Control"] = "public, max-age=120"

    listing_row = (
        await db.execute(
            select(PublicListing.id)
            .where(PublicListing.slug == slug)
            .where(PublicListing.listing_status == "approved")
            .where(PublicListing.listing_enabled.is_(True))
        )
    ).first()
    if listing_row is None:
        raise HTTPException(status_code=404, detail="Business not found")

    listing_id = listing_row[0]
    rows = (
        (
            await db.execute(
                select(BusinessReview)
                .where(BusinessReview.listing_id == listing_id)
                .order_by(BusinessReview.created_at.desc())
                .offset(offset)
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )

    avg_rating, review_count = await _rating_summary(db, listing_id)
    return ReviewsOut(
        items=[
            ReviewOut(
                id=r.id,
                reviewer_name=r.reviewer_name,
                rating=r.rating,
                review_text=r.review_text,
                is_verified=r.is_verified,
                created_at=r.created_at,
            )
            for r in rows
        ],
        avg_rating=avg_rating,
        count=review_count,
    )


async def _rating_summary(db: AsyncSession, listing_id: Any) -> tuple[float | None, int]:
    result = (
        await db.execute(
            select(func.avg(BusinessReview.rating), func.count(BusinessReview.id)).where(
                BusinessReview.listing_id == listing_id
            )
        )
    ).first()
    if result is None or result[1] == 0:
        return None, 0
    avg = round(float(result[0]), 1) if result[0] is not None else None
    return avg, int(result[1])
