"""Booking inside the customer conversation: offer -> choice -> calendar -> confirmation.

The model is scripted and the calendar is an in-memory mock. The key property under test: the
customer is told "booked" only by backend code that runs after the calendar confirmed.
"""

import asyncio
import uuid
from datetime import datetime, timedelta

from sqlalchemy import select, text

from app.db.models import Appointment, CalendarConnection
from app.services.scheduling.booking import cancel_appointment
from tests.ai_helpers import Env, in_days
from tests.booking_helpers import SpyCalendar
from tests.fakes import FakeLLM, turn

READY = dict(
    customer_name="Priya",
    service_requested="AC not cooling",
    location="Indiranagar, Bengaluru",
    preferred_time="10am",
    customer_intent="book_visit",
)


async def sql(env: Env, statement: str, **params: object) -> None:
    async with env.maker() as session:
        await session.execute(text(statement), params)
        await session.commit()


async def appointments(env: Env) -> list[Appointment]:
    async with env.maker() as session:
        return list(
            (await session.scalars(select(Appointment).order_by(Appointment.created_at))).all()
        )


async def setup(
    env: Env,
    *,
    auto_confirm: bool = True,
    calendar: SpyCalendar | None = None,
    connect: bool = True,
) -> SpyCalendar:
    calendar = calendar or SpyCalendar()
    env.calendar = calendar
    if connect:
        async with env.maker() as session:
            session.add(
                CalendarConnection(
                    business_id=env.business_id, provider="mock", calendar_id="cal-1"
                )
            )
            await session.commit()
    await sql(
        env,
        "update business_settings set auto_confirm_appointments = :a where business_id = :b",
        a=auto_confirm,
        b=env.business_id,
    )
    return calendar


async def reach_offer(env: Env, phone: str = "+15550100123"):  # type: ignore[no-untyped-def]
    """Missed call, then a customer message that completes everything and asks for a visit."""
    await env.open(phone)
    env.llm.queue(
        turn("Thanks Priya, I've got everything I need.", preferred_date=in_days(2), **READY)
    )
    return await env.say(
        "Priya, AC not cooling, Indiranagar, this week around 10am please send someone"
    )


def offer_lines(message) -> list[str]:  # type: ignore[no-untyped-def]
    return [
        line for line in message.body.splitlines() if line[:2] in ("1)", "2)", "3)", "4)", "5)")
    ]


async def bodies(env: Env) -> list[str]:
    return [m.body for m in (await env.snap()).messages]


# ------------------------------------------------------------------ the offer


async def test_a_qualified_booking_request_is_answered_with_real_open_times(env: Env) -> None:
    calendar = await setup(env)
    result = await reach_offer(env)
    assert result.qualification.stage == "BOOKING_REQUESTED"
    (offer,) = result.extra_messages
    lines = offer_lines(offer)
    assert 2 <= len(lines) <= 5 and "Reply with the number" in offer.body and "UTC" in offer.body
    snap = await env.snap()
    assert snap.conversation.state["booking"]["phase"] == "offered"
    assert len(snap.conversation.state["booking"]["slots"]) == len(lines)
    assert snap.messages[-1].id == offer.id  # the offer follows the assistant's reply
    assert calendar.calls_to("list_busy")  # it looked at the calendar
    # the model's own reply never carried times or bookings
    assert not any(ch.isdigit() for ch in result.assistant_message.body)


async def test_no_offer_without_a_connected_calendar(env: Env) -> None:
    await setup(env, connect=False)
    result = await reach_offer(env)
    assert result.extra_messages == [] and "booking" not in (await env.snap()).conversation.state


async def test_no_offer_and_no_crash_when_the_calendar_is_down(env: Env) -> None:
    calendar = await setup(env)
    calendar.fail_next("list_busy")
    result = await reach_offer(env)
    assert result.handled_by == "assistant" and result.extra_messages == []
    assert not result.needs_human  # the conversation carries on; the team can book manually


async def test_no_free_time_hands_over_to_a_person(env: Env) -> None:
    await setup(env)
    await sql(
        env,
        "update business_settings set working_hours = '{}'::jsonb where business_id = :b",
        b=env.business_id,
    )
    result = await reach_offer(env)
    assert result.extra_messages[0].body.startswith("I couldn't find an open time")
    assert (await env.snap()).conversation.handoff_reason == "no_availability"


async def test_the_offer_is_not_repeated_while_one_is_pending(env: Env) -> None:
    await setup(env)
    await reach_offer(env)
    env.llm.queue(turn("Sure, happy to help with anything else.", **READY))
    result = await env.say("how long does a visit usually take?")
    assert result.handled_by == "assistant" and result.extra_messages == []
    # the model was told an offer is pending and must not improvise times
    assert '"booking_status": "offer_pending"' in env.llm.calls[-1].dynamic_text
    assert (await env.snap()).conversation.state["booking"]["phase"] == "offered"


# ------------------------------------------------------------------ choosing a time


async def test_choosing_a_number_books_it_and_only_then_confirms(env: Env) -> None:
    calendar = await setup(env)
    await reach_offer(env)
    seen: dict[str, object] = {}

    async def at_creation() -> None:
        seen["messages"] = await bodies(env)
        seen["appointments"] = [(a.status, a.google_event_id) for a in await appointments(env)]

    calendar.on_create = at_creation
    llm_calls = len(env.llm.calls)
    result = await env.say("2")

    assert (
        result.handled_by == "booking" and len(env.llm.calls) == llm_calls
    )  # the model was not involved
    assert seen["appointments"] == [("pending", None)]
    assert not any("booked" in m.lower() or "confirmed" in m.lower() for m in seen["messages"])  # type: ignore[attr-defined]
    (appt,) = await appointments(env)
    assert appt.status == "confirmed" and appt.google_event_id and len(calendar.events) == 1
    assert result.assistant_message.body.startswith("You're booked with CoolAir Services")
    assert (await env.snap()).lead.status == "booked" and result.qualification.stage == "BOOKED"
    assert "booking" not in (await env.snap()).conversation.state  # offer closed
    # exactly one confirmation reached the customer
    assert sum("You're booked" in b for b in await bodies(env)) == 1


async def test_choosing_by_time_of_day(env: Env) -> None:
    calendar = await setup(env)
    offer = (await reach_offer(env)).extra_messages[0]
    label = offer_lines(offer)[0].split(", ")[-1]  # e.g. "09:30"
    hour, minute = (int(x) for x in label.split(":"))
    same_time = [line for line in offer_lines(offer) if line.split(", ")[-1] == label]
    reply = f"{hour % 12 or 12}:{minute:02d}{'am' if hour < 12 else 'pm'}"
    result = await env.say(reply)
    if len(same_time) == 1:
        assert result.handled_by == "booking" and calendar.events
    else:  # two days offer the same time: ambiguity is asked about, never guessed
        assert "wasn't sure which one" in result.assistant_message.body and not calendar.events


async def test_a_calendar_failure_at_booking_time_is_never_reported_as_booked(env: Env) -> None:
    calendar = await setup(env)
    await reach_offer(env)
    calendar.fail_next("create")
    result = await env.say("1")
    body = result.assistant_message.body
    assert "nothing has been booked" in body and "booked with" not in body
    (appt,) = await appointments(env)
    assert appt.status == "failed" and calendar.events == {}
    snap = await env.snap()
    assert snap.conversation.needs_human and snap.conversation.handoff_reason == "booking_failed"
    assert snap.lead.status != "booked"
    assert not any("You're booked" in b or "is confirmed" in b for b in await bodies(env))


async def test_a_time_taken_after_the_offer_produces_a_fresh_offer_not_a_double_booking(
    env: Env,
) -> None:
    calendar = await setup(env)
    offer = (await reach_offer(env)).extra_messages[0]
    first = datetime.fromisoformat((await env.snap()).conversation.state["booking"]["slots"][0])
    calendar.add_external_event(first, first + timedelta(hours=1))  # someone else takes it
    result = await env.say("1")
    assert "just taken" in result.assistant_message.body and calendar.events == {}
    new_slots = (await env.snap()).conversation.state["booking"]["slots"]
    assert first.isoformat() not in new_slots and len(new_slots) >= 1
    assert result.assistant_message.body != offer.body
    # choosing from the fresh offer works
    booked = await env.say("1")
    assert booked.handled_by == "booking" and booked.assistant_message.body.startswith(
        "You're booked"
    )


async def test_declining_all_times_hands_over_without_booking(env: Env) -> None:
    calendar = await setup(env)
    await reach_offer(env)
    result = await env.say("none of these work for me")
    assert "asked the team to contact you" in result.assistant_message.body
    snap = await env.snap()
    assert (
        snap.conversation.handoff_reason == "no_suitable_slot" and not snap.conversation.ai_enabled
    )
    assert await appointments(env) == [] and calendar.events == {}


async def test_an_unclear_reply_repeats_the_options(env: Env) -> None:
    await setup(env)
    await reach_offer(env)
    result = await env.say("option 9")
    assert (
        "wasn't sure which one" in result.assistant_message.body
        and "1)" in result.assistant_message.body
    )
    assert (await env.snap()).conversation.state["booking"]["phase"] == "offered"


# ------------------------------------------------------------------ owner-approval mode


async def test_in_approval_mode_the_customer_is_told_it_is_not_booked_yet(env: Env) -> None:
    calendar = await setup(env, auto_confirm=False)
    await reach_offer(env)
    result = await env.say("1")
    body = result.assistant_message.body
    assert (
        "not booked until they do" in body
        and "You're booked" not in body
        and "confirmed." not in body.split("It is")[0]
    )
    (appt,) = await appointments(env)
    assert (
        appt.status == "requested" and calendar.events == {} and calendar.calls_to("create") == []
    )
    assert (await env.snap()).lead.status == "qualified"  # not booked


# ------------------------------------------------------------------ after booking, and races


async def test_after_a_cancellation_the_customer_can_be_offered_times_again(env: Env) -> None:
    calendar = await setup(env)
    await reach_offer(env)
    await env.say("1")
    (appt,) = await appointments(env)
    async with env.maker() as session:
        a = await session.get(Appointment, appt.id)
        await cancel_appointment(session, lambda _c: calendar, a, reason="rescheduling")  # type: ignore[arg-type]
    assert calendar.events == {}
    assert "has been cancelled" in (await bodies(env))[-1]
    env.llm.queue(turn("No problem, we can find another time.", **READY))
    result = await env.say("can we book another time please")
    assert result.qualification.stage == "BOOKING_REQUESTED" and len(result.extra_messages) == 1
    assert offer_lines(result.extra_messages[0])


async def test_no_second_offer_once_an_appointment_exists(env: Env) -> None:
    await setup(env)
    await reach_offer(env)
    await env.say("1")
    env.llm.queue(turn("You're welcome!", **READY))
    result = await env.say("thanks")
    assert result.extra_messages == []


async def test_two_customers_choosing_the_same_time_cannot_both_get_it(env: Env, engine) -> None:  # type: ignore[no-untyped-def]
    calendar = await setup(env)
    other = Env(engine, env.business_id, env.business_name, FakeLLM(), calendar=calendar)
    await reach_offer(env, "+15550100301")
    other.llm.queue(turn("Thanks!", preferred_date=in_days(2), **READY))
    await other.open("+15550100302")
    await other.say("Priya, AC not cooling, Indiranagar, 10am please send someone")
    a, b = await asyncio.gather(env.say("1"), other.say("1"))
    replies = sorted(r.assistant_message.body.split(".")[0] for r in (a, b))
    assert sum(r.assistant_message.body.startswith("You're booked") for r in (a, b)) == 1
    assert sum("just taken" in r.assistant_message.body for r in (a, b)) == 1, replies
    assert len([x for x in await appointments(env) if x.status == "confirmed"]) == 1
    assert len(calendar.events) == 1


# ------------------------------------------------------------------ the model cannot fake it


async def test_the_model_cannot_announce_a_booking_even_with_a_calendar_connected(env: Env) -> None:
    await setup(env)
    await env.open()
    env.llm.queue(
        turn("Great, your appointment is confirmed for tomorrow at 10am!", **READY),
        turn("Thanks, I've noted your details and the team will confirm.", **READY),
    )
    result = await env.say("book me tomorrow 10am")
    assert "confirmed for tomorrow" not in " ".join(await bodies(env))
    assert result.assistant_message.ai_metadata["guardrail_violations"]
    assert await appointments(env) == []  # the model's words created nothing


async def test_a_reused_chat_message_id_never_creates_an_appointment_without_an_offer(
    env: Env,
) -> None:
    calendar = await setup(env)
    await env.open()
    env.llm.queue(turn("Sure, what time suits you?", customer_intent="book_visit"))
    result = await env.say("2")  # a bare "2" with no offer outstanding is just a message
    assert (
        result.handled_by == "assistant" and await appointments(env) == [] and calendar.events == {}
    )
    assert uuid.UUID(str(env.lead_id))
