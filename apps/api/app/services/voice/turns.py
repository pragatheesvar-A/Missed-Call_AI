"""Voice speech -> speech-to-text -> the EXISTING AI engine -> text-to-speech.

This module calls ``app.services.ai.engine.handle_customer_message`` unmodified - the same
function WhatsApp uses (``app.services.messaging.whatsapp_inbound.run_turn``) - and does not
implement any AI logic itself. Its only two jobs are: get the customer's turn into a stored
``Message`` (reusing the exact model/shape WhatsApp's inbound handler uses, just with
``provider="voice:<name>"`` and no channel-specific delivery fields), and turn the engine's reply
into audio, once the engine has finished validating, guardrail-checking and merging it.

Everything that keeps the AI honest - authorisation, quota, guardrails, the ban on inventing
prices/availability/appointments, lead-merge only from validated fields, human-handoff rules,
tenant isolation via the locked ``Conversation`` row - lives inside the engine and is untouched
here. This module never writes to ``Lead`` fields itself and never decides on its own that an
appointment was booked; it only relays what the engine already decided, then speaks it.

Appointment booking (Phase F) needed no new code in the engine or the booking/calendar/
availability services - ``handle_customer_message`` already calls
``app.services.scheduling.conversation_booking`` (offer real slots, verify and book on a valid
selection, never claim "booked" before the calendar
confirms) whenever a ``calendar_factory`` is passed in, which the voice webhook already does. The
one real gap this module closes: the booking flow's own follow-up messages (a slot offer, "no
availability", a cancellation notice) come back as ``TurnResult.extra_messages``, separate from the
primary reply - without speaking those too, a caller would hear silence at exactly the moment the
AI offers times or confirms a booking.

Human handoff (Phase G) is the same pattern again: the DECISION (``needs_human`` and friends) is
entirely the engine's, unmodified; this module's job is only to act on it once, via
``app.services.voice.handoff.maybe_transfer`` - a real telephony transfer attempt, spoken about
honestly only after the provider confirms (or fails to).
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.models import Business, Call, Conversation, Message
from app.integrations.calendar.factory import CalendarProviderFactory
from app.integrations.llm.base import LLMClient
from app.integrations.voice.base import TextToSpeechResult, VoiceProvider, VoiceProviderError
from app.services.ai.engine import HandledBy, handle_customer_message
from app.services.ai.schemas import clean_text
from app.services.voice.handoff import TransferOutcome, maybe_transfer

logger = logging.getLogger(__name__)


class VoiceTurnError(Exception):
    """The turn could not even be attempted (no speech content to work with). ``reason`` is a
    stable code, safe to log."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass
class VoiceTurnResult:
    transcript: str  # what the customer said, as stored (after speech-to-text, if that ran)
    reply_text: str | None  # everything the assistant said this turn, joined (see reply_messages)
    reply_messages: list[str]  # the same content, one entry per stored Message, in order spoken
    reply_audio: TextToSpeechResult | None  # None if there was no reply, or text-to-speech failed
    needs_human: bool
    handled_by: HandledBy | None
    transfer: TransferOutcome | None = None  # set whenever a handoff was even considered (Phase G)


async def run_voice_turn(
    session: AsyncSession,
    adapter: VoiceProvider,
    llm: LLMClient | None,
    settings: Settings,
    *,
    business_id: UUID,
    conversation_id: UUID,
    call_id: UUID,
    speech_text: str | None,
    speech_audio: bytes | None = None,
    speech_audio_encoding: str | None = None,
    calendar_factory: CalendarProviderFactory | None = None,
) -> VoiceTurnResult:
    """One voice turn. Raises :class:`VoiceTurnError` only when there is no usable speech content
    at all (nothing to transcribe, or transcription itself failed) - not left for the customer to
    sit in silence over, but for the webhook route to turn into a clear response. Once there is
    text, this never raises for an AI or voice-provider failure: it degrades the same way every
    other channel does (a stored message, a human handoff, no fabricated reply), because that
    degradation lives inside the unmodified engine and is preserved by calling it as-is.
    """
    text = speech_text
    if text is None:
        if speech_audio is None or speech_audio_encoding is None:
            raise VoiceTurnError("no_speech_content")
        try:
            transcribed = await adapter.speech_to_text(speech_audio, encoding=speech_audio_encoding)
        except VoiceProviderError as exc:
            logger.warning("voice_stt_failed", extra={"kind": exc.kind, "reason": str(exc)})
            raise VoiceTurnError("speech_to_text_failed") from exc
        text = transcribed.text
    text = clean_text(text)
    if not text:
        raise VoiceTurnError("empty_transcript")

    # Store the customer's turn ourselves (same model/shape as every other channel), then hand its
    # id to the engine so it adopts this row instead of creating a second one - identical to how
    # app.services.messaging.whatsapp_inbound stores the inbound WhatsApp message before calling
    # the same engine function.
    now = datetime.now(UTC)
    inbound = Message(
        business_id=business_id,
        conversation_id=conversation_id,
        direction="inbound",
        sender_type="customer",
        message_type="text",
        body=text,
        status="received",
        provider=adapter.name,
        created_at=now,
    )
    session.add(inbound)
    conversation = await session.get(Conversation, conversation_id)
    if conversation is not None:
        conversation.last_inbound_at = now
        conversation.last_message_at = now
        conversation.last_message_preview = text[:200]
    await session.flush()  # assigns inbound.id, needed below

    if llm is None:
        logger.warning("voice_turn_ai_not_configured", extra={"business_id": str(business_id)})
        if conversation is not None and not conversation.needs_human:
            conversation.needs_human = True
            conversation.handoff_reason = "assistant_unavailable:ai_not_configured"
            conversation.handoff_at = now
        await session.commit()
        return await _speak_and_maybe_transfer(
            session,
            adapter,
            business_id=business_id,
            call_id=call_id,
            conversation=conversation,
            transcript=text,
            reply_messages=[],
            needs_human=True,
            handled_by=None,
        )

    # The engine itself: unmodified, authoritative-state-only, guardrail-checked, quota-enforced.
    # Any AI-provider failure or invalid model output is already handled inside it (a canned
    # fallback reply plus a human handoff) - nothing here needs to (or should) catch that again.
    turn = await handle_customer_message(
        session,
        llm,
        settings,
        business_id=business_id,
        conversation_id=conversation_id,
        text=text,
        calendar_factory=calendar_factory,
        inbound_message_id=inbound.id,
    )

    # Speak EVERYTHING the engine produced this turn, not just the primary reply: booking's own
    # follow-up messages (a slot offer, "no availability", a cancellation notice) arrive as
    # TurnResult.extra_messages, not assistant_message, because the engine posts them as separate
    # Message rows in the conversation. A customer on a live call must hear them too, in the order
    # they were produced.
    reply_messages: list[str] = []
    if turn.assistant_message is not None:
        reply_messages.append(turn.assistant_message.body)
    reply_messages.extend(m.body for m in turn.extra_messages)

    return await _speak_and_maybe_transfer(
        session,
        adapter,
        business_id=business_id,
        call_id=call_id,
        conversation=turn.conversation,
        transcript=text,
        reply_messages=reply_messages,
        needs_human=turn.needs_human,
        handled_by=turn.handled_by,
    )


async def _speak_and_maybe_transfer(
    session: AsyncSession,
    adapter: VoiceProvider,
    *,
    business_id: UUID,
    call_id: UUID,
    conversation: Conversation | None,
    transcript: str,
    reply_messages: list[str],
    needs_human: bool,
    handled_by: HandledBy | None,
) -> VoiceTurnResult:
    """Shared tail for every path through :func:`run_voice_turn`: attempt a real transfer (Phase G)
    if a human is needed, fold its honest confirmation into what gets spoken, then speak everything
    - the primary reply, any booking follow-ups, and the transfer outcome - in ONE utterance, since
    there is one call to speak into and the transfer confirmation must come last.
    """
    # Phase C sets Call.last_event_at from the call-control event itself, before the AI turn (and
    # anything it does - storing messages, booking an appointment) has actually happened. Bump it
    # again here so app.services.voice.analytics's per-call time window (Phase H) covers the whole
    # turn, not just the moment the webhook arrived - found by running Phase H's own tests for real
    # rather than only tracing them by hand.
    call = await session.get(Call, call_id)
    if call is not None:
        call.last_event_at = datetime.now(UTC)
        await session.commit()

    transfer: TransferOutcome | None = None
    if needs_human and conversation is not None:
        business = await session.get(Business, business_id)
        if business is not None:
            transfer = await maybe_transfer(
                session, adapter, call_id=call_id, conversation=conversation, business=business
            )
            if transfer.confirmation_text:
                reply_messages = [*reply_messages, transfer.confirmation_text]
            await session.commit()

    reply_text = "\n\n".join(reply_messages) if reply_messages else None
    reply_audio: TextToSpeechResult | None = None
    if reply_text:
        try:
            reply_audio = await adapter.text_to_speech(reply_text)
        except VoiceProviderError as exc:
            logger.warning("voice_tts_failed", extra={"kind": exc.kind, "reason": str(exc)})
            # The text reply is already safely stored; losing the audio must not lose the turn or
            # invent speech. The customer would hear silence, so this is itself an escalation
            # reason - never left unflagged.
            if conversation is not None and not conversation.needs_human:
                conversation.needs_human = True
                conversation.handoff_reason = "voice_tts_failed"
                conversation.handoff_at = datetime.now(UTC)
                await session.commit()

    return VoiceTurnResult(
        transcript=transcript,
        reply_text=reply_text,
        reply_messages=reply_messages,
        reply_audio=reply_audio,
        needs_human=needs_human,
        handled_by=handled_by,
        transfer=transfer,
    )
