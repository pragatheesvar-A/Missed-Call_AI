"""The customer conversation engine: one call per inbound customer message.

Pipeline (each step is a separate, testable unit):

  1. lock the conversation (turns are serialised) and store the customer's message
  2. short-circuit without calling the model: human has taken over / lead closed / turn cap
  3. keyword safety nets on the customer's text (emergency, "I want a person")
  4. build the prompt from *authoritative* state and call Claude for a structured turn
  5. validate the JSON, then check the reply against the guardrails (one corrective retry)
  6. apply the safety nets to the result and merge the structured facts into the lead
  7. store the assistant's reply and the new conversation state, in one transaction

The model can only propose. Anything it returns passes through validation, guardrails and
:mod:`app.services.ai.state` before it can touch the database, and a failure at any point degrades
to a safe canned reply plus a human handoff - a customer is never left without an answer and their
message is never lost.
"""

import json
import logging
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.billing.plans import Feature, Metric
from app.core.config import Settings
from app.core.errors import AppError, NotFound
from app.db.models import Appointment, Business, BusinessSettings, Conversation, Lead, Message
from app.db.models.scheduling import ACTIVE_APPOINTMENT_STATUSES
from app.domain import CLOSED_LEAD_STATUSES, RELEASING_LEAD_STATUSES
from app.integrations.calendar.factory import CalendarProviderFactory
from app.integrations.llm.base import ChatMessage, LLMClient, LLMError
from app.services import qualification as qual
from app.services.ai import templates
from app.services.ai.guardrails import check_reply
from app.services.ai.prompts import build_system_blocks, services_for
from app.services.ai.safety import emergency_signals, explicit_human_request
from app.services.ai.schemas import TURN_JSON_SCHEMA, AssistantTurn, LeadInfo, clean_text
from app.services.ai.state import apply_lead_info, known_fields, missing_fields
from app.services.billing import usage
from app.services.billing.entitlements import check_quota, get_access
from app.services.messaging.outbound import delivery_fields
from app.services.notifications import notify_lead
from app.services.scheduling import conversation_booking
from app.services.scheduling.booking import notify_released, release_appointments_for_lead

logger = logging.getLogger(__name__)

MAX_CUSTOMER_MESSAGE_CHARS = 2000
MAX_ATTEMPTS = 2  # first call + one corrective retry

HandledBy = Literal["assistant", "fallback", "human", "closed", "booking"]


@dataclass
class TurnResult:
    customer_message: Message
    assistant_message: Message | None
    handled_by: HandledBy
    lead: Lead
    conversation: Conversation
    missing: list[str]
    extracted: LeadInfo | None
    changes: dict[str, Any]
    violations: list[str] = field(default_factory=list)
    needs_human: bool = False
    handoff_reason: str | None = None
    qualification: qual.QualificationResult | None = None
    extra_messages: list[Message] = field(default_factory=list)


@dataclass
class _ModelOutcome:
    turn: AssistantTurn | None = None
    error: str | None = None  # stable code when no usable turn was produced
    attempts: int = 0
    violations: list[str] = field(default_factory=list)
    model: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    latency_ms: int = 0
    request_ids: list[str] = field(default_factory=list)


async def handle_customer_message(
    session: AsyncSession,
    llm: LLMClient,
    app_settings: Settings,
    *,
    business_id: UUID,
    conversation_id: UUID,
    text: str,
    calendar_factory: CalendarProviderFactory | None = None,
    inbound_message_id: UUID | None = None,
) -> TurnResult:
    """One customer turn. ``inbound_message_id`` is for a message a channel already stored (WhatsApp):
    the engine then adopts that row instead of creating one, and leaves the counters to the channel."""
    body = clean_text(text)
    if not body:
        raise AppError(422, "empty_message", "Message is empty")
    if len(body) > MAX_CUSTOMER_MESSAGE_CHARS:
        raise AppError(422, "message_too_long", "Message is too long")

    conversation = await _lock_conversation(session, business_id, conversation_id)
    lead, customer = conversation.lead, conversation.customer
    business = await session.get(Business, business_id)
    biz_settings = await session.get(BusinessSettings, business_id)
    if business is None or biz_settings is None:
        raise NotFound("Business not found")
    log = {
        "business_id": str(business_id),
        "conversation_id": str(conversation_id),
        "lead_id": str(lead.id),
    }

    now = datetime.now(UTC)
    if inbound_message_id is not None:
        stored = await session.get(Message, inbound_message_id)
        if (
            stored is None
            or stored.conversation_id != conversation_id
            or stored.business_id != business_id
            or stored.direction != "inbound"
        ):
            raise NotFound("Message not found")
        inbound = stored
    else:
        inbound = Message(
            business_id=business_id,
            conversation_id=conversation_id,
            direction="inbound",
            sender_type="customer",
            message_type="text",
            body=body,
            status="received",
            provider="simulated",
            created_at=now,
        )
        session.add(inbound)
        conversation.unread_count += 1
        conversation.last_inbound_at = now
        _touch(conversation, body, now)
    await session.flush()

    # -- 2. cases where the assistant must stay silent ---------------------------------------
    turns = int(conversation.state.get("ai_turns", 0))
    if lead.status in CLOSED_LEAD_STATUSES:
        _hand_off(conversation, "lead_closed", now)
        return await _finish(session, conversation, lead, inbound, None, "closed", None, {}, log)
    if not conversation.ai_enabled or not biz_settings.ai_enabled:
        return await _finish(session, conversation, lead, inbound, None, "human", None, {}, log)
    if turns >= app_settings.ai_max_turns_per_conversation:
        reply = templates.turn_limit_reply(business.name)
        _hand_off(conversation, "turn_limit_reached", now)
        outbound = _outbound(conversation, reply, {"fallback": "turn_limit"})
        return await _finish(
            session, conversation, lead, inbound, outbound, "fallback", None, {}, log
        )

    # -- 2-. cost control: a flood of messages in one conversation is stored but not sent to the model ----
    burst = await session.scalar(
        select(func.count(Message.id)).where(
            Message.conversation_id == conversation_id,
            Message.direction == "inbound",
            Message.created_at > now - timedelta(seconds=60),
        )
    )
    if (burst or 0) > app_settings.ai_max_inbound_per_minute:
        conversation.needs_human = True
        conversation.handoff_reason = "too_many_messages"
        conversation.handoff_at = now
        logger.warning("ai_reply_withheld_flood", extra={**log, "messages_last_minute": burst})
        return await _finish(session, conversation, lead, inbound, None, "human", None, {}, log)

    # -- 2a. billing: no assistant replies on a lapsed subscription or a used-up monthly allowance ---
    quota = await check_quota(session, business_id, Metric.AI_REPLIES)
    if not quota.allowed:
        conversation.needs_human = True  # a person is told; the assistant resumes after an upgrade
        conversation.handoff_reason = str(quota.reason)
        conversation.handoff_at = now
        logger.warning("ai_reply_withheld_by_plan", extra={**log, "reason": quota.reason})
        return await _finish(session, conversation, lead, inbound, None, "human", None, {}, log)

    # -- 2b. a pending offer of appointment times: read the choice deterministically ---------
    if (
        calendar_factory is not None
        and conversation_booking.booking_phase(conversation) == "offered"
    ):
        booked = await conversation_booking.handle_offer_reply(
            session,
            calendar_factory,
            conversation=conversation,
            lead=lead,
            customer=conversation.customer,
            business=business,
            settings=biz_settings,
            text=body,
        )
        if booked is not None:
            conversation.state = {**conversation.state, "ai_turns": turns + 1}
            return await _finish(
                session,
                conversation,
                lead,
                inbound,
                booked.message,
                "booking",
                None,
                {},
                log,
                calendar_factory=calendar_factory,
            )

    # -- 3. safety nets on the customer's own words -------------------------------------------
    forced_emergency = emergency_signals(body)
    forced_human = explicit_human_request(body)

    # -- 4/5. ask the model ---------------------------------------------------------------------
    today = _today(biz_settings.timezone)
    system = build_system_blocks(
        business_name=business.name,
        industry=business.industry,
        services=services_for(business.industry, biz_settings.services),
        service_area=biz_settings.service_area,
        working_hours=biz_settings.working_hours,
        timezone=biz_settings.timezone,
        persona=biz_settings.ai_persona
        if (await get_access(session, business_id)).has_feature(Feature.CUSTOM_AI_PERSONA)
        else None,
        language=biz_settings.language,
        today=today,
        known=known_fields(lead),
        missing=missing_fields(lead),
        urgency=lead.urgency or "normal",
        booking_status=(
            "offer_pending"
            if conversation_booking.booking_phase(conversation) == "offered"
            else None
        ),
    )
    history = await _history(session, conversation_id, app_settings.ai_history_messages)
    outcome = await _run_model(llm, system, history, app_settings.ai_max_output_tokens)

    # -- 6. safety nets + merge ------------------------------------------------------------------
    net_overrides: list[str] = []
    if outcome.turn is not None:
        reply = outcome.turn.reply
        info = outcome.turn.lead
        handled_by: HandledBy = "assistant"
        await usage.record(session, business_id, Metric.AI_REPLIES)
    else:
        reply = templates.handoff_reply(business.name)
        info = LeadInfo(needs_human=True, handoff_reason=f"assistant_{outcome.error}")
        handled_by = "fallback"

    if forced_emergency and info.urgency != "emergency":
        net_overrides.append("emergency_keywords")
        reply = templates.emergency_reply(business.name)
        info = info.model_copy(
            update={
                "urgency": "emergency",
                "needs_human": True,
                "handoff_reason": info.handoff_reason or "emergency_keywords",
            }
        )
    elif forced_human and not info.needs_human:
        net_overrides.append("human_requested")
        reply = templates.human_requested_reply(business.name)
        info = info.model_copy(
            update={"needs_human": True, "handoff_reason": "customer_requested_human"}
        )
    if info.urgency == "emergency" and not info.needs_human:
        info = info.model_copy(update={"needs_human": True, "handoff_reason": "emergency"})
    if info.needs_human and not info.handoff_reason:
        info = info.model_copy(update={"handoff_reason": "assistant_requested_handoff"})

    merge = apply_lead_info(lead, customer, info, today=today)
    if info.needs_human and not conversation.needs_human:
        _hand_off(conversation, info.handoff_reason or "assistant_requested_handoff", now)
    if lead.status in CLOSED_LEAD_STATUSES:
        conversation.status = "closed"
    released: list[Appointment] = []
    if merge.changed.get("lead_status") in RELEASING_LEAD_STATUSES:
        # The customer no longer wants the visit: give the calendar slot back (calendar first).
        released, stuck = await release_appointments_for_lead(
            session, calendar_factory, lead, reason="The customer cancelled in the chat"
        )
        if stuck and not conversation.needs_human:  # the calendar could not do it: a person must
            _hand_off(conversation, "appointment_needs_cancellation", now)

    # -- 7. persist -------------------------------------------------------------------------------
    conversation.state = {
        **conversation.state,
        "ai_turns": turns + 1,
        "fallbacks": int(conversation.state.get("fallbacks", 0)) + (handled_by == "fallback"),
    }
    metadata = {
        "model": outcome.model,
        "attempts": outcome.attempts,
        "input_tokens": outcome.input_tokens,
        "output_tokens": outcome.output_tokens,
        "cache_read_tokens": outcome.cache_read_tokens,
        "latency_ms": outcome.latency_ms,
        "request_ids": outcome.request_ids,
        "guardrail_violations": outcome.violations,
        "net_overrides": net_overrides,
        "error": outcome.error,
        "ignored_fields": merge.ignored,
        "extracted": info.model_dump(mode="json"),
    }
    outbound = _outbound(conversation, reply, metadata)
    result = await _finish(
        session,
        conversation,
        lead,
        inbound,
        outbound,
        handled_by,
        info,
        merge.changed,
        log,
        calendar_factory=calendar_factory,
    )
    result.violations = outcome.violations
    if released:  # after the assistant's own reply, so the conversation reads in order
        result.extra_messages.extend(await notify_released(session, released))
        await notify_lead(
            session,
            lead,
            "appointment.cancelled",
            "{who} cancelled their appointment",
            "The calendar slot has been released.",
            conversation_id=conversation.id,
            dedupe=f"lead:{lead.id}:cancelled:{released[0].id}",
        )
        await session.commit()
    logger.info(
        "ai_turn",
        extra={
            **log,
            "handled_by": handled_by,
            "attempts": outcome.attempts,
            "model": outcome.model,
            "input_tokens": outcome.input_tokens,
            "output_tokens": outcome.output_tokens,
            "cache_read_tokens": outcome.cache_read_tokens,
            "latency_ms": outcome.latency_ms,
            "changed_fields": sorted(merge.changed),
            "violations": outcome.violations,
            "net_overrides": net_overrides,
            "needs_human": info.needs_human,
            "error": outcome.error,
        },
    )
    return result


# ---------------------------------------------------------------------------------------------
# model call
# ---------------------------------------------------------------------------------------------


async def _run_model(
    llm: LLMClient, system: list[Any], history: list[ChatMessage], max_tokens: int
) -> _ModelOutcome:
    outcome = _ModelOutcome()
    messages = list(history)
    while outcome.attempts < MAX_ATTEMPTS:
        outcome.attempts += 1
        try:
            result = await llm.generate_json(
                system=system, messages=messages, schema=TURN_JSON_SCHEMA, max_tokens=max_tokens
            )
        except LLMError as exc:
            outcome.error = exc.kind
            logger.warning("llm_error", extra={"kind": exc.kind, "retryable": exc.retryable})
            return outcome
        outcome.model = result.model
        outcome.input_tokens += result.input_tokens
        outcome.output_tokens += result.output_tokens
        outcome.cache_read_tokens += result.cache_read_tokens
        outcome.latency_ms += result.latency_ms
        if result.request_id:
            outcome.request_ids.append(result.request_id)

        try:
            turn = AssistantTurn.model_validate(result.data)
        except ValidationError as exc:
            outcome.error = "invalid_output"
            fields = sorted({".".join(str(p) for p in e["loc"]) for e in exc.errors()})
            logger.warning("llm_invalid_output", extra={"fields": fields})
            feedback = f"[SYSTEM CHECK] Your JSON was invalid in: {', '.join(fields)}. Return a corrected object."
        else:
            violations = check_reply(turn.reply)
            if not violations:
                outcome.turn, outcome.error = turn, None
                return outcome
            codes = [v.code for v in violations]
            outcome.violations.extend(codes)
            outcome.error = "guardrail"
            logger.warning("llm_reply_rejected", extra={"violations": codes})
            feedback = "[SYSTEM CHECK] Your reply was rejected. " + " ".join(
                v.hint for v in violations
            )

        messages = [
            *messages,
            ChatMessage("assistant", json.dumps(result.data, ensure_ascii=False)[:3000]),
            ChatMessage("user", feedback + " Return the full corrected JSON object."),
        ]
    return outcome


# ---------------------------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------------------------


async def _lock_conversation(
    session: AsyncSession, business_id: UUID, conversation_id: UUID
) -> Conversation:
    # FOR UPDATE serialises concurrent messages for one conversation: each turn sees the previous
    # turn's history and state. (Rows of other conversations are unaffected.)
    conversation = await session.scalar(
        select(Conversation)
        .where(Conversation.id == conversation_id, Conversation.business_id == business_id)
        .options(selectinload(Conversation.lead), selectinload(Conversation.customer))
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if conversation is None:
        raise NotFound("Conversation not found")
    return conversation


async def _history(session: AsyncSession, conversation_id: UUID, limit: int) -> list[ChatMessage]:
    """The most recent ``limit`` messages as alternating user/assistant turns, starting with a user turn."""
    rows = list(
        (
            await session.scalars(
                select(Message)
                .where(Message.conversation_id == conversation_id, Message.sender_type != "system")
                .order_by(Message.created_at.desc(), Message.id.desc())
                .limit(limit + 1)  # one extra row tells us whether older messages were cut off
            )
        ).all()
    )
    truncated = len(rows) > limit
    rows = rows[:limit]
    merged: list[ChatMessage] = []
    for row in reversed(rows):
        role: Literal["user", "assistant"] = "user" if row.direction == "inbound" else "assistant"
        if merged and merged[-1].role == role:
            merged[-1] = ChatMessage(role, merged[-1].content + "\n\n" + row.body)
        else:
            merged.append(ChatMessage(role, row.body))
    if merged and merged[0].role == "assistant":
        if truncated:
            merged.pop(0)  # the window cut into an exchange; start at the next customer message
        else:
            merged.insert(
                0, ChatMessage("user", "(The conversation was opened after a missed call.)")
            )
    return merged


def _today(timezone: str) -> date:
    try:
        return datetime.now(ZoneInfo(timezone)).date()
    except Exception:
        import logging as _log

        _log.getLogger(__name__).warning(
            "invalid_timezone_fallback_to_utc", extra={"timezone": timezone}
        )
        return datetime.now(UTC).date()


def _touch(conversation: Conversation, preview: str, at: datetime) -> None:
    conversation.last_message_at = at
    conversation.last_message_preview = preview[:200]


async def _alert_the_team(
    session: AsyncSession,
    lead: Lead,
    conversation: Conversation,
    stage: str,
    changes: dict[str, Any],
) -> None:
    """In-app alerts for the moments the owner cares about. Each fires once (see notifications.notify)."""
    if lead.urgency == "emergency":
        await notify_lead(
            session,
            lead,
            "lead.urgent",
            "Urgent: {who} may have an emergency",
            "The assistant handed the conversation to your team. Please respond now.",
            conversation_id=conversation.id,
            dedupe=f"lead:{lead.id}:urgent",
        )
    elif conversation.needs_human:
        await notify_lead(
            session,
            lead,
            "conversation.needs_human",
            "{who} is waiting for a person",
            conversation.handoff_reason,
            conversation_id=conversation.id,
            dedupe=f"conversation:{conversation.id}:needs_human",
            repeat_after_read=True,  # can recur after the owner hands the chat back
        )
    if ("preferred_time" in changes or "preferred_date" in changes) and await session.scalar(
        select(func.count(Appointment.id)).where(
            Appointment.lead_id == lead.id, Appointment.status.in_(ACTIVE_APPOINTMENT_STATUSES)
        )
    ):
        # Moving an appointment is the owner's decision: the assistant only records the request.
        wanted = " ".join(str(v) for v in (lead.preferred_date, lead.preferred_time) if v)
        await notify_lead(
            session,
            lead,
            "appointment.change_requested",
            "{who} asked for a different time",
            f"They now prefer: {wanted}. Reschedule the appointment if it suits you.",
            conversation_id=conversation.id,
            dedupe=f"lead:{lead.id}:time_change:{wanted}",
        )
    if stage in ("QUALIFIED", "BOOKING_REQUESTED"):
        await notify_lead(
            session,
            lead,
            "lead.qualified",
            "{who} is a qualified lead",
            "The assistant has collected everything needed for a visit.",
            conversation_id=conversation.id,
            dedupe=f"lead:{lead.id}:qualified",
        )


def _hand_off(conversation: Conversation, reason: str, at: datetime) -> None:
    """Stop the assistant and flag the conversation for a person."""
    conversation.needs_human = True
    conversation.handoff_reason = reason[:500]
    conversation.handoff_at = at
    conversation.ai_enabled = False


def _outbound(conversation: Conversation, body: str, metadata: dict[str, Any]) -> Message:
    at = datetime.now(UTC)
    _touch(conversation, body, at)
    conversation.last_outbound_at = at
    return Message(
        business_id=conversation.business_id,
        conversation_id=conversation.id,
        direction="outbound",
        sender_type="ai",
        message_type="text",
        body=body,
        ai_metadata=metadata,
        created_at=at,
        **delivery_fields(at, conversation.customer.phone),
    )


async def _finish(
    session: AsyncSession,
    conversation: Conversation,
    lead: Lead,
    inbound: Message,
    outbound: Message | None,
    handled_by: HandledBy,
    info: LeadInfo | None,
    changes: dict[str, Any],
    log: dict[str, str],
    calendar_factory: CalendarProviderFactory | None = None,
) -> TurnResult:
    # Qualification is decided here by the deterministic rules, from the facts now on the lead.
    business = await session.get(Business, lead.business_id)
    biz_settings = await session.get(BusinessSettings, lead.business_id)
    if business is None:  # cannot happen: loaded earlier in this same transaction
        raise NotFound("Business not found")
    qualification = qual.evaluate(
        qual.build_input(
            lead,
            conversation.customer,
            conversation,
            customer_replied=True,
            business=business,
            settings=biz_settings,
        )
    )
    changes = {**changes, **qual.apply_result(lead, qualification, sync_status=True)}
    extra_messages: list[Message] = []
    if calendar_factory is not None and handled_by in ("assistant", "booking"):
        offer = await conversation_booking.maybe_offer_slots(
            session,
            calendar_factory,
            conversation=conversation,
            lead=lead,
            business=business,
            settings=biz_settings,
            qualification=qualification,
        )
        if offer is not None:
            extra_messages.append(offer)
    if outbound is not None:
        if isinstance(outbound.ai_metadata, dict):
            outbound.ai_metadata = {
                **outbound.ai_metadata,
                "qualification": {"score": qualification.score, "stage": qualification.stage},
            }
        session.add(outbound)
    await _alert_the_team(session, lead, conversation, qualification.stage, changes)
    await session.commit()
    if outbound is None:
        logger.info("ai_turn_skipped", extra={**log, "handled_by": handled_by})
    return TurnResult(
        customer_message=inbound,
        assistant_message=outbound,
        handled_by=handled_by,
        lead=lead,
        conversation=conversation,
        missing=missing_fields(lead),
        extracted=info,
        changes=changes,
        needs_human=conversation.needs_human,
        handoff_reason=conversation.handoff_reason,
        qualification=qualification,
        extra_messages=extra_messages,
    )
