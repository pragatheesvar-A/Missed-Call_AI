"""The headline customer journey, end to end, for "ABC AC Services" and customer Rahul Kumar.

    missed call -> lead -> AI apologises -> "My AC is not cooling." -> "Peelamedu, Coimbatore."
    -> "Tomorrow at 5 PM." -> details complete -> appointment times OFFERED (never claimed as booked)

The model is scripted (no Anthropic calls); everything else is the real code path and a real database:
the engine, qualification, booking offer, the dashboard API and the tenant checks. The live version of
this scenario against real Claude is `python -m scripts.e2e_abc_conversation`.
"""

import json
import logging
import re
import uuid
from dataclasses import dataclass

import pytest
from pydantic import SecretStr
from sqlalchemy import func, select, text

from app.core.config import get_settings
from app.db.models import Appointment, CalendarConnection, Customer, Lead, Message
from app.integrations.llm.base import LLMError
from app.schemas.webhooks import MissedCallWebhook
from app.services.missed_calls import process_missed_call
from tests.ai_helpers import Env, in_days
from tests.booking_helpers import SpyCalendar
from tests.conftest import TestUser
from tests.fakes import FakeLLM, turn

API = "/api/v1"
PHONE = "+919876543210"
SENTINEL_KEY = "sk-ant-api03-SCENARIOSENTINELdoNotLeak0123456789abcdefgh"
FALSE_BOOKING = re.compile(
    r"\b(is|has been|have been|now|all)\s+(booked|confirmed)\b|\bbooked (for|you)\b", re.I
)


@dataclass
class Abc:
    env: Env
    owner: TestUser
    calendar: SpyCalendar


@pytest.fixture
async def abc(engine, make_user, onboard) -> Abc:  # type: ignore[no-untyped-def]
    owner = await make_user("owner")
    business = await onboard(owner, "ABC AC Services")
    env = Env(
        engine=engine,
        business_id=uuid.UUID(business["id"]),
        business_name="ABC AC Services",
        llm=FakeLLM(),
    )
    calendar = SpyCalendar()
    env.calendar = calendar
    hours = {
        d: [{"start": "09:00", "end": "19:00"} for _ in range(1)]
        for d in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
    }
    async with env.maker() as s:
        s.add(CalendarConnection(business_id=env.business_id, provider="mock", calendar_id="cal-1"))
        await s.execute(
            text(
                "update business_settings set working_hours = cast(:h as jsonb), timezone = 'Asia/Kolkata', "
                "service_area = 'Coimbatore', auto_confirm_appointments = false where business_id = :b"
            ),
            {"h": json.dumps(hours), "b": env.business_id},
        )
        await s.commit()
    return Abc(env, owner, calendar)


async def rahul_calls(a: Abc) -> None:
    """Rahul's call is missed. He is already a known customer, so his name is on file."""
    await a.env.open(PHONE)
    async with a.env.maker() as s:
        await s.execute(
            text("update customers set name = 'Rahul Kumar' where business_id = :b and phone = :p"),
            {"b": a.env.business_id, "p": PHONE},
        )
        await s.commit()


READY = dict(
    customer_name="Rahul Kumar",
    service_requested="AC repair",
    location="Peelamedu, Coimbatore",
    customer_intent="book_visit",
)


async def run_conversation(a: Abc):  # type: ignore[no-untyped-def]
    """The three customer messages from the scenario; returns the result of each."""
    a.env.llm.queue(
        turn(
            "I'm sorry to hear that. Could you tell me your area?",
            service_requested="AC repair",
            customer_intent="book_visit",
        ),
        turn(
            "Thank you. What day and time would suit you?",
            service_requested="AC repair",
            location="Peelamedu, Coimbatore",
            customer_intent="book_visit",
        ),
        turn(
            "Thanks Rahul, I have everything I need.",
            preferred_date=in_days(1),
            preferred_time="5 PM",
            **READY,
        ),
    )
    return [
        await a.env.say("My AC is not cooling."),
        await a.env.say("Peelamedu, Coimbatore."),
        await a.env.say("Tomorrow at 5 PM."),
    ]


# ------------------------------------------------------------------------------ the journey


async def test_the_missed_call_creates_the_lead_and_an_apology(abc: Abc) -> None:
    await rahul_calls(abc)
    snap = await abc.env.snap()
    assert snap.lead.source == "missed_call" and snap.lead.status in ("new", "contacted")
    (opening,) = snap.messages  # exactly one message: the opening
    assert opening.direction == "outbound" and re.search(
        r"sorry we missed your call", opening.body, re.I
    )
    assert "ABC AC Services" in opening.body


async def test_details_are_collected_turn_by_turn_and_the_score_rises(abc: Abc) -> None:
    await rahul_calls(abc)
    first, second, third = await run_conversation(abc)

    assert first.lead.service_type == "AC repair" and first.lead.location is None
    assert second.lead.location == "Peelamedu, Coimbatore" and second.lead.preferred_time is None
    assert third.lead.preferred_time == "5 PM" and third.lead.preferred_date is not None
    assert third.lead.customer_name == "Rahul Kumar"
    assert all(t.handled_by == "assistant" for t in (first, second, third))

    scores = [t.lead.qualification_score for t in (first, second, third)]
    assert scores == sorted(scores) and scores[0] < scores[-1] and scores[-1] >= 70, scores
    assert [
        t.missing for t in (first, second)
    ] != [] and third.missing == []  # "all required info collected"
    assert third.qualification.stage == "BOOKING_REQUESTED"
    assert third.lead.qualification_status == "qualified"


async def test_times_are_offered_by_the_system_and_never_claimed_as_booked(abc: Abc) -> None:
    await rahul_calls(abc)
    *_, third = await run_conversation(abc)

    (offer,) = third.extra_messages  # the backend, not the model, offers the times
    options = [ln for ln in offer.body.splitlines() if re.match(r"^\d\)", ln)]
    assert 2 <= len(options) <= 5 and "Reply with the number" in offer.body
    assert abc.calendar.calls_to("list_busy"), "availability was actually checked in the calendar"

    snap = await abc.env.snap()
    assert snap.conversation.state["booking"]["phase"] == "offered"
    ai_text = [m.body for m in snap.messages if m.direction == "outbound"]
    assert not any(FALSE_BOOKING.search(b) for b in ai_text), ai_text
    assert not abc.calendar.calls_to("create_event"), (
        "nothing was booked before the customer chose a time"
    )
    async with abc.env.maker() as s:
        assert await s.scalar(select(func.count(Appointment.id))) == 0
    # ...and the model's own words carry no times or promises
    assert not any(ch.isdigit() for ch in third.assistant_message.body)


async def test_choosing_a_time_creates_one_appointment_that_awaits_approval(abc: Abc) -> None:
    await rahul_calls(abc)
    await run_conversation(abc)
    result = await abc.env.say("1")
    async with abc.env.maker() as s:
        appts = list((await s.scalars(select(Appointment))).all())
    assert len(appts) == 1 and appts[0].status == "requested"  # the owner has not approved yet
    assert result.assistant_message is not None
    assert not re.search(r"\bconfirmed\b", result.assistant_message.body, re.I)


# ------------------------------------------------------------------------------ what is saved


async def test_every_message_is_saved_once_and_in_order(abc: Abc) -> None:
    await rahul_calls(abc)
    await run_conversation(abc)
    snap = await abc.env.snap()
    kinds = [(m.sender_type, m.direction) for m in snap.messages]
    assert kinds == [
        ("ai", "outbound"),  # the opening apology
        ("customer", "inbound"),
        ("ai", "outbound"),
        ("customer", "inbound"),
        ("ai", "outbound"),
        ("customer", "inbound"),
        ("ai", "outbound"),  # the assistant's reply...
        ("ai", "outbound"),  # ...followed by the system's offer of real times
    ]
    ids = [m.id for m in snap.messages]
    assert len(ids) == len(set(ids))
    assert [m.body for m in snap.messages if m.sender_type == "customer"] == [
        "My AC is not cooling.",
        "Peelamedu, Coimbatore.",
        "Tomorrow at 5 PM.",
    ]
    stamps = [m.created_at for m in snap.messages]
    assert stamps == sorted(stamps)
    assert len({m.body for m in snap.messages if m.direction == "outbound"}) == len(
        [m for m in snap.messages if m.direction == "outbound"]
    )


async def test_a_retried_missed_call_webhook_creates_nothing_new(abc: Abc) -> None:
    event = MissedCallWebhook(
        call_id="call_rahul_1",
        business_id=abc.env.business_id,
        caller_phone=PHONE,
        call_status="missed",
        timestamp=__import__("datetime").datetime.now(__import__("datetime").UTC),
        duration=0,
    )
    async with abc.env.maker() as s:
        first = await process_missed_call(s, event)
    async with abc.env.maker() as s:
        again = await process_missed_call(s, event)
    assert first.status == "processed" and again.status == "duplicate"
    async with abc.env.maker() as s:
        assert await s.scalar(select(func.count(Lead.id))) == 1
        assert await s.scalar(select(func.count(Customer.id))) == 1
        assert await s.scalar(select(func.count(Message.id))) == 1  # one opening message, not two


# ------------------------------------------------------------------------------ what the owner sees


async def test_the_dashboard_and_inbox_reflect_the_lead(client, abc: Abc) -> None:  # type: ignore[no-untyped-def]
    await rahul_calls(abc)
    await run_conversation(abc)
    h = abc.owner.headers

    summary = (await client.get(f"{API}/dashboard/summary", headers=h)).json()
    assert summary["total_leads"] == 1 and summary["qualified_leads"] == 1
    assert summary["leads_by_stage"].get("BOOKING_REQUESTED") == 1
    (recent,) = summary["recent_leads"]
    assert recent["customer_name"] == "Rahul Kumar" and recent["service_type"] == "AC repair"
    assert recent["location"] == "Peelamedu, Coimbatore" and recent["qualification_score"] >= 70

    leads = (await client.get(f"{API}/leads", params={"q": "peelamedu"}, headers=h)).json()
    assert leads["total"] == 1

    convs = (await client.get(f"{API}/conversations", headers=h)).json()["items"]
    assert (
        len(convs) == 1
        and convs[0]["lead"]["customer_name"] == "Rahul Kumar"
        and convs[0]["unread_count"] >= 1
    )

    msgs = (await client.get(f"{API}/conversations/{convs[0]['id']}/messages", headers=h)).json()
    assert [m["body"] for m in msgs if m["sender_type"] == "customer"][-1] == "Tomorrow at 5 PM."


async def test_another_business_sees_none_of_it(client, make_user, onboard, abc: Abc) -> None:  # type: ignore[no-untyped-def]
    await rahul_calls(abc)
    await run_conversation(abc)
    rival = await make_user("rival")
    await onboard(rival, "Rival AC")
    summary = (await client.get(f"{API}/dashboard/summary", headers=rival.headers)).json()
    assert summary["total_leads"] == 0 and summary["recent_leads"] == []


# ------------------------------------------------------------------------------ when things go wrong


async def test_a_model_outage_never_loses_the_customers_message_or_shows_an_error(abc: Abc) -> None:
    await rahul_calls(abc)
    abc.env.llm.queue(
        LLMError("timeout talking to claude", kind="timeout", retryable=True),
        LLMError("timeout again", kind="timeout", retryable=True),
    )
    result = await abc.env.say("My AC is not cooling.")
    assert result.handled_by == "fallback" and result.needs_human
    body = result.assistant_message.body
    assert "ABC AC Services" in body and not re.search(
        r"timeout|error|exception|claude|anthropic", body, re.I
    )
    snap = await abc.env.snap()
    assert "My AC is not cooling." in [
        m.body for m in snap.messages
    ]  # the customer's words are kept
    # the conversation recovers once the model is back and a person hands it back
    assert snap.conversation.needs_human


async def test_bad_input_is_rejected_cleanly_and_saves_nothing(client, fake_llm, abc: Abc) -> None:  # type: ignore[no-untyped-def]
    await rahul_calls(abc)
    snap = await abc.env.snap()
    h = abc.owner.headers
    url = f"{API}/dev/simulate-inbound-message"
    cid = str(snap.conversation.id)
    assert (
        await client.post(url, json={"conversation_id": cid, "text": ""}, headers=h)
    ).status_code == 422
    assert (
        await client.post(url, json={"conversation_id": cid, "text": "x" * 20000}, headers=h)
    ).status_code == 422
    assert (
        await client.post(url, json={"conversation_id": str(uuid.uuid4()), "text": "hi"}, headers=h)
    ).status_code == 404
    assert (await client.post(url, json={"conversation_id": cid, "text": "hi"})).status_code == 401
    assert fake_llm.calls == []  # none of that reached the model
    assert len((await abc.env.snap()).messages) == 1  # only the opening message exists


async def test_no_secret_appears_in_any_response_or_log(
    client, fake_llm, monkeypatch, caplog, abc: Abc
) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(get_settings(), "anthropic_api_key", SecretStr(SENTINEL_KEY))
    await rahul_calls(abc)
    cid = str((await abc.env.snap()).conversation.id)
    fake_llm.queue(
        turn("Thanks. Which area are you in?", service_requested="AC repair"),
        LLMError("upstream said: " + "invalid x-api-key", kind="auth"),
        LLMError("again", kind="auth"),
    )
    bodies: list[str] = []
    with caplog.at_level(logging.DEBUG):
        for text_ in ("My AC is not cooling.", "Peelamedu, Coimbatore."):
            r = await client.post(
                f"{API}/dev/simulate-inbound-message",
                json={"conversation_id": cid, "text": text_},
                headers=abc.owner.headers,
            )
            bodies.append(r.text)
        bodies.append(
            (
                await client.get(f"{API}/conversations/{cid}/messages", headers=abc.owner.headers)
            ).text
        )
        bodies.append(
            (await client.get(f"{API}/dashboard/summary", headers=abc.owner.headers)).text
        )
    everything = "\n".join(bodies) + caplog.text
    assert SENTINEL_KEY not in everything and "SCENARIOSENTINEL" not in everything
    assert "sk-ant-" not in "\n".join(bodies)
    assert "ANTHROPIC_API_KEY" not in "\n".join(bodies)
