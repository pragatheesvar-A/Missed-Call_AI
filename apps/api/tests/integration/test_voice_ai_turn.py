"""Voice conversation turns (Phase D): customer speech -> the EXISTING AI engine
(app.services.ai.engine.handle_customer_message, unmodified) -> a spoken reply.

Goes through the real webhook end to end (POST /api/webhooks/voice/mock), the same way a provider
callback would arrive, with the model itself replaced by FakeLLM so turns are deterministic. Speech
transcription and reply-to-speech both run for real, through the deterministic mock voice provider
from Phase B (audio is literal UTF-8 text, never a real codec).

Nothing here tests the AI engine itself (that already has its own test suite); these tests only
prove the voice layer calls it correctly, stores turns on the existing Conversation/Message tables
with channel="voice", and never bypasses its guardrails, quota, or handoff rules.
"""

import base64
import uuid

import pytest

from app.core.config import get_settings
from app.integrations.voice.mock import MOCK_ENCODING, MockVoiceProvider
from app.services.ai import templates
from app.services.voice.turns import run_voice_turn
from tests.fakes import llm_error, turn
from tests.voice_helpers import Voi, post_voice, voice_event


@pytest.fixture
async def voi(client, engine, make_user, onboard) -> Voi:  # type: ignore[no-untyped-def]
    owner = await make_user("owner")
    business = await onboard(owner, "CoolAir Services")
    ctx = Voi(owner, uuid.UUID(business["id"]), engine)
    await ctx.add_number()
    return ctx


async def _start_call(client, call_id: str = "vc-turn") -> None:  # type: ignore[no-untyped-def]
    resp = await post_voice(client, voice_event(call_id, status="ringing"))
    assert resp.status_code == 200


def _speech(call_id: str, text: str, **extra: object) -> dict[str, object]:
    # A unique event_id per call: two speech turns on the same call would otherwise share the
    # mock provider's default derivation (call_id + status) and collide in the webhook_events
    # idempotency ledger, silently dropping the second turn as a "duplicate".
    extra.setdefault("event_id", f"{call_id}:speech:{uuid.uuid4().hex[:8]}")
    return voice_event(
        call_id, status="in_progress", event_type="speech", speech_text=text, **extra
    )


# ------------------------------------------------------------- 1/2/3/4: speech -> text -> reply -> speech


async def test_customer_speech_is_transcribed_answered_and_spoken_back(
    client, voi, fake_llm
) -> None:  # type: ignore[no-untyped-def]
    await _start_call(client)
    fake_llm.queue(turn("Thanks Rahul, may I know your location?", customer_name="Rahul"))

    resp = await post_voice(
        client, _speech("vc-turn", "Hi, my name is Rahul and my AC isn't cooling")
    )
    assert resp.status_code == 200
    (result,) = resp.json()["turns"]

    # 2. transcription
    assert result["transcript"] == "Hi, my name is Rahul and my AC isn't cooling"
    # 3. AI response
    assert result["reply_text"] == "Thanks Rahul, may I know your location?"
    assert result["handled_by"] == "assistant" and result["needs_human"] is False
    # 4. response-to-speech
    assert result["reply_audio_encoding"] == "text/plain;mock=1"
    assert base64.b64decode(result["reply_audio_base64"]).decode() == result["reply_text"]

    # Stored on the existing Conversation/Message architecture, channel="voice", no new table.
    (conversation,) = await voi.conversations()
    assert conversation.channel == "voice"
    msgs = await voi.messages()
    customer_msg = next(m for m in msgs if m.direction == "inbound")
    ai_msg = next(m for m in msgs if m.direction == "outbound")
    assert (customer_msg.sender_type, customer_msg.body) == (
        "customer",
        "Hi, my name is Rahul and my AC isn't cooling",
    )
    assert (ai_msg.sender_type, ai_msg.body) == ("ai", "Thanks Rahul, may I know your location?")


async def test_speech_delivered_as_raw_audio_is_transcribed_via_speech_to_text(
    client, voi, fake_llm
) -> None:  # type: ignore[no-untyped-def]
    """When a provider hands raw audio instead of already-transcribed text, run_voice_turn calls
    the provider's own speech_to_text. The mock provider's webhook JSON contract (Phase B/C) only
    ever carries already-transcribed speech_text, so this exercises the audio path directly at the
    service layer - the same entry point a provider that hands audio would reach either way."""
    await _start_call(client, "vc-audio")
    (conversation,) = await voi.conversations()
    (call,) = await voi.calls()
    fake_llm.queue(turn("Got it, checking now."))
    settings = get_settings()
    adapter = MockVoiceProvider(settings)

    async with voi.maker() as session:
        result = await run_voice_turn(
            session,
            adapter,
            fake_llm,
            settings,
            business_id=voi.business_id,
            conversation_id=conversation.id,
            call_id=call.id,
            speech_text=None,
            speech_audio=b"My AC is broken",
            speech_audio_encoding=MOCK_ENCODING,
        )
    assert (
        result.transcript == "My AC is broken"
    )  # transcribed via speech_to_text, not passed through
    assert result.reply_text == "Got it, checking now."
    assert result.reply_audio is not None and result.reply_audio.audio == b"Got it, checking now."


# --------------------------------------------------------------------- 5: lead information extraction


async def test_lead_information_extracted_by_the_model_is_merged_into_the_existing_lead(
    client, voi, fake_llm
) -> None:  # type: ignore[no-untyped-def]
    await _start_call(client, "vc-lead")
    fake_llm.queue(
        turn(
            "Thanks, I've noted that. Checking availability now.",
            customer_name="Rahul",
            service_requested="AC repair",
            location="Peelamedu",
            preferred_date="2026-09-25",
            urgency="normal",
        )
    )
    resp = await post_voice(
        client, _speech("vc-lead", "My name is Rahul, I need AC repair in Peelamedu on the 25th")
    )
    assert resp.status_code == 200

    (lead,) = await voi.leads()
    assert lead.customer_name == "Rahul"
    assert lead.service_type == "AC repair"
    assert lead.location == "Peelamedu"
    assert str(lead.preferred_date) == "2026-09-25"
    # The lead was merged by the engine's own validated pipeline, not written directly here.
    assert lead.qualification_status in ("pending", "qualified", "not_qualified")


# ------------------------------------------------------------------------------- 6: safety guardrail


async def test_an_invented_price_is_never_spoken_the_retry_produces_a_clean_reply(
    client, voi, fake_llm
) -> None:  # type: ignore[no-untyped-def]
    """The model's first attempt invents a price; app.services.ai.guardrails.check_reply catches it
    and the engine retries. Only the clean second reply may ever reach storage or text-to-speech -
    proving the AI never invents/says a price, exactly as required."""
    await _start_call(client, "vc-price")
    fake_llm.queue(
        turn("A visit will cost ₹500, we can send someone right away."),
        turn("I've noted your request; the team will confirm the cost and timing."),
    )
    resp = await post_voice(client, _speech("vc-price", "How much for an AC repair visit?"))
    assert resp.status_code == 200
    (result,) = resp.json()["turns"]

    assert (
        result["reply_text"]
        == "I've noted your request; the team will confirm the cost and timing."
    )
    assert "₹" not in result["reply_text"] and "500" not in result["reply_text"]
    assert base64.b64decode(result["reply_audio_base64"]).decode() == result["reply_text"]

    msgs = await voi.messages()
    ai_msgs = [m for m in msgs if m.direction == "outbound"]
    assert all("₹" not in m.body and "500" not in m.body for m in ai_msgs)


# ---------------------------------------------------------------------------------- 7: human request


async def test_a_customer_request_for_a_human_forces_handoff_regardless_of_the_model(
    client, voi, fake_llm
) -> None:  # type: ignore[no-untyped-def]
    await _start_call(client, "vc-human")
    fake_llm.queue(
        turn("Sure, I can help with that myself.")
    )  # the model does not want to hand off
    resp = await post_voice(client, _speech("vc-human", "Please connect me to a human, not a bot"))
    assert resp.status_code == 200
    (result,) = resp.json()["turns"]

    assert result["needs_human"] is True
    assert result["reply_text"].startswith(templates.human_requested_reply("CoolAir Services"))
    # Phase G: a real transfer was attempted too (no owner_phone on file here, so honestly not
    # completed - see tests/integration/test_voice_handoff.py for the completed-transfer case).
    assert result["transfer"] == {"attempted": True, "transferred": False, "reason": "no_target"}

    (conversation,) = await voi.conversations()
    assert conversation.needs_human is True
    assert conversation.handoff_reason == "customer_requested_human"


# ------------------------------------------------------------------------------ 8: invalid AI output


async def test_ai_output_that_fails_validation_twice_degrades_to_a_safe_canned_reply(
    client, voi, fake_llm
) -> None:  # type: ignore[no-untyped-def]
    """AssistantTurn requires "reply" and "lead"; a payload missing them fails Pydantic validation.
    Both scripted attempts are invalid, so the engine's corrective retry cannot recover and falls
    back - never sending malformed or fabricated content to the customer."""
    await _start_call(client, "vc-invalid")
    fake_llm.queue({"reply": "hi"}, {"nonsense": True})  # both missing/violate the schema
    resp = await post_voice(client, _speech("vc-invalid", "Hello, is anyone there?"))
    assert resp.status_code == 200
    (result,) = resp.json()["turns"]

    assert result["handled_by"] == "fallback"
    assert result["reply_text"].startswith(templates.handoff_reply("CoolAir Services"))
    assert result["needs_human"] is True
    assert result["transfer"]["attempted"] is True and result["transfer"]["transferred"] is False

    (conversation,) = await voi.conversations()
    assert conversation.needs_human is True
    assert conversation.handoff_reason == "assistant_invalid_output"


# -------------------------------------------------------------------------- 9: AI provider failure


async def test_an_ai_provider_failure_degrades_safely_and_still_speaks_a_reply(
    client, voi, fake_llm
) -> None:  # type: ignore[no-untyped-def]
    """Claude itself is unreachable (a timeout). The engine catches this without retrying (a
    provider outage will not clear up between two calls a second apart) and falls back - the
    customer is never left in silence, and nothing is invented in place of a real answer."""
    await _start_call(client, "vc-fail")
    fake_llm.queue(llm_error("timeout"))
    resp = await post_voice(client, _speech("vc-fail", "Hello?"))
    assert resp.status_code == 200
    (result,) = resp.json()["turns"]

    assert result["handled_by"] == "fallback"
    assert result["reply_text"].startswith(templates.handoff_reply("CoolAir Services"))
    assert result["reply_audio_encoding"] == "text/plain;mock=1"  # still spoken, not left silent
    assert result["needs_human"] is True

    (conversation,) = await voi.conversations()
    assert conversation.handoff_reason == "assistant_timeout"
