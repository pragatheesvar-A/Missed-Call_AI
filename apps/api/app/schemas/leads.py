from datetime import date, datetime
from typing import Annotated, ClassVar
from uuid import UUID

from pydantic import StringConstraints, computed_field

from app.domain import LeadStatus
from app.schemas.common import NonNullableFieldsMixin, OutModel
from app.services.priority import describe


class CustomerOut(OutModel):
    id: UUID
    phone: str
    name: str | None


class ReasonOut(OutModel):
    code: str
    kind: str
    text: str
    points: int = 0
    max: int = 0


class LeadOut(OutModel):
    id: UUID
    status: str
    source: str
    customer: CustomerOut
    customer_name: str | None
    service_type: str | None
    location: str | None
    preferred_date: date | None
    preferred_time: str | None
    qualification_status: str
    qualification_score: int | None
    urgency: str | None
    customer_intent: str | None
    qualification_state: str
    qualification_reasons: list[ReasonOut]
    qualification_evaluated_at: datetime | None
    ai_summary: str | None
    assigned_to: UUID | None
    conversation_id: UUID | None = None
    source_call_id: str | None
    missed_call_at: datetime | None
    first_response_at: datetime | None
    qualified_at: datetime | None
    closed_at: datetime | None
    created_at: datetime
    updated_at: datetime

    # Derived from the validated score, urgency and stage (app/services/priority.py); never stored
    # and never writable, so nothing (including the model) can set a priority directly.
    @computed_field  # type: ignore[prop-decorator]
    @property
    def priority(self) -> str | None:
        return describe(
            self.status, self.urgency, self.qualification_score, self.qualification_state
        ).level

    @computed_field  # type: ignore[prop-decorator]
    @property
    def recommended_action(self) -> str | None:
        return describe(
            self.status, self.urgency, self.qualification_score, self.qualification_state
        ).action

    @computed_field  # type: ignore[prop-decorator]
    @property
    def priority_reason(self) -> str:
        return describe(
            self.status, self.urgency, self.qualification_score, self.qualification_state
        ).reason


class LeadUpdate(NonNullableFieldsMixin):
    non_nullable: ClassVar[tuple[str, ...]] = ("status",)

    status: LeadStatus | None = None
    assigned_to: UUID | None = None
    customer_name: Annotated[str, StringConstraints(max_length=200)] | None = None
    service_type: Annotated[str, StringConstraints(max_length=200)] | None = None
    location: Annotated[str, StringConstraints(max_length=500)] | None = None
    preferred_date: date | None = None
    preferred_time: Annotated[str, StringConstraints(max_length=100)] | None = None
