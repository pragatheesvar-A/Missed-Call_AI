"""Appointment lifecycle: book, confirm, reschedule, cancel.

THE RULE: an appointment is never described to a customer as booked, and its status never becomes
``confirmed``, until the calendar provider has confirmed the event. The order is always

    1. insert the appointment as ``pending`` (or ``requested``) and COMMIT   -> the slot is held
    2. re-check the calendar right now                                        -> catches new events
    3. create the calendar event                                              -> the external truth
    4. only on success: status ``confirmed`` + customer message

Any failure after step 1 marks the appointment ``failed`` (slot released) and tells nobody that
anything was booked. Double bookings are impossible: the database has an exclusion constraint on
overlapping active appointments, so two racing requests cannot both pass step 1.
"""

import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, NotFound
from app.db.models import (
    Appointment,
    Business,
    BusinessSettings,
    CalendarConnection,
    Customer,
    Lead,
    Message,
)
from app.db.models.scheduling import ACTIVE_APPOINTMENT_STATUSES
from app.integrations.calendar.base import CalendarError, CalendarProvider
from app.integrations.calendar.factory import CalendarProviderFactory, persist_rotated_refresh
from app.services.qualification_service import requalify_lead
from app.services.scheduling import messages
from app.services.scheduling.availability import busy_intervals, find_slots, zone

logger = logging.getLogger(__name__)


class SlotUnavailable(AppError):
    def __init__(self, message: str = "That time is no longer available") -> None:
        super().__init__(409, "slot_unavailable", message)


class AlreadyBooked(AppError):
    def __init__(self) -> None:
        super().__init__(409, "already_booked", "This lead already has an active appointment")


class CalendarNotConnected(AppError):
    def __init__(self) -> None:
        super().__init__(
            409, "calendar_not_connected", "Connect a calendar before booking appointments"
        )


class CalendarUnavailable(AppError):
    def __init__(self, kind: str) -> None:
        super().__init__(
            502, "calendar_unavailable", "The calendar could not be reached; nothing was booked"
        )
        self.kind = kind


class InvalidAppointmentState(AppError):
    def __init__(self, status: str) -> None:
        super().__init__(409, "invalid_state", f"This appointment is {status}")


class OutsideBookingWindow(AppError):
    def __init__(self, message: str) -> None:
        super().__init__(422, "outside_booking_window", message)


# ---------------------------------------------------------------------------------------------


async def get_connection(session: AsyncSession, business_id: UUID) -> CalendarConnection | None:
    connection: CalendarConnection | None = await session.scalar(
        select(CalendarConnection).where(
            CalendarConnection.business_id == business_id, CalendarConnection.status == "active"
        )
    )
    return connection


def _provider(factory: CalendarProviderFactory, connection: CalendarConnection) -> CalendarProvider:
    try:
        return factory(connection)
    except CalendarError as exc:
        raise CalendarUnavailable(exc.kind) from exc


async def _mark_failed(
    session: AsyncSession,
    appointment: Appointment,
    connection: CalendarConnection | None,
    error: CalendarError | str,
) -> None:
    kind = error.kind if isinstance(error, CalendarError) else error
    appointment.status = "failed"
    appointment.calendar_error = kind[:200]
    if connection is not None and isinstance(error, CalendarError) and error.kind == "auth_revoked":
        connection.status = "revoked"
        connection.last_error = "Calendar access was revoked. Reconnect the calendar."
    await session.commit()
    logger.warning(
        "appointment_failed", extra={"appointment_id": str(appointment.id), "kind": kind}
    )


def _describe(lead: Lead, customer: Customer, business: Business) -> tuple[str, str]:
    who = lead.customer_name or customer.name or "Customer"
    summary = f"{lead.service_type or 'Service visit'} - {who}"
    description = (
        f"Booked via {business.name} missed-call assistant.\n"
        f"Customer: {who}\nPhone: {customer.phone}\n"
        f"Service: {lead.service_type or '-'}\nAddress: {lead.location or '-'}\n"
        f"Lead: {lead.id}"
    )
    return summary, description


async def _create_in_calendar(
    session: AsyncSession,
    factory: CalendarProviderFactory,
    connection: CalendarConnection,
    appointment: Appointment,
    lead: Lead,
    customer: Customer,
    business: Business,
    notify: bool = True,
    tz_name: str = "UTC",
) -> None:
    """Steps 2-4. Leaves the appointment ``confirmed`` or ``failed``; raises on failure."""
    provider = _provider(factory, connection)
    try:
        # Step 2: the calendar may have changed since availability was computed.
        clash = await provider.list_busy(
            calendar_id=connection.calendar_id,
            start=appointment.starts_at,
            end=appointment.ends_at,
            tz=appointment.timezone,
        )
        persist_rotated_refresh(connection, provider)
        own_event = appointment.google_event_id or appointment.id.hex
        if any(interval.event_id != own_event for interval in clash):
            await _mark_failed(session, appointment, connection, "calendar_conflict")
            raise SlotUnavailable()
        summary, description = _describe(lead, customer, business)
        # Step 3: the event id is the appointment id, so a retry can never duplicate the event.
        event = await provider.create_event(
            calendar_id=connection.calendar_id,
            event_id=appointment.id.hex,
            summary=summary,
            description=description,
            location=lead.location,
            start=appointment.starts_at,
            end=appointment.ends_at,
            timezone=appointment.timezone,
        )
        persist_rotated_refresh(connection, provider)
    except CalendarError as exc:
        await _mark_failed(session, appointment, connection, exc)
        raise CalendarUnavailable(exc.kind) from exc
    except AppError:
        raise  # SlotUnavailable and friends are already handled state, not adapter faults
    except Exception as exc:
        # An unexpected adapter fault: never leave the appointment 'pending', never report it booked.
        await _mark_failed(session, appointment, connection, "unexpected_error")
        logger.error(
            "calendar_unexpected_error",
            extra={"type": type(exc).__name__, "appointment_id": str(appointment.id)},
        )
        raise CalendarUnavailable("unexpected_error") from exc

    # Step 4: the calendar has confirmed.
    now = datetime.now(UTC)
    appointment.status = "confirmed"
    appointment.google_event_id = event.id
    appointment.calendar_connection_id = connection.id
    appointment.confirmed_at = now
    appointment.calendar_error = None
    if lead.status not in ("booked",):
        lead.status = "booked"
    await session.flush()
    await requalify_lead(session, appointment.business_id, lead.id, sync_status=False)
    if notify:  # only ever reached after the calendar confirmed the event
        await messages.notify_customer(
            session,
            appointment,
            "confirmed",
            messages.confirmed(appointment.starts_at, zone(appointment.timezone), business.name),
        )
    await session.commit()
    logger.info(
        "appointment_confirmed",
        extra={"appointment_id": str(appointment.id), "business_id": str(appointment.business_id)},
    )


async def book_appointment(
    session: AsyncSession,
    factory: CalendarProviderFactory,
    *,
    business: Business,
    settings: BusinessSettings,
    lead: Lead,
    customer: Customer,
    starts_at: datetime,
    source: str,
    created_by: UUID | None = None,
    notes: str | None = None,
    enforce_availability: bool = True,
    auto_confirm: bool | None = None,
    notify_customer: bool = True,
    now: datetime | None = None,
) -> Appointment:
    """Book ``starts_at`` for a lead. Commits (twice): once to hold the slot, once with the result."""
    now = now or datetime.now(UTC)
    connection = await get_connection(session, business.id)
    if connection is None:
        raise CalendarNotConnected()
    starts_at = starts_at.astimezone(UTC)
    ends_at = starts_at + timedelta(minutes=settings.appointment_duration_minutes)
    tz = zone(settings.timezone)
    auto = settings.auto_confirm_appointments if auto_confirm is None else auto_confirm

    if starts_at <= now:
        raise OutsideBookingWindow("Appointments must be in the future")
    provider = _provider(factory, connection)
    if enforce_availability:
        try:
            offered = await find_slots(
                session,
                provider,
                connection,
                settings,
                business.id,
                only_date=starts_at.astimezone(tz).date(),
                max_slots=None,
                now=now,
            )
        except CalendarError as exc:
            raise CalendarUnavailable(exc.kind) from exc
        if starts_at not in {s.start for s in offered}:
            raise SlotUnavailable()
    else:  # owner override of working hours still may not collide with anything
        try:
            busy = await busy_intervals(
                session,
                provider,
                connection,
                business.id,
                start=starts_at,
                end=ends_at,
                tz=settings.timezone,
            )
        except CalendarError as exc:
            raise CalendarUnavailable(exc.kind) from exc
        if busy:
            raise SlotUnavailable()

    appointment = Appointment(
        business_id=business.id,
        lead_id=lead.id,
        customer_id=customer.id,
        service_type=lead.service_type,
        address=lead.location,
        starts_at=starts_at,
        ends_at=ends_at,
        status="pending" if auto else "requested",
        source=source,
        notes=notes,
        created_by=created_by,
        timezone=tz.key,
    )
    try:
        # A SAVEPOINT: if the database refuses the overlap, only this insert is undone. The caller's
        # own pending work (e.g. the customer's stored message in a chat turn) is untouched.
        async with session.begin_nested():
            session.add(appointment)
            await session.flush()
    except IntegrityError as exc:
        text = str(exc.orig)
        if "appointments_no_overlap" in text:
            raise SlotUnavailable() from exc
        if "appointments_one_active_per_lead" in text:
            raise AlreadyBooked() from exc
        raise
    except DBAPIError as exc:
        # Two bookings racing for overlapping times can make PostgreSQL abort one as a deadlock
        # victim (SQLSTATE 40P01). To the customer that is simply "someone else got the slot".
        if "deadlock detected" in str(exc.orig).lower():
            raise SlotUnavailable() from exc
        raise
    await session.commit()  # step 1: the slot is now held, atomically
    if not auto:
        logger.info("appointment_requested", extra={"appointment_id": str(appointment.id)})
        return appointment
    await _create_in_calendar(
        session, factory, connection, appointment, lead, customer, business, notify=notify_customer
    )
    return appointment


async def confirm_requested(
    session: AsyncSession, factory: CalendarProviderFactory, appointment: Appointment
) -> Appointment:
    """Owner approves a customer's request: create the calendar event, then confirm."""
    if appointment.status != "requested":
        raise InvalidAppointmentState(appointment.status)
    connection = await get_connection(session, appointment.business_id)
    if connection is None:
        raise CalendarNotConnected()
    business = await session.get(Business, appointment.business_id)
    lead = await session.get(Lead, appointment.lead_id)
    customer = await session.get(Customer, appointment.customer_id)
    if business is None or lead is None or customer is None:
        raise NotFound("Appointment not found")
    appointment.status = "pending"
    await session.commit()
    await _create_in_calendar(session, factory, connection, appointment, lead, customer, business)
    return appointment


async def reschedule_appointment(
    session: AsyncSession,
    factory: CalendarProviderFactory,
    appointment: Appointment,
    new_start: datetime,
    *,
    settings: BusinessSettings,
    enforce_availability: bool = True,
    now: datetime | None = None,
) -> Appointment:
    """Move an active appointment. The calendar is updated first; the database only changes if
    the calendar accepted the move (otherwise nothing changed anywhere)."""
    now = now or datetime.now(UTC)
    if appointment.status not in ("requested", "confirmed"):
        raise InvalidAppointmentState(appointment.status)
    connection = await get_connection(session, appointment.business_id)
    if connection is None:
        raise CalendarNotConnected()
    new_start = new_start.astimezone(UTC)
    new_end = new_start + timedelta(minutes=settings.appointment_duration_minutes)
    tz = zone(settings.timezone)
    if new_start <= now:
        raise OutsideBookingWindow("Appointments must be in the future")
    provider = _provider(factory, connection)
    try:
        if enforce_availability:
            offered = await find_slots(
                session,
                provider,
                connection,
                settings,
                appointment.business_id,
                only_date=new_start.astimezone(tz).date(),
                max_slots=None,
                now=now,
                exclude=appointment,
            )
            if new_start not in {s.start for s in offered}:
                raise SlotUnavailable()
        else:
            busy = await busy_intervals(
                session,
                provider,
                connection,
                appointment.business_id,
                start=new_start,
                end=new_end,
                tz=settings.timezone,
                exclude=appointment,
            )
            if busy:
                raise SlotUnavailable()
    except CalendarError as exc:
        raise CalendarUnavailable(exc.kind) from exc

    old = (appointment.starts_at, appointment.ends_at, appointment.timezone)
    appointment.starts_at, appointment.ends_at, appointment.timezone = new_start, new_end, tz.key
    appointment.rescheduled_count += 1
    try:
        await session.flush()  # the exclusion constraint checks other appointments here
    except IntegrityError as exc:
        await session.rollback()
        raise SlotUnavailable() from exc

    if appointment.status == "confirmed" and appointment.google_event_id:
        try:
            await provider.update_event(
                calendar_id=connection.calendar_id,
                event_id=appointment.google_event_id,
                start=new_start,
                end=new_end,
                timezone=tz.key,
            )
            persist_rotated_refresh(connection, provider)
        except CalendarError as exc:
            if exc.kind == "not_found":
                await _recreate_calendar_event(
                    session, provider, connection, appointment, new_start, new_end, tz.key
                )
            else:
                await session.rollback()  # the calendar kept the old time, so must we
                if exc.kind == "auth_revoked":
                    connection.status = "revoked"
                    connection.last_error = "Calendar access was revoked. Reconnect the calendar."
                    await session.commit()
                raise CalendarUnavailable(exc.kind) from exc
        try:
            await messages.notify_customer(
                session, appointment, "rescheduled", messages.rescheduled(new_start, tz)
            )
            await session.commit()
        except Exception:
            # Calendar moved but we could not record it: put the calendar back, then fail loudly.
            await session.rollback()
            try:
                await provider.update_event(
                    calendar_id=connection.calendar_id,
                    event_id=appointment.google_event_id,
                    start=old[0],
                    end=old[1],
                    timezone=old[2],
                )
            except CalendarError:
                logger.error(
                    "reschedule_revert_failed", extra={"appointment_id": str(appointment.id)}
                )
            raise
    else:
        await messages.notify_customer(
            session,
            appointment,
            "rescheduled",
            f"Thanks! I've noted the new time {messages._when(new_start, tz)} and asked the team to confirm it. It is not booked until they do.",
        )
        await session.commit()
    logger.info("appointment_rescheduled", extra={"appointment_id": str(appointment.id)})
    return appointment


async def cancel_appointment(
    session: AsyncSession,
    factory: CalendarProviderFactory,
    appointment: Appointment,
    *,
    reason: str | None = None,
    notify_customer: bool = True,
) -> Appointment:
    """Cancel. For a confirmed appointment the calendar event is deleted FIRST; if that fails the
    appointment stays confirmed (we never claim a cancellation the calendar has not done)."""
    if appointment.status not in ACTIVE_APPOINTMENT_STATUSES:
        raise InvalidAppointmentState(appointment.status)
    connection = (
        await session.get(CalendarConnection, appointment.calendar_connection_id)
        if appointment.calendar_connection_id
        else None
    )
    if appointment.google_event_id:
        if connection is None:
            connection = await get_connection(session, appointment.business_id)
        if connection is None:
            raise CalendarNotConnected()
        provider = _provider(factory, connection)
        try:
            await provider.delete_event(
                calendar_id=connection.calendar_id, event_id=appointment.google_event_id
            )
            persist_rotated_refresh(connection, provider)
        except CalendarError as exc:
            if exc.kind == "auth_revoked":
                connection.status = "revoked"
                connection.last_error = "Calendar access was revoked. Reconnect the calendar."
                await session.commit()
            raise CalendarUnavailable(exc.kind) from exc

    tz = zone(appointment.timezone)
    appointment.status = "cancelled"
    appointment.cancelled_at = datetime.now(UTC)
    appointment.cancelled_reason = reason[:1000] if reason else None
    lead = await session.get(Lead, appointment.lead_id)
    if lead is not None and lead.status == "booked":
        lead.status = "engaged"  # no longer booked; the rules decide whether it is qualified again
        await session.flush()
        await requalify_lead(session, appointment.business_id, lead.id, sync_status=True)
    if notify_customer:
        await messages.notify_customer(
            session, appointment, "cancelled", messages.cancelled(appointment.starts_at, tz)
        )
    await session.commit()
    logger.info("appointment_cancelled", extra={"appointment_id": str(appointment.id)})
    return appointment


async def release_appointments_for_lead(
    session: AsyncSession,
    factory: CalendarProviderFactory | None,
    lead: Lead,
    *,
    reason: str,
) -> tuple[list[Appointment], list[Appointment]]:
    """A lead that will never be visited (lost, unresponsive, spam) must not keep a slot reserved.

    Cancels each active appointment through :func:`cancel_appointment`, so the calendar event is deleted
    FIRST. Returns ``(released, stuck)``: ``stuck`` are appointments the calendar could not cancel right
    now; they stay active (we never claim a cancellation the calendar has not done) and the caller must
    tell a person. Never raises for an individual appointment."""
    active = list(
        (
            await session.scalars(
                select(Appointment).where(
                    Appointment.lead_id == lead.id,
                    Appointment.status.in_(ACTIVE_APPOINTMENT_STATUSES),
                )
            )
        ).all()
    )
    released: list[Appointment] = []
    stuck: list[Appointment] = []
    for appointment in active:
        try:
            if factory is None and appointment.google_event_id:
                raise CalendarUnavailable(
                    "no_calendar_factory"
                )  # cannot reach the event to delete it
            await cancel_appointment(
                session,
                factory,  # type: ignore[arg-type]  # only used when there is an event to delete
                appointment,
                reason=reason,
                notify_customer=False,
            )
            released.append(appointment)
        except AppError as exc:
            logger.warning(
                "appointment_release_failed",
                extra={"appointment_id": str(appointment.id), "code": exc.code},
            )
            stuck.append(appointment)
    return released, stuck


async def notify_released(session: AsyncSession, released: list[Appointment]) -> list[Message]:
    """Tell the customer, once, that their appointment was cancelled (after the assistant's own reply)."""
    sent: list[Message] = []
    for appointment in released:
        message = await messages.notify_customer(
            session,
            appointment,
            "cancelled",
            messages.cancelled(appointment.starts_at, zone(appointment.timezone)),
        )
        if message is not None:
            sent.append(message)
    return sent


async def get_appointment(
    session: AsyncSession, business_id: UUID, appointment_id: UUID
) -> Appointment:
    appointment = await session.scalar(
        select(Appointment)
        .where(Appointment.id == appointment_id, Appointment.business_id == business_id)
        .execution_options(populate_existing=True)
    )
    if appointment is None:
        raise NotFound("Appointment not found")
    return appointment


def as_dict(appointment: Appointment) -> dict[str, Any]:
    return {"id": str(appointment.id), "status": appointment.status}


async def _recreate_calendar_event(
    session: AsyncSession,
    provider: CalendarProvider,
    connection: CalendarConnection,
    appointment: Appointment,
    start: datetime,
    end: datetime,
    timezone: str,
) -> None:
    """The Google event was deleted out of band: create it again so both systems match."""
    lead = await session.get(Lead, appointment.lead_id)
    customer = await session.get(Customer, appointment.customer_id)
    business = await session.get(Business, appointment.business_id)
    if lead is None or customer is None or business is None:
        await session.rollback()
        raise CalendarUnavailable("not_found")
    summary, description = _describe(lead, customer, business)
    try:
        event = await provider.create_event(
            calendar_id=connection.calendar_id,
            event_id=appointment.id.hex,
            summary=summary,
            description=description,
            location=lead.location,
            start=start,
            end=end,
            timezone=timezone,
        )
        persist_rotated_refresh(connection, provider)
    except CalendarError as exc:
        await session.rollback()
        if exc.kind == "auth_revoked":
            connection.status = "revoked"
            connection.last_error = "Calendar access was revoked. Reconnect the calendar."
            await session.commit()
        raise CalendarUnavailable(exc.kind) from exc
    appointment.google_event_id = event.id
