"""Qualification end to end: engine, webhook, owner edits, settings, API, tenancy."""

import uuid

import httpx
import pytest

from tests.ai_helpers import Env, in_days
from tests.factories import add_member, make_lead
from tests.fakes import FakeLLM, turn
from tests.integration.test_ai_api import SIM, missed_call

API = "/api/v1"


@pytest.fixture
async def biz(make_user, onboard):  # type: ignore[no-untyped-def]
    owner = await make_user("owner")
    return owner, await onboard(owner, "CoolAir Services")


async def get_lead(client: httpx.AsyncClient, owner, lead_id: str) -> dict:  # type: ignore[no-untyped-def]
    return (await client.get(f"{API}/leads/{lead_id}", headers=owner.headers)).json()  # type: ignore[no-any-return]


def codes(lead: dict) -> dict[str, dict]:
    return {r["code"]: r for r in lead["qualification_reasons"]}


# ------------------------------------------------------------ webhook


async def test_a_new_missed_call_is_scored_and_staged(client, biz) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    result = await missed_call(client, business["id"])
    lead = await get_lead(client, owner, result["lead_id"])
    assert lead["qualification_state"] == "CONTACTED"  # greeting sent, nothing else known
    assert 0 < lead["qualification_score"] < 30
    assert lead["qualification_status"] == "pending" and lead["qualification_evaluated_at"]
    assert lead["qualification_reasons"][0]["kind"] == "stage"
    assert codes(lead)["phone_valid"]["points"] == 10
    assert codes(lead)["customer_replied"]["points"] == 0


async def test_when_the_assistant_is_off_the_lead_stays_new(client, biz, db) -> None:  # type: ignore[no-untyped-def]
    from sqlalchemy import text

    owner, business = biz
    await db.execute(
        text("update business_settings set ai_enabled=false where business_id=:b"),
        {"b": uuid.UUID(business["id"])},
    )
    await db.commit()
    lead = await get_lead(client, owner, (await missed_call(client, business["id"]))["lead_id"])
    assert lead["qualification_state"] == "NEW"


# ------------------------------------------------------------ AI extraction -> deterministic rules


async def test_ai_facts_are_scored_by_the_rules_not_by_the_ai(
    client, biz, fake_llm: FakeLLM
) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    started = await missed_call(client, business["id"])
    conv, lead_id = started["conversation_id"], started["lead_id"]
    fake_llm.queue(
        turn(
            "Thanks! Could I have your address?",
            service_requested="AC not cooling",
            customer_intent="ask_price",
        ),
        turn(
            "Thanks Priya, I've noted tomorrow morning; the team will confirm.",
            customer_name="Priya",
            location="Indiranagar",
            preferred_date=in_days(1),
            preferred_time="morning",
            customer_intent="book_visit",
        ),
    )
    r1 = (
        await client.post(
            SIM,
            json={"conversation_id": conv, "text": "how much for AC repair?"},
            headers=owner.headers,
        )
    ).json()
    lead = r1["lead"]
    assert lead["qualification_state"] == "CONTACTED" and lead["customer_intent"] == "ask_price"
    assert codes(lead)["customer_intent"]["points"] == 8
    first_score = lead["qualification_score"]

    r2 = (
        await client.post(
            SIM,
            json={
                "conversation_id": conv,
                "text": "Priya, Indiranagar, tomorrow morning, please come",
            },
            headers=owner.headers,
        )
    ).json()
    lead = r2["lead"]
    assert lead["qualification_state"] == "BOOKING_REQUESTED" and lead["status"] == "qualified"
    assert lead["qualification_status"] == "qualified" and lead["qualification_score"] > first_score
    assert lead["qualification_score"] >= 90
    assert "no appointment exists yet" in lead["qualification_reasons"][0]["text"]
    assert (await get_lead(client, owner, lead_id))["qualification_state"] == "BOOKING_REQUESTED"
    assert r2["changes"]["qualification_state"] == "BOOKING_REQUESTED"
    # the audit trail on the assistant message records what the rules concluded
    msgs = (await client.get(f"{API}/conversations/{conv}/messages", headers=owner.headers)).json()
    assert msgs[-1]["body"].startswith("Thanks Priya")


async def test_unclear_intent_does_not_erase_a_known_intent(env: Env) -> None:
    await env.open()
    env.llm.queue(
        turn("Sure.", customer_intent="book_visit"), turn("OK.", customer_intent="unclear")
    )
    await env.say("please send someone")
    result = await env.say("hmm")
    assert result.lead.customer_intent == "book_visit"


async def test_customer_not_interested_makes_the_lead_unqualified_not_closed(env: Env) -> None:
    await env.open()
    env.llm.queue(turn("No problem, thanks for letting us know.", customer_intent="not_interested"))
    result = await env.say("actually I don't need this anymore")
    assert (
        result.qualification.stage == "UNQUALIFIED"
        and result.lead.qualification_status == "disqualified"
    )
    assert result.lead.status == "engaged"  # the owner decides whether to close it
    assert any("no longer want" in r["text"] for r in result.lead.qualification_reasons)


async def test_emergency_and_handoff_stages_from_the_engine(env: Env) -> None:
    await env.open()
    env.llm.queue(
        turn(
            "Please switch off the AC at the mains. I've alerted the team.",
            urgency="emergency",
            needs_human=True,
            handoff_reason="electrical_emergency",
        )
    )
    result = await env.say("sparks from my AC!")
    assert result.qualification.stage == "URGENT" and result.lead.qualification_state == "URGENT"
    env2 = await Env(env.engine, env.business_id, env.business_name, FakeLLM()).open("+15550100777")
    env2.llm.queue(
        turn("I've passed this to the team.", needs_human=True, handoff_reason="customer_upset")
    )
    assert (await env2.say("this is awful")).qualification.stage == "NEEDS_HUMAN"


async def test_the_assistants_own_qualified_claim_is_impossible(env: Env) -> None:
    await env.open()
    bad = turn("All set!")
    bad["lead"]["lead_status"] = "qualified"
    env.llm.queue(bad, turn("Could I have your name?"))
    result = await env.say("hi")
    assert result.qualification.stage != "QUALIFIED" and result.lead.status == "engaged"


# ------------------------------------------------------------ owner edits and settings


async def test_owner_edits_change_the_score_but_not_their_chosen_status(client, biz) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    lead_id = (await missed_call(client, business["id"]))["lead_id"]
    before = await get_lead(client, owner, lead_id)
    resp = await client.patch(
        f"{API}/leads/{lead_id}",
        json={
            "customer_name": "Asha",
            "service_type": "AC gas refill",
            "location": "HSR Layout",
            "preferred_date": in_days(2),
            "preferred_time": "4pm",
            "status": "engaged",
        },
        headers=owner.headers,
    )
    after = resp.json()
    assert after["qualification_score"] > before["qualification_score"]
    # all five details are now on file, so the rules say QUALIFIED; the owner's status is untouched
    assert after["qualification_state"] == "QUALIFIED"
    assert after["status"] == "engaged"


async def test_manual_status_choice_is_respected(client, biz) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    lead_id = (await missed_call(client, business["id"]))["lead_id"]
    lead = (
        await client.patch(f"{API}/leads/{lead_id}", json={"status": "lost"}, headers=owner.headers)
    ).json()
    assert lead["status"] == "lost" and lead["qualification_state"] == "CLOSED"
    assert "closed (lost)" in lead["qualification_reasons"][0]["text"]


async def test_changing_the_service_area_recomputes_leads(client, biz, db) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    lead = await make_lead(
        db,
        business["id"],
        status="engaged",
        customer_name="A",
        service_type="AC repair",
        location="Indiranagar, Bengaluru",
        preferred_time="9am",
    )
    lead_id = str(lead.id)
    await client.post(f"{API}/leads/{lead_id}/requalify", headers=owner.headers)
    assert (
        codes(await get_lead(client, owner, lead_id))["service_area_match"]["kind"]
        == "not_applicable"
    )

    await client.patch(f"{API}/settings", json={"service_area": "Bengaluru"}, headers=owner.headers)
    assert codes(await get_lead(client, owner, lead_id))["service_area_match"]["points"] == 10

    await client.patch(f"{API}/settings", json={"service_area": "Chennai"}, headers=owner.headers)
    area = codes(await get_lead(client, owner, lead_id))["service_area_match"]
    assert area["points"] == 0 and "team will confirm" in area["text"]


async def test_changing_the_service_list_recomputes_leads(client, biz, db) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    lead = await make_lead(db, business["id"], status="engaged", service_type="fridge repair")
    lead_id = str(lead.id)
    await client.post(f"{API}/leads/{lead_id}/requalify", headers=owner.headers)
    assert codes(await get_lead(client, owner, lead_id))["service_offered"]["points"] == 0
    await client.patch(
        f"{API}/settings", json={"services": [{"name": "Fridge repair"}]}, headers=owner.headers
    )
    assert codes(await get_lead(client, owner, lead_id))["service_offered"]["points"] == 5


# ------------------------------------------------------------ API surface


async def test_rules_endpoint_publishes_the_scoring_table(client, biz) -> None:  # type: ignore[no-untyped-def]
    owner, _ = biz
    rules = (await client.get(f"{API}/qualification/rules", headers=owner.headers)).json()
    assert sum(f["points"] for f in rules["factors"]) == 100
    assert rules["qualified_min_score"] == 70 and "does not predict" in rules["disclaimer"]
    assert (await client.get(f"{API}/qualification/rules")).status_code == 401


async def test_stage_filter_and_dashboard_breakdown(client, biz, fake_llm: FakeLLM) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    await missed_call(client, business["id"], caller_phone="+15550100201")
    b = await missed_call(client, business["id"], caller_phone="+15550100202")
    fake_llm.queue(
        turn(
            "Please stay safe; I've alerted the team.",
            urgency="emergency",
            needs_human=True,
            handoff_reason="emergency",
        )
    )
    await client.post(
        SIM,
        json={"conversation_id": b["conversation_id"], "text": "smoke from AC"},
        headers=owner.headers,
    )
    urgent = (await client.get(f"{API}/leads?stage=URGENT", headers=owner.headers)).json()
    assert urgent["total"] == 1 and urgent["items"][0]["id"] == b["lead_id"]
    assert (await client.get(f"{API}/leads?stage=CONTACTED", headers=owner.headers)).json()[
        "total"
    ] == 1
    assert (await client.get(f"{API}/leads?stage=NOPE", headers=owner.headers)).status_code == 422
    summary = (await client.get(f"{API}/dashboard/summary", headers=owner.headers)).json()
    assert summary["leads_by_stage"] == {"CONTACTED": 1, "URGENT": 1}


async def test_recompute_is_admin_only_and_tenant_scoped(
    client, biz, make_user, onboard, db
) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    other = await make_user("other")
    other_biz = await onboard(other, "Rival")
    mine = await make_lead(db, business["id"], phone="+15550100301")
    theirs = await make_lead(db, other_biz["id"], phone="+15550100302")
    res = await client.post(f"{API}/qualification/recompute", headers=owner.headers)
    assert res.json() == {"recomputed": 1}
    assert (await get_lead(client, owner, str(mine.id)))["qualification_evaluated_at"]
    assert (
        await client.post(f"{API}/leads/{theirs.id}/requalify", headers=owner.headers)
    ).status_code == 404
    agent = await make_user("agent")
    await add_member(db, uuid.UUID(business["id"]), agent.id, "agent")
    assert (
        await client.post(f"{API}/qualification/recompute", headers=agent.headers)
    ).status_code == 403
    assert (
        await client.post(f"{API}/leads/{mine.id}/requalify", headers=agent.headers)
    ).status_code == 200


async def test_demo_data_is_scored_by_the_rules(client, biz) -> None:  # type: ignore[no-untyped-def]
    owner, _ = biz
    await client.post(f"{API}/dev/seed-demo-data", headers=owner.headers)
    items = (await client.get(f"{API}/leads?limit=50", headers=owner.headers)).json()["items"]
    stages = {i["customer"]["phone"]: i["qualification_state"] for i in items}
    assert stages["+15550100101"] == "URGENT"  # Priya: AC not cooling, urgency high
    assert stages["+15550100105"] == "CLOSED"  # lost
    assert stages["+15550100104"] == "BOOKED"
    assert all(i["qualification_evaluated_at"] and i["qualification_reasons"] for i in items)
