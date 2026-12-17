"""In-app notifications: created at the right moments, deduplicated, tenant-safe, and never able to
break the conversation that raised them."""
# ruff: noqa: F811  (a pytest fixture imported from another module is "redefined" by test parameters)

import uuid

from app.db.models import Lead, Notification
from tests.fakes import turn
from tests.integration.test_e2e_workflows import (  # noqa: F401  (shop is a fixture)
    API,
    PHONE,
    Shop,
    known_rahul,
    shop,
    to_offer,
)


async def kinds(s: Shop) -> list[str]:
    rows = await s.rows(Notification, Notification.created_at)
    return [r.type for r in rows]


async def test_the_whole_chain_creates_one_notification_per_event(shop: Shop) -> None:
    await to_offer(shop)  # missed call -> lead -> conversation -> qualified -> times offered
    assert await kinds(shop) == ["lead.new", "lead.qualified"]

    await shop.env.say("1")  # the customer picks a time: the owner is asked to approve it
    got = await kinds(shop)
    assert got[-1] == "appointment.requested" and got.count("lead.new") == 1

    listing = await shop.get("/notifications")
    assert listing["unread"] == 3
    by_type = {n["type"]: n for n in listing["items"]}
    assert "Rahul Kumar" in by_type["lead.qualified"]["title"]
    assert "Approve it to confirm" in by_type["appointment.requested"]["body"]
    assert by_type["appointment.requested"]["data"]["appointment_id"]
    assert by_type["lead.qualified"]["data"][
        "conversation_id"
    ]  # so the UI can link straight to the chat

    # saying more does not repeat any of them (each fires once)
    shop.env.llm.queue(turn("Noted, thank you."))
    await shop.env.say("thanks!")
    assert await kinds(shop) == got


async def test_an_emergency_alerts_the_team_once(shop: Shop) -> None:
    await known_rahul(shop)
    shop.env.llm.queue(turn("Please stay safe.", urgency="normal"))
    await shop.env.say("sparks and a burning smell from the AC")
    await shop.env.say("hurry please")
    got = await kinds(shop)
    assert (
        got.count("lead.urgent") == 1 and "conversation.needs_human" not in got
    )  # one alert, not two
    (n,) = [x for x in (await shop.get("/notifications"))["items"] if x["type"] == "lead.urgent"]
    assert "Urgent" in n["title"] and "Rahul Kumar" in n["title"]


async def test_a_request_for_a_person_alerts_again_only_after_the_first_was_read(
    shop: Shop,
) -> None:
    await known_rahul(shop)
    shop.env.llm.queue(
        turn("Sure, let me help.")
    )  # the model is asked first; the safety net overrides it
    await shop.env.say("I want to speak to a person")
    assert (await kinds(shop)).count("conversation.needs_human") == 1
    await shop.env.say("hello??")  # still waiting: no second alert while the first is unread
    assert (await kinds(shop)).count("conversation.needs_human") == 1

    (n,) = [
        x
        for x in (await shop.get("/notifications"))["items"]
        if x["type"] == "conversation.needs_human"
    ]
    assert (await shop.post(f"/notifications/{n['id']}/read")).status_code == 200
    conv = (await shop.get("/conversations"))["items"][0]
    await shop.post(f"/conversations/{conv['id']}/handback")
    shop.env.llm.queue(turn("Of course."))
    await shop.env.say(
        "I want to talk to a manager"
    )  # a NEW handoff after the owner had dealt with the first
    assert (await kinds(shop)).count("conversation.needs_human") == 2


async def test_a_customer_cancelling_tells_the_owner(shop: Shop) -> None:
    await to_offer(shop)
    await shop.env.say("1")
    shop.env.llm.queue(turn("No problem, I have passed this on.", lead_status="lost"))
    await shop.env.say("please cancel, I don't need it")
    assert "appointment.cancelled" in await kinds(shop)


async def test_a_duplicate_missed_call_creates_one_notification(shop: Shop) -> None:
    import datetime as dt

    from app.schemas.webhooks import MissedCallWebhook
    from app.services.missed_calls import process_missed_call

    event = MissedCallWebhook(
        call_id="c-1",
        business_id=shop.env.business_id,
        caller_phone=PHONE,
        call_status="missed",
        timestamp=dt.datetime.now(dt.UTC),
        duration=0,
    )
    for _ in range(3):
        async with shop.env.maker() as s:
            await process_missed_call(s, event)
    assert await kinds(shop) == ["lead.new"]


# ------------------------------------------------------------------------------------ the API


async def test_read_state_and_tenant_isolation(shop: Shop, make_user, onboard) -> None:
    await to_offer(shop)
    listing = await shop.get("/notifications")
    assert listing["unread"] == 2
    first = listing["items"][-1]

    assert (await shop.post(f"/notifications/{first['id']}/read")).status_code == 200
    assert (await shop.get("/notifications"))["unread"] == 1
    assert (await shop.post(f"/notifications/{first['id']}/read")).status_code == 200  # idempotent
    assert len((await shop.get("/notifications", unread_only=True))["items"]) == 1
    assert (await shop.post("/notifications/read-all")).json() == {"marked": 1}
    assert (await shop.get("/notifications"))["unread"] == 0

    rival = await make_user("rival")
    await onboard(rival, "Rival AC")
    theirs = (await shop.client.get(f"{API}/notifications", headers=rival.headers)).json()
    assert theirs == {"items": [], "unread": 0}  # another business sees nothing
    r = await shop.client.post(f"{API}/notifications/{first['id']}/read", headers=rival.headers)
    assert r.status_code == 404  # and cannot even confirm that it exists
    assert (
        await shop.client.post(f"{API}/notifications/{uuid.uuid4()}/read", headers=shop.h)
    ).status_code == 404
    assert (await shop.client.get(f"{API}/notifications")).status_code == 401
    assert (
        await shop.client.get(f"{API}/notifications", params={"limit": 0}, headers=shop.h)
    ).status_code == 422


async def test_erasing_a_customer_removes_the_notifications_that_name_them(shop: Shop) -> None:
    await to_offer(shop)
    assert len(await shop.rows(Notification)) == 2
    (lead,) = await shop.rows(Lead)
    r = await shop.client.delete(f"{API}/privacy/customers/{lead.customer_id}", headers=shop.h)
    assert r.status_code == 200 and r.json()["notifications"] == 2
    assert await shop.rows(Notification) == []


# --------------------------------------------------------------------------------- resilience


async def test_a_notification_failure_never_breaks_the_conversation(
    shop: Shop, monkeypatch, caplog
) -> None:  # type: ignore[no-untyped-def]
    import app.services.notifications as svc

    def explode(*_a: object, **_k: object) -> None:
        raise RuntimeError("database says no")

    monkeypatch.setattr(svc, "Notification", explode)
    await known_rahul(shop)  # (the lead already exists; the first alert failed silently)
    shop.env.llm.queue(turn("Which area are you in?", service_requested="AC repair"))
    result = await shop.env.say("My AC is not cooling.")
    assert result.handled_by == "assistant" and result.assistant_message is not None
    (lead,) = await shop.rows(Lead)
    assert lead.service_type == "AC repair"  # the conversation's own work was kept
    assert await shop.rows(Notification) == []
    assert "database says no" not in caplog.text or "notification_failed" in caplog.text
