"""Development helpers. This router is only mounted when APP_ENV != production."""

import secrets
import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import ADMIN_TENANT, SessionDep, SettingsDep
from app.integrations.calendar.factory import CalendarProviderFactory, get_calendar_factory
from app.integrations.llm.base import LLMClient
from app.integrations.llm.factory import get_llm_client
from app.schemas.ai import ExtractedOut, SimulateInboundMessage, TurnOut
from app.schemas.common import E164, ApiModel
from app.schemas.conversations import ConversationOut, MessageOut
from app.schemas.leads import LeadOut
from app.schemas.webhooks import CallStatus, MissedCallResult, MissedCallWebhook
from app.services import conversations as conversation_svc
from app.services import leads as lead_svc
from app.services.ai.engine import handle_customer_message
from app.services.demo_data import seed_demo_data
from app.services.missed_calls import process_missed_call

router = APIRouter(prefix="/dev", tags=["dev"])


@router.post("/seed-demo-data")
async def seed(tenant: ADMIN_TENANT, session: SessionDep) -> dict[str, int]:
    return {"created_leads": await seed_demo_data(session, tenant.business_id)}


class SimulateMissedCall(ApiModel):
    caller_phone: E164 | None = None  # omit for a random fictional number
    call_status: CallStatus = "missed"


@router.post("/simulate-missed-call", response_model=MissedCallResult)
async def simulate_missed_call(
    payload: SimulateMissedCall, tenant: ADMIN_TENANT, session: SessionDep
) -> MissedCallResult:
    """Runs the same service the webhook uses, for the signed-in user's own business.

    Exists so the dashboard can trigger a missed call without the browser ever holding the webhook
    signing secret. To exercise the real HTTP endpoint use ``scripts/simulate_missed_call.py``.
    """
    event = MissedCallWebhook(
        call_id=f"sim_{uuid.uuid4().hex[:16]}",
        business_id=tenant.business_id,
        # 555-01xx numbers are reserved for fiction.
        caller_phone=payload.caller_phone or f"+1555010{secrets.randbelow(10_000):04d}",
        call_status=payload.call_status,
        timestamp=datetime.now(UTC),
        duration=0,
    )
    return await process_missed_call(session, event)


@router.post("/simulate-inbound-message", response_model=TurnOut)
async def simulate_inbound_message(
    payload: SimulateInboundMessage,
    tenant: ADMIN_TENANT,
    session: SessionDep,
    settings: SettingsDep,
    llm: Annotated[LLMClient, Depends(get_llm_client)],
    calendar: Annotated[CalendarProviderFactory, Depends(get_calendar_factory)],
) -> TurnOut:
    """Plays the customer: runs the same engine a real WhatsApp message will use (Phase 6/7).

    Answers 503 ``ai_not_configured`` when ANTHROPIC_API_KEY is not set on the server.
    """
    result = await handle_customer_message(
        session,
        llm,
        settings,
        business_id=tenant.business_id,
        conversation_id=payload.conversation_id,
        text=payload.text,
        calendar_factory=calendar,
    )
    customer_out = MessageOut.model_validate(result.customer_message)
    assistant_out = (
        MessageOut.model_validate(result.assistant_message) if result.assistant_message else None
    )
    extra_out = [MessageOut.model_validate(m) for m in result.extra_messages]
    extracted = None
    if result.extracted is not None:
        extracted = ExtractedOut(**result.extracted.model_dump(mode="json"))
    changes = {k: str(v) for k, v in result.changes.items()}
    missing, violations = result.missing, result.violations
    needs_human, handoff_reason, handled_by = (
        result.needs_human,
        result.handoff_reason,
        result.handled_by,
    )
    lead_id, conversation_id = result.lead.id, result.conversation.id

    session.expire_all()  # re-read with eager loads so the response models can be built
    # Conversation first: its eager load re-reads the Lead, so the lead (with its own eager loads) goes last.
    conversation = await conversation_svc.get_conversation(
        session, tenant.business_id, conversation_id
    )
    lead = await lead_svc.get_lead(session, tenant.business_id, lead_id)
    return TurnOut(
        handled_by=handled_by,
        customer_message=customer_out,
        assistant_message=assistant_out,
        extra_messages=extra_out,
        lead=LeadOut.model_validate(lead),
        conversation=ConversationOut.model_validate(conversation),
        missing_fields=missing,
        changes=changes,
        extracted=extracted,
        guardrail_violations=violations,
        needs_human=needs_human,
        handoff_reason=handoff_reason,
    )
