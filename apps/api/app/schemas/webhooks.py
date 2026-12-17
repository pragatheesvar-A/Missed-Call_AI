from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, field_validator

from app.schemas.common import E164, OutModel

CallStatus = Literal["missed", "no_answer", "busy", "rejected", "answered", "completed"]
# Only these create/refresh a lead. "answered"/"completed" are acknowledged and ignored.
MISSED_CALL_STATUSES: frozenset[str] = frozenset({"missed", "no_answer", "busy", "rejected"})

MAX_CLOCK_SKEW = timedelta(minutes=5)
MAX_EVENT_AGE = timedelta(days=7)

CallId = Annotated[
    str, StringConstraints(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.:-]+$")
]


class MissedCallWebhook(BaseModel):
    """Payload sent by the (simulated) telephony provider.

    Unknown extra fields are ignored rather than rejected: providers add fields over time and a
    webhook receiver that starts failing on them would silently drop leads.
    """

    model_config = ConfigDict(str_strip_whitespace=True, extra="ignore")

    call_id: CallId
    business_id: UUID
    caller_phone: E164
    call_status: CallStatus
    timestamp: AwareDatetime
    duration: Annotated[int, Field(ge=0, le=86_400)]  # seconds

    @field_validator("timestamp")
    @classmethod
    def _plausible_time(cls, value: datetime) -> datetime:
        now = datetime.now(UTC)
        if value > now + MAX_CLOCK_SKEW:
            raise ValueError("timestamp is in the future")
        if value < now - MAX_EVENT_AGE:
            raise ValueError("timestamp is too old")
        return value

    @property
    def is_missed(self) -> bool:
        return self.call_status in MISSED_CALL_STATUSES


class MissedCallResult(OutModel):
    status: Literal["processed", "duplicate", "ignored"]
    call_id: str
    lead_id: UUID | None
    lead_created: bool
    conversation_id: UUID | None = None
