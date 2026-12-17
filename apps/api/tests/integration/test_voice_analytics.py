"""Voice call transcript and analytics (Phase H): app.services.voice.analytics.call_summary,
computed entirely from the existing Call/Conversation/Message/Lead/Appointment tables.

The transcript itself is just the existing Message rows (checked directly via Voi.messages());
these tests focus on the derived analytics fields, since those are the new (read-only) logic.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.core.errors import NotFound
from app.integrations.calendar.factory import get_calendar_factory
from app.services.voice.analytics import call_summary
from tests.booking_helpers import SpyCalendar, connect_calendar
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


async def _summary(voi: Voi, call_id: uuid.UUID):  # type: ignore[no-untyped-def]
    async with voi.maker() as session:
        return await call_summary(session, voi.business_id, call_id)


async def _call_row_id(voi: Voi, provider_call_id: str) -> uuid.UUID:  # type: ignore[no-untyped-def]
    (call,) = [c for c in await voi.calls() if c.provider_call_id == provider_call_id]
    return call.id  # type: ignore[no-any-return]


# --------------------------------------------------------------- duration, status, turn counts


async def test_call_summary_reports_duration_status_and_scoped_turn_counts(
    client, voi, fake_llm
) -> None:  # type: ignore[no-untyped-def]
    await _start_call(client, "vc-a1")
    fake_llm.queue(turn("Thanks, what's the issue?"))
    await post_voice(client, _speech("vc-a1", "Hi, my AC isn't cooling"))
    await post_voice(client, voice_event("vc-a1", status="completed", duration=95))

    call_id = await _call_row_id(voi, "vc-a1")
    summary = await _summary(voi, call_id)

    assert summary.status == "completed"
    assert summary.direction == "inbound"
    assert summary.duration_seconds == 95
    assert summary.ended_at is not None
    assert summary.customer_turns == 1
    assert summary.ai_turns == 1
    assert summary.human_transfer is False


async def test_an_ongoing_calls_ended_at_is_none(client, voi) -> None:  # type: ignore[no-untyped-def]
    await _start_call(client, "vc-a2")
    call_id = await _call_row_id(voi, "vc-a2")
    summary = await _summary(voi, call_id)
    assert summary.status == "ringing" and summary.ended_at is None


# --------------------------------------------------- scoping across more than one call per lead


async def test_turn_counts_are_scoped_to_this_call_not_the_whole_conversation(
    client, voi, fake_llm
) -> None:  # type: ignore[no-untyped-def]
    await _start_call(client, "vc-a3-first")
    fake_llm.queue(turn("Got it, what's your location?"))
    await post_voice(client, _speech("vc-a3-first", "This is Arun, AC gas refill"))
    await post_voice(client, voice_event("vc-a3-first", status="completed", duration=40))

    # The same caller rings back: reuses the same lead and conversation (Phase E).
    await _start_call(client, "vc-a3-second")
    fake_llm.queue(turn("Thanks, noted."))
    await post_voice(client, _speech("vc-a3-second", "I'm in Peelamedu by the way"))
    await post_voice(client, voice_event("vc-a3-second", status="completed", duration=20))

    first_id = await _call_row_id(voi, "vc-a3-first")
    second_id = await _call_row_id(voi, "vc-a3-second")
    first_summary = await _summary(voi, first_id)
    second_summary = await _summary(voi, second_id)

    assert (first_summary.customer_turns, first_summary.ai_turns) == (1, 1)
    assert (second_summary.customer_turns, second_summary.ai_turns) == (1, 1)
    assert first_summary.conversation_id == second_summary.conversation_id  # one shared lead
    assert first_summary.lead_id == second_summary.lead_id


# ------------------------------------------------------------------------------- human transfer


async def test_a_transferred_calls_summary_reports_the_transfer_and_human_handoff_outcome(
    client, voi, fake_llm
) -> None:  # type: ignore[no-untyped-def]
    await voi.set_owner_phone(OWNER_PHONE)
    await _start_call(client, "vc-a4")
    fake_llm.queue({"reply": "hi"}, {"nonsense": True})  # exhausts retries -> needs_human
    await post_voice(client, _speech("vc-a4", "Hello, is anyone there?"))

    call_id = await _call_row_id(voi, "vc-a4")
    summary = await _summary(voi, call_id)
    assert summary.status == "transferred"
    assert summary.human_transfer is True
    assert summary.ai_outcome == "human_handoff"


# --------------------------------------------------------------------- qualified / follow-up


async def test_a_fully_qualified_lead_reports_qualified_and_follow_up_otherwise(
    client, voi, fake_llm
) -> None:  # type: ignore[no-untyped-def]
    await _start_call(client, "vc-a5-partial")
    fake_llm.queue(turn("Got it, what's your location?", customer_name="Priya"))
    await post_voice(client, _speech("vc-a5-partial", "This is Priya"))
    partial_id = await _call_row_id(voi, "vc-a5-partial")
    partial = await _summary(voi, partial_id)
    assert partial.qualified_lead is False
    assert partial.ai_outcome == "follow_up_required"

    await _start_call(client, "vc-a5-full", caller="+919876500001")
    fake_llm.queue(
        turn(
            "Thanks, I've got everything.",
            customer_name="Kiran",
            service_requested="AC repair",
            location="Peelamedu",
            preferred_date="2026-09-25",
            preferred_time="evening",
            customer_intent="ask_info",  # avoid the booking-offer path for this test
        )
    )
    await post_voice(
        client,
        _speech("vc-a5-full", "Kiran, AC repair, Peelamedu, 25th evening", caller="+919876500001"),
    )
    full_id = await _call_row_id(voi, "vc-a5-full")
    full = await _summary(voi, full_id)
    assert full.qualified_lead is True
    assert full.ai_outcome == "qualified"


# ------------------------------------------------------------------------------- appointment


async def test_a_booked_appointment_is_reported_as_the_appointment_outcome(
    client, voi, app, fake_llm
) -> None:  # type: ignore[no-untyped-def]
    calendar = SpyCalendar()
    app.dependency_overrides[get_calendar_factory] = lambda: lambda connection: calendar
    async with voi.maker() as session:
        await connect_calendar(session, str(voi.business_id))
    await voi.set_settings(auto_confirm_appointments=True)

    await _start_call(client, "vc-a6")
    fake_llm.queue(
        turn(
            "Thanks, I've got everything.",
            customer_name="Meera",
            service_requested="AC repair",
            location="Peelamedu",
            preferred_date=(datetime.now(UTC).date() + timedelta(days=2)).isoformat(),
            preferred_time="10am",
            customer_intent="book_visit",
        )
    )
    await post_voice(client, _speech("vc-a6", "Meera, AC repair, Peelamedu, in two days at 10am"))
    await post_voice(client, _speech("vc-a6", "the first one please"))

    call_id = await _call_row_id(voi, "vc-a6")
    summary = await _summary(voi, call_id)
    assert summary.appointment_outcome == "confirmed"
    assert summary.ai_outcome == "appointment"


# --------------------------------------------------------------------------------- no lead


async def test_a_call_that_never_opened_a_lead_reports_none_for_lead_fields(client, voi) -> None:  # type: ignore[no-untyped-def]
    resp = await post_voice(client, voice_event("vc-a7", caller="+918041239999", status="ringing"))
    assert resp.status_code == 200  # the business's own number calling itself
    call_id = await _call_row_id(voi, "vc-a7")
    summary = await _summary(voi, call_id)
    assert summary.lead_id is None
    assert summary.qualified_lead is None
    assert summary.appointment_outcome is None
    assert summary.ai_outcome is None
    assert summary.customer_turns == 0 and summary.ai_turns == 0


# ------------------------------------------------------------------------ tenant isolation


async def test_a_call_cannot_be_summarised_through_another_businesss_id(
    client, voi, make_user, onboard, engine
) -> None:  # type: ignore[no-untyped-def]
    other_owner = await make_user("owner2")
    other_business = await onboard(other_owner, "Second Business")
    other = Voi(other_owner, uuid.UUID(other_business["id"]), engine)

    await _start_call(client, "vc-a8")
    call_id = await _call_row_id(voi, "vc-a8")

    async with other.maker() as session:
        with pytest.raises(NotFound):
            await call_summary(session, other.business_id, call_id)
