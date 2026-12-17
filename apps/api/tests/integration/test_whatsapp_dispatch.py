"""Outbound delivery: the queue, the 24-hour window, templates, retries, rate limits and locking."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.db.models import Conversation, Lead, Message, MessagingChannel
from app.integrations.messaging.base import MessagingError
from app.integrations.messaging.factory import get_messaging_provider
from app.integrations.messaging.mock import MockMessagingProvider
from app.schemas.webhooks import MissedCallWebhook
from app.services.messaging.dispatcher import BACKOFF_SECONDS, dispatch_due
from app.services.missed_calls import process_missed_call
from app.workers import messaging as worker
from tests.factories import make_lead
from tests.whatsapp_helpers import (
    API,
    CUSTOMER_PHONE,
    GREETING_TEMPLATES,
    PHONE_NUMBER_ID,
    add_channel,
    enable_whatsapp,
    messages_of,
)

T0 = datetime(2026, 9, 21, 9, 0, tzinfo=UTC)


class Ctx:
    def __init__(
        self, engine, owner, business_id, conversation_id, lead_id, provider, settings, headers
    ):  # type: ignore[no-untyped-def]
        self.engine, self.owner, self.business_id = engine, owner, business_id
        self.conversation_id, self.lead_id = conversation_id, lead_id
        self.provider, self.settings, self.headers = provider, settings, headers
        self.maker = async_sessionmaker(engine, expire_on_commit=False)

    async def queue(self, body="Hello", *, kind="text", template=None, at=T0, minutes_ago=0):  # type: ignore[no-untyped-def]
        async with self.maker() as s:
            m = Message(
                business_id=self.business_id,
                conversation_id=self.conversation_id,
                direction="outbound",
                sender_type="ai",
                message_type=kind,
                template_name=template,
                body=body,
                status="queued",
                provider="whatsapp_cloud",
                next_attempt_at=at,
                created_at=at - timedelta(minutes=minutes_ago),
            )
            s.add(m)
            await s.commit()
            return m.id

    async def run(self, now=T0, **kw):  # type: ignore[no-untyped-def]
        return await dispatch_due(self.maker, self.provider, self.settings, now=now, **kw)

    async def get(self, message_id):  # type: ignore[no-untyped-def]
        async with self.maker() as s:
            return await s.scalar(
                select(Message)
                .where(Message.id == message_id)
                .execution_options(populate_existing=True)
            )

    async def conversation(self):  # type: ignore[no-untyped-def]
        async with self.maker() as s:
            return await s.scalar(
                select(Conversation)
                .where(Conversation.id == self.conversation_id)
                .execution_options(populate_existing=True)
            )

    async def lead(self):  # type: ignore[no-untyped-def]
        async with self.maker() as s:
            return await s.scalar(
                select(Lead)
                .where(Lead.id == self.lead_id)
                .execution_options(populate_existing=True)
            )

    async def channel(self):  # type: ignore[no-untyped-def]
        async with self.maker() as s:
            return await s.scalar(
                select(MessagingChannel).execution_options(populate_existing=True)
            )

    async def open_window(self, at=T0):  # type: ignore[no-untyped-def]
        async with self.maker() as s:
            await s.execute(
                update(Conversation)
                .where(Conversation.id == self.conversation_id)
                .values(last_inbound_at=at)
            )
            await s.commit()


@pytest.fixture
async def dx(client, app, engine, db, make_user, onboard, monkeypatch) -> Ctx:  # type: ignore[no-untyped-def]
    settings = enable_whatsapp(monkeypatch)
    provider = MockMessagingProvider(name="whatsapp_cloud")
    app.dependency_overrides[get_messaging_provider] = lambda: provider
    owner = await make_user("owner")
    business = await onboard(owner, "CoolAir Services")
    await add_channel(engine, business["id"], templates=GREETING_TEMPLATES)
    lead = await make_lead(db, business["id"], phone=CUSTOMER_PHONE, status="new")
    await db.commit()
    conversation = await db.scalar(select(Conversation).where(Conversation.lead_id == lead.id))
    ctx = Ctx(
        engine,
        owner,
        uuid.UUID(business["id"]),
        conversation.id,
        lead.id,
        provider,
        settings,
        owner.headers,
    )
    await ctx.open_window()
    return ctx


# ------------------------------------------------------------------------------ happy path


async def test_a_queued_text_inside_the_window_is_sent_and_only_then_marked_sent(dx) -> None:  # type: ignore[no-untyped-def]
    mid = await dx.queue("We can visit tomorrow at 10:00.")
    assert (await dx.get(mid)).status == "queued"
    stats = await dx.run()
    assert (stats.sent, stats.failed, stats.retried) == (1, 0, 0)
    message = await dx.get(mid)
    assert message.status == "sent" and message.provider_message_id == "wamid.MOCK000001"
    assert message.attempts == 1 and message.next_attempt_at is None and message.sent_at == T0
    (sent,) = dx.provider.sent
    assert (sent.kind, sent.to, sent.body, sent.sender_id) == (
        "text",
        CUSTOMER_PHONE,
        "We can visit tomorrow at 10:00.",
        PHONE_NUMBER_ID,
    )


async def test_the_lead_is_marked_contacted_only_once_a_message_really_went_out(dx) -> None:  # type: ignore[no-untyped-def]
    await dx.queue("Hi")
    assert (await dx.lead()).status == "new" and (await dx.lead()).first_response_at is None
    await dx.run()
    lead = await dx.lead()
    assert lead.status == "contacted" and lead.first_response_at == T0


async def test_the_missed_call_opening_is_a_template_sent_with_its_parameters(dx) -> None:  # type: ignore[no-untyped-def]
    async with dx.maker() as s:
        result = await process_missed_call(
            s,
            MissedCallWebhook(
                call_id="call_wa_1",
                business_id=dx.business_id,
                caller_phone="+919812345678",
                call_status="missed",
                timestamp=datetime.now(UTC),
                duration=0,
            ),
        )
    async with dx.maker() as s:
        (opening,) = await messages_of(s, conversation_id=result.conversation_id)
        assert (opening.status, opening.message_type, opening.provider) == (
            "queued",
            "template",
            "whatsapp_cloud",
        )
        lead = await s.get(Lead, result.lead_id)
        assert lead.status == "new"  # nothing has been sent yet, so nobody was "contacted"
    await dx.run(now=datetime.now(UTC) + timedelta(seconds=1))
    (sent,) = dx.provider.sent
    assert (sent.kind, sent.template, sent.language, sent.params, sent.to) == (
        "template",
        "missed_call_v1",
        "en",
        ("CoolAir Services",),
        "+919812345678",
    )
    async with dx.maker() as s:
        assert (await s.get(Lead, result.lead_id)).status == "contacted"


# ---------------------------------------------------------------------- template rules


async def test_an_unconfigured_opening_template_fails_visibly_without_calling_the_provider(
    dx,
) -> None:  # type: ignore[no-untyped-def]
    async with dx.maker() as s:
        await s.execute(update(MessagingChannel).values(templates={}))
        await s.commit()
    mid = await dx.queue(
        "Hi, sorry we missed your call", kind="template", template="missed_call_greeting"
    )
    stats = await dx.run()
    message = await dx.get(mid)
    assert stats.failed == 1 and message.status == "failed" and dx.provider.sent == []
    assert "not configured" in message.error_message and message.failed_at == T0
    assert (await dx.conversation()).needs_human  # the owner sees the customer was never contacted
    assert (await dx.lead()).status == "new"


async def test_after_the_window_closes_text_becomes_the_reengagement_template(dx) -> None:  # type: ignore[no-untyped-def]
    await dx.open_window(T0 - timedelta(hours=25))
    async with dx.maker() as s:
        await s.execute(update(Lead).values(customer_name="Asha"))
        await s.commit()
    mid = await dx.queue("Your visit is confirmed for 10:00.")
    await dx.run()
    (sent,) = dx.provider.sent
    assert (sent.kind, sent.template, sent.params) == ("template", "follow_up_v1", ("Asha",))
    message = await dx.get(mid)
    assert (
        message.status == "sent"
        and message.message_type == "template"
        and message.template_name == "reengagement"
    )
    assert message.ai_metadata == {"sent_as_template": "reengagement"}


async def test_after_the_window_closes_without_a_template_the_message_fails_without_calling_meta(
    dx,
) -> None:  # type: ignore[no-untyped-def]
    await dx.open_window(T0 - timedelta(hours=30))
    async with dx.maker() as s:
        await s.execute(update(MessagingChannel).values(templates={}))
        await s.commit()
    mid = await dx.queue("Anything")
    await dx.run()
    message = await dx.get(mid)
    assert message.status == "failed" and dx.provider.sent == []
    assert "24-hour" in message.error_message and message.error_code == "window_closed"


@pytest.mark.parametrize(
    ("age", "expect"),
    [(timedelta(hours=23, minutes=59), "text"), (timedelta(hours=24, minutes=1), "template")],
)
async def test_the_24_hour_boundary(dx, age, expect) -> None:  # type: ignore[no-untyped-def]
    await dx.open_window(T0 - age)
    await dx.queue("x")
    await dx.run()
    assert dx.provider.sent[0].kind == expect


async def test_a_customer_who_never_wrote_has_no_open_window(dx) -> None:  # type: ignore[no-untyped-def]
    async with dx.maker() as s:
        await s.execute(update(Conversation).values(last_inbound_at=None))
        await s.commit()
    await dx.queue("hello?")
    await dx.run()
    assert dx.provider.sent[0].kind == "template"


async def test_template_message_text_parameters_are_single_line(dx) -> None:  # type: ignore[no-untyped-def]
    async with dx.maker() as s:
        await s.execute(
            update(MessagingChannel).values(
                templates={
                    "reengagement": {"name": "n", "language": "en", "params": ["message_text"]}
                }
            )
        )
        await s.commit()
    await dx.open_window(T0 - timedelta(hours=48))
    await dx.queue("Line one\n\nLine   two\tend")
    await dx.run()
    assert dx.provider.sent[0].params == ("Line one Line two end",)


async def test_no_usable_channel_fails_the_message_without_calling_the_provider(dx) -> None:  # type: ignore[no-untyped-def]
    async with dx.maker() as s:
        await s.execute(update(MessagingChannel).values(status="disabled"))
        await s.commit()
    first = await dx.queue("a")
    await dx.run()
    assert (await dx.get(first)).status == "failed"  # a disabled number is never used
    async with dx.maker() as s:
        await s.execute(text("delete from messaging_channels"))
        await s.commit()
    second = await dx.queue("b")
    await dx.run()
    assert "No WhatsApp number" in (await dx.get(second)).error_message and dx.provider.sent == []


async def test_a_disabled_channel_pinned_to_the_conversation_is_reported_as_disabled(dx) -> None:  # type: ignore[no-untyped-def]
    async with dx.maker() as s:
        channel = await s.scalar(select(MessagingChannel))
        channel.status = "disabled"
        await s.execute(update(Conversation).values(messaging_channel_id=channel.id))
        await s.commit()
    mid = await dx.queue("a")
    await dx.run()
    assert "disabled" in (await dx.get(mid)).error_message and dx.provider.sent == []


async def test_a_pending_channel_never_sends_even_if_pinned_to_the_conversation(dx) -> None:  # type: ignore[no-untyped-def]
    async with dx.maker() as s:
        channel = await s.scalar(select(MessagingChannel))
        channel.status = "pending"
        await s.execute(update(Conversation).values(messaging_channel_id=channel.id))
        await s.commit()
    mid = await dx.queue("a")
    await dx.run()
    message = await dx.get(mid)
    assert "waiting for approval" in message.error_message and message.status == "failed"
    assert dx.provider.sent == []


async def test_a_recipient_specific_limit_only_delays_that_message(dx, db) -> None:  # type: ignore[no-untyped-def]
    dx.provider.fail_next(
        MessagingError("too many to this recipient", kind="rate_limited", code=131056)
    )
    first = await dx.queue("first", minutes_ago=2)
    second = await dx.queue("second", minutes_ago=1)
    stats = await dx.run()
    assert stats.rate_limited and (await dx.get(second)).next_attempt_at == T0  # untouched
    assert (await dx.run(now=T0 + timedelta(seconds=1))).sent == 1  # the other chat goes out now
    assert (await dx.get(first)).status == "queued"


# ------------------------------------------------------------------------------- retries


async def test_a_rate_limit_backs_off_pauses_the_batch_and_retries_later(dx) -> None:  # type: ignore[no-untyped-def]
    limited = MessagingError("WhatsApp error 130429: throughput", kind="rate_limited", code=130429)
    dx.provider.fail_next(limited)
    first = await dx.queue("first", minutes_ago=2)
    second = await dx.queue("second", minutes_ago=1)

    stats = await dx.run()
    assert stats.rate_limited and stats.retried == 1 and stats.sent == 0
    one = await dx.get(first)
    assert one.status == "queued" and one.attempts == 1 and one.error_code == "130429"
    assert one.next_attempt_at == T0 + timedelta(
        seconds=BACKOFF_SECONDS[0] * 2
    )  # rate limits wait twice as long
    assert (await dx.get(second)).attempts == 0  # not even tried: the provider said slow down

    assert (await dx.run(now=T0 + timedelta(seconds=30))).sent == 0  # still backing off
    later = await dx.run(now=T0 + timedelta(seconds=61))
    assert later.sent == 2
    assert [m.body for m in dx.provider.sent] == ["first", "second"]  # order preserved
    assert (await dx.get(first)).status == "sent" and (await dx.get(first)).attempts == 2


async def test_retry_after_from_the_provider_is_respected(dx) -> None:  # type: ignore[no-untyped-def]
    dx.provider.fail_next(MessagingError("slow", kind="rate_limited", code=130429, retry_after=500))
    mid = await dx.queue()
    await dx.run()
    assert (await dx.get(mid)).next_attempt_at == T0 + timedelta(seconds=500)


async def test_transient_errors_retry_with_growing_delays_then_succeed(dx) -> None:  # type: ignore[no-untyped-def]
    boom = MessagingError("WhatsApp service error", kind="transient")
    dx.provider.fail_next(boom, boom)
    mid = await dx.queue()
    await dx.run(now=T0)
    assert (await dx.get(mid)).next_attempt_at == T0 + timedelta(seconds=BACKOFF_SECONDS[0])
    t1 = T0 + timedelta(seconds=BACKOFF_SECONDS[0])
    await dx.run(now=t1)
    assert (await dx.get(mid)).next_attempt_at == t1 + timedelta(seconds=BACKOFF_SECONDS[1])
    await dx.run(now=t1 + timedelta(seconds=BACKOFF_SECONDS[1]))
    message = await dx.get(mid)
    assert (
        message.status == "sent"
        and message.attempts == 3
        and message.error_code is None
        and message.error_message is None
    )


async def test_after_the_last_attempt_the_message_fails_and_a_person_is_flagged(dx) -> None:  # type: ignore[no-untyped-def]
    dx.settings.messaging_max_attempts = 3
    dx.provider.fail_next(*[MessagingError("down", kind="transient", code=2)] * 3)
    mid = await dx.queue()
    now = T0
    for _ in range(3):
        await dx.run(now=now)
        now += timedelta(hours=3)
    message = await dx.get(mid)
    assert message.status == "failed" and message.attempts == 3 and message.next_attempt_at is None
    assert message.error_code == "2" and message.failed_at is not None
    conversation = await dx.conversation()
    assert conversation.needs_human and conversation.handoff_reason == "message_delivery_failed"
    assert (await dx.run(now=now)).sent == 0  # a failed message is never picked up again by itself


@pytest.mark.parametrize(
    ("kind", "code"),
    [
        ("invalid_recipient", 131026),
        ("policy", 131050),
        ("template", 132001),
        ("invalid_request", 100),
        ("window_closed", 131047),
        ("unknown", None),
    ],
)
async def test_permanent_errors_fail_at_once_without_retrying(dx, kind, code) -> None:  # type: ignore[no-untyped-def]
    dx.provider.fail_next(MessagingError("nope", kind=kind, code=code))
    mid = await dx.queue()
    await dx.run()
    message = await dx.get(mid)
    assert message.status == "failed" and message.attempts == 1 and dx.provider.sent == []
    assert message.error_code == (str(code) if code else kind)


async def test_rejected_credentials_mark_the_channel_and_recover_when_a_send_succeeds(dx) -> None:  # type: ignore[no-untyped-def]
    dx.provider.fail_next(
        MessagingError("WhatsApp error 190: Access token expired", kind="auth", code=190)
    )
    mid = await dx.queue()
    await dx.run()
    channel = await dx.channel()
    assert channel.status == "error" and "190" in channel.last_error and channel.last_error_at == T0
    assert (await dx.get(mid)).status == "queued"  # kept: it can be sent once the token is fixed
    await dx.run(now=T0 + timedelta(minutes=5))  # the token was replaced: this send works
    assert (await dx.get(mid)).status == "sent"
    channel = await dx.channel()
    assert channel.status == "active" and channel.last_error is None


async def test_an_unexpected_provider_bug_is_contained_and_retried(dx, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    calls = {"n": 0}
    original = dx.provider.send_text

    async def flaky(**kwargs):  # type: ignore[no-untyped-def]
        calls["n"] += 1
        if calls["n"] == 1:
            raise KeyError("secret customer text")
        return await original(**kwargs)

    monkeypatch.setattr(dx.provider, "send_text", flaky)
    mid = await dx.queue()
    await dx.run()
    message = await dx.get(mid)
    assert message.status == "queued" and message.error_message == "Unexpected error (KeyError)"
    assert "secret" not in message.error_message
    await dx.run(now=T0 + timedelta(minutes=1))
    assert (await dx.get(mid)).status == "sent"


# ------------------------------------------------------------------ queue mechanics


async def test_messages_that_are_not_due_yet_are_left_alone(dx) -> None:  # type: ignore[no-untyped-def]
    await dx.queue(at=T0 + timedelta(minutes=10))
    assert (await dx.run(now=T0)).sent == 0 and dx.provider.sent == []


async def test_oldest_due_messages_go_first_and_the_batch_limit_applies(dx) -> None:  # type: ignore[no-untyped-def]
    for n in range(5):
        await dx.queue(f"m{n}", minutes_ago=10 - n)
    stats = await dx.run(limit=3)
    assert stats.sent == 3 and [m.body for m in dx.provider.sent] == ["m0", "m1", "m2"]


async def test_two_workers_never_send_the_same_message_twice(dx) -> None:  # type: ignore[no-untyped-def]
    class Slow(MockMessagingProvider):
        async def send_text(self, **kwargs):  # type: ignore[no-untyped-def]
            await asyncio.sleep(0.3)  # long enough for the other worker to look at the same row
            return await super().send_text(**kwargs)

    slow = Slow(name="whatsapp_cloud")
    dx.provider = slow
    await dx.queue("only once")
    results = await asyncio.gather(*(dx.run(limit=5) for _ in range(4)))
    assert sum(r.sent for r in results) == 1 and len(slow.sent) == 1


async def test_many_messages_across_workers_are_each_sent_exactly_once(dx) -> None:  # type: ignore[no-untyped-def]
    for n in range(12):
        await dx.queue(f"m{n}", minutes_ago=20 - n)
    await asyncio.gather(*(dx.run(limit=12) for _ in range(3)))
    bodies = [m.body for m in dx.provider.sent]
    assert sorted(bodies) == sorted(f"m{n}" for n in range(12)) and len(set(bodies)) == 12


async def test_the_background_worker_delivers_and_stops_cleanly(dx, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(worker, "build_provider", lambda _settings: dx.provider)
    dx.settings.messaging_dispatch_interval_seconds = 0.05
    mid = await dx.queue("via worker", at=datetime.now(UTC) - timedelta(seconds=1))
    stop = asyncio.Event()
    task = asyncio.create_task(worker.run_forever(dx.settings, dx.maker, stop))
    for _ in range(100):
        if (await dx.get(mid)).status == "sent":
            break
        await asyncio.sleep(0.05)
    stop.set()
    await asyncio.wait_for(task, timeout=5)
    assert (await dx.get(mid)).status == "sent" and len(dx.provider.sent) == 1


async def test_the_worker_survives_a_failing_tick(dx, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    calls = {"n": 0}

    def flaky(_settings):  # type: ignore[no-untyped-def]
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("provider misconfigured")
        return dx.provider

    monkeypatch.setattr(worker, "build_provider", flaky)
    dx.settings.messaging_dispatch_interval_seconds = 0.05
    mid = await dx.queue(at=datetime.now(UTC) - timedelta(seconds=1))
    stop = asyncio.Event()
    task = asyncio.create_task(worker.run_forever(dx.settings, dx.maker, stop))
    for _ in range(100):
        if (await dx.get(mid)).status == "sent":
            break
        await asyncio.sleep(0.05)
    stop.set()
    await asyncio.wait_for(task, timeout=5)
    assert (await dx.get(mid)).status == "sent"


# -------------------------------------------------------------------- manual retry


async def test_the_owner_can_retry_a_failed_message(client, dx) -> None:  # type: ignore[no-untyped-def]
    dx.provider.fail_next(MessagingError("nope", kind="invalid_request", code=100))
    mid = await dx.queue()
    await dx.run()
    assert (await dx.get(mid)).status == "failed"
    resp = await client.post(f"{API}/messages/{mid}/retry", headers=dx.headers)
    assert resp.status_code == 200 and resp.json()["status"] == "queued"
    message = await dx.get(mid)
    assert message.attempts == 0 and message.error_code is None and message.failed_at is None
    await dx.run(now=datetime.now(UTC) + timedelta(seconds=1))
    assert (await dx.get(mid)).status == "sent"


async def test_only_failed_whatsapp_messages_of_your_own_business_can_be_retried(
    client, dx, make_user, onboard
) -> None:  # type: ignore[no-untyped-def]
    sent_id = await dx.queue()
    await dx.run()
    resp = await client.post(f"{API}/messages/{sent_id}/retry", headers=dx.headers)
    assert resp.status_code == 409 and resp.json()["error"]["code"] == "not_retryable"

    dx.provider.fail_next(MessagingError("nope", kind="policy", code=131050))
    failed_id = await dx.queue()
    await dx.run()
    stranger = await make_user("stranger")
    await onboard(stranger, "Other Business")
    assert (
        await client.post(f"{API}/messages/{failed_id}/retry", headers=stranger.headers)
    ).status_code == 404
    assert (
        await client.post(f"{API}/messages/{uuid.uuid4()}/retry", headers=dx.headers)
    ).status_code == 404
    assert (await client.post(f"{API}/messages/{failed_id}/retry")).status_code == 401

    async with dx.maker() as s:  # simulated-provider rows are not WhatsApp messages
        await s.execute(update(Message).where(Message.id == failed_id).values(provider="simulated"))
        await s.commit()
    assert (
        await client.post(f"{API}/messages/{failed_id}/retry", headers=dx.headers)
    ).status_code == 409


# --------------------------------------------------------- the default stays simulated


async def test_with_the_simulated_provider_messages_are_sent_immediately_as_before(
    client, engine, make_user, onboard
) -> None:  # type: ignore[no-untyped-def]
    assert get_settings().messaging_provider == "simulated"
    owner = await make_user("sim")
    business = await onboard(owner, "Sim Biz")
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as s:
        result = await process_missed_call(
            s,
            MissedCallWebhook(
                call_id="call_sim_1",
                business_id=uuid.UUID(business["id"]),
                caller_phone="+15550100999",
                call_status="missed",
                timestamp=datetime.now(UTC),
                duration=0,
            ),
        )
    async with maker() as s:
        (opening,) = await messages_of(s, conversation_id=result.conversation_id)
        assert (opening.status, opening.provider, opening.next_attempt_at) == (
            "sent",
            "simulated",
            None,
        )
        assert opening.sent_at is not None
        assert (await s.get(Lead, result.lead_id)).status == "contacted"
