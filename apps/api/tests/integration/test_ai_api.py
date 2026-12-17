"""HTTP-level behaviour of Phase 3: conversation start, the simulate-customer endpoint, takeover."""

import uuid

import httpx
import pytest
from sqlalchemy import func, select, text

from app.core.config import Settings
from app.db.models import Conversation, Message
from app.main import create_app
from tests.ai_helpers import in_days
from tests.conftest import TestUser
from tests.factories import add_member
from tests.fakes import FakeLLM, turn
from tests.integration.test_missed_call_webhook import URL as WEBHOOK
from tests.integration.test_missed_call_webhook import payload, signed

API = "/api/v1"
SIM = f"{API}/dev/simulate-inbound-message"


@pytest.fixture
async def biz(make_user, onboard):  # type: ignore[no-untyped-def]
    owner = await make_user("owner")
    return owner, await onboard(owner, "CoolAir Services")


async def missed_call(client: httpx.AsyncClient, business_id: str, **over) -> dict:  # type: ignore[no-untyped-def]
    resp = await client.post(WEBHOOK, **signed(payload(business_id, **over)))
    assert resp.status_code == 200, resp.text
    return resp.json()  # type: ignore[no-any-return]


# ------------------------------------------------------------ conversation starts on the missed call


async def test_missed_call_opens_a_conversation_with_the_greeting(client, biz, db) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    result = await missed_call(client, business["id"])
    assert result["lead_created"] and result["conversation_id"]

    messages = (
        await db.scalars(
            select(Message).where(Message.conversation_id == uuid.UUID(result["conversation_id"]))
        )
    ).all()
    assert len(messages) == 1
    greeting = messages[0]
    assert (greeting.sender_type, greeting.direction, greeting.message_type) == (
        "ai",
        "outbound",
        "template",
    )
    assert "automated assistant for CoolAir Services" in greeting.body
    assert "Sorry we missed your call" in greeting.body

    lead = (await client.get(f"{API}/leads/{result['lead_id']}", headers=owner.headers)).json()
    assert (
        lead["status"] == "contacted"
        and lead["first_response_at"]
        and lead["conversation_id"] == result["conversation_id"]
    )
    convs = (await client.get(f"{API}/conversations", headers=owner.headers)).json()["items"]
    assert convs[0]["last_message_preview"].startswith("Hi, this is the automated assistant")
    assert (convs[0]["needs_human"], convs[0]["ai_enabled"], convs[0]["unread_count"]) == (
        False,
        True,
        0,
    )


async def test_repeat_calls_never_send_a_second_greeting(client, biz, db) -> None:  # type: ignore[no-untyped-def]
    _, business = biz
    first = await missed_call(client, business["id"])
    again = await missed_call(client, business["id"])  # same number, new call id
    assert (
        again["lead_id"] == first["lead_id"]
        and again["conversation_id"] == first["conversation_id"]
    )
    assert await db.scalar(select(func.count()).select_from(Message)) == 1
    assert await db.scalar(select(func.count()).select_from(Conversation)) == 1


async def test_duplicate_webhook_delivery_returns_the_same_conversation(client, biz) -> None:  # type: ignore[no-untyped-def]
    _, business = biz
    body = payload(business["id"], call_id="call_same")
    first = (await client.post(WEBHOOK, **signed(body))).json()
    second = (await client.post(WEBHOOK, **signed(body))).json()
    assert second["status"] == "duplicate" and second["conversation_id"] == first["conversation_id"]


async def test_assistant_disabled_means_a_conversation_but_no_greeting(client, biz, db) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    await db.execute(
        text("update business_settings set ai_enabled=false where business_id=:b"),
        {"b": uuid.UUID(business["id"])},
    )
    await db.commit()
    result = await missed_call(client, business["id"])
    assert result["conversation_id"]
    assert await db.scalar(select(func.count()).select_from(Message)) == 0
    lead = (await client.get(f"{API}/leads/{result['lead_id']}", headers=owner.headers)).json()
    assert lead["status"] == "new" and lead["first_response_at"] is None


# ------------------------------------------------------------ simulate a customer message


async def test_full_journey_missed_call_to_collected_lead_over_http(
    client, biz, fake_llm: FakeLLM
) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    h = owner.headers
    started = await missed_call(client, business["id"])
    conv = started["conversation_id"]
    fake_llm.queue(
        turn(
            "Sorry about that! Could I have your name and area?", service_requested="AC not cooling"
        ),
        turn(
            "Thanks Priya, I've noted tomorrow morning and the team will confirm.",
            customer_name="Priya",
            location="Indiranagar",
            preferred_date=in_days(1),
            preferred_time="morning",
        ),
    )
    r1 = await client.post(
        SIM, json={"conversation_id": conv, "text": "My AC isn't cooling"}, headers=h
    )
    assert r1.status_code == 200, r1.text
    body = r1.json()
    assert body["handled_by"] == "assistant"
    assert body["customer_message"]["body"] == "My AC isn't cooling"
    assert body["assistant_message"]["sender_type"] == "ai"
    assert body["missing_fields"] == [
        "customer_name",
        "location",
        "preferred_date",
        "preferred_time",
    ]
    assert body["lead"]["status"] == "engaged" and body["lead"]["service_type"] == "AC not cooling"
    assert body["extracted"]["service_requested"] == "AC not cooling"

    r2 = (
        await client.post(
            SIM,
            json={"conversation_id": conv, "text": "Priya, Indiranagar, tomorrow morning"},
            headers=h,
        )
    ).json()
    assert r2["missing_fields"] == [] and r2["lead"]["status"] == "qualified"
    assert r2["lead"]["customer_name"] == "Priya" and r2["lead"]["preferred_date"] == in_days(1)
    assert r2["changes"]["lead_status"] == "qualified"

    # ...and it all shows up in the dashboard API
    thread = (await client.get(f"{API}/conversations/{conv}/messages", headers=h)).json()
    assert [m["sender_type"] for m in thread] == ["ai", "customer", "ai", "customer", "ai"]
    summary = (await client.get(f"{API}/dashboard/summary", headers=h)).json()
    assert summary["qualified_leads"] == 1
    detail = (await client.get(f"{API}/conversations/{conv}", headers=h)).json()
    assert detail["unread_count"] == 2 and detail["lead"]["qualification_status"] == "qualified"


async def test_escalation_is_visible_through_the_api(client, biz, fake_llm: FakeLLM) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    conv = (await missed_call(client, business["id"]))["conversation_id"]
    fake_llm.queue(
        turn("I've passed this to the team.", needs_human=True, handoff_reason="customer_upset")
    )
    body = (
        await client.post(
            SIM, json={"conversation_id": conv, "text": "this is terrible"}, headers=owner.headers
        )
    ).json()
    assert body["needs_human"] and body["handoff_reason"] == "customer_upset"
    listing = (await client.get(f"{API}/conversations", headers=owner.headers)).json()["items"][0]
    assert (listing["needs_human"], listing["ai_enabled"], listing["handoff_reason"]) == (
        True,
        False,
        "customer_upset",
    )
    assert listing["handoff_at"] is not None


async def test_endpoint_answers_503_when_claude_is_not_configured(client, biz, db) -> None:  # type: ignore[no-untyped-def]
    """No API key on the server (and no fake): a clear error, and the message is not half-stored."""
    owner, business = biz
    conv = (await missed_call(client, business["id"]))["conversation_id"]
    resp = await client.post(
        SIM, json={"conversation_id": conv, "text": "hello"}, headers=owner.headers
    )
    assert resp.status_code == 503
    assert resp.json()["error"]["code"] == "ai_not_configured"
    assert await db.scalar(select(func.count()).select_from(Message)) == 1  # just the greeting


async def test_simulate_endpoint_validation(client, biz, fake_llm: FakeLLM) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    conv = (await missed_call(client, business["id"]))["conversation_id"]
    h = owner.headers
    for body in (
        {"conversation_id": conv, "text": ""},
        {"conversation_id": conv, "text": "x" * 2001},
        {"conversation_id": "not-a-uuid", "text": "hi"},
        {"text": "hi"},
        {"conversation_id": conv, "text": "hi", "business_id": str(uuid.uuid4())},
    ):
        assert (await client.post(SIM, json=body, headers=h)).status_code == 422, body
    # whitespace-only passes schema length but is rejected by the engine
    assert (
        await client.post(SIM, json={"conversation_id": conv, "text": "   "}, headers=h)
    ).status_code == 422
    assert not fake_llm.calls


async def test_simulate_endpoint_is_scoped_to_the_callers_business(
    client, biz, make_user, onboard, fake_llm
) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    other = await make_user("other")
    await onboard(other, "Rival Plumbing")
    conv = (await missed_call(client, business["id"]))["conversation_id"]
    resp = await client.post(
        SIM, json={"conversation_id": conv, "text": "hi"}, headers=other.headers
    )
    assert resp.status_code == 404
    assert not fake_llm.calls


async def test_simulate_endpoint_requires_auth_and_admin_role(
    client, biz, make_user, db, fake_llm
) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    conv = (await missed_call(client, business["id"]))["conversation_id"]
    payload_ = {"conversation_id": conv, "text": "hi"}
    assert (await client.post(SIM, json=payload_)).status_code == 401
    agent = await make_user("agent")
    await add_member(db, uuid.UUID(business["id"]), agent.id, "agent")
    assert (await client.post(SIM, json=payload_, headers=agent.headers)).status_code == 403
    assert not fake_llm.calls


async def test_dev_endpoints_do_not_exist_in_production() -> None:
    settings = Settings(  # type: ignore[call-arg]
        _env_file=None,
        app_env="production",
        database_url="postgresql://u:p@h/d",
        supabase_jwt_secret="x" * 32,
    )
    transport = httpx.ASGITransport(app=create_app(settings), raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        # absent -> 404; a route that exists but needs auth would answer 401
        assert (await c.post(SIM, json={})).status_code == 404
        assert (await c.post(f"{API}/dev/simulate-missed-call", json={})).status_code == 404
        assert (await c.post(f"{API}/conversations/{uuid.uuid4()}/takeover")).status_code == 401


async def test_the_api_key_never_appears_in_any_response(
    client, biz, fake_llm: FakeLLM, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    from app.core.config import get_settings

    secret = "sk-ant-should-never-be-served"
    monkeypatch.setattr(get_settings(), "anthropic_api_key", secret)
    owner, business = biz
    conv = (await missed_call(client, business["id"]))["conversation_id"]
    fake_llm.queue(turn("hi"))
    responses = [
        await client.post(
            SIM, json={"conversation_id": conv, "text": "hello"}, headers=owner.headers
        ),
        await client.get(f"{API}/settings", headers=owner.headers),
        await client.get(f"{API}/conversations/{conv}", headers=owner.headers),
        await client.get(f"{API}/me", headers=owner.headers),
        await client.get("/openapi.json"),
    ]
    assert all(secret not in r.text for r in responses)


# ------------------------------------------------------------ takeover / handback


async def test_takeover_silences_the_assistant_and_handback_restores_it(
    client, biz, fake_llm: FakeLLM
) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    h = owner.headers
    conv = (await missed_call(client, business["id"]))["conversation_id"]

    taken = await client.post(f"{API}/conversations/{conv}/takeover", headers=h)
    assert taken.status_code == 200 and taken.json()["ai_enabled"] is False
    silent = (
        await client.post(SIM, json={"conversation_id": conv, "text": "anyone there?"}, headers=h)
    ).json()
    assert silent["handled_by"] == "human" and silent["assistant_message"] is None
    assert not fake_llm.calls

    fake_llm.queue(turn("Welcome back!"))
    back = await client.post(f"{API}/conversations/{conv}/handback", headers=h)
    assert back.json()["ai_enabled"] is True
    assert (await client.post(SIM, json={"conversation_id": conv, "text": "hi"}, headers=h)).json()[
        "handled_by"
    ] == "assistant"


async def test_handback_clears_the_needs_human_flag(client, biz, fake_llm: FakeLLM) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    h = owner.headers
    conv = (await missed_call(client, business["id"]))["conversation_id"]
    fake_llm.queue(turn("Passing to the team.", needs_human=True, handoff_reason="customer_upset"))
    await client.post(SIM, json={"conversation_id": conv, "text": "awful service"}, headers=h)
    back = (await client.post(f"{API}/conversations/{conv}/handback", headers=h)).json()
    assert (
        back["needs_human"],
        back["handoff_reason"],
        back["handoff_at"],
        back["ai_enabled"],
    ) == (False, None, None, True)


async def test_takeover_is_scoped_and_allowed_for_agents(client, biz, make_user, db) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    conv = (await missed_call(client, business["id"]))["conversation_id"]
    other = await make_user("other")
    assert (
        await client.post(
            f"{API}/conversations/{conv}/takeover", headers=TestUser.headers.fget(other)
        )
    ).status_code == 403
    agent = await make_user("agent")
    await add_member(db, uuid.UUID(business["id"]), agent.id, "agent")
    assert (
        await client.post(f"{API}/conversations/{conv}/takeover", headers=agent.headers)
    ).status_code == 200
    assert (
        await client.post(f"{API}/conversations/{uuid.uuid4()}/takeover", headers=agent.headers)
    ).status_code == 404
    assert (await client.post(f"{API}/conversations/{conv}/takeover")).status_code == 401
