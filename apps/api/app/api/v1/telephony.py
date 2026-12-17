"""Telephony management: the business's number, the follow-up consent confirmation, the call log.
Provider credentials are environment variables; nothing here accepts or returns a secret."""

import logging
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.api.deps import ADMIN_TENANT, SessionDep, SettingsDep, TenantDep
from app.core.errors import AppError, Conflict, NotFound, PaymentRequired
from app.core.phone import normalize_phone
from app.db.models import BusinessPhoneNumber, BusinessSettings, Call
from app.schemas.common import Page
from app.schemas.telephony import (
    CallOut,
    ConsentIn,
    ConsentOut,
    ProviderStatusOut,
    TelephonyNumberIn,
    TelephonyNumberOut,
    TelephonyStatusOut,
)
from app.services import audit
from app.services.billing.entitlements import get_access

logger = logging.getLogger(__name__)
router = APIRouter(tags=["telephony"])


def _consent(settings_row: BusinessSettings | None) -> ConsentOut:
    at = settings_row.followup_consent_confirmed_at if settings_row else None
    return ConsentOut(
        confirmed=at is not None,
        confirmed_at=at,
        basis=settings_row.followup_consent_basis if settings_row else None,
    )


@router.get("/integrations/telephony", response_model=TelephonyStatusOut)
async def telephony_status(
    tenant: TenantDep, session: SessionDep, settings: SettingsDep
) -> TelephonyStatusOut:
    numbers = (
        await session.scalars(
            select(BusinessPhoneNumber)
            .where(BusinessPhoneNumber.business_id == tenant.business_id)
            .order_by(BusinessPhoneNumber.created_at)
        )
    ).all()
    providers = [
        ProviderStatusOut(
            name="exotel",
            configured=settings.exotel_configured,
            webhook_path="/api/webhooks/telephony/exotel",
            ip_allowlist=bool(settings.exotel_allowed_ips),
            api_verification=settings.exotel_verify_with_api,
        )
    ]
    if settings.telephony_mock_secret is not None and not settings.is_production:
        providers.append(
            ProviderStatusOut(
                name="mock",
                configured=True,
                webhook_path="/api/webhooks/telephony/mock",
                ip_allowlist=False,
                api_verification=False,
            )
        )
    return TelephonyStatusOut(
        providers=providers,
        numbers=[TelephonyNumberOut.model_validate(n) for n in numbers],
        consent=_consent(await session.get(BusinessSettings, tenant.business_id)),
        default_region=settings.telephony_default_region,
        messaging_enabled=settings.messaging_provider == "whatsapp_cloud",
    )


@router.put("/integrations/telephony/number", response_model=TelephonyNumberOut)
async def save_number(
    payload: TelephonyNumberIn, tenant: ADMIN_TENANT, session: SessionDep, settings: SettingsDep
) -> TelephonyNumberOut:
    """Register the number the provider reports calls on (for Exotel: the ExoPhone)."""
    if payload.provider == "mock" and (
        settings.telephony_mock_secret is None or settings.is_production
    ):
        raise AppError(422, "unknown_provider", "This provider is not available")
    phone = normalize_phone(payload.phone, default_region=settings.telephony_default_region)
    if phone is None:
        raise AppError(422, "invalid_phone", "That is not a valid phone number")

    taken = await session.scalar(
        select(BusinessPhoneNumber).where(
            BusinessPhoneNumber.phone == phone.e164,
            BusinessPhoneNumber.business_id != tenant.business_id,
        )
    )
    if taken is not None:  # a number can only route to one business, or calls would cross tenants
        raise Conflict("This number is already connected to another business", code="number_in_use")

    row = await session.scalar(
        select(BusinessPhoneNumber).where(
            BusinessPhoneNumber.business_id == tenant.business_id,
            BusinessPhoneNumber.provider == payload.provider,
        )
    )
    if row is None:
        access = await get_access(session, tenant.business_id)
        if not access.allowed:
            raise PaymentRequired(
                "Your subscription is not active.",
                code="subscription_inactive",
                details={"reason": access.reason},
            )
        held = await session.scalar(
            select(func.count(BusinessPhoneNumber.id)).where(
                BusinessPhoneNumber.business_id == tenant.business_id
            )
        )
        if access.plan is not None and (held or 0) >= access.limits.phone_numbers:
            raise PaymentRequired(
                f"Your {'trial' if access.limits_override else access.plan.name + ' plan'} allows "
                f"{access.limits.phone_numbers} phone number(s).",
                code="plan_limit_reached",
                details={"limit": "phone_numbers", "allowed": access.limits.phone_numbers},
            )
        has_primary = await session.scalar(
            select(BusinessPhoneNumber.id).where(
                BusinessPhoneNumber.business_id == tenant.business_id,
                BusinessPhoneNumber.is_primary.is_(True),
            )
        )
        row = BusinessPhoneNumber(
            business_id=tenant.business_id,
            provider=payload.provider,
            is_primary=has_primary is None,
        )
        session.add(row)
    changed_number = row.phone != phone.e164  # a brand-new row has no phone yet
    row.phone = phone.e164
    row.label = payload.label
    if settings.telephony_number_approval_required:
        # A number the operator has not checked carries no calls (the webhook looks up active numbers
        # only). Renaming an approved number's label does not take it offline; changing the number does.
        if changed_number:
            row.status = "pending"
    else:
        row.status = "active"
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise Conflict(
            "This number is already connected to another business", code="number_in_use"
        ) from None
    await session.refresh(row)
    logger.info("telephony_number_saved", extra={"business_id": str(tenant.business_id)})
    await audit.record(
        session,
        tenant,
        "telephony.number_saved",
        target_type="phone_number",
        target_id=row.id,
        metadata={"provider": row.provider, "status": row.status},
    )
    return TelephonyNumberOut.model_validate(row)


@router.delete("/integrations/telephony/number/{number_id}", status_code=204)
async def delete_number(number_id: UUID, tenant: ADMIN_TENANT, session: SessionDep) -> None:
    row = await session.scalar(
        select(BusinessPhoneNumber).where(
            BusinessPhoneNumber.id == number_id,
            BusinessPhoneNumber.business_id == tenant.business_id,
        )
    )
    if row is not None:
        await session.delete(row)
        await session.commit()
        await audit.record(
            session,
            tenant,
            "telephony.number_removed",
            target_type="phone_number",
            target_id=number_id,
        )


@router.put("/integrations/telephony/consent", response_model=ConsentOut)
async def confirm_followup_consent(
    payload: ConsentIn, tenant: ADMIN_TENANT, session: SessionDep
) -> ConsentOut:
    """An owner/admin confirms callers are told about, and agree to, an automatic WhatsApp message
    (for example an announcement in the call flow, or a notice on the published number). Until this
    is confirmed, missed calls still create leads but no WhatsApp message is sent."""
    row = await session.get(BusinessSettings, tenant.business_id)
    if row is None:
        raise NotFound("Business settings not found")
    row.followup_consent_confirmed_at = datetime.now(UTC)
    row.followup_consent_confirmed_by = tenant.user.id
    row.followup_consent_basis = payload.basis
    await session.commit()
    await session.refresh(row)
    logger.info("followup_consent_confirmed", extra={"business_id": str(tenant.business_id)})
    await audit.record(session, tenant, "telephony.consent_confirmed", target_type="settings")
    return _consent(row)


@router.delete("/integrations/telephony/consent", response_model=ConsentOut)
async def withdraw_followup_consent(tenant: ADMIN_TENANT, session: SessionDep) -> ConsentOut:
    row = await session.get(BusinessSettings, tenant.business_id)
    if row is None:
        raise NotFound("Business settings not found")
    row.followup_consent_confirmed_at = None
    row.followup_consent_confirmed_by = None
    row.followup_consent_basis = None
    await session.commit()
    await session.refresh(row)
    logger.info("followup_consent_withdrawn", extra={"business_id": str(tenant.business_id)})
    await audit.record(session, tenant, "telephony.consent_withdrawn", target_type="settings")
    return _consent(row)


@router.get("/calls", response_model=Page[CallOut])
async def list_calls(
    tenant: TenantDep,
    session: SessionDep,
    missed_only: bool = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[CallOut]:
    conditions = [Call.business_id == tenant.business_id]
    if missed_only:
        conditions.append(Call.is_missed.is_(True))
    total = await session.scalar(select(func.count(Call.id)).where(*conditions))
    rows = await session.scalars(
        select(Call)
        .where(*conditions)
        .order_by(Call.created_at.desc(), Call.id)
        .limit(limit)
        .offset(offset)
    )
    return Page[CallOut](
        items=[CallOut.model_validate(c) for c in rows],
        total=total or 0,
        limit=limit,
        offset=offset,
    )
