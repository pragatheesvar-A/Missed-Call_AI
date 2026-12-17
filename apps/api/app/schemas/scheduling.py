from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, StringConstraints

from app.schemas.common import ApiModel, OutModel

AppointmentStatus = Literal[
    "requested", "pending", "confirmed", "failed", "cancelled", "completed", "no_show"
]


class AppointmentOut(OutModel):
    id: UUID
    lead_id: UUID
    customer_name: str | None
    customer_phone: str
    service_type: str | None
    address: str | None
    starts_at: datetime
    ends_at: datetime
    timezone: str  # the business time zone the times should be shown in
    status: AppointmentStatus
    source: str
    notes: str | None
    cancelled_reason: str | None
    calendar_synced: bool  # true only when the calendar has confirmed the event
    calendar_error: str | None
    rescheduled_count: int
    confirmed_at: datetime | None
    cancelled_at: datetime | None
    created_at: datetime


class AppointmentCreate(ApiModel):
    lead_id: UUID
    starts_at: AwareDatetime
    notes: Annotated[str, StringConstraints(max_length=2000)] | None = None
    ignore_working_hours: bool = False  # owner override; still may not collide with anything


class RescheduleRequest(ApiModel):
    starts_at: AwareDatetime
    ignore_working_hours: bool = False


class CancelRequest(ApiModel):
    reason: Annotated[str, StringConstraints(max_length=1000)] | None = None
    notify_customer: bool = True


class SlotOut(OutModel):
    start: datetime
    end: datetime
    label: str  # e.g. "Tue 24 Sep, 10:00" in the business time zone


class AvailabilityOut(OutModel):
    timezone: str
    duration_minutes: int
    slots: list[SlotOut]


class CalendarStatusOut(OutModel):
    connected: bool
    provider: str | None
    account_email: str | None
    calendar_id: str | None
    status: str | None  # active | revoked | error
    connection_state: Literal[
        "not_connected", "connecting", "connected", "error", "reconnect_required"
    ]
    last_error: str | None
    google_configured: bool  # server has Google client credentials + encryption key
    mock_available: bool  # development mock calendar can be connected
    configured_provider: str  # CALENDAR_PROVIDER


class CalendarTestOut(OutModel):
    ok: bool
    calendar_id: str
    account_email: str | None


class ConnectUrlOut(OutModel):
    url: str
