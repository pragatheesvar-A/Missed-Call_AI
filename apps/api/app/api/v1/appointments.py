from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from app.api.billing_deps import requires_feature
from app.api.deps import SessionDep, TenantDep
from app.billing.plans import Feature
from app.core.errors import Conflict, Forbidden, NotFound
from app.db.models import Appointment, Business, BusinessSettings, Lead
from app.domain import ADMIN_ROLES, CLOSED_LEAD_STATUSES
from app.integrations.calendar.base import CalendarError
from app.integrations.calendar.factory import CalendarProviderFactory, get_calendar_factory
from app.schemas.common import Page
from app.schemas.scheduling import (
    AppointmentCreate,
    AppointmentOut,
    AppointmentStatus,
    AvailabilityOut,
    CancelRequest,
    RescheduleRequest,
    SlotOut,
)
from app.services.scheduling import booking
from app.services.scheduling.availability import find_slots, zone
from app.services.scheduling.slots import format_slot

router = APIRouter(tags=["appointments"])
FactoryDep = Annotated[CalendarProviderFactory, Depends(get_calendar_factory)]


def to_out(a: Appointment) -> AppointmentOut:
    return AppointmentOut(
        id=a.id,
        lead_id=a.lead_id,
        customer_name=a.lead.customer_name or a.customer.name,
        customer_phone=a.customer.phone,
        service_type=a.service_type,
        address=a.address,
        starts_at=a.starts_at,
        ends_at=a.ends_at,
        timezone=a.timezone,
        status=a.status,
        source=a.source,
        notes=a.notes,
        cancelled_reason=a.cancelled_reason,
        calendar_synced=a.status in ("confirmed", "completed", "no_show")
        and a.google_event_id is not None,
        calendar_error=a.calendar_error,
        rescheduled_count=a.rescheduled_count,
        confirmed_at=a.confirmed_at,
        cancelled_at=a.cancelled_at,
        created_at=a.created_at,
    )


async def _load(session: SessionDep, business_id: UUID, appointment_id: UUID) -> Appointment:
    appointment = await session.scalar(
        select(Appointment)
        .where(Appointment.id == appointment_id, Appointment.business_id == business_id)
        .options(selectinload(Appointment.lead), selectinload(Appointment.customer))
        .execution_options(populate_existing=True)
    )
    if appointment is None:
        raise NotFound("Appointment not found")
    return appointment


async def _context(session: SessionDep, business_id: UUID) -> tuple[Business, BusinessSettings]:
    business = await session.get(Business, business_id)
    settings = await session.get(BusinessSettings, business_id)
    if business is None or settings is None:
        raise NotFound("Business not found")
    return business, settings


CALENDAR = [Depends(requires_feature(Feature.CALENDAR_BOOKING))]


@router.get("/availability", response_model=AvailabilityOut, dependencies=CALENDAR)
async def availability(
    tenant: TenantDep,
    session: SessionDep,
    factory: FactoryDep,
    lead_id: UUID | None = None,
    max_slots: Annotated[int, Query(ge=1, le=20)] = 6,
) -> AvailabilityOut:
    """Open times in the business's time zone (calendar + working hours + existing appointments)."""
    _, settings = await _context(session, tenant.business_id)
    connection = await booking.get_connection(session, tenant.business_id)
    if connection is None:
        raise booking.CalendarNotConnected()
    lead = None
    if lead_id is not None:
        lead = await session.scalar(
            select(Lead).where(Lead.id == lead_id, Lead.business_id == tenant.business_id)
        )
        if lead is None:
            raise NotFound("Lead not found")
    try:
        provider = factory(connection)
        slots = await find_slots(
            session,
            provider,
            connection,
            settings,
            tenant.business_id,
            lead=lead,
            max_slots=max_slots,
        )
    except CalendarError as exc:
        raise booking.CalendarUnavailable(exc.kind) from exc
    await session.commit()  # expire_stale_pending may have released holds
    tz = zone(settings.timezone)
    return AvailabilityOut(
        timezone=tz.key,
        duration_minutes=settings.appointment_duration_minutes,
        slots=[SlotOut(start=s.start, end=s.end, label=format_slot(s, tz)) for s in slots],
    )


@router.get("/appointments", response_model=Page[AppointmentOut])
async def list_appointments(
    tenant: TenantDep,
    session: SessionDep,
    status: AppointmentStatus | None = None,
    lead_id: UUID | None = None,
    upcoming: bool = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[AppointmentOut]:
    conditions = [Appointment.business_id == tenant.business_id]
    if status:
        conditions.append(Appointment.status == status)
    if lead_id:
        conditions.append(Appointment.lead_id == lead_id)
    if upcoming:
        conditions.append(Appointment.ends_at >= datetime.now(UTC))
    total = await session.scalar(select(func.count(Appointment.id)).where(*conditions))
    rows = await session.scalars(
        select(Appointment)
        .where(*conditions)
        .options(selectinload(Appointment.lead), selectinload(Appointment.customer))
        .order_by(Appointment.starts_at.desc() if not upcoming else Appointment.starts_at)
        .limit(limit)
        .offset(offset)
    )
    return Page[AppointmentOut](
        items=[to_out(a) for a in rows], total=total or 0, limit=limit, offset=offset
    )


@router.get("/appointments/{appointment_id}", response_model=AppointmentOut)
async def get_appointment(
    appointment_id: UUID, tenant: TenantDep, session: SessionDep
) -> AppointmentOut:
    return to_out(await _load(session, tenant.business_id, appointment_id))


@router.post("/appointments", response_model=AppointmentOut, status_code=201, dependencies=CALENDAR)
async def create_appointment(
    payload: AppointmentCreate, tenant: TenantDep, session: SessionDep, factory: FactoryDep
) -> AppointmentOut:
    """Owner/agent books a time for a lead. The appointment becomes confirmed only after the
    calendar confirms; otherwise the request fails and nothing is booked."""
    if payload.ignore_working_hours and tenant.role not in ADMIN_ROLES:
        raise Forbidden(
            "Only owners and admins can book outside working hours", code="insufficient_role"
        )
    business, settings = await _context(session, tenant.business_id)
    lead = await session.scalar(
        select(Lead)
        .where(Lead.id == payload.lead_id, Lead.business_id == tenant.business_id)
        .options(selectinload(Lead.customer))
    )
    if lead is None:
        raise NotFound("Lead not found")
    if lead.status in CLOSED_LEAD_STATUSES:
        raise Conflict("This lead is closed", code="lead_closed")
    appointment = await booking.book_appointment(
        session,
        factory,
        business=business,
        settings=settings,
        lead=lead,
        customer=lead.customer,
        starts_at=payload.starts_at,
        source="owner",
        created_by=tenant.user.id,
        notes=payload.notes,
        enforce_availability=not payload.ignore_working_hours,
        auto_confirm=True,
    )
    return to_out(await _load(session, tenant.business_id, appointment.id))


@router.post(
    "/appointments/{appointment_id}/confirm", response_model=AppointmentOut, dependencies=CALENDAR
)
async def confirm_appointment(
    appointment_id: UUID, tenant: TenantDep, session: SessionDep, factory: FactoryDep
) -> AppointmentOut:
    """Approve a customer's requested time (when auto-confirm is off): creates the calendar event."""
    appointment = await _load(session, tenant.business_id, appointment_id)
    await booking.confirm_requested(session, factory, appointment)
    return to_out(await _load(session, tenant.business_id, appointment_id))


@router.post(
    "/appointments/{appointment_id}/reschedule",
    response_model=AppointmentOut,
    dependencies=CALENDAR,
)
async def reschedule_appointment(
    appointment_id: UUID,
    payload: RescheduleRequest,
    tenant: TenantDep,
    session: SessionDep,
    factory: FactoryDep,
) -> AppointmentOut:
    if payload.ignore_working_hours and tenant.role not in ADMIN_ROLES:
        raise Forbidden(
            "Only owners and admins can book outside working hours", code="insufficient_role"
        )
    appointment = await _load(session, tenant.business_id, appointment_id)
    _, settings = await _context(session, tenant.business_id)
    await booking.reschedule_appointment(
        session,
        factory,
        appointment,
        payload.starts_at,
        settings=settings,
        enforce_availability=not payload.ignore_working_hours,
    )
    return to_out(await _load(session, tenant.business_id, appointment_id))


@router.post("/appointments/{appointment_id}/cancel", response_model=AppointmentOut)
async def cancel_appointment(
    appointment_id: UUID,
    payload: CancelRequest,
    tenant: TenantDep,
    session: SessionDep,
    factory: FactoryDep,
) -> AppointmentOut:
    appointment = await _load(session, tenant.business_id, appointment_id)
    await booking.cancel_appointment(
        session,
        factory,
        appointment,
        reason=payload.reason,
        notify_customer=payload.notify_customer,
    )
    return to_out(await _load(session, tenant.business_id, appointment_id))
