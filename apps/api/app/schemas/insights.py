from datetime import datetime
from typing import Literal
from uuid import UUID

from app.schemas.common import OutModel


class RevenueOut(OutModel):
    days: int
    currency: str
    average_job_value_paise: int | None  # None: not set, so no rupee figure is given
    missed_call_leads: int  # leads created from missed calls in the period
    booked: int
    completed: int
    estimated_paise: int | None  # (booked + completed) x job value; bookings can fall through
    confirmed_paise: int | None  # completed x job value


class Busiest(OutModel):
    weekday: int  # 0 = Monday
    day: str
    start_hour: int  # the window is start_hour .. start_hour + 2
    count: int


class MissedHoursOut(OutModel):
    days: int
    timezone: str
    total: int
    outside_hours: int | None  # None when the business has no working hours set
    grid: list[list[int]]  # 7 weekdays (Monday first) x 24 hours, in the business time zone
    busiest: Busiest | None
    suggestion: str | None


ActionKind = Literal["urgent", "needs_person", "approve_booking", "qualified_waiting", "gone_quiet"]


class ActionItem(OutModel):
    kind: ActionKind
    priority: int
    title: str
    detail: str
    since: datetime | None
    lead_id: UUID | None = None
    conversation_id: UUID | None = None
    appointment_id: UUID | None = None


class ActionsOut(OutModel):
    total: int  # how many need attention, before the list is cut to the top few
    items: list[ActionItem]


class PeakWindow(OutModel):
    start_hour: int  # local hour the three-hour window starts
    messages: int  # customer messages inside it


class Measured(OutModel):
    """Counted straight from the business records. No estimate and no model is involved."""

    missed_calls: int
    followed_up: int  # missed-call customers who were sent a first message
    replied: int  # missed-call customers who wrote back
    qualified: int  # missed-call leads the qualification rules mark qualified
    appointments: (
        int  # appointments created in the period (requested, pending, confirmed, completed)
    )
    open_hot_without_appointment: int  # open HOT leads with no live appointment right now
    top_service: str | None
    top_service_count: int
    peak_customer_window: PeakWindow | None
    avg_first_response_seconds: int | None


class Observation(OutModel):
    text: str
    basis: list[str]  # the measured fields this sentence is computed from


class BusinessSummary(OutModel):
    days: int
    timezone: str
    measured: Measured
    # A reading of the numbers by fixed rules: not a language model, never a source of numbers.
    interpretation: list[Observation]
    interpretation_source: str  # "rules"
