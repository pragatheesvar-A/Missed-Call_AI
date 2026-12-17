"""Turns an existing handoff decision into an actual telephony transfer.

Nothing here decides WHETHER a human is needed - that decision (and the ``needs_human`` /
``handoff_reason`` / ``handoff_at`` / ``ai_enabled=False`` columns it is recorded in) is made
entirely by the existing, unmodified ``app.services.ai.engine`` and its safety nets
(``app.services.ai.safety``, ``app.services.ai.guardrails``): an explicit customer request, an
emergency keyword, a guardrail violation or invalid model output that exhausts the retry budget, a
flood of messages, or the per-conversation turn limit. Every one of those already sets
``conversation.needs_human = True`` before this module ever runs, which is exactly why this module
does not need to know or care which reason triggered it - it reacts to the one flag, the same way
for all of them.

("Repeated misunderstanding" and a business-configurable escalation rule are not, today, distinct
triggers inside the reused engine - only a fixed turn limit and a flood-control check exist. This
module will cover either the moment the engine grows one, without any change here, because it only
ever depends on the already-reused ``needs_human`` flag.)

This module's only job is the voice-specific "last mile": once a turn says a human is needed,
attempt one real transfer through the ``VoiceProvider`` (Phase B's ``transfer_call()``, unused until
now), and only ever tell the customer a transfer happened after the provider has confirmed it. A
provider that raises, or one that answers without ``transferred=True``, is treated identically to a
provider with nobody to transfer to: honest, non-fabricated language, and the conversation stays
flagged for a person regardless.

Reuses, adds nothing new to the data model:
  - ``Conversation.needs_human`` / ``handoff_reason`` / ``handoff_at`` / ``ai_enabled`` (Phase D)
  - ``Conversation.state`` (existing JSONB scratch space; the same pattern the booking flow already
    uses for its own sub-state) for one new key, ``"voice_handoff"``, so a call is attempted at most
    once - never a change to the schema, never a second table.
  - ``Business.owner_phone`` (existing column) as the transfer target. No new configuration: a
    business with no owner phone on file is exactly "no human available to transfer to".
  - ``VoiceCallStatus.TRANSFERRED`` (existing enum value, Phase B) on the ``Call`` row.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Business, Call, Conversation
from app.integrations.voice.base import VoiceCallStatus, VoiceProvider, VoiceProviderError
from app.services.voice import messages

logger = logging.getLogger(__name__)

STATE_KEY = "voice_handoff"


@dataclass
class TransferOutcome:
    attempted: bool
    transferred: bool
    reason: str  # "not_needed" | "already_attempted" | "no_target" | "failed" | "transferred"
    confirmation_text: str | None  # spoken only when non-None; never claims a transfer that failed


async def maybe_transfer(
    session: AsyncSession,
    adapter: VoiceProvider,
    *,
    call_id: UUID,
    conversation: Conversation,
    business: Business,
) -> TransferOutcome:
    """At most one transfer attempt per call. The caller commits."""
    if not conversation.needs_human:
        return TransferOutcome(False, False, "not_needed", None)

    existing = conversation.state.get(STATE_KEY)
    if isinstance(existing, dict) and existing.get("attempted"):
        return TransferOutcome(False, bool(existing.get("transferred")), "already_attempted", None)

    call = await session.get(Call, call_id)
    if call is None:  # cannot happen: the caller only passes a call id it just resolved
        return TransferOutcome(False, False, "call_not_found", None)

    log = {"business_id": str(business.id), "call_id": str(call_id)}

    if not business.owner_phone:
        _record(conversation, transferred=False, reason="no_target")
        logger.warning("voice_transfer_unavailable", extra={**log, "reason": "no_target"})
        return TransferOutcome(True, False, "no_target", messages.no_one_available())

    try:
        result = await adapter.transfer_call(call.provider_call_id, target=business.owner_phone)
    except VoiceProviderError as exc:
        _record(conversation, transferred=False, reason="provider_error", error_kind=exc.kind)
        logger.warning("voice_transfer_failed", extra={**log, "kind": exc.kind, "reason": str(exc)})
        return TransferOutcome(True, False, "failed", messages.transfer_failed())

    if not result.transferred:
        # A well-behaved adapter never returns this (it should raise instead - see
        # app.integrations.voice.base.TransferResult), but the customer's safety does not depend on
        # every future adapter being well-behaved: only a literal ``transferred=True`` is believed.
        _record(conversation, transferred=False, reason="not_confirmed")
        logger.warning("voice_transfer_not_confirmed", extra=log)
        return TransferOutcome(True, False, "failed", messages.transfer_failed())

    call.status = VoiceCallStatus.TRANSFERRED.value
    call.last_event_at = datetime.now(UTC)
    _record(
        conversation,
        transferred=True,
        reason="transferred",
        target=result.target,
        provider_ref=result.provider_ref,
    )
    logger.info("voice_transfer_succeeded", extra=log)
    return TransferOutcome(True, True, "transferred", messages.transferring())


def _record(conversation: Conversation, *, transferred: bool, reason: str, **extra: object) -> None:
    conversation.state = {
        **conversation.state,
        STATE_KEY: {"attempted": True, "transferred": transferred, "reason": reason, **extra},
    }
