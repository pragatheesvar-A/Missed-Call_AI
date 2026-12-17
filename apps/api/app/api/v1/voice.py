"""AI Voice dashboard endpoints (Phase I). Read-only; every value is reused from the existing
Call/Lead/Customer/Message tables or app.services.voice.analytics/dashboard (Phases H/I) - nothing
computed here decides anything new, and nothing is exposed that is not backend-confirmed."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from app.api.deps import SessionDep, TenantDep
from app.db.models import Call, Lead
from app.schemas.common import Page
from app.schemas.conversations import MessageOut
from app.schemas.voice import (
    VoiceAnalyticsOut,
    VoiceCallDetailOut,
    VoiceCallOut,
    VoiceStatusOut,
)
from app.services.voice import dashboard as svc
from app.services.voice.analytics import VoiceCallSummary, call_summary

router = APIRouter(prefix="/voice", tags=["voice"])


def _base_fields(
    call: Call, name: str | None, phone: str | None, lead: Lead | None, summary: VoiceCallSummary
) -> dict[str, object]:
    return {
        "id": call.id,
        "lead_id": call.lead_id,
        "conversation_id": summary.conversation_id,
        "customer_name": name,
        "phone": phone,
        "status": call.status,
        "direction": call.direction,
        "duration_seconds": call.duration_seconds or 0,
        "intent": lead.customer_intent if lead else None,
        "lead_status": lead.status if lead else None,
        "qualification_status": lead.qualification_status if lead else None,
        "appointment_outcome": summary.appointment_outcome,
        "ai_outcome": summary.ai_outcome,
        "human_transfer": summary.human_transfer,
        "started_at": call.first_event_at,
        "ended_at": summary.ended_at,
    }


async def _row_out(session: SessionDep, business_id: UUID, call: Call) -> VoiceCallOut:
    name, phone = await svc.customer_for(session, call)
    lead = await session.get(Lead, call.lead_id) if call.lead_id else None
    summary = await call_summary(session, business_id, call.id)
    return VoiceCallOut(**_base_fields(call, name, phone, lead, summary))


@router.get("/calls", response_model=Page[VoiceCallOut])
async def list_voice_calls(
    tenant: TenantDep,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[VoiceCallOut]:
    calls, total = await svc.list_calls(session, tenant.business_id, limit=limit, offset=offset)
    items = [await _row_out(session, tenant.business_id, call) for call in calls]
    return Page[VoiceCallOut](items=items, total=total, limit=limit, offset=offset)


@router.get("/calls/{call_id}", response_model=VoiceCallDetailOut)
async def get_voice_call(
    call_id: UUID, tenant: TenantDep, session: SessionDep
) -> VoiceCallDetailOut:
    call, summary = await svc.call_row_and_summary(session, tenant.business_id, call_id)

    async def _get_lead() -> Lead | None:
        return await session.get(Lead, call.lead_id) if call.lead_id else None

    lead = await _get_lead()
    name, phone = await svc.customer_for(session, call)
    messages = await svc.transcript(session, summary.conversation_id)
    return VoiceCallDetailOut(
        **_base_fields(call, name, phone, lead, summary),
        location=lead.location if lead else None,
        preferred_date=lead.preferred_date.isoformat() if lead and lead.preferred_date else None,
        preferred_time=lead.preferred_time if lead else None,
        urgency=lead.urgency if lead else None,
        customer_turns=summary.customer_turns,
        ai_turns=summary.ai_turns,
        messages=[MessageOut.model_validate(m) for m in messages],
    )


@router.get("/status", response_model=VoiceStatusOut)
async def get_voice_status(tenant: TenantDep, session: SessionDep) -> VoiceStatusOut:
    return VoiceStatusOut(**await svc.voice_status(session, tenant.business_id))


@router.get("/analytics", response_model=VoiceAnalyticsOut)
async def get_voice_analytics(
    tenant: TenantDep,
    session: SessionDep,
    days: Annotated[int, Query(ge=1, le=90)] = 30,
) -> VoiceAnalyticsOut:
    return VoiceAnalyticsOut(**await svc.analytics(session, tenant.business_id, days=days))
