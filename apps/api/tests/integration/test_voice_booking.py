"""Voice calls connected to the EXISTING appointment booking system (Phase F).

No booking engine, availability service, calendar integration or appointment model was created or
modified. app.services.ai.engine.handle_customer_message already calls
app.services.scheduling.conversation_booking (offer real slots, verify and book on a valid
selection, never say "booked" before the calendar confirms) whenever it is given a calendar_factory
- which app.api.webhooks.voice already passes in (Phase D). The one real Phase F change was in
app.services.voice.turns: speaking the booking flow's own follow-up messages (a slot offer, "no
availability", a cancellation notice), which arrive separately from the AI's primary reply and were
previously never spoken to the caller.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.integrations.calendar.factory import get_calendar_factory
from tests.ai_helpers import in_days
from tests.booking_helpers import SpyCalendar, book, connect_calendar
from tests.fakes import turn
from tests.voice_helpers import CALLER, Voi, post_voice, voice_event

READY = dict(
    customer_name="Priya",
    service_requested="AC not cooling",
    location="Indiranagar, Bengaluru",
    preferred_time="10am",
    customer_intent="book_visit",
)


@pytest.fixture
async def voi(client, app, engine, make_user, onboard) -> Voi:  # type: ignore[no-untyped-def]
    owner = await make_user("owner")
    business = await onboard(owner, "CoolAir Services")
    ctx = Voi(owner, uuid.UUID(business["id"]), engine)
    await ctx.add_number()
    return ctx


async def _use_calendar(app, voi, calendar: SpyCalendar | None = None) -> SpyCalendar:  # type: ignore[no-untyped-def]
    """Mirrors tests/integration/test_booking_conversation.py's setup(): a connected mock calendar,
    wired the same way the real webhook resolves it (Depends(get_calendar_factory))."""
    calendar = calendar or SpyCalendar()
    app.dependency_overrides[get_calendar_factory] = lambda: lambda connection: calendar
    async with voi.maker() as session:
        await connect_calendar(session, str(voi.business_id))
    return calendar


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


async def _reach_offer(client, voi, fake_llm, call_id: str) -> dict[str, object]:  # type: ignore[no-untyped-def]
    """Give every required detail plus a booking intent in one turn, and return that turn's result."""
    fake_llm.queue(
        turn("Thanks Priya, I've got everything I need.", preferred_date=in_days(2), **READY)
    )
    resp = await post_voice(
        client, _speech(call_id, "Priya, AC not cooling, Indiranagar, around 10am please")
    )
    assert resp.status_code == 200
    return resp.json()["turns"][0]  # type: ignore[no-any-return]


# --------------------------------------------------------------------------------- 1: available slot


async def test_a_qualified_request_is_offered_real_open_times_never_invented_ones(
    client, voi, app, fake_llm
) -> None:  # type: ignore[no-untyped-def]
    calendar = await _use_calendar(app, voi)
    result = await _reach_offer(client, voi, fake_llm, "vc-offer")

    assert "Reply with the number" in result["reply_text"]
    assert len(result["reply_messages"]) == 2  # the assistant's own reply + the offer, both spoken
    assert calendar.calls_to("list_busy")  # the offer came from a real calendar lookup
    assert "booked" not in result["reply_text"].lower()  # nothing is confirmed yet
    assert await voi.appointments() == []

    (conversation,) = await voi.conversations()
    assert conversation.state["booking"]["phase"] == "offered"


# ------------------------------------------------------------------------------- 2: unavailable slot


async def test_no_open_times_hands_off_and_invents_nothing(client, voi, app, fake_llm) -> None:  # type: ignore[no-untyped-def]
    await _use_calendar(app, voi)
    await voi.set_settings(working_hours={})  # nowhere is open
    result = await _reach_offer(client, voi, fake_llm, "vc-none")

    assert "couldn't find an open time" in result["reply_text"]
    assert await voi.appointments() == []
    (conversation,) = await voi.conversations()
    assert conversation.handoff_reason == "no_availability" and conversation.needs_human is True


# ----------------------------------------------------------------------------- 3: conflicting booking


async def test_a_slot_taken_between_the_offer_and_the_choice_is_never_booked(
    client, voi, app, fake_llm
) -> None:  # type: ignore[no-untyped-def]
    calendar = await _use_calendar(app, voi)
    await _reach_offer(client, voi, fake_llm, "vc-conflict")

    (conversation,) = await voi.conversations()
    first_slot = conversation.state["booking"]["slots"][0]
    start = datetime.fromisoformat(first_slot)
    # Someone else's event lands on the first offered slot after it was offered (a genuine race).
    calendar.add_external_event(start, start + timedelta(hours=1))

    resp = await post_voice(client, _speech("vc-conflict", "the first one please"))
    assert resp.status_code == 200
    (result,) = resp.json()["turns"]
    assert "just taken" in result["reply_text"]

    # app.services.scheduling.booking.book_appointment's own availability re-check
    # (enforce_availability=True, the default handle_offer_reply uses) runs BEFORE any Appointment
    # row is created - find_slots() itself already excludes the newly-busy time, so this conflict
    # is caught before anything is held, not after (verified directly: no row of any status here).
    assert await voi.appointments() == []
    (conversation_after,) = await voi.conversations()
    assert conversation_after.state["booking"]["phase"] == "offered"  # re-offered, not abandoned


# ------------------------------------------------------------------------- 4: customer changes slot


async def test_an_ambiguous_reply_is_re_offered_then_a_clear_choice_books_that_one(
    client, voi, app, fake_llm
) -> None:  # type: ignore[no-untyped-def]
    await _use_calendar(app, voi)
    await voi.set_settings(auto_confirm_appointments=True)
    await _reach_offer(client, voi, fake_llm, "vc-change")
    (conversation,) = await voi.conversations()
    slots = conversation.state["booking"]["slots"]

    # A number outside the offered range is what app.services.scheduling.selection.parse_selection
    # itself calls "ambiguous" (as opposed to "none": unrecognisable, which is not about the offer
    # at all and would correctly go to the model instead - see test_voice_ai_turn.py for that case).
    ambiguous = await post_voice(client, _speech("vc-change", "option 9 please"))
    assert ambiguous.status_code == 200
    assert "wasn't sure which one" in ambiguous.json()["turns"][0]["reply_text"]
    assert await voi.appointments() == []  # nothing booked from the ambiguous reply

    picked = await post_voice(client, _speech("vc-change", "option 2 please"))
    assert picked.status_code == 200
    result = picked.json()["turns"][0]
    assert "booked" in result["reply_text"].lower() and "confirmed" in result["reply_text"].lower()

    (appointment,) = await voi.appointments()
    assert appointment.status == "confirmed"
    assert appointment.starts_at == datetime.fromisoformat(slots[1]).astimezone(UTC)


# ------------------------------------------------------------------------------------ 5: cancellation


async def test_a_confirmed_appointment_is_cancelled_only_after_the_calendar_confirms_it(
    client, voi, app, fake_llm
) -> None:  # type: ignore[no-untyped-def]
    await _use_calendar(app, voi)
    await voi.set_settings(auto_confirm_appointments=True)
    await _reach_offer(client, voi, fake_llm, "vc-cancel")
    await post_voice(client, _speech("vc-cancel", "the first one please"))
    (appointment,) = await voi.appointments()
    assert appointment.status == "confirmed"

    fake_llm.queue(turn("I'm sorry to hear that. I've cancelled it.", lead_status="lost"))
    resp = await post_voice(client, _speech("vc-cancel", "Actually, please cancel my appointment"))
    assert resp.status_code == 200
    result = resp.json()["turns"][0]
    assert "cancelled" in result["reply_text"].lower()

    (appointment_after,) = await voi.appointments()
    assert appointment_after.status == "cancelled"


# ---------------------------------------------------------------------------------- 6: rescheduling


async def test_cancellation_closes_the_lead_so_automated_rescheduling_does_not_happen(
    client, voi, app, fake_llm
) -> None:  # type: ignore[no-untyped-def]
    """There is no reschedule-from-conversation function to reuse: app.services.scheduling.booking
    .reschedule_appointment exists only behind the owner-facing PATCH /appointments/{id}/reschedule
    endpoint, and app.services.scheduling.conversation_booking never calls it - true for every
    channel, not a voice-specific gap. The only release mechanism an AI conversation can trigger at
    all (a "lost" lead status, which frees the calendar slot) closes the lead under the existing
    rules (app.domain.CLOSED_LEAD_STATUSES), and a closed lead is the very first thing
    handle_customer_message refuses to continue - unmodified, for every channel. So today a
    cancelled customer cannot be automatically rebooked in the same conversation on any channel;
    they are correctly handed to a person (and, per Phase G, a real transfer is attempted for
    them). This documents that real, existing behaviour rather than inventing a new "instant
    reschedule" capability that would be a new booking code path."""
    await _use_calendar(app, voi)
    await voi.set_settings(auto_confirm_appointments=True)
    await _reach_offer(client, voi, fake_llm, "vc-reschedule")
    await post_voice(client, _speech("vc-reschedule", "the first one please"))
    (first,) = await voi.appointments()
    assert first.status == "confirmed"

    fake_llm.queue(turn("I'm sorry, I've cancelled it.", lead_status="lost"))
    resp1 = await post_voice(client, _speech("vc-reschedule", "Actually, cancel my appointment"))
    assert "cancelled" in resp1.json()["turns"][0]["reply_text"].lower()
    (appointment_after_cancel,) = await voi.appointments()
    assert appointment_after_cancel.status == "cancelled"
    (lead,) = await voi.leads()
    assert lead.status == "lost"

    # No FakeLLM turn is queued here on purpose: a closed lead is refused before the model would
    # ever be called (engine.py's own first check). Closing the lead is itself a fresh handoff
    # (app.services.ai.engine._hand_off("lead_closed")), so - per Phase G - a real transfer is
    # attempted here too; nothing is silently dropped, and with no owner_phone on file it is
    # honestly reported as unavailable rather than invented as having happened.
    resp2 = await post_voice(client, _speech("vc-reschedule", "Can we find a different time?"))
    assert resp2.status_code == 200
    result2 = resp2.json()["turns"][0]
    assert result2["handled_by"] == "closed"
    assert result2["reply_text"] == (
        "There's no one available to transfer you to right now, but I've passed on everything "
        "you told me and the team will call you back shortly."
    )
    assert result2["transfer"] == {"attempted": True, "transferred": False, "reason": "no_target"}


# ------------------------------------------------------------------------------------- 7: timezone


async def test_offered_and_confirmed_times_use_the_businesss_configured_timezone(
    client, voi, app, fake_llm
) -> None:  # type: ignore[no-untyped-def]
    await _use_calendar(app, voi)
    await voi.set_settings(timezone="Asia/Kolkata", auto_confirm_appointments=True)
    result = await _reach_offer(client, voi, fake_llm, "vc-tz")
    assert "Asia/Kolkata" in result["reply_text"]  # the offer names the zone it is showing times in

    picked = await post_voice(client, _speech("vc-tz", "the first one please"))
    confirmed_text = picked.json()["turns"][0]["reply_text"]
    assert "Asia/Kolkata" in confirmed_text

    (appointment,) = await voi.appointments()
    assert appointment.timezone == "Asia/Kolkata"
    assert (
        appointment.starts_at.tzinfo is not None
    )  # stored as an absolute instant (UTC), not naive


# ------------------------------------------------------------------------------ 8: calendar failure


async def test_a_calendar_outage_never_crashes_or_invents_availability(
    client, voi, app, fake_llm
) -> None:  # type: ignore[no-untyped-def]
    calendar = await _use_calendar(app, voi)
    calendar.fail_next("list_busy")
    result = await _reach_offer(client, voi, fake_llm, "vc-down")

    # The assistant's own reply still went through (and was still spoken); only the offer is
    # skipped - the conversation is not lost, and nothing invents a time the calendar could not
    # confirm was open.
    assert result["reply_text"] == "Thanks Priya, I've got everything I need."
    assert len(result["reply_messages"]) == 1
    assert await voi.appointments() == []
    (conversation,) = await voi.conversations()
    assert "booking" not in conversation.state  # no offer was ever made


# ------------------------------------------------------------------------- 9: duplicate booking attempt


async def test_a_second_active_appointment_for_the_same_lead_is_never_created(
    client, voi, app, fake_llm
) -> None:  # type: ignore[no-untyped-def]
    await _use_calendar(app, voi)
    await _reach_offer(client, voi, fake_llm, "vc-dup")
    (lead,) = await voi.leads()
    (conversation,) = await voi.conversations()
    slots = conversation.state["booking"]["slots"]

    # Between the offer and the customer's choice, another appointment is made for the same lead on
    # a different DAY (e.g. the owner booked it by hand from the dashboard) - a genuine race on the
    # one-active-appointment-per-lead rule, enforced by the database itself. Deliberately the most
    # distant offered slot, not merely a different one: offered slots sit on a tighter grid than one
    # appointment's own duration (confirmed directly - a same-day slot only 30 minutes after the
    # first genuinely overlaps a 60-minute appointment), so a nearby slot would hit the earlier
    # "slot taken" availability check instead (already covered by its own test) rather than
    # AlreadyBooked.
    raced = await book(client, voi.owner, lead.id, slots[-1])
    assert raced.status_code in (200, 201), raced.text

    resp = await post_voice(client, _speech("vc-dup", "the first one please"))
    assert resp.status_code == 200
    result = resp.json()["turns"][0]
    assert "already have an appointment" in result["reply_text"]

    appts = await voi.appointments()
    assert len(appts) == 1  # the raced one; the voice flow never added a second
