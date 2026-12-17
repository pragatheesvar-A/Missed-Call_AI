from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import StringConstraints

from app.schemas.common import ApiModel, OutModel

ProviderName = Literal["exotel", "mock"]


class TelephonyNumberIn(ApiModel):
    # Any way the number is usually written ("080 4123 4567", "+91 80 4123 4567"): it is normalised.
    phone: Annotated[str, StringConstraints(min_length=5, max_length=40)]
    provider: ProviderName = "exotel"
    label: Annotated[str, StringConstraints(max_length=100)] | None = None


class TelephonyNumberOut(OutModel):
    id: UUID
    phone: str
    provider: str
    label: str | None
    status: str


class ConsentIn(ApiModel):
    # How callers are told about (and agree to) an automatic WhatsApp message, in the owner's words.
    basis: Annotated[str, StringConstraints(min_length=10, max_length=500)]


class ConsentOut(OutModel):
    confirmed: bool
    confirmed_at: datetime | None
    basis: str | None


class ProviderStatusOut(OutModel):
    name: str
    configured: bool  # the server has what it needs to accept this provider's webhooks
    webhook_path: (
        str  # append ?token=<EXOTEL_WEBHOOK_TOKEN>; the token is never returned by the API
    )
    ip_allowlist: bool
    api_verification: bool


class TelephonyStatusOut(OutModel):
    providers: list[ProviderStatusOut]
    numbers: list[TelephonyNumberOut]
    consent: ConsentOut
    default_region: str
    messaging_enabled: bool  # WhatsApp sending is on (otherwise follow-ups stay inside the app)


class CallOut(OutModel):
    id: UUID
    provider: str
    direction: str
    from_phone: str | None
    to_phone: str | None
    status: str
    raw_status: str | None
    is_missed: bool
    duration_seconds: int | None
    lead_id: UUID | None
    followup_status: str | None
    created_at: datetime
