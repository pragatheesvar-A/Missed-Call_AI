import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.billing.plans import TRIAL_DAYS, TRIAL_PLAN
from app.core.errors import Conflict, NotFound, Unauthorized
from app.core.security import AuthUser
from app.db.models import Business, BusinessMember, BusinessSettings, Subscription
from app.schemas.businesses import BusinessCreate, BusinessUpdate
from app.schemas.settings import SettingsUpdate
from app.services.qualification_service import requalify_business

logger = logging.getLogger(__name__)

_WEEKDAY_HOURS = [{"start": "09:00", "end": "18:00"}]
DEFAULT_WORKING_HOURS = {day: _WEEKDAY_HOURS for day in ("mon", "tue", "wed", "thu", "fri", "sat")}


async def list_memberships(
    session: AsyncSession, user_id: UUID
) -> list[tuple[BusinessMember, Business]]:
    rows = await session.execute(
        select(BusinessMember, Business)
        .join(Business, Business.id == BusinessMember.business_id)
        .where(BusinessMember.user_id == user_id, Business.status == "active")
        .order_by(BusinessMember.created_at)
    )
    return [(m, b) for m, b in rows.all()]


async def create_business(
    session: AsyncSession, user: AuthUser, payload: BusinessCreate
) -> Business:
    # Serialise concurrent onboarding for the same user so a double-submit can't create two.
    await session.execute(
        text("select pg_advisory_xact_lock(hashtext(:k))"), {"k": f"onboard:{user.id}"}
    )
    existing = await session.execute(
        select(BusinessMember.business_id).where(BusinessMember.user_id == user.id).limit(1)
    )
    if existing.first() is not None:
        raise Conflict("You already belong to a business", code="business_exists")

    business = Business(
        name=payload.name,
        industry=payload.industry,
        owner_phone=payload.owner_phone,
        owner_email=payload.owner_email or user.email,
        country=payload.country,
    )
    session.add(business)
    try:
        await session.flush()
        session.add(BusinessMember(business_id=business.id, user_id=user.id, role="owner"))
        session.add(
            Subscription(
                business_id=business.id,
                plan_code=TRIAL_PLAN.value,
                status="trialing",
                trial_ends_at=datetime.now(UTC) + timedelta(days=TRIAL_DAYS),
            )
        )
        session.add(
            BusinessSettings(
                business_id=business.id,
                timezone=payload.timezone,
                working_hours=DEFAULT_WORKING_HOURS,
            )
        )
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        # The token is valid but the auth user no longer exists (FK to auth.users).
        logger.warning("onboarding_failed", extra={"user_id": str(user.id)})
        raise Unauthorized("Account not found") from exc
    await session.refresh(business)
    logger.info(
        "business_created", extra={"business_id": str(business.id), "user_id": str(user.id)}
    )
    return business


async def get_business(session: AsyncSession, business_id: UUID) -> Business:
    business = await session.get(Business, business_id)
    if business is None:
        raise NotFound("Business not found")
    return business


async def update_business(
    session: AsyncSession, business_id: UUID, payload: BusinessUpdate
) -> Business:
    business = await get_business(session, business_id)
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(business, key, value)
    await session.commit()
    await session.refresh(business)
    return business


async def get_settings_row(session: AsyncSession, business_id: UUID) -> BusinessSettings:
    row = await session.get(BusinessSettings, business_id)
    if row is None:
        raise NotFound("Settings not found")
    return row


async def update_settings(
    session: AsyncSession, business_id: UUID, payload: SettingsUpdate
) -> BusinessSettings:
    row = await get_settings_row(session, business_id)
    # mode="json" turns the validated TimeRange/ServiceItem models into plain JSONB-able dicts.
    changed = payload.model_dump(exclude_unset=True, mode="json")
    for key, value in changed.items():
        setattr(row, key, value)
    await session.flush()
    if {"services", "service_area"} & changed.keys():
        await requalify_business(session, business_id)  # service/area matching depends on these
    await session.commit()
    await session.refresh(row)
    return row
