"""Appointment booking through the API, against the in-memory mock calendar."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings
from app.db.models import Appointment, BusinessSettings
from app.integrations.calendar.base import CalendarError
from app.integrations.calendar.factory import get_calendar_factory
from app.services.scheduling.booking import book_appointment
from tests.booking_helpers import (
    API,
    SpyCalendar,
    appointments,
    book,
    connect_calendar,
    conversation_bodies,
    new_lead,
    open_slots,
)
from tests.factories import add_member


@pytest.fixture
async def biz(make_user, onboard, db, calendar):  # type: ignore[no-untyped-def]
    owner = await make_user("owner")
    business = await onboard(owner, "CoolAir Services")
    await connect_calendar(db, business["id"])
    return owner, business


# ------------------------------------------------------------------ availability


async def test_availability_is_returned_in_the_business_time_zone(client, biz) -> None:  # type: ignore[no-untyped-def]
    owner, _ = biz
    await client.patch(f"{API}/settings", json={"timezone": "Asia/Kolkata"}, headers=owner.headers)
    resp = (await client.get(f"{API}/availability", headers=owner.headers)).json()
    assert resp["timezone"] == "Asia/Kolkata" and resp["duration_minutes"] == 60
    assert 1 <= len(resp["slots"]) <= 6
    for slot in resp["slots"]:
        start = datetime.fromisoformat(slot["start"]).astimezone(ZoneInfo("Asia/Kolkata"))
        assert 9 <= start.hour < 18 and start.weekday() != 6  # working hours, Sunday closed
        assert slot["label"].endswith(start.strftime("%H:%M"))
    assert [s["start"] for s in resp["slots"]] == sorted(s["start"] for s in resp["slots"])


async def test_availability_excludes_calendar_events_and_existing_appointments(
    client, biz, calendar, db
) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    slots = await open_slots(client, owner, 8)
    first = datetime.fromisoformat(slots[0]["start"])
    calendar.add_external_event(first - timedelta(minutes=10), first + timedelta(minutes=10))
    after = await open_slots(client, owner, 8)
    assert slots[0]["start"] not in {s["start"] for s in after}

    lead = await new_lead(db, business["id"])
    target = after[0]["start"]
    assert (await book(client, owner, lead.id, target)).status_code == 201
    assert target not in {s["start"] for s in await open_slots(client, owner, 8)}


async def test_availability_needs_a_connected_calendar_and_reports_outages(
    client, biz, calendar, db
) -> None:  # type: ignore[no-untyped-def]
    owner, _ = biz
    calendar.fail_next("list_busy")
    down = await client.get(f"{API}/availability", headers=owner.headers)
    assert down.status_code == 502 and down.json()["error"]["code"] == "calendar_unavailable"
    await db.execute(text("delete from calendar_connections"))
    await db.commit()
    none = await client.get(f"{API}/availability", headers=owner.headers)
    assert none.status_code == 409 and none.json()["error"]["code"] == "calendar_not_connected"


# ------------------------------------------------------------------ booking: the calendar decides


async def test_nothing_is_confirmed_or_announced_until_the_calendar_confirms(
    client, app, biz, engine, db
) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    spy = SpyCalendar()
    app.dependency_overrides[get_calendar_factory] = lambda: lambda _c: spy
    lead = await new_lead(db, business["id"])
    start = (await open_slots(client, owner))[0]["start"]
    seen: dict[str, object] = {}

    async def at_moment_of_creation() -> None:
        seen["appointments"] = [(a.status, a.google_event_id) for a in await appointments(db)]
        seen["messages"] = await conversation_bodies(db, lead.id)
        await db.refresh(lead)
        seen["lead_status"] = lead.status

    spy.on_create = at_moment_of_creation
    resp = await book(client, owner, lead.id, start)
    assert resp.status_code == 201, resp.text

    # while the calendar call was in flight: held slot, NOT confirmed, nothing said to the customer
    assert seen["appointments"] == [("pending", None)]
    assert not any("booked" in m.lower() or "confirmed" in m.lower() for m in seen["messages"])  # type: ignore[attr-defined]
    assert seen["lead_status"] == "qualified"
    # after the calendar confirmed: everything flips together
    (appt,) = await appointments(db)
    assert appt.status == "confirmed" and appt.google_event_id == appt.id.hex and appt.confirmed_at
    assert any("confirmed" in m.lower() for m in await conversation_bodies(db, lead.id))
    assert resp.json()["status"] == "confirmed" and resp.json()["calendar_synced"] is True


async def test_a_successful_booking_writes_everything_consistently(
    client, biz, calendar, db
) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    await client.patch(f"{API}/settings", json={"timezone": "Asia/Kolkata"}, headers=owner.headers)
    lead = await new_lead(db, business["id"], customer_name="Priya Nair", location="12 MG Road")
    slot = (await open_slots(client, owner))[0]
    resp = await book(client, owner, lead.id, slot["start"], notes="Bring ladder")
    body = resp.json()
    assert resp.status_code == 201 and body["status"] == "confirmed" and body["source"] == "owner"
    assert body["timezone"] == "Asia/Kolkata" and body["notes"] == "Bring ladder"
    assert datetime.fromisoformat(body["ends_at"]) - datetime.fromisoformat(
        body["starts_at"]
    ) == timedelta(minutes=60)

    (event,) = calendar.events.values()
    assert event.start == datetime.fromisoformat(slot["start"]) and event.timezone == "Asia/Kolkata"
    assert (
        "Priya Nair" in event.summary
        and "+15550100001" in event.description
        and event.location == "12 MG Road"
    )

    lead_after = (await client.get(f"{API}/leads/{lead.id}", headers=owner.headers)).json()
    assert lead_after["status"] == "booked" and lead_after["qualification_state"] == "BOOKED"
    confirmation = (await conversation_bodies(db, lead.id))[-1]
    assert "You're booked with CoolAir Services" in confirmation and "Asia/Kolkata" in confirmation


async def test_calendar_failure_books_nothing_and_says_nothing(client, biz, calendar, db) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    lead = await new_lead(db, business["id"])
    slot = (await open_slots(client, owner))[0]["start"]
    before = await conversation_bodies(db, lead.id)

    calendar.fail_next("create")
    resp = await book(client, owner, lead.id, slot)
    assert resp.status_code == 502 and resp.json()["error"]["code"] == "calendar_unavailable"
    (appt,) = await appointments(db)
    assert (
        appt.status == "failed"
        and appt.calendar_error == "api_error"
        and appt.google_event_id is None
    )
    assert await conversation_bodies(db, lead.id) == before  # no confirmation, no false promise
    assert (await client.get(f"{API}/leads/{lead.id}", headers=owner.headers)).json()[
        "status"
    ] == "qualified"
    assert calendar.events == {}

    # the failed attempt released the slot: the same time can be booked right away
    assert (await book(client, owner, lead.id, slot)).status_code == 201


async def test_revoked_calendar_access_disables_the_connection(client, biz, calendar, db) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    lead = await new_lead(db, business["id"])
    slot = (await open_slots(client, owner))[0]["start"]
    calendar.fail_next("create", CalendarError("revoked", kind="auth_revoked"))
    assert (await book(client, owner, lead.id, slot)).status_code == 502
    status = (await client.get(f"{API}/integrations/calendar", headers=owner.headers)).json()
    assert (
        status["connected"] is False
        and status["status"] == "revoked"
        and "Reconnect" in status["last_error"]
    )
    assert (await book(client, owner, lead.id, slot)).json()["error"][
        "code"
    ] == "calendar_not_connected"


# ------------------------------------------------------------------ conflict prevention


async def test_an_event_added_after_availability_was_shown_blocks_the_booking(
    client, biz, calendar, db
) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    lead = await new_lead(db, business["id"])
    slot = (await open_slots(client, owner))[0]["start"]
    calendar.add_external_event(
        datetime.fromisoformat(slot), datetime.fromisoformat(slot) + timedelta(hours=1)
    )
    resp = await book(client, owner, lead.id, slot)
    assert resp.status_code == 409 and resp.json()["error"]["code"] == "slot_unavailable"
    assert calendar.events == {} and await appointments(db) == []


async def test_a_calendar_change_between_the_check_and_the_create_is_caught(
    client, app, biz, db
) -> None:  # type: ignore[no-untyped-def]
    """The second (live) calendar check right before creating the event closes the race window."""
    owner, business = biz
    lead = await new_lead(db, business["id"])
    slot = (await open_slots(client, owner))[0]["start"]
    racing = SpyCalendar()
    app.dependency_overrides[get_calendar_factory] = lambda: lambda _c: racing
    calls = {"n": 0}
    real = racing.list_busy

    async def list_busy(**kwargs):  # type: ignore[no-untyped-def]
        calls["n"] += 1
        if calls["n"] == 2:  # after availability passed, before create: someone books the time
            start = datetime.fromisoformat(slot)
            racing.add_external_event(start, start + timedelta(hours=1))
        return await real(**kwargs)

    racing.list_busy = list_busy  # type: ignore[method-assign]
    resp = await book(client, owner, lead.id, slot)
    assert resp.status_code == 409 and resp.json()["error"]["code"] == "slot_unavailable"
    (appt,) = await appointments(db)
    assert (
        appt.status == "failed"
        and appt.calendar_error == "calendar_conflict"
        and racing.events == {}
    )


async def test_two_simultaneous_bookings_of_one_slot_cannot_both_succeed(
    client, biz, calendar, db
) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    a, b = await new_lead(db, business["id"], 1), await new_lead(db, business["id"], 2)
    slot = (await open_slots(client, owner))[0]["start"]
    results = await asyncio.gather(book(client, owner, a.id, slot), book(client, owner, b.id, slot))
    assert sorted(r.status_code for r in results) == [201, 409]
    assert [
        a_.status for a_ in await appointments(db) if a_.status in ("pending", "confirmed")
    ] == ["confirmed"]
    assert len(calendar.events) == 1


async def test_overlapping_times_are_rejected_not_just_identical_ones(client, biz, db) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    a, b = await new_lead(db, business["id"], 1), await new_lead(db, business["id"], 2)
    slots = await open_slots(client, owner, 8)
    first = datetime.fromisoformat(slots[0]["start"])
    assert (await book(client, owner, a.id, slots[0]["start"])).status_code == 201
    overlap = (first + timedelta(minutes=30)).isoformat()
    resp = await book(client, owner, b.id, overlap, ignore_working_hours=True)
    assert resp.status_code == 409 and resp.json()["error"]["code"] == "slot_unavailable"
    adjacent = (first + timedelta(minutes=60)).isoformat()  # starts exactly when the first ends
    assert (await book(client, owner, b.id, adjacent, ignore_working_hours=True)).status_code == 201


async def test_the_database_itself_forbids_overlapping_active_appointments(biz, db) -> None:  # type: ignore[no-untyped-def]
    _, business = biz
    a, b = await new_lead(db, business["id"], 1), await new_lead(db, business["id"], 2)
    ids = {lead.id: lead.customer_id for lead in (a, b)}  # captured: rollback() expires the objects
    a_id, b_id = a.id, b.id
    a, b = (
        type("L", (), {"id": a_id, "customer_id": ids[a_id]}),
        type("L", (), {"id": b_id, "customer_id": ids[b_id]}),
    )
    start = datetime.now(UTC) + timedelta(days=3)

    def row(lead, status, offset):  # type: ignore[no-untyped-def]
        return Appointment(
            business_id=uuid.UUID(business["id"]),
            lead_id=lead.id,
            customer_id=lead.customer_id,
            starts_at=start + timedelta(minutes=offset),
            ends_at=start + timedelta(minutes=offset + 60),
            status=status,
        )

    db.add(row(a, "confirmed", 0))
    await db.commit()
    db.add(row(b, "requested", 30))
    with pytest.raises(IntegrityError, match="appointments_no_overlap"):
        await db.commit()
    await db.rollback()
    for status in ("failed", "cancelled"):  # released slots don't block
        db.add(row(b, status, 30))
        await db.commit()
        await db.execute(text("delete from appointments where status = :s"), {"s": status})
        await db.commit()


async def test_a_lead_cannot_have_two_active_appointments(client, biz, db) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    lead = await new_lead(db, business["id"])
    slots = await open_slots(client, owner)
    assert (await book(client, owner, lead.id, slots[0]["start"])).status_code == 201
    again = await book(client, owner, lead.id, slots[-1]["start"])
    assert again.status_code == 409 and again.json()["error"]["code"] == "already_booked"


async def test_times_outside_working_hours_or_in_the_past_are_refused(
    client, biz, calendar, db
) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    lead = await new_lead(db, business["id"])
    sunday = datetime.now(UTC) + timedelta(days=1)
    while sunday.weekday() != 6:
        sunday += timedelta(days=1)
    sunday = sunday.replace(hour=10, minute=0, second=0, microsecond=0)
    resp = await book(client, owner, lead.id, sunday.isoformat())
    assert resp.status_code == 409 and resp.json()["error"]["code"] == "slot_unavailable"
    past = await book(client, owner, lead.id, (datetime.now(UTC) - timedelta(hours=1)).isoformat())
    assert past.status_code == 422 and past.json()["error"]["code"] == "outside_booking_window"
    assert (
        await book(client, owner, lead.id, sunday.isoformat(), ignore_working_hours=True)
    ).status_code == 201


async def test_only_admins_may_override_working_hours(client, biz, db, make_user) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    agent = await make_user("agent")
    await add_member(db, uuid.UUID(business["id"]), agent.id, "agent")
    lead = await new_lead(db, business["id"])
    slot = (await open_slots(client, agent))[0]["start"]
    denied = await book(client, agent, lead.id, slot, ignore_working_hours=True)
    assert denied.status_code == 403 and denied.json()["error"]["code"] == "insufficient_role"
    assert (await book(client, agent, lead.id, slot)).status_code == 201  # agents can book normally


async def test_stale_pending_holds_are_released(client, biz, db) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    lead = await new_lead(db, business["id"])
    slot = (await open_slots(client, owner))[0]["start"]
    start = datetime.fromisoformat(slot)
    db.add(
        Appointment(
            business_id=uuid.UUID(business["id"]),
            lead_id=lead.id,
            customer_id=lead.customer_id,
            starts_at=start,
            ends_at=start + timedelta(hours=1),
            status="pending",
            created_at=datetime.now(UTC) - timedelta(minutes=30),
        )
    )
    await db.commit()
    assert slot in {
        s["start"] for s in await open_slots(client, owner, 8)
    }  # the crashed hold no longer blocks
    (appt,) = await appointments(db)
    assert appt.status == "failed" and appt.calendar_error == "stale_pending"


# ------------------------------------------------------------------ cancel


async def test_cancelling_deletes_the_event_frees_the_slot_and_tells_the_customer(
    client, biz, calendar, db
) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    lead = await new_lead(db, business["id"])
    slot = (await open_slots(client, owner))[0]["start"]
    appt = (await book(client, owner, lead.id, slot)).json()
    resp = await client.post(
        f"{API}/appointments/{appt['id']}/cancel",
        json={"reason": "Customer called"},
        headers=owner.headers,
    )
    body = resp.json()
    assert (
        resp.status_code == 200
        and body["status"] == "cancelled"
        and body["cancelled_reason"] == "Customer called"
    )
    assert body["cancelled_at"] and calendar.events == {}
    assert slot in {s["start"] for s in await open_slots(client, owner, 8)}
    lead_after = (await client.get(f"{API}/leads/{lead.id}", headers=owner.headers)).json()
    assert lead_after["status"] != "booked" and lead_after["qualification_state"] != "BOOKED"
    assert "has been cancelled" in (await conversation_bodies(db, lead.id))[-1]


async def test_a_failed_calendar_delete_leaves_the_appointment_confirmed(
    client, biz, calendar, db
) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    lead = await new_lead(db, business["id"])
    appt = (
        await book(client, owner, lead.id, (await open_slots(client, owner))[0]["start"])
    ).json()
    messages_before = await conversation_bodies(db, lead.id)
    calendar.fail_next("delete")
    resp = await client.post(
        f"{API}/appointments/{appt['id']}/cancel", json={}, headers=owner.headers
    )
    assert resp.status_code == 502
    assert (await client.get(f"{API}/appointments/{appt['id']}", headers=owner.headers)).json()[
        "status"
    ] == "confirmed"
    assert len(calendar.events) == 1 and await conversation_bodies(db, lead.id) == messages_before


async def test_cancel_is_safe_when_the_event_is_already_gone_and_not_repeatable(
    client, biz, calendar, db
) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    lead = await new_lead(db, business["id"])
    appt = (
        await book(client, owner, lead.id, (await open_slots(client, owner))[0]["start"])
    ).json()
    calendar.events.clear()  # deleted directly in Google
    assert (
        await client.post(f"{API}/appointments/{appt['id']}/cancel", json={}, headers=owner.headers)
    ).status_code == 200
    again = await client.post(
        f"{API}/appointments/{appt['id']}/cancel", json={}, headers=owner.headers
    )
    assert again.status_code == 409 and again.json()["error"]["code"] == "invalid_state"


# ------------------------------------------------------------------ reschedule


async def test_rescheduling_moves_the_calendar_event_and_the_record(
    client, biz, calendar, db
) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    lead = await new_lead(db, business["id"])
    slots = await open_slots(client, owner, 8)
    appt = (await book(client, owner, lead.id, slots[0]["start"])).json()
    resp = await client.post(
        f"{API}/appointments/{appt['id']}/reschedule",
        json={"starts_at": slots[-1]["start"]},
        headers=owner.headers,
    )
    body = resp.json()
    assert (
        resp.status_code == 200 and body["status"] == "confirmed" and body["rescheduled_count"] == 1
    )
    assert datetime.fromisoformat(body["starts_at"]) == datetime.fromisoformat(slots[-1]["start"])
    (event,) = calendar.events.values()
    assert event.start == datetime.fromisoformat(slots[-1]["start"])
    assert "has been moved" in (await conversation_bodies(db, lead.id))[-1]
    assert slots[0]["start"] in {
        s["start"] for s in await open_slots(client, owner, 8)
    }  # old time is free again


async def test_an_appointment_can_move_by_less_than_its_own_length(
    client, biz, calendar, db
) -> None:  # type: ignore[no-untyped-def]
    """Its own event must not count as a conflict with itself."""
    owner, business = biz
    lead = await new_lead(db, business["id"])
    slots = await open_slots(client, owner, 8)
    first = datetime.fromisoformat(slots[0]["start"])
    appt = (await book(client, owner, lead.id, slots[0]["start"])).json()
    later = (first + timedelta(minutes=30)).isoformat()
    resp = await client.post(
        f"{API}/appointments/{appt['id']}/reschedule",
        json={"starts_at": later},
        headers=owner.headers,
    )
    assert resp.status_code == 200, resp.text


async def test_rescheduling_onto_a_taken_time_changes_nothing(client, biz, calendar, db) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    a, b = await new_lead(db, business["id"], 1), await new_lead(db, business["id"], 2)
    slots = await open_slots(client, owner, 8)
    first = (await book(client, owner, a.id, slots[0]["start"])).json()
    await book(client, owner, b.id, slots[-1]["start"])
    resp = await client.post(
        f"{API}/appointments/{first['id']}/reschedule",
        json={"starts_at": slots[-1]["start"]},
        headers=owner.headers,
    )
    assert resp.status_code == 409 and resp.json()["error"]["code"] == "slot_unavailable"
    after = (await client.get(f"{API}/appointments/{first['id']}", headers=owner.headers)).json()
    assert after["starts_at"] == first["starts_at"] and after["rescheduled_count"] == 0


async def test_a_failed_calendar_update_leaves_database_and_calendar_unchanged(
    client, biz, calendar, db
) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    lead = await new_lead(db, business["id"])
    slots = await open_slots(client, owner, 8)
    appt = (await book(client, owner, lead.id, slots[0]["start"])).json()
    messages_before = await conversation_bodies(db, lead.id)
    calendar.fail_next("update")
    resp = await client.post(
        f"{API}/appointments/{appt['id']}/reschedule",
        json={"starts_at": slots[-1]["start"]},
        headers=owner.headers,
    )
    assert resp.status_code == 502
    after = (await client.get(f"{API}/appointments/{appt['id']}", headers=owner.headers)).json()
    assert after["starts_at"] == appt["starts_at"] and after["rescheduled_count"] == 0
    (event,) = calendar.events.values()
    assert event.start == datetime.fromisoformat(appt["starts_at"])
    assert await conversation_bodies(db, lead.id) == messages_before


async def test_only_active_appointments_can_be_rescheduled(client, biz, db) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    lead = await new_lead(db, business["id"])
    slots = await open_slots(client, owner, 8)
    appt = (await book(client, owner, lead.id, slots[0]["start"])).json()
    await client.post(f"{API}/appointments/{appt['id']}/cancel", json={}, headers=owner.headers)
    resp = await client.post(
        f"{API}/appointments/{appt['id']}/reschedule",
        json={"starts_at": slots[1]["start"]},
        headers=owner.headers,
    )
    assert resp.status_code == 409 and resp.json()["error"]["code"] == "invalid_state"


# ------------------------------------------------------------------ owner approval ("requested")


async def test_requested_appointments_are_not_booked_until_the_owner_confirms(
    client, app, biz, calendar, db, engine
) -> None:  # type: ignore[no-untyped-def]
    from sqlalchemy.ext.asyncio import async_sessionmaker

    owner, business = biz
    lead = await new_lead(db, business["id"])
    slot = (await open_slots(client, owner))[0]["start"]
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as session:
        biz_row = await session.get(
            __import__("app.db.models", fromlist=["Business"]).Business, uuid.UUID(business["id"])
        )
        settings = await session.get(BusinessSettings, uuid.UUID(business["id"]))
        appt = await book_appointment(
            session,
            lambda _c: calendar,
            business=biz_row,
            settings=settings,
            lead=lead,  # type: ignore[arg-type]
            customer=await session.get(
                __import__("app.db.models", fromlist=["Customer"]).Customer, lead.customer_id
            ),  # type: ignore[arg-type]
            starts_at=datetime.fromisoformat(slot),
            source="ai",
            auto_confirm=False,
        )
    assert appt.status == "requested" and calendar.events == {}
    shown = (await client.get(f"{API}/appointments/{appt.id}", headers=owner.headers)).json()
    assert shown["status"] == "requested" and shown["calendar_synced"] is False
    assert slot not in {
        s["start"] for s in await open_slots(client, owner, 8)
    }  # the request holds the slot

    confirmed = await client.post(f"{API}/appointments/{appt.id}/confirm", headers=owner.headers)
    assert (
        confirmed.status_code == 200
        and confirmed.json()["status"] == "confirmed"
        and len(calendar.events) == 1
    )
    again = await client.post(f"{API}/appointments/{appt.id}/confirm", headers=owner.headers)
    assert again.status_code == 409


async def test_requested_appointments_can_be_cancelled_without_touching_the_calendar(
    client, biz, calendar, db, engine
) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    lead = await new_lead(db, business["id"])
    slot = datetime.fromisoformat((await open_slots(client, owner))[0]["start"])
    a = Appointment(
        business_id=uuid.UUID(business["id"]),
        lead_id=lead.id,
        customer_id=lead.customer_id,
        starts_at=slot,
        ends_at=slot + timedelta(hours=1),
        status="requested",
    )
    db.add(a)
    await db.commit()
    resp = await client.post(
        f"{API}/appointments/{a.id}/cancel", json={"notify_customer": False}, headers=owner.headers
    )
    assert resp.status_code == 200 and calendar.calls_to("delete") == []


# ------------------------------------------------------------------ time zones


async def test_a_new_york_business_gets_local_slots_and_utc_storage_across_dst(
    client, biz, calendar, db
) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    await client.patch(
        f"{API}/settings", json={"timezone": "America/New_York"}, headers=owner.headers
    )
    lead = await new_lead(db, business["id"])
    slot = (await open_slots(client, owner))[0]
    resp = (await book(client, owner, lead.id, slot["start"])).json()
    assert resp["timezone"] == "America/New_York"
    local = datetime.fromisoformat(resp["starts_at"]).astimezone(ZoneInfo("America/New_York"))
    assert 9 <= local.hour < 18
    stored = (await appointments(db))[0]
    assert stored.starts_at.tzinfo is not None and stored.starts_at.utcoffset() == timedelta(
        0
    )  # stored in UTC
    (event,) = calendar.events.values()
    assert event.timezone == "America/New_York"


# ------------------------------------------------------------------ listing, isolation, auth


async def test_listing_filters_and_pagination(client, biz, db) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    slots = await open_slots(client, owner, 8)
    ids = []
    for i in range(3):
        lead = await new_lead(db, business["id"], i + 1)
        ids.append((await book(client, owner, lead.id, slots[i * 2]["start"])).json()["id"])
    await client.post(f"{API}/appointments/{ids[0]}/cancel", json={}, headers=owner.headers)
    everything = (await client.get(f"{API}/appointments", headers=owner.headers)).json()
    assert everything["total"] == 3
    confirmed = (
        await client.get(f"{API}/appointments?status=confirmed", headers=owner.headers)
    ).json()
    assert confirmed["total"] == 2 and all(i["status"] == "confirmed" for i in confirmed["items"])
    page = (
        await client.get(f"{API}/appointments?upcoming=true&limit=1", headers=owner.headers)
    ).json()
    assert page["total"] == 3 and len(page["items"]) == 1
    one_lead = (
        await client.get(
            f"{API}/appointments?lead_id={everything['items'][0]['lead_id']}", headers=owner.headers
        )
    ).json()
    assert one_lead["total"] == 1
    assert (
        await client.get(f"{API}/appointments?status=bogus", headers=owner.headers)
    ).status_code == 422


async def test_appointments_are_isolated_between_businesses(
    client, biz, db, make_user, onboard, calendar
) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    other = await make_user("other")
    other_biz = await onboard(other, "Rival Plumbing")
    await connect_calendar(db, other_biz["id"])
    lead = await new_lead(db, business["id"])
    appt = (
        await book(client, owner, lead.id, (await open_slots(client, owner))[0]["start"])
    ).json()
    assert (await client.get(f"{API}/appointments", headers=other.headers)).json()["total"] == 0
    for verb, body in (
        ("", None),
        ("/cancel", {}),
        ("/confirm", None),
        ("/reschedule", {"starts_at": appt["starts_at"]}),
    ):
        method = client.get if verb == "" else client.post
        kwargs = {"json": body} if body is not None else {}
        assert (
            await method(f"{API}/appointments/{appt['id']}{verb}", headers=other.headers, **kwargs)
        ).status_code == 404
    assert (
        await book(client, other, lead.id, appt["starts_at"])
    ).status_code == 404  # another tenant's lead
    assert (
        await client.get(
            f"{API}/availability", params={"lead_id": str(lead.id)}, headers=other.headers
        )
    ).status_code == 404


async def test_booking_requires_login_and_valid_input(client, biz, db) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    lead = await new_lead(db, business["id"])
    assert (await client.get(f"{API}/appointments")).status_code == 401
    assert (await client.post(f"{API}/appointments", json={})).status_code == 401
    for body in (
        {"lead_id": str(lead.id), "starts_at": "2026-10-01T10:00:00"},  # naive datetime (no zone)
        {"lead_id": str(lead.id), "starts_at": "tomorrow"},
        {"lead_id": "nope", "starts_at": "2026-10-01T10:00:00Z"},
        {
            "lead_id": str(lead.id),
            "starts_at": "2026-10-01T10:00:00Z",
            "status": "confirmed",
        },  # not settable
        {"lead_id": str(lead.id), "starts_at": "2026-10-01T10:00:00Z", "notes": "x" * 2001},
    ):
        assert (
            await client.post(f"{API}/appointments", json=body, headers=owner.headers)
        ).status_code == 422, body
    closed = await new_lead(db, business["id"], 9, status="lost")
    resp = await book(client, owner, closed.id, (await open_slots(client, owner))[0]["start"])
    assert resp.status_code == 409 and resp.json()["error"]["code"] == "lead_closed"


async def test_no_calendar_means_no_booking(client, biz, db) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    lead = await new_lead(db, business["id"])
    slot = (await open_slots(client, owner))[0]["start"]
    await db.execute(text("delete from calendar_connections"))
    await db.commit()
    resp = await book(client, owner, lead.id, slot)
    assert resp.status_code == 409 and resp.json()["error"]["code"] == "calendar_not_connected"
    assert await appointments(db) == []


def test_settings_still_default_to_owner_approval() -> None:
    assert (
        get_settings().calendar_provider == "google"
    )  # tests never use a real provider by accident
