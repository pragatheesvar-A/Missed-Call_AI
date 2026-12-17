"""Voice calls connected to the EXISTING lead qualification system (Phase E).

Nothing here re-implements qualification, priority or lead storage. Every assertion checks that
data the voice layer collected flows, unmodified, through app.services.qualification (the same
deterministic rules WhatsApp and missed-call leads use), app.services.priority (read by the leads
API, never written directly), and the existing Lead/Conversation/Message tables - the same tables
and the same GET /api/v1/leads endpoint the dashboard already uses for every other channel.
"""

import uuid

import pytest

from app.db.models import Conversation
from tests.fakes import turn
from tests.voice_helpers import CALLER, Voi, post_voice, voice_event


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


# ------------------------------------------------------------------------- 1: complete information


async def test_complete_information_qualifies_the_lead(client, voi, fake_llm) -> None:  # type: ignore[no-untyped-def]
    await _start_call(client, "vc-complete")
    fake_llm.queue(
        turn(
            "Thanks, I've noted everything. The team will confirm shortly.",
            customer_name="Rahul",
            service_requested="AC repair",
            location="Peelamedu",
            preferred_date="2026-09-25",
            preferred_time="evening",
            urgency="normal",
            customer_intent="book_visit",
        )
    )
    resp = await post_voice(client, _speech("vc-complete", "AC repair, Peelamedu, 25th evening"))
    assert resp.status_code == 200

    (lead,) = await voi.leads()
    assert lead.customer_name == "Rahul"
    assert lead.service_type == "AC repair"
    assert lead.location == "Peelamedu"
    assert str(lead.preferred_date) == "2026-09-25"
    assert lead.preferred_time == "evening"
    # All 5 required details on file + a book_visit intent -> the existing rules qualify it and
    # move it to the booking-requested stage (app.services.qualification._stage).
    assert lead.qualification_status == "qualified"
    assert lead.qualification_state == "BOOKING_REQUESTED"
    assert lead.status == "qualified"


# ----------------------------------------------------------------------- 2: incomplete information


async def test_incomplete_information_leaves_the_lead_pending_with_only_the_given_fields(
    client, voi, fake_llm
) -> None:  # type: ignore[no-untyped-def]
    await _start_call(client, "vc-partial")
    fake_llm.queue(
        turn("Got it, what's the address?", customer_name="Priya", service_requested="AC repair")
    )
    resp = await post_voice(client, _speech("vc-partial", "This is Priya, my AC needs repair"))
    assert resp.status_code == 200

    (lead,) = await voi.leads()
    assert (lead.customer_name, lead.service_type) == ("Priya", "AC repair")
    assert lead.location is None and lead.preferred_date is None and lead.preferred_time is None
    assert lead.qualification_status == "pending"  # missing details -> in_progress -> "pending"
    reasons = {r["code"]: r for r in lead.qualification_reasons}
    assert (
        "location" in reasons["missing_details"]["text"]
    )  # not silently dropped, just not yet known


# ------------------------------------------------------------------- 3: customer changes information


async def test_a_later_turn_overwrites_an_earlier_answer_not_merges_with_it(
    client, voi, fake_llm
) -> None:  # type: ignore[no-untyped-def]
    await _start_call(client, "vc-change")
    fake_llm.queue(turn("Noted, the 25th.", preferred_date="2026-09-25"))
    r1 = await post_voice(client, _speech("vc-change", "Can someone come on the 25th?"))
    assert r1.status_code == 200
    (lead,) = await voi.leads()
    assert str(lead.preferred_date) == "2026-09-25"

    fake_llm.queue(turn("No problem, I've updated it to the 26th.", preferred_date="2026-09-26"))
    r2 = await post_voice(client, _speech("vc-change", "Actually, make it the 26th instead"))
    assert r2.status_code == 200
    (lead_after,) = await voi.leads()
    assert str(lead_after.preferred_date) == "2026-09-26"  # the new answer, not both/either


# ------------------------------------------------------------------------------ 4: urgent request


async def test_an_emergency_keyword_forces_urgency_and_priority_regardless_of_the_model(
    client, voi, fake_llm
) -> None:  # type: ignore[no-untyped-def]
    await _start_call(client, "vc-urgent")
    fake_llm.queue(
        turn("I understand, let me get some details.", urgency="normal")
    )  # model misses it
    resp = await post_voice(client, _speech("vc-urgent", "I smell gas in the kitchen, please help"))
    assert resp.status_code == 200

    (lead,) = await voi.leads()
    assert lead.urgency == "emergency"
    assert lead.qualification_state == "URGENT"
    (conversation,) = await voi.conversations()
    assert conversation.needs_human is True

    # The dashboard's own priority computation (app.services.priority, read-only) reflects it too.
    api_lead = await _get_lead_via_api(client, voi, lead.id)
    assert api_lead["priority"] == "HOT"


# -------------------------------------------------------------------------- 5: unsupported request


async def test_a_service_the_business_does_not_offer_is_recorded_not_fabricated_or_blocked(
    client, voi, fake_llm
) -> None:  # type: ignore[no-untyped-def]
    """The AI must not invent a match to a service the business doesn't offer, and must not
    silently drop what the customer actually said either: it is recorded as stated, and the
    existing rules (not a new "unsupported" concept) score it lower without disqualifying it."""
    await _start_call(client, "vc-unsupported")
    fake_llm.queue(
        turn(
            "I'm not sure we offer that, but I've passed it to the team to confirm.",
            service_requested="haircut",
            customer_intent="ask_info",
        )
    )
    resp = await post_voice(client, _speech("vc-unsupported", "Do you do haircuts?"))
    assert resp.status_code == 200

    (lead,) = await voi.leads()
    assert (
        lead.service_type == "haircut"
    )  # recorded exactly as validated, never invented as a match
    assert lead.qualification_status != "disqualified"  # a service mismatch is not a blocker
    reasons = {r["code"]: r for r in lead.qualification_reasons}
    assert reasons["service_offered"]["points"] == 0
    assert "confirm" in reasons["service_offered"]["text"]


# ----------------------------------------------------------------------------- 6: human handoff


async def test_a_human_handoff_is_reflected_in_qualification_and_stays_open_for_a_person(
    client, voi, fake_llm
) -> None:  # type: ignore[no-untyped-def]
    await _start_call(client, "vc-handoff")
    fake_llm.queue(turn("Sure, I can help."))  # the model itself does not ask to hand off
    resp = await post_voice(
        client, _speech("vc-handoff", "I'd like to speak to a real person please")
    )
    assert resp.status_code == 200

    (lead,) = await voi.leads()
    assert lead.qualification_state == "NEEDS_HUMAN"
    (conversation,) = await voi.conversations()
    assert (conversation.needs_human, conversation.handoff_reason) == (
        True,
        "customer_requested_human",
    )
    api_lead = await _get_lead_via_api(client, voi, lead.id)
    assert api_lead["recommended_action"] == "reply_now"


# --------------------------------------------------------------------------- 7: duplicate customer


async def test_the_same_customer_calling_twice_extends_one_lead_not_two(
    client, voi, fake_llm
) -> None:  # type: ignore[no-untyped-def]
    await _start_call(client, "vc-first-call")
    fake_llm.queue(
        turn(
            "Thanks, what's your location?", customer_name="Arun", service_requested="AC gas refill"
        )
    )
    r1 = await post_voice(client, _speech("vc-first-call", "This is Arun, I need an AC gas refill"))
    assert r1.status_code == 200
    (lead_after_call_1,) = await voi.leads()
    (customer_after_call_1,) = await voi.customers()

    # A second, separate call from the same number (a hang-up and call-back, not a redelivery).
    await _start_call(client, "vc-second-call")
    fake_llm.queue(turn("Got it, noted the location.", location="Peelamedu"))
    r2 = await post_voice(client, _speech("vc-second-call", "I'm in Peelamedu, by the way"))
    assert r2.status_code == 200

    leads = await voi.leads()
    customers = await voi.customers()
    assert len(leads) == 1 and len(customers) == 1  # never duplicated
    assert leads[0].id == lead_after_call_1.id
    assert customers[0].id == customer_after_call_1.id
    # Both calls' information landed on the one lead.
    assert (leads[0].customer_name, leads[0].service_type, leads[0].location) == (
        "Arun",
        "AC gas refill",
        "Peelamedu",
    )
    calls = await voi.calls()
    assert len(calls) == 2 and len({c.lead_id for c in calls}) == 1  # both point at the same lead


# --------------------------------------------------------------------------- 8: cross-tenant isolation


async def test_voice_collected_lead_data_never_crosses_into_another_business(
    client, voi, make_user, onboard, engine, fake_llm
) -> None:  # type: ignore[no-untyped-def]
    other_owner = await make_user("owner2")
    other_business = await onboard(other_owner, "Second Business")
    other = Voi(other_owner, uuid.UUID(other_business["id"]), engine)
    await other.add_number("+918041230002")

    await _start_call(client, "vc-tenant-a")
    fake_llm.queue(turn("Thanks, noted.", customer_name="Deepa", service_requested="AC repair"))
    resp = await post_voice(client, _speech("vc-tenant-a", "This is Deepa, AC needs repair"))
    assert resp.status_code == 200

    # Business A has exactly the one lead, with the right data.
    (lead_a,) = await voi.leads()
    assert lead_a.customer_name == "Deepa"

    # Business B sees nothing - neither through direct DB reads nor through its own API view.
    assert await other.leads() == []
    assert await other.customers() == []
    assert await other.conversations() == []
    resp_b = await client.get("/api/v1/leads", headers=other.owner.headers)
    assert resp_b.status_code == 200 and resp_b.json()["items"] == []

    # And business A's own API view is unaffected by business B existing at all.
    resp_a = await client.get("/api/v1/leads", headers=voi.owner.headers)
    assert resp_a.status_code == 200
    assert [item["id"] for item in resp_a.json()["items"]] == [str(lead_a.id)]


# ----------------------------------------------------------------- dashboard visibility (existing API)


async def test_the_existing_leads_dashboard_endpoint_shows_the_voice_generated_lead(
    client, voi, fake_llm
) -> None:  # type: ignore[no-untyped-def]
    await _start_call(client, "vc-dashboard")
    fake_llm.queue(
        turn(
            "Thanks, I've passed this on.",
            customer_name="Kumar",
            service_requested="AC installation",
            location="Peelamedu",
            preferred_date="2026-09-27",
            preferred_time="morning",
            customer_intent="book_visit",
        )
    )
    resp = await post_voice(
        client, _speech("vc-dashboard", "AC installation in Peelamedu, 27th morning")
    )
    assert resp.status_code == 200
    (lead,) = await voi.leads()

    api_lead = await _get_lead_via_api(client, voi, lead.id)
    assert api_lead["source"] == "voice_call"
    assert api_lead["customer_name"] == "Kumar"
    assert api_lead["service_type"] == "AC installation"
    assert api_lead["conversation_id"] is not None
    assert api_lead["priority"] in ("HOT", "WARM", "COLD")  # computed, never a raw AI value

    # Same lead, in the plain list view too - exactly what the dashboard's lead list calls.
    listed = await client.get("/api/v1/leads", headers=voi.owner.headers)
    assert listed.status_code == 200
    ids = [item["id"] for item in listed.json()["items"]]
    assert str(lead.id) in ids

    # The conversation behind it is on the existing table, channel="voice" - nothing new.
    async with voi.maker() as session:
        conversation = await session.get(Conversation, uuid.UUID(api_lead["conversation_id"]))
        assert conversation is not None and conversation.channel == "voice"


async def _get_lead_via_api(client, voi, lead_id) -> dict[str, object]:  # type: ignore[no-untyped-def]
    resp = await client.get(f"/api/v1/leads/{lead_id}", headers=voi.owner.headers)
    assert resp.status_code == 200, resp.text
    return dict(resp.json())
