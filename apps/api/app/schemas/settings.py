from datetime import datetime
from typing import Annotated, Any, ClassVar

from pydantic import Field, StringConstraints, field_validator

from app.schemas.common import HHMM, ApiModel, NonNullableFieldsMixin, OutModel, Timezone

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


class TimeRange(ApiModel):
    start: str
    end: str

    @field_validator("start", "end")
    @classmethod
    def _hhmm(cls, value: str) -> str:
        if not HHMM.match(value):
            raise ValueError("Use 24-hour HH:MM")
        return value

    @field_validator("end")
    @classmethod
    def _ordered(cls, end: str, info: Any) -> str:
        start = info.data.get("start")
        if start is not None and end <= start:
            raise ValueError("end must be after start")
        return end


class ServiceItem(ApiModel):
    name: Annotated[str, StringConstraints(min_length=1, max_length=100)]
    description: Annotated[str, StringConstraints(max_length=500)] | None = None


class SettingsOut(OutModel):
    timezone: str
    language: str
    working_hours: dict[str, Any]
    services: list[dict[str, Any]]
    service_area: str | None
    ai_enabled: bool
    ai_persona: str | None
    appointment_duration_minutes: int
    auto_confirm_appointments: bool
    average_job_value_paise: int | None
    updated_at: datetime


class SettingsUpdate(NonNullableFieldsMixin):
    non_nullable: ClassVar[tuple[str, ...]] = (
        "timezone",
        "language",
        "working_hours",
        "services",
        "ai_enabled",
        "appointment_duration_minutes",
        "auto_confirm_appointments",
    )

    timezone: Timezone | None = None
    language: Annotated[str, StringConstraints(pattern=r"^[a-z]{2}(-[A-Z]{2})?$")] | None = None
    working_hours: dict[str, list[TimeRange]] | None = None
    services: Annotated[list[ServiceItem], Field(max_length=30)] | None = None
    service_area: Annotated[str, StringConstraints(max_length=1000)] | None = None
    ai_enabled: bool | None = None
    ai_persona: Annotated[str, StringConstraints(max_length=2000)] | None = None
    appointment_duration_minutes: Annotated[int, Field(ge=15, le=480)] | None = None
    auto_confirm_appointments: bool | None = None
    # nullable on purpose: null clears the estimate. Capped like the database check (₹10,00,000).
    average_job_value_paise: Annotated[int, Field(ge=0, le=100_000_000)] | None = None

    @field_validator("working_hours")
    @classmethod
    def _valid_days(
        cls, value: dict[str, list[TimeRange]] | None
    ) -> dict[str, list[TimeRange]] | None:
        if value is None:
            return value
        unknown = set(value) - set(DAYS)
        if unknown:
            raise ValueError(f"Unknown day keys: {sorted(unknown)}")
        for day, ranges in value.items():
            if len(ranges) > 4:
                raise ValueError(f"Too many ranges for {day}")
            ordered = sorted(ranges, key=lambda r: r.start)
            for a, b in zip(ordered, ordered[1:], strict=False):
                if b.start < a.end:
                    raise ValueError(f"Overlapping ranges on {day}")
        return value
