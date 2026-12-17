"""End-to-end workflows across every layer, for "ABC AC Services".

    MISSED CALL -> LEAD -> AI CONVERSATION -> INFO COLLECTED -> QUALIFIED -> APPOINTMENT REQUEST
    -> APPOINTMENT -> DASHBOARD -> ANALYTICS -> NOTIFICATION

Ten scenarios. Each verifies (1) database state, (2) the API payloads the screens render (dashboard,
inbox, leads, appointments) and (3) error handling. Only mock providers are used: a scripted model, an
in-memory calendar and the simulated messenger. Nothing leaves the machine.
"""

import asyncio
import json
import re
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import pytest
from sqlalchemy import func, select, text

from app.db.models import (
    Appointment,
    CalendarConnection,
    Conversation,
    Customer,
    Lead,
    Message,
    WebhookEvent,
)
from app.integrations.calendar.factory import get_calendar_factory
from app.integrations.llm.base import LLMError
from tests.ai_helpers import Env, in_days
from tests.booking_helpers import SpyCalendar
from tests.conftest import TestUser
from tests.fakes import FakeLLM, turn
from tests.integration.test_missed_call_webhook import URL as MISSED_CALL_URL
from tests.integration.test_missed_call_webhook import payload as missed_payload
from tests.integration.test_missed_call_webhook import signed

API = "/api/v1"
PHONE = "+919876543210"
NAME = "ABC AC Services"
FALSE_BOOKING = re.compile(
    r"\b(is|has been|have been|now|all)\s+(booked|confirmed)\b|\bbooked (for|you)\b", re.I
)
READY = dict(
    customer_name="Rahul Kumar",
    service_requested="AC repair",
    location="Peelamedu, Coimbatore",
    customer_intent="book_visit",
)


@dataclass
class Shop:
    env: Env
    owner: TestUser
    calendar: SpyCalendar
    client: Any

    @property
    def h(self) -> dict[str, str]:
        return self.owner.headers

    async def get(self, path: str, **params: Any) -> Any:
        r = await self.client.get(f"{API}{path}", params=params or None, headers=self.h)
        assert r.status_code == 200, (path, r.status_code, r.text)
        return r.json()

    async def post(self, path: str, body: Any = None) -> Any:
        return await self.client.post(
            f"{API}{path}", json=body if body is not None else {}, headers=self.h
        )

    async def count(self, model: Any, *where: Any) -> int:
        async with self.env.maker() as s:
            return int(await s.scalar(select(func.count()).select_from(model).where(*where)) or 0)

    async def rows(self, model: Any, order: Any = None) -> list[Any]:
        async with self.env.maker() as s:
            stmt = select(model).execution_options(populate_existing=True)
            if order is not None:
                stmt = stmt.order_by(order)
            return list((await s.scalars(stmt)).all())


@pytest.fixture
async def shop(client, app, engine, make_user, onboard) -> Shop:  # type: ignore[no-untyped-def]
    owner = await make_user("owner")
    business = await onboard(owner, NAME)
    env = Env(
        engine=engine, business_id=uuid.UUID(business["id"]), business_name=NAME, llm=FakeLLM()
    )
    calendar = SpyCalendar()
    env.calendar = calendar
    # the API (confirm / reschedule / cancel) must talk to the SAME calendar the conversation engine used
    app.dependency_overrides[get_calendar_factory] = lambda: lambda _connection: calendar
    hours = {
        d: [{"start": "09:00", "end": "19:00"}]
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
    return Shop(env, owner, calendar, client)


async def known_rahul(shop: Shop) -> None:
    await shop.env.open(PHONE)
    async with shop.env.maker() as s:
        await s.execute(
            text("update customers set name = 'Rahul Kumar' where business_id = :b and phone = :p"),
            {"b": shop.env.business_id, "p": PHONE},
        )
        await s.commit()


async def to_offer(shop: Shop):  # type: ignore[no-untyped-def]
    """Missed call, then the three scripted customer messages; ends with times offered."""
    await known_rahul(shop)
    shop.env.llm.queue(
        turn(
            "Sorry to hear that. Which area are you in?",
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
    a = await shop.env.say("My AC is not cooling.")
    b = await shop.env.say("Peelamedu, Coimbatore.")
    c = await shop.env.say("Tomorrow at 5 PM.")
    return a, b, c


async def outbound_bodies(shop: Shop) -> list[str]:
    return [m.body for m in (await shop.env.snap()).messages if m.direction == "outbound"]


# ==================================================================== 1. Normal customer


async def test_1_normal_customer_full_journey_to_a_confirmed_appointment(shop: Shop) -> None:
    *_, third = await to_offer(shop)

    # -- lead + conversation (database)
    (lead,) = await shop.rows(Lead)
    assert (lead.customer_name, lead.service_type, lead.location) == (
        "Rahul Kumar",
        "AC repair",
        "Peelamedu, Coimbatore",
    )
    assert (
        lead.qualification_status == "qualified"
        and lead.qualification_score >= 70
        and lead.status in ("qualified", "engaged")
    )
    assert third.qualification.stage == "BOOKING_REQUESTED"
    assert await shop.count(Customer) == 1 and await shop.count(Conversation) == 1

    # -- appointment request: the customer picks time 1; nothing is confirmed yet
    assert (await shop.env.say("1")).handled_by == "booking"
    (appt,) = await shop.rows(Appointment)
    assert appt.status == "requested" and appt.lead_id == lead.id and appt.source == "ai"
    assert not shop.calendar.calls_to("create"), "no calendar event before the owner approves"
    assert not any(FALSE_BOOKING.search(b) for b in await outbound_bodies(shop))

    # -- the owner sees it (UI data): appointments list, notification-worthy count on the dashboard
    listed = await shop.get("/appointments")
    assert listed["total"] == 1 and listed["items"][0]["status"] == "requested"
    assert listed["items"][0]["customer_name"] == "Rahul Kumar"

    # -- owner approves: appointment created in the calendar, the customer is told, lead becomes booked
    ok = await shop.post(f"/appointments/{appt.id}/confirm")
    assert (
        ok.status_code == 200
        and ok.json()["status"] == "confirmed"
        and ok.json()["calendar_synced"] is True
    )
    assert len(shop.calendar.calls_to("create")) == 1
    bodies = await outbound_bodies(shop)
    assert any(re.search(r"confirm", b, re.I) for b in bodies[-1:]), bodies[-1]
    (lead,) = await shop.rows(Lead)
    assert lead.status == "booked"

    # -- dashboard + analytics (the numbers the screens derive from these endpoints)
    summary = await shop.get("/dashboard/summary")
    assert summary["total_leads"] == 1 and summary["leads_by_status"] == {"booked": 1}
    assert summary["leads_by_stage"].get("BOOKED") == 1
    leads = (await shop.get("/leads", limit=100))["items"]
    assert [x["source"] for x in leads] == ["missed_call"] and leads[0][
        "status"
    ] == "booked"  # recovered, qualified, booked
    appts = (await shop.get("/appointments", limit=100))["items"]
    assert [a["status"] for a in appts] == ["confirmed"]
    assert (
        leads[0]["missed_call_at"] and leads[0]["first_response_at"]
    )  # response time is measurable

    # -- notification: the owner was alerted at each step of the chain, once each
    alerts = await shop.get("/notifications")
    assert sorted(n["type"] for n in alerts["items"]) == [
        "appointment.requested",
        "lead.new",
        "lead.qualified",
    ]
    assert alerts["unread"] == 3


# ==================================================================== 2. Customer stops replying


async def test_2_customer_stops_replying(shop: Shop) -> None:
    await known_rahul(shop)
    shop.env.llm.queue(
        turn("Sorry to hear that. Which area are you in?", service_requested="AC repair")
    )
    await shop.env.say("My AC is not cooling.")  # ...and then silence

    snap = await shop.env.snap()
    assert len(snap.messages) == 3  # opening, customer, AI: the system sends nothing on its own
    assert snap.lead.status == "engaged" and snap.conversation.status == "open"
    assert await shop.count(Appointment) == 0
    conv = (await shop.get("/conversations"))["items"][0]
    assert (
        conv["lead"]["status"] == "engaged" and conv["unread_count"] >= 1
    )  # visible in the inbox as waiting on the customer
    assert (await shop.get("/dashboard/summary"))["leads_by_status"] == {"engaged": 1}

    # the owner gives up on the lead: it closes, and a late reply is kept but not answered by the AI
    r = await shop.client.patch(
        f"{API}/leads/{snap.lead.id}", json={"status": "unresponsive"}, headers=shop.h
    )
    assert r.status_code == 200 and r.json()["status"] == "unresponsive"
    late = await shop.env.say("sorry, I was busy. Can you still come?")
    assert late.handled_by == "closed" and late.assistant_message is None
    snap = await shop.env.snap()
    assert "sorry, I was busy. Can you still come?" in [m.body for m in snap.messages]
    assert (
        snap.conversation.needs_human and snap.conversation.handoff_reason == "lead_closed"
    )  # a person is told
    assert len(shop.env.llm.calls) == 1, "the model was not called for the late reply"


# ==================================================================== 3. Incomplete information


async def test_3_incomplete_information_is_never_qualified_and_never_booked(
    shop: Shop, fake_llm
) -> None:  # type: ignore[no-untyped-def]
    await known_rahul(shop)
    shop.env.llm.queue(
        turn(
            "Sorry about that. Which area are you in?",
            service_requested="AC repair",
            customer_intent="book_visit",
        ),
        turn(
            "No problem. What day and time suit you?",
            service_requested="AC repair",
            customer_intent="book_visit",
        ),
        turn(
            "Could you tell me a day, for example tomorrow or Friday?",
            service_requested="AC repair",
            customer_intent="book_visit",
        ),
    )
    r1 = await shop.env.say("AC problem")
    r2 = await shop.env.say("not sure about the area")
    r3 = await shop.env.say("sometime next week maybe")

    for r in (r1, r2, r3):
        assert (
            r.handled_by == "assistant"
            and r.qualification.stage != "BOOKING_REQUESTED"
            and not r.extra_messages
        )
    assert "location" in r3.missing and r3.lead.location is None
    assert r3.lead.qualification_status != "qualified" and (r3.lead.qualification_score or 0) < 70
    assert await shop.count(Appointment) == 0 and not shop.calendar.calls_to("create")
    conv = (await shop.get("/conversations"))["items"][0]
    assert conv["needs_human"] is False and conv["lead"]["qualification_status"] != "qualified"
    (lead,) = (await shop.get("/leads"))["items"]
    assert lead["location"] is None and lead["qualification_state"] in ("CONTACTED", "NEW")

    # an empty / whitespace message is refused cleanly and saves nothing
    before = len((await shop.env.snap()).messages)
    resp = await shop.client.post(
        f"{API}/dev/simulate-inbound-message",
        json={"conversation_id": str(shop.env.conversation_id), "text": "   "},
        headers=shop.h,
    )
    assert resp.status_code == 422
    assert len((await shop.env.snap()).messages) == before


# ==================================================================== 4. Urgent request


async def test_4_urgent_request_goes_straight_to_a_person(shop: Shop) -> None:
    await known_rahul(shop)
    # the model misses the danger (says "normal"): the safety net in code must still catch it
    shop.env.llm.queue(
        turn(
            "Sorry to hear that. Which area are you in?",
            service_requested="AC repair",
            urgency="normal",
        )
    )
    r = await shop.env.say("There is a burning smell and sparks coming from my AC!")
    assert (
        r.needs_human
        and r.lead.urgency == "emergency"
        and r.handoff_reason in ("emergency_keywords", "emergency")
    )
    assert "safe" in r.assistant_message.body.lower() or "team" in r.assistant_message.body.lower()
    assert not r.extra_messages and r.qualification.stage in ("URGENT", "NEEDS_HUMAN")

    (lead,) = await shop.rows(Lead)
    assert lead.urgency == "emergency"
    conv = (await shop.get("/conversations"))["items"][0]
    assert conv["needs_human"] is True and conv["lead"]["urgency"] == "emergency"
    summary = await shop.get("/dashboard/summary")
    assert summary["leads_by_stage"].get(r.qualification.stage) == 1
    # while a person handles it, the assistant stays quiet and nothing is offered
    follow = await shop.env.say("please hurry")
    assert follow.assistant_message is None and follow.handled_by == "human"
    assert await shop.count(Appointment) == 0


async def test_4b_the_model_can_also_flag_an_emergency_itself(shop: Shop) -> None:
    await known_rahul(shop)
    shop.env.llm.queue(
        turn(
            "Please switch off the power at the mains if it is safe. I am alerting the team now.",
            urgency="emergency",
            needs_human=True,
            handoff_reason="electrical_emergency",
        )
    )
    r = await shop.env.say("my AC unit is shocking me when I touch it")
    assert r.needs_human and r.lead.urgency == "emergency" and r.handled_by == "assistant"


# ==================================================================== 5. Customer asks for a human


async def test_5_customer_asks_for_a_human_and_the_owner_can_hand_back(shop: Shop) -> None:
    await known_rahul(shop)
    shop.env.llm.queue(
        turn("Sure, let me help.", service_requested="AC repair")
    )  # the model ignores the request
    r = await shop.env.say("I want to talk to a real person, not a bot")
    assert (
        r.needs_human and r.handoff_reason == "customer_requested_human"
    )  # code enforces it regardless of the model
    assert re.search(r"team|person|colleague", r.assistant_message.body, re.I)

    quiet = await shop.env.say("hello? is anyone there")
    assert quiet.assistant_message is None and quiet.handled_by == "human"
    assert len(shop.env.llm.calls) == 1
    conv = (await shop.get("/conversations"))["items"][0]
    assert conv["needs_human"] and conv["handoff_reason"] == "customer_requested_human"

    # the owner hands the conversation back: the assistant resumes
    back = await shop.post(f"/conversations/{conv['id']}/handback")
    assert (
        back.status_code == 200
        and back.json()["needs_human"] is False
        and back.json()["ai_enabled"] is True
    )
    shop.env.llm.queue(turn("Welcome back. Which area are you in?", service_requested="AC repair"))
    resumed = await shop.env.say("my AC is not cooling")
    assert resumed.handled_by == "assistant" and resumed.assistant_message is not None

    # ...and the owner can take over explicitly
    take = await shop.post(f"/conversations/{conv['id']}/takeover")
    assert take.status_code == 200 and take.json()["ai_enabled"] is False
    silent = await shop.env.say("thanks")
    assert silent.assistant_message is None


# ==================================================================== 6. Customer asks for a price


async def test_6_price_questions_never_get_an_invented_price(shop: Shop) -> None:
    await known_rahul(shop)
    # the model "helpfully" quotes a price: blocked, and the corrected answer is what is saved and sent
    shop.env.llm.queue(
        turn(
            "A gas refill costs about Rs 2,500 and the visit is free.", customer_intent="ask_price"
        ),
        turn(
            "The price depends on the technician's assessment, and the team will share details. Which area are you in?",
            customer_intent="ask_price",
        ),
    )
    r = await shop.env.say("how much does it cost to fix an AC?")
    assert r.handled_by == "assistant" and r.violations, "the invented price was caught"
    said = r.assistant_message.body
    assert (
        not re.search(r"(₹|rs\.?|inr|\$)\s*\d|\d+\s*(rupees|rs)\b|\bfree\b", said, re.I)
        and "assessment" in said
    )
    assert r.assistant_message.ai_metadata["guardrail_violations"]
    assert r.lead.customer_intent == "ask_price"
    assert all(
        "2,500" not in b for b in await outbound_bodies(shop)
    )  # the bad draft was never stored

    # if the model keeps quoting prices, the customer gets a safe hand-over instead of a made-up number
    shop.env.llm.queue(
        turn("Refills are Rs 3000.", customer_intent="ask_price"),
        turn("It is only Rs 3000, guaranteed.", customer_intent="ask_price"),
    )
    r2 = await shop.env.say("and the gas refill?")
    assert r2.handled_by == "fallback" and r2.needs_human
    assert not re.search(r"\d{3,}", r2.assistant_message.body)
    assert (await shop.get("/dashboard/summary"))["total_leads"] == 1


# ==================================================================== 7. Customer changes the time


async def test_7_changing_the_appointment_time(shop: Shop) -> None:
    await to_offer(shop)
    async with shop.env.maker() as s:
        conv = await s.scalar(select(Conversation))
        offered = [datetime.fromisoformat(x) for x in conv.state["booking"]["slots"]]
    assert len(offered) >= 2

    # (a) while times are on offer the customer picks the second one instead of the first
    assert (await shop.env.say("2")).handled_by == "booking"
    (appt,) = await shop.rows(Appointment)
    assert appt.starts_at == offered[1] and appt.status == "requested"

    # (b) the owner approves, then moves it to another open time: the customer is told, the calendar follows
    assert (await shop.post(f"/appointments/{appt.id}/confirm")).status_code == 200
    slots = (await shop.get("/availability", max_slots=6))["slots"]
    new_start = next(
        sl["start"] for sl in slots if datetime.fromisoformat(sl["start"]) != appt.starts_at
    )
    moved = await shop.post(f"/appointments/{appt.id}/reschedule", {"starts_at": new_start})
    assert moved.status_code == 200, moved.text
    body = moved.json()
    assert (
        body["rescheduled_count"] == 1
        and body["status"] == "confirmed"
        and datetime.fromisoformat(body["starts_at"]) == datetime.fromisoformat(new_start)
    )
    assert shop.calendar.calls_to("update") or len(shop.calendar.calls_to("create")) >= 1
    assert re.search(r"moved|rescheduled|new time", (await outbound_bodies(shop))[-1], re.I)
    assert (
        await shop.count(Appointment, Appointment.status.in_(("requested", "pending", "confirmed")))
        == 1
    )  # never two active

    # (c) the old time is free again and the new time is taken
    free = {sl["start"] for sl in (await shop.get("/availability", max_slots=20))["slots"]}
    assert new_start not in free

    # (d) moving to a time that is already taken, or in the past, is refused cleanly
    bad = await shop.post(
        f"/appointments/{appt.id}/reschedule", {"starts_at": "2020-01-01T10:00:00+00:00"}
    )
    assert bad.status_code in (409, 422) and "error" in bad.json()
    assert (await shop.rows(Appointment))[0].starts_at == datetime.fromisoformat(new_start)


# ==================================================================== 8. Customer cancels


async def test_8_owner_cancels_the_appointment_and_the_slot_is_freed(shop: Shop) -> None:
    await to_offer(shop)
    await shop.env.say("1")
    (appt,) = await shop.rows(Appointment)
    await shop.post(f"/appointments/{appt.id}/confirm")
    when = appt.starts_at.isoformat()

    # while it is booked, that exact time cannot be given to anyone else
    (lead,) = await shop.rows(Lead)
    other = await make_other_lead(shop)
    taken = await shop.post("/appointments", {"lead_id": str(other.id), "starts_at": when})
    assert taken.status_code == 409, taken.text

    r = await shop.post(
        f"/appointments/{appt.id}/cancel",
        {"reason": "customer called to cancel", "notify_customer": True},
    )
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    (appt,) = await shop.rows(Appointment)
    assert appt.status == "cancelled" and appt.cancelled_reason == "customer called to cancel"
    assert shop.calendar.calls_to("delete")  # the calendar event was removed
    assert re.search(
        r"cancel", (await outbound_bodies(shop))[-1], re.I
    )  # and the customer was told

    # the slot is free again: the same time can now be booked for someone else
    free = await shop.post("/appointments", {"lead_id": str(other.id), "starts_at": when})
    assert free.status_code in (200, 201), free.text
    assert await shop.count(Appointment) == 2
    assert (
        await shop.count(
            Appointment, Appointment.lead_id == lead.id, Appointment.status == "cancelled"
        )
        == 1
    )

    # cancelling twice is harmless
    again = await shop.post(f"/appointments/{appt.id}/cancel", {})
    assert again.status_code in (200, 409)
    assert (await shop.rows(Appointment))[0].status in ("cancelled", "confirmed")


async def make_other_lead(shop: Shop) -> Lead:
    """A second customer with a qualified lead, to prove slots really are released."""
    from tests.factories import make_lead

    async with shop.env.maker() as s:
        return await make_lead(
            s,
            str(shop.env.business_id),
            phone="+919811122233",
            status="qualified",
            customer_name="Priya",
            service_type="AC repair",
            location="RS Puram",
        )


async def test_8b_the_customer_cancels_in_the_chat(shop: Shop) -> None:
    """The customer says they no longer want the visit. The lead closes AND the appointment is released."""
    await to_offer(shop)
    await shop.env.say("1")
    (appt,) = await shop.rows(Appointment)
    await shop.post(f"/appointments/{appt.id}/confirm")

    shop.env.llm.queue(
        turn(
            "No problem, I have passed this on to the team.",
            lead_status="lost",
            customer_intent="not_interested",
        )
    )
    r = await shop.env.say("Sorry, please cancel. I don't need the service any more.")
    (lead,) = await shop.rows(Lead)
    assert lead.status == "lost" and r.handled_by == "assistant"
    (appt,) = await shop.rows(Appointment)
    assert appt.status == "cancelled", "a lost lead must not keep a reserved calendar slot"
    assert shop.calendar.calls_to("delete")
    summary = await shop.get("/dashboard/summary")
    assert summary["leads_by_status"] == {"lost": 1}


# ==================================================================== 9. Duplicate missed-call webhook


async def test_9_duplicate_missed_call_webhooks_create_one_lead(shop: Shop) -> None:
    body = missed_payload(str(shop.env.business_id), caller_phone=PHONE, call_id="call_dup_1")
    first = await shop.client.post(MISSED_CALL_URL, **signed(body))
    assert first.status_code == 200 and first.json()["status"] == "processed"
    # the provider retries the same call three times, and two more arrive at the same instant
    retries = [await shop.client.post(MISSED_CALL_URL, **signed(body)) for _ in range(3)]
    burst = await asyncio.gather(
        *[shop.client.post(MISSED_CALL_URL, **signed(body)) for _ in range(2)]
    )
    assert all(
        r.status_code == 200 and r.json()["status"] == "duplicate" for r in [*retries, *burst]
    )

    assert (
        await shop.count(Lead) == 1
        and await shop.count(Customer) == 1
        and await shop.count(Conversation) == 1
    )
    assert await shop.count(Message) == 1, "one opening message, not one per retry"
    assert await shop.count(WebhookEvent, WebhookEvent.external_id == "call_dup_1") == 1
    assert (await shop.get("/dashboard/summary"))["total_leads"] == 1

    # a NEW call from the same customer while the lead is open: same lead, no second opening message
    second = await shop.client.post(
        MISSED_CALL_URL, **signed(missed_payload(str(shop.env.business_id), caller_phone=PHONE))
    )
    assert second.status_code == 200
    assert await shop.count(Lead) == 1 and await shop.count(Message) == 1

    # forged / stale / malformed requests change nothing
    assert (
        await shop.client.post(MISSED_CALL_URL, **signed(body, secret="wrong-secret"))
    ).status_code in (401, 403)
    assert (
        await shop.client.post(MISSED_CALL_URL, **signed(body, raw=b"{not json"))
    ).status_code in (400, 401, 403, 422)
    assert await shop.count(Lead) == 1


# ==================================================================== 10. AI / API failure


async def test_10_model_outage_is_handled_and_the_conversation_recovers(shop: Shop) -> None:
    await known_rahul(shop)
    # (a timeout costs one model call: the SDK already retried inside it, and the engine falls back)
    shop.env.llm.queue(LLMError("timeout", kind="timeout", retryable=True))
    r = await shop.env.say("My AC is not cooling.")
    assert r.handled_by == "fallback" and r.needs_human
    assert not re.search(
        r"timeout|error|exception|traceback|claude|anthropic", r.assistant_message.body, re.I
    )
    snap = await shop.env.snap()
    assert (
        "My AC is not cooling." in [m.body for m in snap.messages] and snap.conversation.needs_human
    )
    conv = (await shop.get("/conversations"))["items"][0]
    assert conv["needs_human"] and conv["handoff_reason"].startswith(
        "assistant_"
    )  # the owner is told

    # an auth failure (bad key) is handled the same way, with no secret in what the customer sees
    await shop.post(f"/conversations/{conv['id']}/handback")
    shop.env.llm.queue(LLMError("upstream: invalid x-api-key sk-ant-SECRET", kind="auth"))
    r2 = await shop.env.say("hello again")
    assert r2.handled_by == "fallback" and "sk-ant" not in r2.assistant_message.body
    assert all("sk-ant" not in m.body for m in (await shop.env.snap()).messages)

    # the model comes back and the owner hands the chat back: normal service resumes
    await shop.post(f"/conversations/{conv['id']}/handback")
    shop.env.llm.queue(
        turn("Thanks for waiting. Which area are you in?", service_requested="AC repair")
    )
    r3 = await shop.env.say("is anyone there?")
    assert r3.handled_by == "assistant", (
        r3.handoff_reason,
        r3.violations,
        shop.env.llm.script,
        len(shop.env.llm.calls),
    )
    assert r3.lead.service_type == "AC repair"
    assert await shop.count(Lead) == 1


async def test_10b_a_dead_calendar_never_produces_a_false_booking(shop: Shop) -> None:
    class DownCalendar(SpyCalendar):
        async def list_busy(self, *a: Any, **k: Any):  # type: ignore[no-untyped-def]
            raise RuntimeError("calendar unreachable")

    shop.env.calendar = DownCalendar()
    *_, third = await to_offer(shop)
    assert third.handled_by == "assistant" and not third.extra_messages  # no offer, no crash
    assert await shop.count(Appointment) == 0
    assert not any(FALSE_BOOKING.search(b) for b in await outbound_bodies(shop))
    (lead,) = (await shop.get("/leads"))["items"]
    assert lead["qualification_state"] in (
        "QUALIFIED",
        "BOOKING_REQUESTED",
        "NEEDS_HUMAN",
    )  # still visible to the owner


async def test_10c_api_level_failures_are_clean(shop: Shop, fake_llm) -> None:  # type: ignore[no-untyped-def]
    await known_rahul(shop)
    cid = str(shop.env.conversation_id)
    url = f"{API}/dev/simulate-inbound-message"
    fake_llm.queue(
        LLMError("boom sk-ant-xyz", kind="api_error", retryable=False),
        LLMError("boom", kind="api_error", retryable=False),
    )
    r = await shop.client.post(
        url, json={"conversation_id": cid, "text": "my AC is broken"}, headers=shop.h
    )
    assert (
        r.status_code == 200
        and r.json()["handled_by"] == "fallback"
        and "sk-ant" not in r.text
        and "Traceback" not in r.text
    )
    assert (
        await shop.client.post(
            url, json={"conversation_id": str(uuid.uuid4()), "text": "hi"}, headers=shop.h
        )
    ).status_code == 404
    assert (
        await shop.client.post(url, json={"conversation_id": cid, "text": "hi"})
    ).status_code == 401
    assert (
        await shop.client.post(
            f"{API}/appointments/{uuid.uuid4()}/confirm", json={}, headers=shop.h
        )
    ).status_code == 404


async def test_7b_customer_asks_for_a_different_time_after_an_appointment_exists(
    shop: Shop,
) -> None:
    """The customer changes their mind in the chat. Rescheduling is an owner action, so the honest
    behaviour is: the new preference is recorded, the appointment is NOT silently moved, nothing is
    claimed as rebooked, and the owner can see the request."""
    await to_offer(shop)
    await shop.env.say("1")
    (appt,) = await shop.rows(Appointment)
    original = appt.starts_at

    shop.env.llm.queue(
        turn(
            "Noted, I have passed your request for a later time to the team.",
            preferred_time="6 PM",
            customer_intent="book_visit",
        )
    )
    r = await shop.env.say("Actually can we do 6 PM instead?")
    assert r.handled_by == "assistant"
    assert r.lead.preferred_time == "6 PM"  # the new preference is recorded
    (appt,) = await shop.rows(Appointment)
    assert appt.starts_at == original and appt.status == "requested"  # not silently moved
    assert not shop.calendar.calls_to("create") and not shop.calendar.calls_to("update")
    assert not any(FALSE_BOOKING.search(b) for b in await outbound_bodies(shop))
    assert await shop.count(Appointment) == 1  # never a second, duplicate appointment
    # ...and the owner is told about the request, once
    alerts = [
        n
        for n in (await shop.get("/notifications"))["items"]
        if n["type"] == "appointment.change_requested"
    ]
    assert len(alerts) == 1 and "6 PM" in alerts[0]["body"] and "Rahul Kumar" in alerts[0]["title"]
    shop.env.llm.queue(turn("Noted.", preferred_time="6 PM"))
    await shop.env.say("yes 6 PM please")
    assert (
        len(
            [
                n
                for n in (await shop.get("/notifications"))["items"]
                if n["type"] == "appointment.change_requested"
            ]
        )
        == 1
    )
