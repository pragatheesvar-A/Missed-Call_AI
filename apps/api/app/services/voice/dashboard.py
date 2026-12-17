"""Read-only queries behind the AI Voice dashboard (Phase I): list calls, one call's full detail,
whether voice is actually configured, and a bounded-window analytics rollup.

Everything here reads the existing Call/Lead/Customer/BusinessPhoneNumber/BusinessSettings/Business
tables and app.services.voice.analytics.call_summary (Phase H). No new table, no new AI or
qualification logic - this module only shapes existing, already-validated data for the UI.
"""

from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFound
from app.db.models import (
    Business,
    BusinessPhoneNumber,
    BusinessSettings,
    Call,
    Customer,
    Lead,
    Message,
)
from app.services.voice.analytics import AiOutcome, VoiceCallSummary, call_summary

VOICE_PROVIDER_PREFIX = "voice:"
_TERMINAL_FAILED = frozenset({"failed", "no_answer", "busy"})


def _voice_calls_stmt(business_id: UUID):  # type: ignore[no-untyped-def]
    return select(Call).where(
        Call.business_id == business_id, Call.provider.like(f"{VOICE_PROVIDER_PREFIX}%")
    )


async def list_calls(
    session: AsyncSession, business_id: UUID, *, limit: int, offset: int
) -> tuple[list[Call], int]:
    stmt = _voice_calls_stmt(business_id)
    total = await session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = await session.scalars(stmt.order_by(Call.created_at.desc()).limit(limit).offset(offset))
    return list(rows.all()), int(total)


async def get_call(session: AsyncSession, business_id: UUID, call_id: UUID) -> Call:
    call = await session.scalar(
        select(Call).where(
            Call.id == call_id,
            Call.business_id == business_id,
            Call.provider.like(f"{VOICE_PROVIDER_PREFIX}%"),
        )
    )
    if call is None:
        raise NotFound("Call not found")
    return call


async def customer_for(session: AsyncSession, call: Call) -> tuple[str | None, str | None]:
    """(customer_name, phone) - from the Lead's customer if the call opened one, else the raw
    caller number the provider reported (never invented)."""
    if call.lead_id is not None:
        lead = await session.get(Lead, call.lead_id)
        if lead is not None:
            customer = await session.get(Customer, lead.customer_id)
            name = lead.customer_name or (customer.name if customer else None)
            phone = customer.phone if customer else call.from_phone
            return name, phone
    return None, call.from_phone


async def call_row_and_summary(
    session: AsyncSession, business_id: UUID, call_id: UUID
) -> tuple[Call, VoiceCallSummary]:
    call = await get_call(session, business_id, call_id)
    summary = await call_summary(session, business_id, call_id)
    return call, summary


async def transcript(session: AsyncSession, conversation_id: UUID | None) -> list[Message]:
    if conversation_id is None:
        return []
    rows = await session.scalars(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.created_at, Message.id)
    )
    return list(rows.all())


async def voice_status(session: AsyncSession, business_id: UUID) -> dict[str, object]:
    number_id = await session.scalar(
        select(BusinessPhoneNumber.id).where(
            BusinessPhoneNumber.business_id == business_id,
            BusinessPhoneNumber.provider.like(f"{VOICE_PROVIDER_PREFIX}%"),
            BusinessPhoneNumber.status == "active",
        )
    )
    settings = await session.get(BusinessSettings, business_id)
    business = await session.get(Business, business_id)
    configured = number_id is not None
    ai_enabled = bool(settings and settings.ai_enabled)
    owner_phone_set = bool(business and business.owner_phone)
    active = configured and ai_enabled
    reason = None
    if not configured:
        reason = "no_voice_number"
    elif not ai_enabled:
        reason = "ai_disabled"
    return {
        "configured": configured,
        "ai_enabled": ai_enabled,
        "owner_phone_set": owner_phone_set,
        "active": active,
        "reason": reason,
    }


async def analytics(session: AsyncSession, business_id: UUID, *, days: int) -> dict[str, object]:
    since = datetime.now(UTC) - timedelta(days=days)
    calls = list(
        (
            await session.scalars(_voice_calls_stmt(business_id).where(Call.created_at >= since))
        ).all()
    )

    total = len(calls)
    completed = sum(1 for c in calls if c.status == "completed")
    failed = sum(1 for c in calls if c.status in _TERMINAL_FAILED)
    transfers = sum(1 for c in calls if c.status == "transferred")
    durations = [c.duration_seconds for c in calls if c.duration_seconds]
    avg_duration = (sum(durations) / len(durations)) if durations else None

    lead_ids = {c.lead_id for c in calls if c.lead_id is not None}
    leads = (
        list((await session.scalars(select(Lead).where(Lead.id.in_(lead_ids)))).all())
        if lead_ids
        else []
    )
    qualified = sum(1 for lead in leads if lead.qualification_status == "qualified")

    # Bounded: analytics windows are short (7/30 days) and per-business, so this call count stays
    # small - the same trade-off the existing Analytics page already makes for its own per-item
    # aggregation (see app/services/insights.py).
    outcomes: dict[AiOutcome, int] = {}
    appointments = 0
    for call in calls:
        summary = await call_summary(session, business_id, call.id)
        if summary.ai_outcome is not None:
            outcomes[summary.ai_outcome] = outcomes.get(summary.ai_outcome, 0) + 1
        if summary.appointment_outcome in ("confirmed", "requested", "pending"):
            appointments += 1

    by_day: dict[date, int] = {}
    for call in calls:
        day = call.created_at.astimezone(UTC).date()
        by_day[day] = by_day.get(day, 0) + 1
    calls_per_day = [{"day": d.isoformat(), "count": n} for d, n in sorted(by_day.items())]

    return {
        "days": days,
        "total_calls": total,
        "completed_calls": completed,
        "failed_calls": failed,
        "human_transfers": transfers,
        "qualified_leads": qualified,
        "appointments": appointments,
        "avg_duration_seconds": avg_duration,
        "calls_per_day": calls_per_day,
        "outcomes": {
            "qualified": outcomes.get("qualified", 0),
            "not_qualified": outcomes.get("not_qualified", 0),
            "human_handoff": outcomes.get("human_handoff", 0),
            "appointment": outcomes.get("appointment", 0),
            "follow_up_required": outcomes.get("follow_up_required", 0),
        },
    }
