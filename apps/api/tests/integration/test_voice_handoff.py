"""Voice human handoff (Phase G): an existing handoff decision turned into a real telephony
transfer, using app.services.voice.handoff.maybe_transfer.

The DECISION to hand off (needs_human / handoff_reason / handoff_at / ai_enabled=False) is made
entirely by the existing, unmodified app.services.ai.engine and its safety nets - nothing here
duplicates or second-guesses it. These tests only prove the voice-specific "last mile": a real
transfer_call() attempt, at most once per call, and honest, non-fabricated language about whether
it actually succeeded.
"""

import uuid

import pytest

from app.core.config import Settings
from app.integrations.voice import factory as voice_factory
from app.integrations.voice.base import VoiceProviderError
from app.services.ai import templates
from tests.fakes import turn
from tests.voice_helpers import CALLER, Voi, post_voice, voice_event

OWNER_PHONE = "+919000000001"


@pytest.fixture
async def voi(client, engine, make_user, onboard) -> Voi:  # type: ignore[no-untyped-def]
    owner = await make_user("owner")
    business = await onboard(owner, "CoolAir Services")
    ctx = Voi(owner, uuid.UUID(business["id"]), engine)
    await ctx.add_number()
    return ctx


async def _start_call(client, call_id: str, *, caller: str = CALLER) -> None:  # type: ignore[no-untyped-def]
    resp = await post_voice(client, voice_event(call_id, caller=caller, status="ringing"))
    assert resp.status_code == 200


def _speech(call_id: str, text: str, *, caller: str = CALLER) -> dict[str, object]:
    # A unique event_id per turn: two speech turns on the same call would otherwise collide in
    # the webhook_events idempotency ledger (the mock provider's default event_id is call_id +
    # status, which repeats for consecutive "in_progress" turns) and the second would be silently
    # dropped as a duplicate.
    return voice_event(
        call_id,
        caller=caller,
        status="in_progress",
        event_type="speech",
        speech_text=text,
        event_id=f"{call_id}:speech:{uuid.uuid4().hex[:8]}",
    )


# --------------------------------------------------------------------------- 1: successful transfer


async def test_a_confirmed_transfer_is_only_ever_claimed_after_the_provider_confirms_it(
    client, voi, fake_llm
) -> None:  # type: ignore[no-untyped-def]
    await voi.set_owner_phone(OWNER_PHONE)
    await _start_call(client, "vc-transfer-ok")
    # Two invalid model outputs -> the engine's own retry budget is exhausted -> "AI cannot answer
    # reliably" -> needs_human, without any human-request keyword from the customer at all.
    fake_llm.queue({"reply": "hi"}, {"nonsense": True})
    resp = await post_voice(client, _speech("vc-transfer-ok", "Hello, is anyone there?"))
    assert resp.status_code == 200
    (result,) = resp.json()["turns"]

    assert result["needs_human"] is True
    assert result["transfer"] == {"attempted": True, "transferred": True, "reason": "transferred"}
    assert result["reply_text"].endswith("Connecting you now, please hold.")
    # The template text never claimed a transfer on its own; only the last line (spoken only after
    # the provider confirmed) does.
    assert "connect" not in templates.handoff_reply("CoolAir Services").lower()

    (call,) = await voi.calls()
    assert call.status == "transferred"
    (conversation,) = await voi.conversations()
    assert conversation.state["voice_handoff"] == {
        "attempted": True,
        "transferred": True,
        "reason": "transferred",
        "target": OWNER_PHONE,
        "provider_ref": f"mock-xfer-{call.provider_call_id}",
    }

    # A further turn on the same (now human-handled) call never attempts a second transfer.
    resp2 = await post_voice(client, _speech("vc-transfer-ok", "Hello? Still there?"))
    assert resp2.status_code == 200
    result2 = resp2.json()["turns"][0]
    assert result2["transfer"] == {
        "attempted": False,
        "transferred": True,
        "reason": "already_attempted",
    }
    assert result2["reply_text"] is None  # nothing new to say; already handed off


# ------------------------------------------------------------------------------- 2: failed transfer


async def test_a_failed_transfer_is_never_claimed_to_have_happened(
    client, voi, monkeypatch, fake_llm
) -> None:  # type: ignore[no-untyped-def]
    await voi.set_owner_phone(OWNER_PHONE)
    _fail_the_next_transfer(monkeypatch, kind="call_not_active")
    await _start_call(client, "vc-transfer-fail")

    fake_llm.queue(turn("Sure, I can help with that myself."))
    resp = await post_voice(client, _speech("vc-transfer-fail", "Please connect me to a human"))
    assert resp.status_code == 200
    (result,) = resp.json()["turns"]

    assert result["transfer"] == {"attempted": True, "transferred": False, "reason": "failed"}
    assert "wasn't able to connect" in result["reply_text"]
    assert "connecting you now" not in result["reply_text"].lower()  # never claimed

    (call,) = await voi.calls()
    assert call.status != "transferred"


# --------------------------------------------------------------------------- 3: unavailable human


async def test_no_owner_phone_on_file_never_attempts_a_transfer(client, voi, fake_llm) -> None:  # type: ignore[no-untyped-def]
    # voi's business has no owner_phone (the default from onboarding) - nothing to reach.
    await _start_call(client, "vc-no-human")
    fake_llm.queue(turn("I understand."))
    resp = await post_voice(client, _speech("vc-no-human", "Can I speak to a person please"))
    assert resp.status_code == 200
    (result,) = resp.json()["turns"]

    assert result["transfer"] == {"attempted": True, "transferred": False, "reason": "no_target"}
    assert "no one available" in result["reply_text"].lower()

    (call,) = await voi.calls()
    assert call.status != "transferred"


# ----------------------------------------------------------------------- 4: customer asks for human


async def test_an_explicit_customer_request_triggers_a_real_transfer_attempt(
    client, voi, fake_llm
) -> None:  # type: ignore[no-untyped-def]
    await voi.set_owner_phone(OWNER_PHONE)
    await _start_call(client, "vc-ask-human")
    fake_llm.queue(
        turn("Sure, I can help with that myself.")
    )  # the model itself refuses to hand off
    resp = await post_voice(client, _speech("vc-ask-human", "I want to talk to a real person"))
    assert resp.status_code == 200
    (result,) = resp.json()["turns"]

    assert result["reply_text"].startswith(templates.human_requested_reply("CoolAir Services"))
    assert result["transfer"] == {"attempted": True, "transferred": True, "reason": "transferred"}
    (conversation,) = await voi.conversations()
    assert (
        conversation.handoff_reason == "customer_requested_human"
    )  # the existing safety net's own reason
    assert conversation.ai_enabled is False


# ------------------------------------------------------------------------- 5: emergency escalation


async def test_an_emergency_triggers_a_transfer_after_the_safety_reply_is_spoken(
    client, voi, fake_llm
) -> None:  # type: ignore[no-untyped-def]
    await voi.set_owner_phone(OWNER_PHONE)
    await _start_call(client, "vc-emergency")
    fake_llm.queue(turn("Let me get some details.", urgency="normal"))  # the model misses it
    resp = await post_voice(client, _speech("vc-emergency", "I smell gas, please help"))
    assert resp.status_code == 200
    (result,) = resp.json()["turns"]

    # The existing emergency safety text is spoken first, then (and only then, since it is now
    # confirmed) the transfer.
    assert result["reply_text"].startswith(templates.emergency_reply("CoolAir Services"))
    assert result["reply_text"].endswith("Connecting you now, please hold.")
    assert result["transfer"]["transferred"] is True

    (lead,) = await voi.leads()
    assert lead.urgency == "emergency"
    (call,) = await voi.calls()
    assert call.status == "transferred"


# ---------------------------------------------------------------------------- 6: provider failure


async def test_a_provider_outage_degrades_honestly_regardless_of_what_triggered_the_handoff(
    client, voi, monkeypatch, fake_llm
) -> None:  # type: ignore[no-untyped-def]
    await voi.set_owner_phone(OWNER_PHONE)
    _fail_the_next_transfer(monkeypatch, kind="transient")
    await _start_call(client, "vc-provider-down")

    fake_llm.queue(turn("Let me check on that.", urgency="normal"))
    resp = await post_voice(
        client, _speech("vc-provider-down", "There's smoke coming from the unit")
    )
    assert resp.status_code == 200
    (result,) = resp.json()["turns"]

    assert result["reply_text"].startswith(templates.emergency_reply("CoolAir Services"))
    assert "wasn't able to connect" in result["reply_text"]
    assert result["transfer"] == {"attempted": True, "transferred": False, "reason": "failed"}
    (call,) = await voi.calls()
    assert call.status != "transferred"
    # The conversation is still flagged for a person even though the transfer itself failed.
    (conversation,) = await voi.conversations()
    assert conversation.needs_human is True


# --------------------------------------------------------------------------------------- helpers


def _fail_the_next_transfer(monkeypatch: pytest.MonkeyPatch, *, kind: str) -> None:
    """Makes every MockVoiceProvider the webhook builds for the rest of this test raise on
    transfer_call(). Patches the factory function at the seam the webhook itself calls it through
    (app.api.webhooks.voice.build_provider), the same way other webhook tests patch a single
    collaborator rather than reaching into an instance the route never exposes."""
    real_build = voice_factory.build_provider

    def build_and_break(name: str, settings: Settings) -> object:
        adapter = real_build(name, settings)
        if adapter is not None:
            adapter.transfer_error = VoiceProviderError(f"simulated {kind}", kind=kind)
        return adapter

    monkeypatch.setattr("app.api.webhooks.voice.build_provider", build_and_break)
