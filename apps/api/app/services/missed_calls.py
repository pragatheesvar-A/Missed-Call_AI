"""Turns a validated missed-call event into a customer + lead, exactly once per call_id."""

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.billing.plans import Metric
from app.core.errors import AppError, Conflict
from app.db.models import Business, BusinessSettings, Conversation, Customer, Lead, WebhookEvent
from app.domain import OPEN_LEAD_STATUSES
from app.schemas.webhooks import MissedCallResult, MissedCallWebhook
from app.services.billing import usage
from app.services.billing.gates import lead_followup_allowed
from app.services.conversation_start import ensure_conversation
from app.services.notifications import notify_lead
from app.services.qualification_service import requalify_lead

logger = logging.getLogger(__name__)

PROVIDER = "simulated"
EVENT_TYPE = "missed_call"


class UnknownBusiness(AppError):
    def __init__(self) -> None:
        super().__init__(404, "unknown_business", "Unknown or inactive business")


async def process_missed_call(session: AsyncSession, event: MissedCallWebhook) -> MissedCallResult:
    """Idempotent on ``call_id``. Everything below commits (or rolls back) as one transaction.

    Outcomes:
      * ``processed`` + ``lead_created``  - new customer/lead
      * ``processed`` (not created)       - customer already had an open lead; it is reused
      * ``duplicate``                     - call_id already handled; original outcome returned
      * ``ignored``                       - call was answered/completed, so nothing to recover
    """
    log = {"call_id": event.call_id, "business_id": str(event.business_id)}

    business = await session.get(Business, event.business_id)
    if business is None or business.status != "active":
        logger.warning("missed_call_unknown_business", extra=log)
        raise UnknownBusiness()

    # 1. Claim the call_id. The unique index makes this the single point of idempotency: a
    #    concurrent delivery of the same call blocks here until we commit, then sees a conflict.
    claimed = await session.scalar(
        pg_insert(WebhookEvent)
        .values(
            provider=PROVIDER,
            event_type=EVENT_TYPE,
            external_id=event.call_id,
            business_id=event.business_id,
            payload=event.model_dump(mode="json"),
            signature_valid=True,
        )
        .on_conflict_do_nothing(
            index_elements=[
                WebhookEvent.provider,
                WebhookEvent.event_type,
                WebhookEvent.external_id,
            ],
            index_where=WebhookEvent.external_id.is_not(None),
        )
        .returning(WebhookEvent.id)
    )
    if claimed is None:
        return await _duplicate(session, event, log)

    # 2. Not a missed call: record it and stop.
    if not event.is_missed:
        await _finish(session, claimed, status="ignored", lead_id=None)
        await session.commit()
        logger.info("missed_call_ignored", extra={**log, "call_status": event.call_status})
        return MissedCallResult(
            status="ignored", call_id=event.call_id, lead_id=None, lead_created=False
        )

    # 3-5. Customer, lead and conversation (shared with real telephony).
    biz_settings = await session.get(BusinessSettings, event.business_id)
    opened = await open_lead_for_missed_call(
        session,
        business,
        biz_settings,
        phone=event.caller_phone,
        call_id=event.call_id,
        occurred_at=event.timestamp,
    )
    lead, created, conversation = opened.lead, opened.created, opened.conversation

    await _finish(session, claimed, status="processed", lead_id=lead.id)
    await session.commit()
    logger.info(
        "missed_call_processed",
        extra={**log, "lead_id": str(lead.id), "lead_created": created},
    )
    return MissedCallResult(
        status="processed",
        call_id=event.call_id,
        lead_id=lead.id,
        lead_created=created,
        conversation_id=conversation.id if conversation else None,
    )


@dataclass
class OpenedLead:
    lead: Lead
    created: bool
    conversation: Conversation | None
    # Why the WhatsApp opening was or was not queued: "queued", "existing_conversation",
    # "skipped_assistant_disabled", or whatever reason the follow-up gate gave.
    followup: str


# Decides, per customer, whether an automatic WhatsApp opening may be queued: (allowed, reason).
FollowupGate = Callable[[AsyncSession, UUID], Awaitable[tuple[bool, str]]]


async def open_lead_for_missed_call(
    session: AsyncSession,
    business: Business,
    biz_settings: BusinessSettings | None,
    *,
    phone: str,
    call_id: str,
    occurred_at: datetime,
    followup_gate: FollowupGate | None = None,
) -> OpenedLead:
    """Customer + lead + conversation for a missed call. The caller commits.

    Vendor-neutral: used by the simulated webhook and by every real telephony provider. Without a
    ``followup_gate`` the opening message is queued whenever the assistant is enabled (the
    simulated behaviour); real telephony passes a gate that enforces consent, opt-out and cool-downs.
    """
    # Customer: single-statement upsert. It also takes a row lock on the customer, so two calls
    # from the same number processed at once are serialised through the steps below.
    customer_id = await session.scalar(
        pg_insert(Customer)
        .values(business_id=business.id, phone=phone)
        .on_conflict_do_update(
            index_elements=[Customer.business_id, Customer.phone],
            set_={"updated_at": func.now()},
        )
        .returning(Customer.id)
    )
    if customer_id is None:  # an upsert always returns its row; never proceed without one
        raise AppError(503, "retry_later", "Please retry")

    # Lead: reuse the customer's open lead, otherwise create one. (The DB also enforces one open
    # lead per customer with a partial unique index, as a backstop.)
    lead = await session.scalar(
        select(Lead)
        .where(Lead.customer_id == customer_id, Lead.status.in_(OPEN_LEAD_STATUSES))
        .order_by(Lead.created_at.desc())
        .limit(1)
    )
    created = lead is None
    if lead is None:
        lead = Lead(
            business_id=business.id,
            customer_id=customer_id,
            source="missed_call",
            status="new",
            source_call_id=call_id,
            missed_call_at=occurred_at,
        )
        session.add(lead)
        await session.flush()
        await usage.record(session, business.id, Metric.LEADS)
        await notify_lead(
            session, lead, "lead.new", "New missed call from {who}", dedupe=f"lead:{lead.id}:new"
        )
    elif lead.missed_call_at is None or occurred_at > lead.missed_call_at:
        lead.missed_call_at = occurred_at

    # Conversation (idempotent: a repeat call never sends a second greeting).
    conversation = None
    followup = "skipped_assistant_disabled"
    if biz_settings is not None:
        existing = await session.scalar(
            select(Conversation.id).where(Conversation.lead_id == lead.id)
        )
        allowed, reason = (
            (True, "queued") if followup_gate is None else await followup_gate(session, customer_id)
        )
        if allowed:  # billing: a lapsed subscription or a used-up allowance still keeps the lead
            allowed, reason = await lead_followup_allowed(session, business.id)
        conversation, opened_now = await ensure_conversation(
            session, business, biz_settings, lead, send_opening=allowed, customer_phone=phone
        )
        if existing is not None:
            followup = "existing_conversation"
        elif opened_now and allowed and biz_settings.ai_enabled:
            followup = "queued"
        elif not allowed:
            followup = reason

    await requalify_lead(session, business.id, lead.id, sync_status=True)
    return OpenedLead(lead, created, conversation, followup)


async def _duplicate(
    session: AsyncSession, event: MissedCallWebhook, log: dict[str, str]
) -> MissedCallResult:
    existing = await session.scalar(
        select(WebhookEvent).where(
            WebhookEvent.provider == PROVIDER,
            WebhookEvent.event_type == EVENT_TYPE,
            WebhookEvent.external_id == event.call_id,
        )
    )
    if existing is None:  # pragma: no cover - the row that caused the conflict was just committed
        raise AppError(503, "retry_later", "Please retry")
    if existing.business_id != event.business_id:
        # Same call id claimed for a different business: never answer with the other tenant's data.
        logger.warning("missed_call_id_conflict", extra=log)
        raise Conflict("call_id was already used for a different business", code="call_id_conflict")
    logger.info("missed_call_duplicate", extra={**log, "lead_id": str(existing.lead_id)})
    conversation_id = None
    if existing.lead_id is not None:
        conversation_id = await session.scalar(
            select(Conversation.id).where(Conversation.lead_id == existing.lead_id)
        )
    return MissedCallResult(
        status="duplicate",
        call_id=event.call_id,
        lead_id=existing.lead_id,
        lead_created=False,
        conversation_id=conversation_id,
    )


async def _finish(session: AsyncSession, event_id: object, *, status: str, lead_id: object) -> None:
    await session.execute(
        update(WebhookEvent)
        .where(WebhookEvent.id == event_id)
        .values(status=status, lead_id=lead_id, processed_at=datetime.now(UTC))
    )
