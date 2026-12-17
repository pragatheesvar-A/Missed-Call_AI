"""AI Voice webhook end to end (Phase C): a mock voice provider callback becomes a call record and,
on an inbound call's first turn, a lead + conversation - reusing the same tables, idempotency
ledger and business lookup as the telephony webhook. No AI engine call happens here (Phase D);
these tests only prove the webhook/call-lifecycle layer itself.
"""

import asyncio
import uuid

import pytest
from sqlalchemy import select

from app.db.models import Conversation, Customer, Lead
from tests.voice_helpers import CALLER, VOICE_NUMBER, Voi, enable_voice, post_voice, voice_event


@pytest.fixture
async def voi(client, engine, make_user, onboard) -> Voi:  # type: ignore[no-untyped-def]
    owner = await make_user("owner")
    business = await onboard(owner, "CoolAir Services")
    ctx = Voi(owner, uuid.UUID(business["id"]), engine)
    await ctx.add_number()
    return ctx


# ------------------------------------------------------------------ incoming call / call creation


async def test_an_incoming_call_creates_a_call_a_lead_and_a_conversation(client, voi) -> None:  # type: ignore[no-untyped-def]
    resp = await post_voice(client, voice_event("vc-1", status="ringing"))
    # "turns" (Phase D+) is only ever populated for SPEECH events; a plain "ringing" event never
    # reaches the AI engine, so it stays empty here.
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "events": 1, "turns": []}

    (call,) = await voi.calls()
    assert (call.provider, call.provider_call_id, call.direction) == (
        "voice:mock",
        "vc-1",
        "inbound",
    )
    assert (call.from_phone, call.to_phone, call.status) == (CALLER, VOICE_NUMBER, "ringing")

    (lead,) = await voi.leads()
    (customer,) = await voi.customers()
    assert customer.phone == CALLER
    assert (lead.source, lead.source_call_id, lead.status) == ("voice_call", "vc-1", "new")
    assert call.lead_id == lead.id

    (conversation,) = await voi.conversations()
    assert (conversation.lead_id, conversation.customer_id, conversation.channel) == (
        lead.id,
        customer.id,
        "voice",
    )


async def test_a_call_that_starts_with_speech_instead_of_ringing_still_opens_a_lead(
    client, voi
) -> None:  # type: ignore[no-untyped-def]
    """Not every vendor sends a distinct "call started" callback first; the first inbound event for
    an unseen call_id must open the lead regardless of which event type it is."""
    resp = await post_voice(
        client,
        voice_event(
            "vc-2", status="in_progress", event_type="speech", speech_text="My AC isn't cooling"
        ),
    )
    assert resp.status_code == 200
    (lead,) = await voi.leads()
    assert lead.source_call_id == "vc-2"


# --------------------------------------------------------------------------- call lifecycle / completion


async def test_call_completion_updates_status_and_duration_without_opening_a_second_lead(
    client, voi
) -> None:  # type: ignore[no-untyped-def]
    await post_voice(client, voice_event("vc-3", status="ringing"))
    resp = await post_voice(client, voice_event("vc-3", status="completed", duration=47))
    assert resp.status_code == 200

    (call,) = await voi.calls()
    assert (call.status, call.duration_seconds) == ("completed", 47)
    assert len(await voi.leads()) == 1  # the same lead the ringing event opened
    assert len(await voi.conversations()) == 1  # never a second conversation for the same call


async def test_status_only_moves_forward_a_late_ringing_cannot_undo_completed(client, voi) -> None:  # type: ignore[no-untyped-def]
    await post_voice(client, voice_event("vc-4", status="ringing"))
    await post_voice(client, voice_event("vc-4", status="completed", duration=10))
    await post_voice(client, voice_event("vc-4", status="ringing", event_id="vc-4:late-retry"))

    (call,) = await voi.calls()
    assert call.status == "completed"  # the late "ringing" is recorded but never adopted


async def test_a_call_from_the_businesss_own_number_never_opens_a_lead(client, voi) -> None:  # type: ignore[no-untyped-def]
    resp = await post_voice(client, voice_event("vc-5", caller=VOICE_NUMBER, status="ringing"))
    assert resp.status_code == 200
    assert await voi.leads() == []
    (call,) = await voi.calls()
    assert call.lead_id is None


# ----------------------------------------------------------------------------------- idempotency


async def test_a_redelivered_webhook_is_processed_once(client, voi) -> None:  # type: ignore[no-untyped-def]
    body = voice_event("vc-6", status="ringing", event_id="vc-6:ringing")
    first = await post_voice(client, body)
    second = await post_voice(client, body)  # the exact same callback, redelivered
    assert first.status_code == 200 and second.status_code == 200

    assert len(await voi.calls()) == 1
    assert len(await voi.leads()) == 1
    (customer,) = await voi.customers()
    assert customer.phone == CALLER  # never a second customer row either


async def test_simultaneous_deliveries_of_one_event_are_processed_once(client, voi) -> None:  # type: ignore[no-untyped-def]
    body = voice_event("vc-7", status="ringing", event_id="vc-7:ringing")
    results = await asyncio.gather(*(post_voice(client, body) for _ in range(5)))
    assert all(r.status_code == 200 for r in results)
    assert len(await voi.calls()) == 1
    assert len(await voi.leads()) == 1


# --------------------------------------------------------------------------------- invalid webhook


async def test_an_invalid_payload_is_rejected(client, voi) -> None:  # type: ignore[no-untyped-def]
    resp = await post_voice(client, {"status": "ringing"})  # no call_id
    assert resp.status_code == 400 and resp.json()["error"]["code"] == "invalid_payload"
    assert await voi.calls() == []


async def test_malformed_json_is_rejected(client, voi) -> None:  # type: ignore[no-untyped-def]
    resp = await post_voice(client, content=b"{not json")
    assert resp.status_code == 400
    assert await voi.calls() == []


# -------------------------------------------------------------------------------- unknown provider


async def test_an_unknown_provider_is_rejected(client, voi) -> None:  # type: ignore[no-untyped-def]
    resp = await post_voice(
        client, voice_event("vc-8"), path="/api/webhooks/voice/some-future-vendor"
    )
    assert resp.status_code == 404 and resp.json()["error"]["code"] == "unknown_provider"


# -------------------------------------------------------------------------------- invalid signature


async def test_an_invalid_signature_is_rejected(client, voi) -> None:  # type: ignore[no-untyped-def]
    resp = await post_voice(client, voice_event("vc-9"), secret="wrong-secret")
    assert resp.status_code == 401 and resp.json()["error"]["code"] == "invalid_webhook"
    assert await voi.calls() == []
    assert await voi.events() == []  # never claimed in the ledger: auth happens before idempotency


async def test_a_missing_signature_header_is_rejected(client, voi) -> None:  # type: ignore[no-untyped-def]
    resp = await post_voice(client, voice_event("vc-10"), secret=None)
    assert resp.status_code == 401


# ------------------------------------------------------------------------------ provider failure


async def test_an_unconfigured_provider_fails_closed(client, voi, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    enable_voice(monkeypatch, voice_mock_secret=None)
    resp = await post_voice(client, voice_event("vc-11"))
    assert resp.status_code == 503 and resp.json()["error"]["code"] == "webhook_not_configured"
    assert await voi.calls() == []


async def test_a_get_request_is_rejected_since_the_mock_provider_does_not_allow_get(
    client, voi
) -> None:  # type: ignore[no-untyped-def]
    resp = await post_voice(client, method="GET")
    assert resp.status_code == 405


# -------------------------------------------------------------------------------- tenant isolation


async def test_a_call_to_one_businesss_number_never_touches_another_business(
    client, voi, make_user, onboard, engine
) -> None:  # type: ignore[no-untyped-def]
    other_owner = await make_user("owner2")
    other_business = await onboard(other_owner, "Second Business")
    other = Voi(other_owner, uuid.UUID(other_business["id"]), engine)
    other_number = "+918041230001"
    await other.add_number(other_number)

    resp = await post_voice(client, voice_event("vc-12", to=VOICE_NUMBER, status="ringing"))
    assert resp.status_code == 200

    (call,) = await voi.calls()
    assert call.business_id == voi.business_id
    assert await other.calls() == []  # the other business sees nothing from this call

    async with voi.maker() as s:
        leads_for_other = (
            await s.scalars(select(Lead).where(Lead.business_id == other.business_id))
        ).all()
        assert leads_for_other == []
        convos_for_other = (
            await s.scalars(
                select(Conversation).where(Conversation.business_id == other.business_id)
            )
        ).all()
        assert convos_for_other == []
        customers_for_other = (
            await s.scalars(select(Customer).where(Customer.business_id == other.business_id))
        ).all()
        assert customers_for_other == []


async def test_a_call_to_an_unregistered_number_is_ignored_not_misrouted(client, voi) -> None:  # type: ignore[no-untyped-def]
    resp = await post_voice(client, voice_event("vc-13", to="+919999999999", status="ringing"))
    assert resp.status_code == 200  # acknowledged, but nothing is created for anyone
    assert await voi.calls() == []
    assert await voi.leads() == []
