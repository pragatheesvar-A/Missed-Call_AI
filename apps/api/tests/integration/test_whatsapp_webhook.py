"""The WhatsApp webhook: verification, signature checks, idempotent recording, the AI turn, replies
being sent, delivery statuses, privacy and recovery. The provider is a mock; nothing touches Meta."""

import asyncio
import json
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from app.core.config import get_settings
from app.db.models import Conversation, Customer, Lead, Message, WebhookEvent
from app.integrations.llm.factory import AINotConfigured, get_llm_resolver
from app.integrations.messaging.factory import get_messaging_provider
from app.integrations.messaging.mock import MockMessagingProvider
from app.integrations.messaging.whatsapp_cloud import parse_webhook
from app.services.messaging import whatsapp_inbound
from app.services.messaging.whatsapp_inbound import (
    CHANNEL_PROVIDER,
    record_webhook,
    recover,
)
from tests.fakes import FakeLLM, turn
from tests.whatsapp_helpers import (
    ACCESS_TOKEN,
    APP_SECRET,
    CUSTOMER_PHONE,
    CUSTOMER_WA_ID,
    GREETING_TEMPLATES,
    PHONE_NUMBER_ID,
    VERIFY_TOKEN,
    WEBHOOK,
    add_channel,
    enable_whatsapp,
    events_of,
    inbound_payload,
    messages_of,
    post_webhook,
    status_payload,
)


@dataclass
class WA:
    business_id: uuid.UUID
    provider: MockMessagingProvider
    llm: FakeLLM
    owner: object


@pytest.fixture
async def wa(client, app, engine, make_user, onboard, monkeypatch, fake_llm) -> WA:  # type: ignore[no-untyped-def]
    enable_whatsapp(monkeypatch)
    provider = MockMessagingProvider(name="whatsapp_cloud")
    app.dependency_overrides[get_messaging_provider] = lambda: provider
    owner = await make_user("owner")
    business = await onboard(owner, "CoolAir Services")
    await add_channel(engine, business["id"], templates=GREETING_TEMPLATES)
    return WA(uuid.UUID(business["id"]), provider, fake_llm, owner)


# ------------------------------------------------------------------------- verification


async def test_verification_handshake_echoes_the_challenge(client, wa) -> None:  # type: ignore[no-untyped-def]
    resp = await client.get(
        WEBHOOK,
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": VERIFY_TOKEN,
            "hub.challenge": "1158201444",
        },
    )
    assert resp.status_code == 200 and resp.text == "1158201444"
    assert resp.headers["content-type"].startswith("text/plain")


@pytest.mark.parametrize(
    "params",
    [
        {"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "1"},
        {"hub.mode": "subscribe", "hub.challenge": "1"},
        {"hub.mode": "unsubscribe", "hub.verify_token": VERIFY_TOKEN, "hub.challenge": "1"},
        {"hub.verify_token": VERIFY_TOKEN, "hub.challenge": "1"},
        {"hub.mode": "subscribe", "hub.verify_token": VERIFY_TOKEN},
        {},
    ],
)
async def test_verification_is_refused_without_the_right_token(client, wa, params) -> None:  # type: ignore[no-untyped-def]
    resp = await client.get(WEBHOOK, params=params)
    assert resp.status_code == 403 and resp.json()["error"]["code"] == "verification_failed"
    assert VERIFY_TOKEN not in resp.text


async def test_the_challenge_cannot_be_used_to_reflect_markup(client, wa) -> None:  # type: ignore[no-untyped-def]
    resp = await client.get(
        WEBHOOK,
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": VERIFY_TOKEN,
            "hub.challenge": "<script>x</script>",
        },
    )
    assert resp.status_code == 422 and "<script>" not in resp.text


async def test_verification_fails_closed_when_no_verify_token_is_configured(
    client, wa, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(get_settings(), "whatsapp_verify_token", None)
    resp = await client.get(
        WEBHOOK, params={"hub.mode": "subscribe", "hub.verify_token": "", "hub.challenge": "1"}
    )
    assert resp.status_code == 503


# --------------------------------------------------------------------------- signatures


async def test_unsigned_or_wrongly_signed_requests_are_rejected_and_store_nothing(
    client, wa, db
) -> None:  # type: ignore[no-untyped-def]
    payload = inbound_payload("hello")
    for kwargs in (
        {"secret": None},
        {"secret": "wrong-secret"},
        {"signature": "sha256=" + "0" * 64},
        {"signature": "garbage"},
    ):
        resp = await post_webhook(client, payload, **kwargs)
        assert resp.status_code == 401 and resp.json()["error"]["code"] == "invalid_signature"
    assert (await db.scalars(select(Customer))).all() == []
    assert await events_of(db) == []


async def test_a_tampered_body_fails_the_signature(client, wa, db) -> None:  # type: ignore[no-untyped-def]
    original = json.dumps(inbound_payload("pay me 100")).encode()
    signature = (
        "sha256=" + __import__("hmac").new(APP_SECRET.encode(), original, "sha256").hexdigest()
    )
    tampered = original.replace(b"100", b"999")
    resp = await post_webhook(client, None, raw=tampered, signature=signature)
    assert resp.status_code == 401


async def test_signed_but_invalid_json_is_a_400(client, wa) -> None:  # type: ignore[no-untyped-def]
    resp = await post_webhook(client, None, raw=b"{not json")
    assert resp.status_code == 400 and resp.json()["error"]["code"] == "invalid_json"


async def test_oversized_bodies_are_refused_before_anything_else(client, wa) -> None:  # type: ignore[no-untyped-def]
    resp = await post_webhook(client, None, raw=b" " * 1_000_001, secret=None)
    assert resp.status_code == 413


async def test_the_receiver_is_disabled_unless_whatsapp_is_the_provider(
    client, wa, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(get_settings(), "messaging_provider", "simulated")
    assert (await post_webhook(client, inbound_payload("hi"))).status_code == 503


async def test_the_receiver_fails_closed_without_an_app_secret(client, wa, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(get_settings(), "whatsapp_app_secret", None)
    assert (await post_webhook(client, inbound_payload("hi"), secret=None)).status_code == 503


# ------------------------------------------------------------------ inbound → AI → reply


async def test_a_customer_message_creates_the_lead_runs_the_assistant_and_sends_the_reply(
    client, wa, db
) -> None:  # type: ignore[no-untyped-def]
    wa.llm.queue(turn("Sorry to hear that! May I have your name?", service_requested="AC repair"))
    payload = inbound_payload("My AC stopped cooling", message_id="wamid.IN1")
    resp = await post_webhook(client, payload)
    assert resp.status_code == 200 and resp.json() == {"status": "ok"}

    customer = await db.scalar(select(Customer))
    lead = await db.scalar(select(Lead).execution_options(populate_existing=True))
    assert (
        customer.phone == CUSTOMER_PHONE and customer.name is None
    )  # Meta's profile name is not stored
    assert lead.source == "inbound_message" and lead.service_type == "AC repair"

    messages = await messages_of(db)
    assert [(m.direction, m.sender_type) for m in messages] == [
        ("inbound", "customer"),
        ("outbound", "ai"),
    ]
    inbound, reply = messages
    assert inbound.provider == CHANNEL_PROVIDER and inbound.provider_message_id == "wamid.IN1"
    assert inbound.body == "My AC stopped cooling" and inbound.status == "received"

    # The reply was queued by the assistant, then really sent: only now is it "sent".
    assert reply.status == "sent" and reply.provider_message_id == "wamid.MOCK000001"
    assert [(m.kind, m.to, m.body) for m in wa.provider.sent] == [
        ("text", CUSTOMER_PHONE, "Sorry to hear that! May I have your name?")
    ]
    assert wa.provider.sent[0].sender_id == PHONE_NUMBER_ID
    assert lead.status in ("contacted", "engaged")
    conversation = await db.scalar(select(Conversation).execution_options(populate_existing=True))
    assert conversation.unread_count == 1 and conversation.last_inbound_at is not None


async def test_no_opening_template_is_sent_when_the_customer_wrote_first(client, wa, db) -> None:  # type: ignore[no-untyped-def]
    wa.llm.queue(turn("Hello!"))
    await post_webhook(client, inbound_payload("hi"))
    assert all(m.message_type != "template" for m in await messages_of(db))
    assert [m.kind for m in wa.provider.sent] == ["text"]


async def test_a_second_message_continues_the_same_conversation(client, wa, db) -> None:  # type: ignore[no-untyped-def]
    wa.llm.queue(turn("Name?"), turn("Thanks Asha!", customer_name="Asha"))
    await post_webhook(client, inbound_payload("AC broken"))
    await post_webhook(client, inbound_payload("I'm Asha"))
    assert len((await db.scalars(select(Conversation))).all()) == 1
    assert len((await db.scalars(select(Lead))).all()) == 1
    assert len(await messages_of(db, "inbound")) == 2 and len(wa.provider.sent) == 2


# --------------------------------------------------------------------------- idempotency


async def test_a_redelivered_webhook_is_processed_once(client, wa, db) -> None:  # type: ignore[no-untyped-def]
    wa.llm.queue(turn("Name?"))
    payload = inbound_payload("hello", message_id="wamid.DUP1")
    for _ in range(3):
        assert (await post_webhook(client, payload)).status_code == 200
    assert len(await messages_of(db, "inbound")) == 1
    assert len(wa.llm.calls) == 1 and len(wa.provider.sent) == 1
    assert len(await events_of(db, "message")) == 1


async def test_simultaneous_deliveries_of_one_message_are_processed_once(client, wa, db) -> None:  # type: ignore[no-untyped-def]
    wa.llm.queue(turn("Name?"))
    payload = inbound_payload("hello", message_id="wamid.RACE1")
    responses = await asyncio.gather(*(post_webhook(client, payload) for _ in range(4)))
    assert [r.status_code for r in responses] == [200] * 4
    assert len(await messages_of(db, "inbound")) == 1
    assert len(wa.llm.calls) == 1 and len(wa.provider.sent) == 1


async def test_two_messages_in_one_payload_are_both_handled_in_order(client, wa, db) -> None:  # type: ignore[no-untyped-def]
    payload = inbound_payload("first", message_id="wamid.M1")
    payload["entry"][0]["changes"][0]["value"]["messages"].append(
        {
            "from": CUSTOMER_WA_ID,
            "id": "wamid.M2",
            "timestamp": "1780000001",
            "type": "text",
            "text": {"body": "second"},
        }
    )
    wa.llm.queue(turn("one"), turn("two"))
    await post_webhook(client, payload)
    assert [m.body for m in await messages_of(db, "inbound")] == ["first", "second"]
    assert len(wa.provider.sent) == 2


async def test_the_same_person_messaging_two_businesses_stays_separate(
    client, wa, db, engine, make_user, onboard
) -> None:  # type: ignore[no-untyped-def]
    other_owner = await make_user("rival")
    other = await onboard(other_owner, "Rival Plumbing")
    await add_channel(engine, other["id"], phone_number_id="555000111222333")
    wa.llm.queue(turn("hi from A"), turn("hi from B"))
    await post_webhook(client, inbound_payload("to A"))
    await post_webhook(client, inbound_payload("to B", phone_number_id="555000111222333"))
    customers = (await db.scalars(select(Customer))).all()
    assert len(customers) == 2 and {c.business_id for c in customers} == {
        wa.business_id,
        uuid.UUID(other["id"]),
    }
    by_business = {m.business_id: m.body for m in await messages_of(db, "inbound")}
    assert by_business == {wa.business_id: "to A", uuid.UUID(other["id"]): "to B"}


# --------------------------------------------------------------- what is (not) processed


async def test_messages_for_an_unknown_number_are_acknowledged_and_ignored(client, wa, db) -> None:  # type: ignore[no-untyped-def]
    resp = await post_webhook(client, inbound_payload("hi", phone_number_id="999999999999999"))
    assert resp.status_code == 200  # never make Meta retry something we will never accept
    assert (await db.scalars(select(Customer))).all() == []
    (event,) = await events_of(db, "message")
    assert event.status == "ignored" and event.error == "unknown_channel"


async def test_a_disabled_channel_receives_nothing(client, wa, db, engine) -> None:  # type: ignore[no-untyped-def]
    async with engine.begin() as conn:
        from sqlalchemy import text

        await conn.execute(text("update messaging_channels set status = 'disabled'"))
    await post_webhook(client, inbound_payload("hi"))
    assert (await db.scalars(select(Customer))).all() == []


async def test_reactions_and_empty_text_are_ignored(client, wa, db) -> None:  # type: ignore[no-untyped-def]
    await post_webhook(
        client, inbound_payload(None, kind="reaction", extra={"reaction": {"emoji": "x"}})
    )
    await post_webhook(client, inbound_payload("   \x00  "))
    assert await messages_of(db) == [] and wa.llm.calls == []


async def test_very_long_text_is_truncated_not_rejected(client, wa, db) -> None:  # type: ignore[no-untyped-def]
    wa.llm.queue(turn("ok"))
    await post_webhook(client, inbound_payload("x" * 5000))
    (inbound,) = await messages_of(db, "inbound")
    assert len(inbound.body) == 2000


async def test_a_non_text_message_gets_one_polite_notice_and_never_reaches_the_model(
    client, wa, db
) -> None:  # type: ignore[no-untyped-def]
    for _ in range(2):
        await post_webhook(
            client, inbound_payload(None, kind="image", extra={"image": {"id": "m1"}})
        )
    inbound = await messages_of(db, "inbound")
    assert len(inbound) == 2 and all(m.message_type == "media" for m in inbound)
    assert "image" in inbound[0].body and "m1" not in inbound[0].body
    assert wa.llm.calls == []
    notices = await messages_of(db, "outbound")
    assert (
        len(notices) == 1
        and notices[0].sender_type == "system"
        and "text messages" in notices[0].body
    )
    assert notices[0].status == "sent" and len(wa.provider.sent) == 1
    assert {e.status for e in await events_of(db, "message")} == {"processed"}


async def test_interactive_and_unsupported_types_are_handled_like_other_non_text(
    client, wa, db
) -> None:  # type: ignore[no-untyped-def]
    await post_webhook(
        client,
        inbound_payload(None, kind="interactive", extra={"interactive": {"type": "button_reply"}}),
    )
    (inbound,) = await messages_of(db, "inbound")
    assert inbound.message_type == "text" and "interactive" in inbound.body
    assert wa.llm.calls == []


async def test_when_a_person_has_taken_over_no_notice_or_ai_reply_is_sent(client, wa, db) -> None:  # type: ignore[no-untyped-def]
    wa.llm.queue(turn("hello"))
    await post_webhook(client, inbound_payload("hi"))
    await db.execute(update(Conversation).values(ai_enabled=False))
    await db.commit()
    sent_before = len(wa.provider.sent)
    await post_webhook(client, inbound_payload(None, kind="audio", extra={"audio": {"id": "a"}}))
    await post_webhook(client, inbound_payload("still there?"))
    assert len(wa.provider.sent) == sent_before and len(wa.llm.calls) == 1


# ------------------------------------------------------------------------ failures


async def test_when_the_ai_is_not_configured_the_message_is_kept_and_a_person_is_flagged(
    client, app, wa, db
) -> None:  # type: ignore[no-untyped-def]
    def unavailable():  # type: ignore[no-untyped-def]
        raise AINotConfigured()

    app.dependency_overrides[get_llm_resolver] = lambda: unavailable
    resp = await post_webhook(client, inbound_payload("hello", message_id="wamid.NOAI"))
    assert resp.status_code == 200  # Meta is not made to retry because our AI is off
    assert [m.body for m in await messages_of(db)] == ["hello"]
    conversation = await db.scalar(select(Conversation).execution_options(populate_existing=True))
    assert conversation.needs_human and conversation.handoff_reason.startswith(
        "assistant_unavailable"
    )
    (event,) = await events_of(db, "message")
    assert event.status == "failed" and event.error == "ai_not_configured"


async def test_a_crash_inside_the_turn_never_breaks_the_webhook_response(
    client, wa, db, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    async def boom(*args, **kwargs):  # type: ignore[no-untyped-def]
        raise RuntimeError("model exploded with secret customer text")

    monkeypatch.setattr(whatsapp_inbound, "handle_customer_message", boom)
    resp = await post_webhook(client, inbound_payload("hello"))
    assert resp.status_code == 200
    (event,) = await events_of(db, "message")
    assert event.status == "failed" and event.error == "RuntimeError"
    assert "secret customer text" not in (event.error or "")
    conversation = await db.scalar(select(Conversation).execution_options(populate_existing=True))
    assert conversation.needs_human


# ------------------------------------------------------------------------- statuses


async def _sent_reply(client, wa, db) -> Message:  # type: ignore[no-untyped-def]
    wa.llm.queue(turn("Name?"))
    await post_webhook(client, inbound_payload("hi"))
    (reply,) = await messages_of(db, "outbound")
    assert reply.status == "sent"
    return reply


async def test_statuses_move_a_message_from_sent_to_delivered_to_read(client, wa, db) -> None:  # type: ignore[no-untyped-def]
    reply = await _sent_reply(client, wa, db)
    wid = reply.provider_message_id
    await post_webhook(client, status_payload(wid, "delivered", timestamp=1_780_000_100))
    await db.refresh(reply)
    assert reply.status == "delivered" and reply.delivered_at == datetime.fromtimestamp(
        1_780_000_100, UTC
    )
    await post_webhook(client, status_payload(wid, "read", timestamp=1_780_000_200))
    await db.refresh(reply)
    assert reply.status == "read" and reply.read_at == datetime.fromtimestamp(1_780_000_200, UTC)


async def test_out_of_order_and_repeated_statuses_never_move_a_message_backwards(
    client, wa, db
) -> None:  # type: ignore[no-untyped-def]
    reply = await _sent_reply(client, wa, db)
    wid = reply.provider_message_id
    await post_webhook(client, status_payload(wid, "read"))
    await post_webhook(client, status_payload(wid, "delivered"))  # arrives late
    await post_webhook(client, status_payload(wid, "sent"))
    await post_webhook(client, status_payload(wid, "read"))  # repeat
    await db.refresh(reply)
    assert reply.status == "read" and reply.delivered_at is not None  # 'read' implies delivered
    assert len(await events_of(db, "status")) == 3  # the repeat was recognised


async def test_a_failure_status_after_acceptance_marks_the_message_failed_and_flags_a_person(
    client, wa, db
) -> None:  # type: ignore[no-untyped-def]
    reply = await _sent_reply(client, wa, db)
    await post_webhook(
        client,
        status_payload(
            reply.provider_message_id,
            "failed",
            error_code=131047,
            error_title="Re-engagement message",
        ),
    )
    await db.refresh(reply)
    assert reply.status == "failed" and reply.error_code == "131047"
    assert reply.error_message == "Re-engagement message" and reply.failed_at is not None
    conversation = await db.scalar(select(Conversation).execution_options(populate_existing=True))
    assert conversation.needs_human and conversation.handoff_reason == "message_delivery_failed"
    assert (
        "919876543210" not in reply.error_message
    )  # the recipient's details in error_data are never stored


async def test_a_late_failure_cannot_undo_a_delivery(client, wa, db) -> None:  # type: ignore[no-untyped-def]
    reply = await _sent_reply(client, wa, db)
    await post_webhook(client, status_payload(reply.provider_message_id, "delivered"))
    await post_webhook(
        client, status_payload(reply.provider_message_id, "failed", error_code=131026)
    )
    await db.refresh(reply)
    assert reply.status == "delivered" and reply.error_code is None


async def test_played_counts_as_read(client, wa, db) -> None:  # type: ignore[no-untyped-def]
    reply = await _sent_reply(client, wa, db)
    await post_webhook(client, status_payload(reply.provider_message_id, "played"))
    await db.refresh(reply)
    assert reply.status == "read"


async def test_a_status_for_a_message_we_do_not_know_yet_is_parked_then_applied(
    client, wa, db, engine
) -> None:  # type: ignore[no-untyped-def]
    """A status can beat our own commit of the id Meta returned for the send."""
    await post_webhook(client, status_payload("wamid.EARLY", "delivered", timestamp=1_780_000_300))
    (event,) = await events_of(db, "status")
    assert event.status == "received"  # parked, and Meta still got its 200

    conversation_id, customer_id, lead_id = await _seed_conversation(db, wa.business_id)
    db.add(
        Message(
            business_id=wa.business_id,
            conversation_id=conversation_id,
            direction="outbound",
            sender_type="ai",
            body="late id",
            status="sent",
            provider=CHANNEL_PROVIDER,
            provider_message_id="wamid.EARLY",
        )
    )
    await db.commit()

    from sqlalchemy.ext.asyncio import async_sessionmaker

    maker = async_sessionmaker(engine, expire_on_commit=False)
    counts = await recover(
        maker, get_settings(), None, None, now=datetime.now(UTC) + timedelta(seconds=30)
    )
    assert counts["statuses"] == 1
    (msg,) = await messages_of(db, provider_message_id="wamid.EARLY")
    assert msg.status == "delivered"
    (event,) = await events_of(db, "status")
    assert event.status == "processed"


async def test_a_parked_status_for_a_message_that_never_appears_is_eventually_dropped(
    client, wa, db, engine
) -> None:  # type: ignore[no-untyped-def]
    await post_webhook(client, status_payload("wamid.GHOST", "sent"))
    from sqlalchemy.ext.asyncio import async_sessionmaker

    maker = async_sessionmaker(engine, expire_on_commit=False)
    await recover(maker, get_settings(), None, None, now=datetime.now(UTC) + timedelta(hours=2))
    (event,) = await events_of(db, "status")
    assert event.status == "ignored" and event.error == "unknown_message"


async def _seed_conversation(db, business_id):  # type: ignore[no-untyped-def]
    from tests.factories import make_lead

    lead = await make_lead(db, str(business_id), phone="+919000000001", status="engaged")
    await db.commit()
    conversation = await db.scalar(select(Conversation).where(Conversation.lead_id == lead.id))
    return conversation.id, lead.customer_id, lead.id


# --------------------------------------------------------------------------- recovery


async def test_recovery_answers_a_message_whose_turn_was_interrupted(
    client, wa, db, engine
) -> None:  # type: ignore[no-untyped-def]
    from sqlalchemy.ext.asyncio import async_sessionmaker

    maker = async_sessionmaker(engine, expire_on_commit=False)
    parsed = parse_webhook(inbound_payload("hello, are you there?", message_id="wamid.CRASH"))
    recorded = await record_webhook(maker, parsed)  # ...and the process dies before the turn runs
    assert len(recorded.work) == 1 and wa.llm.calls == []

    wa.llm.queue(turn("Yes, I'm here!"))
    later = datetime.now(UTC) + timedelta(minutes=5)
    counts = await recover(maker, get_settings(), lambda: wa.llm, None, now=later)
    assert counts["turns"] == 1
    (reply,) = await messages_of(db, "outbound")
    assert reply.body == "Yes, I'm here!" and reply.status == "queued"  # the worker sends it next
    (event,) = await events_of(db, "message")
    assert event.status == "processed"

    assert (await recover(maker, get_settings(), lambda: wa.llm, None, now=later))[
        "turns"
    ] == 0  # idempotent


async def test_recovery_does_not_answer_twice_when_only_the_bookkeeping_was_lost(
    client, wa, db, engine
) -> None:  # type: ignore[no-untyped-def]
    from sqlalchemy.ext.asyncio import async_sessionmaker

    wa.llm.queue(turn("Hi!"))
    await post_webhook(client, inbound_payload("hello", message_id="wamid.HALF"))
    await db.execute(update(WebhookEvent).values(status="received", processed_at=None))
    await db.commit()  # simulate: the reply exists but the event was never marked processed
    maker = async_sessionmaker(engine, expire_on_commit=False)
    counts = await recover(
        maker, get_settings(), lambda: wa.llm, None, now=datetime.now(UTC) + timedelta(minutes=5)
    )
    assert counts["turns"] == 0 and len(wa.llm.calls) == 1
    (event,) = await events_of(db, "message")
    assert event.status == "processed"


async def test_recovery_gives_up_on_very_old_unanswered_messages(client, wa, db, engine) -> None:  # type: ignore[no-untyped-def]
    from sqlalchemy.ext.asyncio import async_sessionmaker

    maker = async_sessionmaker(engine, expire_on_commit=False)
    await record_webhook(maker, parse_webhook(inbound_payload("hello", message_id="wamid.OLD")))
    counts = await recover(
        maker, get_settings(), lambda: wa.llm, None, now=datetime.now(UTC) + timedelta(hours=2)
    )
    assert counts["abandoned"] == 1 and wa.llm.calls == []
    (event,) = await events_of(db, "message")
    assert event.status == "failed" and event.error == "gave_up"


# ---------------------------------------------------------------------------- privacy


async def test_stored_webhook_events_hold_no_message_text_names_or_phone_numbers(
    client, wa, db
) -> None:  # type: ignore[no-untyped-def]
    wa.llm.queue(turn("Name?"))
    await post_webhook(
        client, inbound_payload("my card is 4111 1111 1111 1111", profile_name="Asha Rao")
    )
    reply = (await messages_of(db, "outbound"))[0]
    await post_webhook(
        client, status_payload(reply.provider_message_id, "failed", error_code=131047)
    )
    blob = json.dumps([e.payload for e in await events_of(db)])
    for secret in ("4111", "Asha", CUSTOMER_WA_ID, "card", "details about"):
        assert secret not in blob, secret


async def test_logs_never_contain_message_text_phone_numbers_or_tokens(
    client, wa, db, caplog
) -> None:  # type: ignore[no-untyped-def]
    caplog.set_level(logging.DEBUG)
    wa.llm.queue(turn("Please share your address"))
    await post_webhook(client, inbound_payload("my secret complaint text"))
    reply = (await messages_of(db, "outbound"))[0]
    await post_webhook(client, status_payload(reply.provider_message_id, "delivered"))
    await post_webhook(
        client, inbound_payload("x"), secret="wrong"
    )  # a rejected request is logged too
    assert caplog.records, "expected the flow to log something"
    for record in caplog.records:
        rendered = " ".join([record.getMessage(), *(str(v) for v in record.__dict__.values())])
        for forbidden in (
            "secret complaint",
            "Please share your address",
            CUSTOMER_WA_ID,
            ACCESS_TOKEN,
            APP_SECRET,
            VERIFY_TOKEN,
        ):
            assert forbidden not in rendered, (forbidden, record.getMessage())


async def test_business_and_customer_data_are_not_echoed_in_webhook_responses(client, wa) -> None:  # type: ignore[no-untyped-def]
    wa.llm.queue(turn("Hi"))
    resp = await post_webhook(client, inbound_payload("hello"))
    assert resp.json() == {"status": "ok"} and CUSTOMER_WA_ID not in resp.text
