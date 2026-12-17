"""Read-only response shapes for the AI Voice dashboard (Phase I).

Every field here is either a column already on Call/Lead/Customer/BusinessSettings/Business, or a
value already computed by app.services.voice.analytics.call_summary (Phase H) - nothing invented,
nothing stored anywhere new. Reuses app.schemas.conversations.MessageOut for the transcript rather
than defining a second message shape.
"""

from datetime import datetime
from uuid import UUID

from app.schemas.common import OutModel
from app.schemas.conversations import MessageOut


class VoiceCallOut(OutModel):
    id: UUID
    lead_id: UUID | None
    conversation_id: UUID | None
    customer_name: str | None
    phone: str | None
    status: str  # a VoiceCallStatus value (ringing/in_progress/completed/.../transferred)
    direction: str
    duration_seconds: int
    intent: str | None  # Lead.customer_intent
    lead_status: str | None
    qualification_status: str | None
    appointment_outcome: str | None
    ai_outcome: str | None
    human_transfer: bool
    started_at: datetime
    ended_at: datetime | None


class VoiceCallDetailOut(VoiceCallOut):
    location: str | None
    preferred_date: str | None
    preferred_time: str | None
    urgency: str | None
    customer_turns: int
    ai_turns: int
    messages: list[MessageOut]


class VoiceStatusOut(OutModel):
    configured: bool  # an active voice-capable number is registered
    ai_enabled: bool  # the one, existing AI toggle (Settings.ai_enabled) - shared with chat
    owner_phone_set: bool  # Business.owner_phone: required for a real human-transfer attempt
    active: bool  # configured AND ai_enabled - never true unless the backend confirms both
    reason: str | None  # why it is not active, when it is not


class VoiceOutcomeCounts(OutModel):
    qualified: int = 0
    not_qualified: int = 0
    human_handoff: int = 0
    appointment: int = 0
    follow_up_required: int = 0


class VoiceCallsPerDay(OutModel):
    day: str  # ISO date
    count: int


class VoiceAnalyticsOut(OutModel):
    days: int
    total_calls: int
    completed_calls: int
    failed_calls: int
    human_transfers: int
    qualified_leads: int
    appointments: int
    avg_duration_seconds: float | None
    calls_per_day: list[VoiceCallsPerDay]
    outcomes: VoiceOutcomeCounts
