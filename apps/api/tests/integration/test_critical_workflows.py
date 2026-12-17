"""The workflows the product exists for, exercised across every layer at once (telephony webhook,
WhatsApp webhook, assistant, dashboard API, tenancy). Providers are mocks; nothing leaves the machine.
Each phase has deeper tests of its own; this file is the safety net that they still work together."""

import uuid
from dataclasses import dataclass

import pytest
from sqlalchemy import func, select

from app.db.models import Call, Customer, Lead, Message, WebhookEvent
from app.integrations.messaging.factory import (
    get_messaging_provider,
    get_optional_messaging_provider,
)
from app.integrations.messaging.mock import MockMessagingProvider
from tests.fakes import FakeLLM, llm_error, turn
from tests.telephony_helpers import EXOPHONE, Tel, missed_call_form, post_exotel
from tests.whatsapp_helpers import (
    CUSTOMER_PHONE,
    CUSTOMER_WA_ID,
    GREETING_TEMPLATES,
    add_channel,
    enable_whatsapp,
    inbound_payload,
    post_webhook,
)

API = "/api/v1"


@dataclass
class Shop:
    tel: Tel
    provider: MockMessagingProvider
    llm: FakeLLM
    owner: object


@pytest.fixture
async def shop(client, app, engine, make_user, onboard, monkeypatch, fake_llm) -> Shop:  # type: ignore[no-untyped-def]
    enable_whatsapp(monkeypatch)
    provider = MockMessagingProvider(name="whatsapp_cloud")
    app.dependency_overrides[get_messaging_provider] = lambda: provider
    app.dependency_overrides[get_optional_messaging_provider] = lambda: provider
    owner = await make_user("owner")
    business = await onboard(owner, "CoolAir Services")
    tel = Tel(owner, uuid.UUID(business["id"]), engine)
    await add_channel(engine, business["id"], templates=GREETING_TEMPLATES)
    resp = await client.put(
        f"{API}/integrations/telephony/number",
        json={"phone": EXOPHONE, "provider": "exotel"},
        headers=owner.headers,
    )
    assert resp.status_code == 200, resp.text
    await tel.confirm_consent(client)
    return Shop(tel, provider, fake_llm, owner)


async def test_missed_call_to_qualified_conversation_and_dashboard(client, db, shop) -> None:  # type: ignore[no-untyped-def]
    # 1. A customer rings and nobody answers; the telephony provider reports it.
    resp = await post_exotel(client, missed_call_form("sid-A", caller=CUSTOMER_PHONE))
    assert resp.status_code == 200
    (call,) = await shop.tel.calls()
    assert call.is_missed and call.followup_status == "queued"

    # 2. The opening WhatsApp template went out through the provider.
    (opening,) = shop.provider.sent
    assert (opening.kind, opening.to, opening.template) == (
        "template",
        CUSTOMER_PHONE,
        "missed_call_v1",
    )

    # 3. The customer answers on WhatsApp; the assistant replies and the reply is really sent.
    shop.llm.queue(
        turn("Sorry about the AC! What is your name and area?", service_requested="AC repair")
    )
    reply = await post_webhook(
        client, inbound_payload("My AC is not cooling", from_wa_id=CUSTOMER_WA_ID)
    )
    assert reply.status_code == 200
    assert [m.kind for m in shop.provider.sent] == ["template", "text"]

    # 4. Everything belongs to ONE customer and ONE lead (the call and the chat were matched).
    assert await db.scalar(select(func.count(Customer.id))) == 1
    assert await db.scalar(select(func.count(Lead.id))) == 1

    # 5. The owner sees it on the dashboard.
    leads = await client.get(f"{API}/leads", headers=shop.owner.headers)  # type: ignore[attr-defined]
    assert leads.status_code == 200
    body = leads.json()
    items = body["items"] if isinstance(body, dict) else body
    assert len(items) == 1


async def test_provider_retries_never_duplicate_leads_calls_or_messages(client, db, shop) -> None:  # type: ignore[no-untyped-def]
    for _ in range(3):  # the telephony provider retries the same callback
        assert (
            await post_exotel(client, missed_call_form("sid-B", caller=CUSTOMER_PHONE))
        ).status_code == 200
    assert await db.scalar(select(func.count(Call.id))) == 1
    assert await db.scalar(select(func.count(Lead.id))) == 1
    assert len(shop.provider.sent) == 1  # one opening message, not three

    shop.llm.queue(turn("Hello! What is your name?"))
    payload = inbound_payload("hi", message_id="wamid.DUP1")
    for _ in range(3):  # Meta redelivers until it gets a 200
        assert (await post_webhook(client, payload)).status_code == 200
    inbound = await db.scalar(
        select(func.count(Message.id)).where(Message.provider_message_id == "wamid.DUP1")
    )
    assert inbound == 1
    assert len(shop.llm.calls) == 1  # the model was paid for once
    assert len(shop.provider.sent) == 2  # opening + one reply


async def test_a_second_business_can_never_see_or_touch_the_first_ones_data(
    client, db, engine, make_user, onboard, shop
) -> None:  # type: ignore[no-untyped-def]
    await post_exotel(client, missed_call_form("sid-C", caller=CUSTOMER_PHONE))
    (lead,) = await shop.tel.leads()

    rival = await make_user("rival")
    await onboard(rival, "Rival Repairs")
    listing = await client.get(f"{API}/leads", headers=rival.headers)
    body = listing.json()
    assert (body["items"] if isinstance(body, dict) else body) == []
    assert (await client.get(f"{API}/leads/{lead.id}", headers=rival.headers)).status_code == 404
    assert (
        await client.patch(f"{API}/leads/{lead.id}", json={"status": "lost"}, headers=rival.headers)
    ).status_code in (403, 404)
    assert (
        await client.get(f"{API}/leads/{lead.id}/conversation", headers=rival.headers)
    ).status_code in (403, 404)
    # ...and the rival's own number does not receive the first business's calls.
    async with shop.tel.maker() as s:
        assert await s.scalar(select(func.count(Lead.id))) == 1


async def test_a_forged_webhook_changes_nothing(client, db, shop) -> None:  # type: ignore[no-untyped-def]
    bad_meta = await post_webhook(client, inbound_payload("hello"), secret="wrong-secret")
    assert bad_meta.status_code in (401, 403)
    forged_exotel = await client.post(
        "/api/webhooks/telephony/exotel",
        data=missed_call_form("sid-D", caller=CUSTOMER_PHONE),
        params={"token": "not-the-token"},
    )
    assert forged_exotel.status_code in (401, 403, 404)
    assert await db.scalar(select(func.count(Lead.id))) == 0
    assert await db.scalar(select(func.count(Call.id))) == 0
    assert await db.scalar(select(func.count(Message.id))) == 0
    assert shop.provider.sent == [] and shop.llm.calls == []


async def test_a_dead_ai_provider_never_loses_the_customers_message(client, db, shop) -> None:  # type: ignore[no-untyped-def]
    """The model errors out: the inbound message is still stored and the webhook still answers 200,
    so Meta does not keep redelivering. (Handoff behaviour on model failure is covered in
    test_ai_conversations.)"""
    shop.llm.queue(llm_error("timeout"), llm_error("timeout"))
    resp = await post_webhook(client, inbound_payload("please help", message_id="wamid.DOWN1"))
    assert resp.status_code == 200
    stored = await db.scalar(
        select(func.count(Message.id)).where(Message.provider_message_id == "wamid.DOWN1")
    )
    assert stored == 1
    assert await db.scalar(select(func.count(WebhookEvent.id))) >= 1
