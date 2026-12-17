"""A customer who texts STOP is never messaged automatically again (Meta's policy requires this)."""

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import select, update

from app.core.config import get_settings
from app.db.models import Conversation, Customer, Message
from app.integrations.messaging.base import MessagingError
from app.integrations.messaging.factory import get_messaging_provider
from app.integrations.messaging.mock import MockMessagingProvider
from app.services.messaging.dispatcher import dispatch_due
from app.services.messaging.opt_out import is_opt_in_request, is_opt_out_request
from tests.fakes import FakeLLM, turn
from tests.whatsapp_helpers import (
    GREETING_TEMPLATES,
    add_channel,
    enable_whatsapp,
    events_of,
    inbound_payload,
    messages_of,
    post_webhook,
)


@pytest.fixture
async def wa(client, app, engine, make_user, onboard, monkeypatch, fake_llm):  # type: ignore[no-untyped-def]
    enable_whatsapp(monkeypatch)
    provider = MockMessagingProvider(name="whatsapp_cloud")
    app.dependency_overrides[get_messaging_provider] = lambda: provider
    owner = await make_user("owner")
    business = await onboard(owner, "CoolAir Services")
    await add_channel(engine, business["id"], templates=GREETING_TEMPLATES)
    return {
        "provider": provider,
        "llm": fake_llm,
        "business_id": uuid.UUID(business["id"]),
        "engine": engine,
    }


async def customer(db) -> Customer:  # type: ignore[no-untyped-def]
    return await db.scalar(select(Customer).execution_options(populate_existing=True))


@pytest.mark.parametrize(
    "text",
    [
        "stop",
        "STOP",
        "Stop.",
        "  stop  ",
        "STOP!!",
        "Unsubscribe",
        "opt out",
        "opt-out",
        "OPTOUT",
        "stop all",
        "stop messaging me",
    ],
)
def test_opt_out_keywords(text: str) -> None:
    assert is_opt_out_request(text) and not is_opt_in_request(text)


@pytest.mark.parametrize(
    "text",
    [
        "please stop the AC leak",  # a service request, not an opt-out
        "stop by tomorrow at 10",
        "cancel",  # may mean "cancel my appointment"
        "cancel my appointment",
        "end",
        "quit",
        "I can't stop sneezing from the dust",
        "",
        "start the repair",
    ],
)
def test_ordinary_messages_are_not_opt_outs(text: str) -> None:
    assert not is_opt_out_request(text)


@pytest.mark.parametrize("text", ["START", "start", "Unstop", "subscribe", "Opt in"])
def test_opt_in_keywords(text: str) -> None:
    assert is_opt_in_request(text) and not is_opt_out_request(text)


async def test_stop_marks_the_customer_and_gets_no_ai_reply(client, wa, db) -> None:  # type: ignore[no-untyped-def]
    wa["llm"].queue(turn("Hi! What's your name?"))
    await post_webhook(client, inbound_payload("hello, AC broken"))
    assert len(wa["provider"].sent) == 1

    resp = await post_webhook(client, inbound_payload("STOP"))
    assert resp.status_code == 200
    assert (await customer(db)).opted_out_at is not None
    assert (
        len(wa["llm"].calls) == 1 and len(wa["provider"].sent) == 1
    )  # nothing more, not even a confirmation
    stop_event = [e for e in await events_of(db, "message")][-1]
    assert stop_event.status == "processed" and stop_event.error == "opt_out"
    lead_state = await db.scalar(select(Conversation).execution_options(populate_existing=True))
    assert not lead_state.needs_human  # they asked to be left alone; nothing to escalate


async def test_stop_cancels_messages_that_were_waiting_to_be_sent(client, wa, db) -> None:  # type: ignore[no-untyped-def]
    wa["llm"].queue(turn("Hello!"))
    await post_webhook(client, inbound_payload("hi"))
    conv = await db.scalar(select(Conversation))
    async with wa["engine"].begin() as conn:
        from sqlalchemy import insert

        await conn.execute(
            insert(Message).values(
                business_id=wa["business_id"],
                conversation_id=conv.id,
                direction="outbound",
                sender_type="ai",
                message_type="text",
                body="Your visit is tomorrow",
                status="queued",
                provider="whatsapp_cloud",
                next_attempt_at=datetime.now(UTC),
            )
        )
    await post_webhook(client, inbound_payload("stop"))
    queued = [m for m in await messages_of(db, "outbound") if m.body == "Your visit is tomorrow"]
    assert queued[0].status == "failed" and queued[0].error_code == "opted_out"
    assert queued[0].error_message == "The customer opted out of messages"


async def test_someone_who_opted_out_and_writes_again_is_left_for_a_person(client, wa, db) -> None:  # type: ignore[no-untyped-def]
    wa["llm"].queue(turn("Hello!"))
    await post_webhook(client, inbound_payload("hi"))
    await post_webhook(client, inbound_payload("stop"))
    calls_before = len(wa["llm"].calls)
    resp = await post_webhook(client, inbound_payload("actually my AC is dripping"))
    assert resp.status_code == 200
    assert (
        len(wa["llm"].calls) == calls_before and len(wa["provider"].sent) == 1
    )  # no AI, no automatic reply
    assert len(await messages_of(db, "inbound")) == 3  # ...but their message is kept
    conv = await db.scalar(select(Conversation).execution_options(populate_existing=True))
    assert conv.needs_human and conv.handoff_reason == "customer_opted_out_messaged"


async def test_start_lets_them_back_in(client, wa, db) -> None:  # type: ignore[no-untyped-def]
    wa["llm"].queue(turn("Hello!"), turn("Welcome back! How can I help?"))
    await post_webhook(client, inbound_payload("hi"))
    await post_webhook(client, inbound_payload("STOP"))
    assert (await customer(db)).opted_out_at is not None
    await post_webhook(client, inbound_payload("START"))
    assert (await customer(db)).opted_out_at is None
    assert (
        wa["provider"].sent[-1].body == "Welcome back! How can I help?"
    )  # the assistant answers again


async def test_a_service_request_containing_the_word_stop_is_answered_normally(
    client, wa, db
) -> None:  # type: ignore[no-untyped-def]
    wa["llm"].queue(turn("Sorry about the leak! Where are you?"))
    await post_webhook(client, inbound_payload("please stop the AC leak"))
    assert (await customer(db)).opted_out_at is None and len(wa["llm"].calls) == 1


async def test_the_dispatcher_refuses_to_send_to_an_opted_out_customer_and_does_not_raise_an_alarm(
    client, wa, db
) -> None:  # type: ignore[no-untyped-def]
    wa["llm"].queue(turn("Hello!"))
    await post_webhook(client, inbound_payload("hi"))
    conv = await db.scalar(select(Conversation))
    cust = await customer(db)
    async with wa["engine"].begin() as conn:
        await conn.execute(
            update(Customer).where(Customer.id == cust.id).values(opted_out_at=datetime.now(UTC))
        )
    from sqlalchemy.ext.asyncio import async_sessionmaker

    maker = async_sessionmaker(wa["engine"], expire_on_commit=False)
    async with maker() as s:
        s.add(
            Message(
                business_id=wa["business_id"],
                conversation_id=conv.id,
                direction="outbound",
                sender_type="ai",
                message_type="text",
                body="Reminder: visit tomorrow",
                status="queued",
                provider="whatsapp_cloud",
                next_attempt_at=datetime.now(UTC),
            )
        )
        await s.commit()
    sent_before = len(wa["provider"].sent)
    await dispatch_due(maker, wa["provider"], get_settings())
    (blocked,) = [
        m for m in await messages_of(db, "outbound") if m.body == "Reminder: visit tomorrow"
    ]
    assert (
        blocked.status == "failed" and blocked.error_message == "The customer opted out of messages"
    )
    assert len(wa["provider"].sent) == sent_before
    conv = await db.scalar(select(Conversation).execution_options(populate_existing=True))
    assert not conv.needs_human  # honouring an opt-out is not a delivery problem


async def test_opt_out_does_not_leak_between_businesses(
    client, wa, db, engine, make_user, onboard
) -> None:  # type: ignore[no-untyped-def]
    wa["llm"].queue(turn("Hello A"), turn("Hello B"))
    await post_webhook(client, inbound_payload("hi"))
    rival_owner = await make_user("rival")
    rival = await onboard(rival_owner, "Rival Plumbing")
    await add_channel(engine, rival["id"], phone_number_id="555000111222333")
    await post_webhook(client, inbound_payload("stop"))  # opts out of business A only
    await post_webhook(
        client, inbound_payload("hi from the same person", phone_number_id="555000111222333")
    )
    customers = {
        c.business_id: c
        for c in (
            await db.scalars(select(Customer).execution_options(populate_existing=True))
        ).all()
    }
    assert customers[wa["business_id"]].opted_out_at is not None
    assert customers[uuid.UUID(rival["id"])].opted_out_at is None
    assert wa["provider"].sent[-1].body == "Hello B"


async def test_messaging_error_kind_opted_out_is_never_retried() -> None:
    assert not MessagingError("x", kind="opted_out").retryable
    assert FakeLLM  # keeps the import used for type checkers
