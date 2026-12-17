"""AI Voice dashboard API (Phase I backend support): GET /api/v1/voice/calls,
/voice/calls/{id}, /voice/status, /voice/analytics. Read-only; every field traced back to
app.services.voice.dashboard/analytics (Phases H/I) over the existing tables.
"""

import uuid

import pytest

from tests.fakes import turn
from tests.voice_helpers import CALLER, Voi, post_voice, voice_event

API = "/api/v1"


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


# --------------------------------------------------------------------------------- /voice/calls


async def test_list_voice_calls_shows_real_data_from_the_existing_backend(
    client, voi, fake_llm
) -> None:  # type: ignore[no-untyped-def]
    await _start_call(client, "vc-dash-1")
    fake_llm.queue(turn("Thanks, what's your location?", customer_name="Rahul"))
    await post_voice(client, _speech("vc-dash-1", "Hi, this is Rahul, my AC isn't cooling"))
    await post_voice(client, voice_event("vc-dash-1", status="completed", duration=90))

    resp = await client.get(f"{API}/voice/calls", headers=voi.owner.headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 1
    (call,) = body["items"]
    assert call["customer_name"] == "Rahul"
    assert call["phone"] == CALLER
    assert call["status"] == "completed"
    assert call["duration_seconds"] == 90
    assert call["ai_outcome"] in ("follow_up_required", "qualified", "human_handoff", "appointment")


async def test_an_empty_business_shows_no_calls_not_fake_ones(client, voi) -> None:  # type: ignore[no-untyped-def]
    resp = await client.get(f"{API}/voice/calls", headers=voi.owner.headers)
    assert resp.status_code == 200
    assert resp.json() == {"items": [], "total": 0, "limit": 25, "offset": 0}


# ------------------------------------------------------------------------- /voice/calls/{id}


async def test_call_detail_includes_the_real_stored_transcript(client, voi, fake_llm) -> None:  # type: ignore[no-untyped-def]
    await _start_call(client, "vc-dash-2")
    fake_llm.queue(turn("Got it, checking now."))
    await post_voice(client, _speech("vc-dash-2", "My AC isn't cooling"))

    listed = await client.get(f"{API}/voice/calls", headers=voi.owner.headers)
    call_id = listed.json()["items"][0]["id"]

    resp = await client.get(f"{API}/voice/calls/{call_id}", headers=voi.owner.headers)
    assert resp.status_code == 200
    detail = resp.json()
    bodies = [m["body"] for m in detail["messages"]]
    assert "My AC isn't cooling" in bodies
    assert "Got it, checking now." in bodies
    assert detail["customer_turns"] == 1 and detail["ai_turns"] == 1


async def test_a_missing_call_id_is_not_found(client, voi) -> None:  # type: ignore[no-untyped-def]
    resp = await client.get(f"{API}/voice/calls/{uuid.uuid4()}", headers=voi.owner.headers)
    assert resp.status_code == 404


# ----------------------------------------------------------------------------------- /voice/status


async def test_status_reports_setup_required_when_nothing_is_configured(
    client, make_user, onboard, engine
) -> None:  # type: ignore[no-untyped-def]
    owner = await make_user("owner-bare")
    await onboard(owner, "Bare Business")
    resp = await client.get(f"{API}/voice/status", headers=owner.headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["configured"] is False and body["active"] is False
    assert body["reason"] == "no_voice_number"


async def test_status_is_active_only_once_a_number_is_registered_and_ai_is_on(client, voi) -> None:  # type: ignore[no-untyped-def]
    resp = await client.get(f"{API}/voice/status", headers=voi.owner.headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["configured"] is True  # voi's fixture already registers a number
    assert body["ai_enabled"] is True  # the default
    assert body["active"] is True
    assert body["reason"] is None


# -------------------------------------------------------------------------------- /voice/analytics


async def test_analytics_counts_only_real_calls_never_a_fabricated_trend(
    client, voi, fake_llm
) -> None:  # type: ignore[no-untyped-def]
    resp = await client.get(f"{API}/voice/analytics", headers=voi.owner.headers)
    assert resp.status_code == 200
    empty = resp.json()
    assert empty["total_calls"] == 0
    assert empty["calls_per_day"] == []
    assert empty["outcomes"] == {
        "qualified": 0,
        "not_qualified": 0,
        "human_handoff": 0,
        "appointment": 0,
        "follow_up_required": 0,
    }

    await _start_call(client, "vc-dash-3")
    await post_voice(client, voice_event("vc-dash-3", status="completed", duration=60))
    resp2 = await client.get(f"{API}/voice/analytics", headers=voi.owner.headers)
    body = resp2.json()
    assert body["total_calls"] == 1 and body["completed_calls"] == 1
    assert body["avg_duration_seconds"] == 60


# ------------------------------------------------------------------------- tenant isolation


async def test_voice_dashboard_data_never_crosses_tenants(
    client, voi, fake_llm, make_user, onboard, engine
) -> None:  # type: ignore[no-untyped-def]
    await _start_call(client, "vc-dash-4")
    fake_llm.queue(turn("Noted."))
    await post_voice(client, _speech("vc-dash-4", "Hello"))

    other_owner = await make_user("owner2")
    await onboard(other_owner, "Second Business")

    resp = await client.get(f"{API}/voice/calls", headers=other_owner.headers)
    assert resp.status_code == 200 and resp.json()["items"] == []

    listed = await client.get(f"{API}/voice/calls", headers=voi.owner.headers)
    call_id = listed.json()["items"][0]["id"]
    detail = await client.get(f"{API}/voice/calls/{call_id}", headers=other_owner.headers)
    assert detail.status_code == 404  # never leaks another business's call, even by guessed id
