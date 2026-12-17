"""Real telephony end to end: an Exotel callback becomes a call record, a lead and (when allowed) a
queued WhatsApp opening. The WhatsApp provider is a mock; nothing touches Exotel or Meta."""

import asyncio
import logging
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select, text, update

from app.db.models import Conversation, Customer, Lead, Message
from app.integrations.messaging.factory import get_optional_messaging_provider
from app.integrations.messaging.mock import MockMessagingProvider
from app.integrations.telephony.factory import get_telephony_http_client
from tests.telephony_helpers import (
    API,
    CALLER,
    EXOPHONE,
    TOKEN,
    Tel,
    enable_telephony,
    missed_call_form,
    passthru_form,
    post_exotel,
)
from tests.whatsapp_helpers import GREETING_TEMPLATES, add_channel, enable_whatsapp


@pytest.fixture
async def tel(client, engine, make_user, onboard) -> Tel:  # type: ignore[no-untyped-def]
    owner = await make_user("owner")
    business = await onboard(owner, "CoolAir Services")
    ctx = Tel(owner, uuid.UUID(business["id"]), engine)
    resp = await client.put(
        f"{API}/integrations/telephony/number",
        json={"phone": "080 4123 4567", "provider": "exotel"},
        headers=owner.headers,
    )
    assert resp.status_code == 200 and resp.json()["phone"] == EXOPHONE
    return ctx


async def messages(tel: Tel) -> list[Message]:
    async with tel.maker() as s:
        rows = await s.scalars(
            select(Message).order_by(Message.created_at).execution_options(populate_existing=True)
        )
        return list(rows.all())


# ------------------------------------------------------------------ the headline flow


async def test_a_missed_call_creates_a_call_record_a_lead_and_a_conversation(client, tel) -> None:  # type: ignore[no-untyped-def]
    resp = await post_exotel(client, missed_call_form("sid-1"))
    assert resp.status_code == 200 and resp.json() == {"status": "ok", "events": 1}

    (call,) = await tel.calls()
    assert (call.provider, call.provider_call_id, call.direction) == ("exotel", "sid-1", "inbound")
    assert (call.from_phone, call.to_phone, call.status, call.is_missed) == (
        CALLER,
        EXOPHONE,
        "missed",
        True,
    )
    (lead,) = await tel.leads()
    (customer,) = await tel.customers()
    assert (
        customer.phone == CALLER and lead.source == "missed_call" and lead.source_call_id == "sid-1"
    )
    assert lead.missed_call_at is not None and call.lead_id == lead.id
    async with tel.maker() as s:
        assert (
            await s.scalar(select(Conversation).where(Conversation.lead_id == lead.id))
        ) is not None


async def test_by_default_no_whatsapp_message_is_sent_until_an_owner_confirms_caller_consent(
    client, tel
) -> None:  # type: ignore[no-untyped-def]
    await post_exotel(client, missed_call_form("sid-1"))
    (call,) = await tel.calls()
    assert call.followup_status == "skipped_consent_not_confirmed"
    assert await messages(tel) == []  # the lead exists, but nobody was messaged
    (lead,) = await tel.leads()
    assert lead.status == "new"


async def test_with_consent_confirmed_the_opening_message_is_queued_and_sent_over_whatsapp(
    client, app, engine, tel, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    enable_whatsapp(monkeypatch)
    provider = MockMessagingProvider(name="whatsapp_cloud")
    app.dependency_overrides[get_optional_messaging_provider] = lambda: provider
    await add_channel(engine, tel.business_id, templates=GREETING_TEMPLATES)
    await tel.confirm_consent(client)

    resp = await post_exotel(
        client, missed_call_form("sid-1", caller="09876543210")
    )  # a 0-prefixed number
    assert resp.status_code == 200

    (call,) = await tel.calls()
    assert call.followup_status == "queued" and call.from_phone == CALLER
    (opening,) = await messages(tel)
    assert (opening.message_type, opening.template_name, opening.direction) == (
        "template",
        "missed_call_greeting",
        "outbound",
    )
    # ...and the background kick already delivered it through the WhatsApp provider
    assert opening.status == "sent" and opening.provider_message_id == "wamid.MOCK000001"
    (sent,) = provider.sent
    assert (sent.kind, sent.template, sent.to, sent.params) == (
        "template",
        "missed_call_v1",
        CALLER,
        ("CoolAir Services",),
    )
    (lead,) = await tel.leads()
    assert lead.status == "contacted"  # only now, because the message really went out


async def test_a_whatsapp_outage_never_stops_the_call_being_recorded(
    client, app, engine, tel, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    enable_whatsapp(monkeypatch, whatsapp_access_token=None)  # WhatsApp selected but not configured
    app.dependency_overrides.pop(get_optional_messaging_provider, None)
    await tel.confirm_consent(client)
    resp = await post_exotel(client, missed_call_form("sid-1"))
    assert resp.status_code == 200
    (call,) = await tel.calls()
    assert call.is_missed and call.lead_id is not None
    (opening,) = await messages(tel)
    assert opening.status == "queued"  # waits for the worker once WhatsApp is configured


async def test_with_the_simulated_messenger_the_follow_up_stays_inside_the_app(client, tel) -> None:  # type: ignore[no-untyped-def]
    await tel.confirm_consent(client)
    await post_exotel(client, missed_call_form("sid-1"))
    (opening,) = await messages(tel)
    assert (opening.status, opening.provider) == ("sent", "simulated")


# --------------------------------------------------------------- idempotency & duplicates


async def test_a_redelivered_callback_is_processed_once(client, tel) -> None:  # type: ignore[no-untyped-def]
    form = missed_call_form("sid-dup")
    for _ in range(3):
        assert (await post_exotel(client, form)).status_code == 200
    assert len(await tel.calls()) == 1 and len(await tel.leads()) == 1
    (event,) = await tel.events()
    assert event.external_id == "sid-dup:missed-call" and event.status == "processed"


async def test_simultaneous_deliveries_of_one_callback_make_one_lead(client, tel) -> None:  # type: ignore[no-untyped-def]
    form = missed_call_form("sid-race")
    responses = await asyncio.gather(*(post_exotel(client, form) for _ in range(5)))
    assert [r.status_code for r in responses] == [200] * 5
    assert (
        len(await tel.calls()) == 1 and len(await tel.leads()) == 1 and len(await tel.events()) == 1
    )


async def test_different_callbacks_for_one_call_make_one_lead_and_terminal_status_is_final(
    client, tel
) -> None:  # type: ignore[no-untyped-def]
    await post_exotel(client, passthru_form("sid-9", status="no-answer"))
    await post_exotel(
        client, missed_call_form("sid-9")
    )  # a second, differently-worded "missed" for the same call
    await post_exotel(
        client, passthru_form("sid-9", status="completed", DialCallDuration="0")
    )  # late, contradictory
    (call,) = await tel.calls()
    assert call.status == "no_answer" and call.is_missed  # the first terminal status won
    assert len(await tel.leads()) == 1 and len(await tel.events()) == 3


async def test_a_call_that_was_answered_never_becomes_a_lead_even_if_a_missed_status_arrives_late(
    client, tel
) -> None:  # type: ignore[no-untyped-def]
    await post_exotel(client, passthru_form("sid-7", status="completed", DialCallDuration="42"))
    await post_exotel(client, passthru_form("sid-7", status="no-answer"))
    (call,) = await tel.calls()
    assert call.status == "completed" and not call.is_missed and call.duration_seconds == 42
    assert await tel.leads() == []


async def test_a_repeat_missed_call_reuses_the_open_lead_and_sends_no_second_greeting(
    client, tel
) -> None:  # type: ignore[no-untyped-def]
    await tel.confirm_consent(client)
    await post_exotel(client, missed_call_form("sid-a"))
    await post_exotel(
        client, missed_call_form("sid-b", caller="+91 98765 43210")
    )  # same person, other format
    calls = await tel.calls()
    assert [c.followup_status for c in calls] == ["queued", "existing_conversation"]
    assert len(await tel.leads()) == 1 and len(await tel.customers()) == 1
    assert len(await messages(tel)) == 1


@pytest.mark.parametrize(
    "raw",
    [
        "+919876543210",
        "919876543210",
        "09876543210",
        "9876543210",
        "0091 98765 43210",
        "+91 98765-43210",
    ],
)
async def test_every_phone_format_lands_on_the_same_customer(client, tel, raw) -> None:  # type: ignore[no-untyped-def]
    await post_exotel(client, missed_call_form(caller=raw))
    (customer,) = await tel.customers()
    assert customer.phone == CALLER


async def test_the_called_number_may_arrive_in_any_format_too(client, tel) -> None:  # type: ignore[no-untyped-def]
    for i, to in enumerate(["08041234567", "+91 80 4123 4567", "918041234567"]):
        assert (await post_exotel(client, missed_call_form(f"sid-{i}", to=to))).status_code == 200
    assert (
        all(c.business_id == tel.business_id for c in await tel.calls())
        and len(await tel.calls()) == 3
    )


# ------------------------------------------------------ what is not a lead


async def test_an_anonymous_caller_is_recorded_but_there_is_nobody_to_follow_up(
    client, tel
) -> None:  # type: ignore[no-untyped-def]
    await tel.confirm_consent(client)
    for i, caller in enumerate(["anonymous", "", "restricted", "12345"]):
        await post_exotel(client, missed_call_form(f"sid-{i}", caller=caller))
    calls = await tel.calls()
    assert len(calls) == 4 and all(c.is_missed and c.lead_id is None for c in calls)
    assert {c.followup_status for c in calls} == {"skipped_no_caller_id"}
    assert await tel.leads() == [] and await tel.customers() == []


async def test_a_landline_caller_gets_a_lead_but_no_whatsapp_attempt(client, tel) -> None:  # type: ignore[no-untyped-def]
    await tel.confirm_consent(client)
    await post_exotel(client, missed_call_form("sid-1", caller="011 2345 6789"))
    (call,) = await tel.calls()
    assert call.followup_status == "skipped_not_whatsapp_capable" and call.lead_id is not None
    assert (
        await messages(tel) == []
    )  # a landline cannot receive WhatsApp: don't queue a doomed message


async def test_outbound_and_unrecognised_events_are_recorded_but_never_create_leads(
    client, tel
) -> None:  # type: ignore[no-untyped-def]
    await post_exotel(client, passthru_form("out-1", status="no-answer", direction="outgoing"))
    await post_exotel(client, passthru_form("weird-1", status="client-hangup"))
    await post_exotel(client, passthru_form("ring-1", status="ringing"))
    await post_exotel(client, passthru_form("fail-1", status="failed"))
    calls = {c.provider_call_id: c for c in await tel.calls()}
    assert set(calls) == {"out-1", "weird-1", "ring-1", "fail-1"}
    assert not any(c.is_missed for c in calls.values()) and await tel.leads() == []
    assert calls["out-1"].direction == "outbound" and calls["fail-1"].status == "failed"
    assert calls["weird-1"].status == "unknown" and calls["weird-1"].raw_status == "client-hangup"


async def test_a_call_from_the_businesss_own_number_is_ignored(client, tel) -> None:  # type: ignore[no-untyped-def]
    await post_exotel(client, missed_call_form("sid-loop", caller=EXOPHONE))
    assert await tel.leads() == [] and await tel.customers() == []


async def test_calls_to_numbers_we_do_not_know_are_acknowledged_and_ignored(client, tel) -> None:  # type: ignore[no-untyped-def]
    resp = await post_exotel(client, missed_call_form("sid-x", to="+918099999999"))
    assert resp.status_code == 200  # not a reason for Exotel to retry forever
    assert await tel.calls() == [] and await tel.leads() == []
    (event,) = await tel.events()
    assert event.status == "ignored" and event.error == "unknown_number"
    resp = await post_exotel(client, missed_call_form("sid-y", to="nonsense"))
    assert (
        resp.status_code == 200
        and [e.error for e in await tel.events()][-1] == "invalid_called_number"
    )


async def test_a_number_registered_for_another_provider_does_not_match(client, tel) -> None:  # type: ignore[no-untyped-def]
    async with tel.maker() as s:
        await s.execute(text("update business_phone_numbers set provider = 'mock'"))
        await s.commit()
    await post_exotel(client, missed_call_form("sid-1"))
    assert await tel.leads() == []


async def test_a_disabled_number_receives_nothing(client, tel) -> None:  # type: ignore[no-untyped-def]
    async with tel.maker() as s:
        await s.execute(text("update business_phone_numbers set status = 'disabled'"))
        await s.commit()
    await post_exotel(client, missed_call_form("sid-1"))
    assert await tel.calls() == []


# --------------------------------------------------------- follow-up gate, reason by reason


async def test_an_opted_out_customer_is_never_messaged_again(client, tel) -> None:  # type: ignore[no-untyped-def]
    await tel.confirm_consent(client)
    async with tel.maker() as s:
        s.add(Customer(business_id=tel.business_id, phone=CALLER, opted_out_at=datetime.now(UTC)))
        await s.commit()
    await post_exotel(client, missed_call_form("sid-1"))
    (call,) = await tel.calls()
    assert call.followup_status == "skipped_opted_out" and call.lead_id is not None
    assert await messages(tel) == []


async def test_when_the_assistant_is_off_nothing_is_sent(client, tel) -> None:  # type: ignore[no-untyped-def]
    await tel.confirm_consent(client)
    await tel.set_settings(ai_enabled=False)
    await post_exotel(client, missed_call_form("sid-1"))
    (call,) = await tel.calls()
    assert call.followup_status == "skipped_assistant_disabled" and await messages(tel) == []


async def test_a_customer_messaged_in_the_last_24_hours_is_not_messaged_again(client, tel) -> None:  # type: ignore[no-untyped-def]
    await tel.confirm_consent(client)
    await post_exotel(client, missed_call_form("sid-1"))  # opening #1
    async with tel.maker() as s:  # the owner closed that lead; the customer rings again soon after
        await s.execute(update(Lead).values(status="completed"))
        await s.commit()
    await post_exotel(client, missed_call_form("sid-2"))
    calls = await tel.calls()
    assert [c.followup_status for c in calls] == ["queued", "skipped_recent_followup"]
    assert len(await tel.leads()) == 2 and len(await messages(tel)) == 1
    # ...but a day later it is fine again
    async with tel.maker() as s:
        await s.execute(update(Message).values(created_at=datetime.now(UTC) - timedelta(hours=25)))
        await s.execute(update(Lead).values(status="completed"))
        await s.commit()
    await post_exotel(client, missed_call_form("sid-3"))
    assert (await tel.calls())[-1].followup_status == "queued"


async def test_withdrawing_consent_stops_follow_ups_again(client, tel) -> None:  # type: ignore[no-untyped-def]
    await tel.confirm_consent(client)
    assert (
        await client.delete(f"{API}/integrations/telephony/consent", headers=tel.owner.headers)
    ).json()["confirmed"] is False
    await post_exotel(client, missed_call_form("sid-1"))
    assert (await tel.calls())[0].followup_status == "skipped_consent_not_confirmed"


# ------------------------------------------------------------------ authentication


@pytest.mark.parametrize("token", [None, "", "wrong", TOKEN + "x"])
async def test_a_request_without_the_right_token_is_rejected_and_stores_nothing(
    client, tel, token
) -> None:  # type: ignore[no-untyped-def]
    resp = await post_exotel(client, missed_call_form("sid-1"), token=token)
    assert resp.status_code == 401 and resp.json()["error"]["code"] == "invalid_webhook"
    assert TOKEN not in resp.text
    assert await tel.calls() == [] and await tel.leads() == [] and await tel.events() == []


async def test_the_token_cannot_be_smuggled_in_the_body_or_a_header(client, tel) -> None:  # type: ignore[no-untyped-def]
    resp = await post_exotel(
        client,
        {**missed_call_form("sid-1"), "token": TOKEN},
        token=None,
        headers={"X-Token": TOKEN, "Authorization": f"Bearer {TOKEN}"},
    )
    assert resp.status_code == 401 and await tel.calls() == []


async def test_get_requests_work_for_passthru_style_callbacks(client, tel) -> None:  # type: ignore[no-untyped-def]
    resp = await post_exotel(client, passthru_form("sid-get", status="no-answer"), method="GET")
    assert resp.status_code == 200 and (await tel.calls())[0].is_missed
    assert (
        await post_exotel(
            client, passthru_form("sid-get2", status="no-answer"), method="GET", token="wrong"
        )
    ).status_code == 401


async def test_the_ip_allowlist_applies_to_the_socket_address(client, tel, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    enable_telephony(monkeypatch, exotel_allowed_ips=["10.20.30.0/24"])
    assert (
        await post_exotel(client, missed_call_form("sid-1"))
    ).status_code == 401  # 127.0.0.1 is not allowed
    assert await tel.calls() == []
    enable_telephony(monkeypatch, exotel_allowed_ips=["127.0.0.0/8"])
    assert (await post_exotel(client, missed_call_form("sid-2"))).status_code == 200


async def test_x_forwarded_for_is_ignored_unless_proxies_are_trusted_and_only_the_trusted_hop_counts(
    client, tel, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    enable_telephony(monkeypatch, exotel_allowed_ips=["10.0.0.0/24"])
    # Not trusted (hops = 0): the header is ignored, the socket address (127.0.0.1) is used.
    spoof = {"X-Forwarded-For": "10.0.0.5"}
    assert (await post_exotel(client, missed_call_form("sid-1"), headers=spoof)).status_code == 401
    # One trusted proxy: the LAST entry is the address it saw.
    enable_telephony(monkeypatch, telephony_trusted_proxy_hops=1)
    assert (
        await post_exotel(
            client, missed_call_form("sid-2"), headers={"X-Forwarded-For": "6.6.6.6, 10.0.0.5"}
        )
    ).status_code == 200
    # An attacker prepending a "good" address does not help: it is to the LEFT of the trusted hop.
    assert (
        await post_exotel(
            client, missed_call_form("sid-3"), headers={"X-Forwarded-For": "10.0.0.5, 6.6.6.6"}
        )
    ).status_code == 401
    # A header shorter than the trusted chain falls back to the socket address.
    assert (await post_exotel(client, missed_call_form("sid-4"), headers={})).status_code == 401


async def test_the_receiver_fails_closed_when_the_provider_is_not_configured(
    client, tel, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    enable_telephony(monkeypatch, exotel_webhook_token=None)
    resp = await post_exotel(client, missed_call_form("sid-1"))
    assert resp.status_code == 503 and resp.json()["error"]["code"] == "webhook_not_configured"
    assert await tel.calls() == []


async def test_unknown_providers_and_oversized_bodies_are_refused(client, tel) -> None:  # type: ignore[no-untyped-def]
    assert (
        await post_exotel(client, missed_call_form("s"), path="/api/webhooks/telephony/acme")
    ).status_code == 404
    assert (await post_exotel(client, content=b"a=" + b"x" * 70_000)).status_code == 413


async def test_garbled_content_from_an_authentic_sender_is_a_400_and_stores_nothing(
    client, tel
) -> None:  # type: ignore[no-untyped-def]
    assert (
        await post_exotel(client, {"Status": "missed-call", "From": CALLER, "To": EXOPHONE})
    ).status_code == 400  # no CallSid
    assert (await post_exotel(client, missed_call_form("bad sid with spaces"))).status_code == 400
    assert (await post_exotel(client, content=b"\xff\xfe\x00bad")).status_code == 400
    assert await tel.calls() == [] and await tel.events() == []


# --------------------------------------------------- verification with Exotel's API


@pytest.fixture
def exotel_api(app):  # type: ignore[no-untyped-def]
    state = {"status": 200, "body": None, "calls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        state["calls"] += 1
        sid = request.url.path.rsplit("/", 1)[-1].removesuffix(".json")
        body = state["body"] or {
            "Call": {"Sid": sid, "From": "09876543210", "To": "08041234567", "Status": "completed"}
        }
        return httpx.Response(state["status"], json=body)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    app.dependency_overrides[get_telephony_http_client] = lambda: client
    return state


@pytest.fixture
def verify_on(monkeypatch):  # type: ignore[no-untyped-def]
    enable_telephony(
        monkeypatch,
        exotel_verify_with_api=True,
        exotel_api_key=__import__("pydantic").SecretStr("key"),
        exotel_api_token=__import__("pydantic").SecretStr("tok"),
        exotel_account_sid="acme1",
    )


async def test_with_verification_a_call_exotel_confirms_is_accepted(
    client, tel, exotel_api, verify_on
) -> None:  # type: ignore[no-untyped-def]
    assert (await post_exotel(client, missed_call_form("sid-1"))).status_code == 200
    assert exotel_api["calls"] == 1 and len(await tel.calls()) == 1


async def test_with_verification_a_forged_call_exotel_never_heard_of_is_rejected(
    client, tel, exotel_api, verify_on
) -> None:  # type: ignore[no-untyped-def]
    exotel_api["status"] = 404
    resp = await post_exotel(client, missed_call_form("forged"))
    assert resp.status_code == 401 and await tel.calls() == [] and await tel.events() == []


async def test_with_verification_a_mismatched_caller_is_rejected(
    client, tel, exotel_api, verify_on
) -> None:  # type: ignore[no-untyped-def]
    resp = await post_exotel(
        client, missed_call_form("sid-1", caller="+919000000000")
    )  # Exotel says 09876543210
    assert resp.status_code == 401 and await tel.leads() == []


async def test_when_exotels_api_is_unavailable_the_webhook_asks_for_a_retry_and_loses_nothing(
    client, tel, exotel_api, verify_on
) -> None:  # type: ignore[no-untyped-def]
    exotel_api["status"] = 503
    form = missed_call_form("sid-1")
    resp = await post_exotel(client, form)
    assert resp.status_code == 503 and await tel.calls() == [] and await tel.events() == []
    exotel_api["status"] = 200  # Exotel retries later
    assert (await post_exotel(client, form)).status_code == 200
    assert len(await tel.leads()) == 1


# ------------------------------------------------------------------- tenant isolation


async def test_two_businesses_are_routed_by_the_number_that_was_called(
    client, tel, make_user, onboard
) -> None:  # type: ignore[no-untyped-def]
    rival = await make_user("rival")
    other = await onboard(rival, "Rival Repairs")
    await client.put(
        f"{API}/integrations/telephony/number",
        json={"phone": "+918042222222"},
        headers=rival.headers,
    )
    await post_exotel(client, missed_call_form("sid-a", to=EXOPHONE))
    await post_exotel(client, missed_call_form("sid-b", to="+918042222222", caller="+919811111111"))
    calls = {c.provider_call_id: c for c in await tel.calls()}
    assert calls["sid-a"].business_id == tel.business_id and calls[
        "sid-b"
    ].business_id == uuid.UUID(other["id"])
    async with tel.maker() as s:
        rows = (await s.scalars(select(Lead))).all()
        assert {(x.business_id, x.source_call_id) for x in rows} == {
            (tel.business_id, "sid-a"),
            (uuid.UUID(other["id"]), "sid-b"),
        }


async def test_a_call_id_already_used_for_another_business_is_not_applied(
    client, tel, make_user, onboard
) -> None:  # type: ignore[no-untyped-def]
    rival = await make_user("rival")
    other = await onboard(rival, "Rival Repairs")
    await client.put(
        f"{API}/integrations/telephony/number",
        json={"phone": "+918042222222"},
        headers=rival.headers,
    )
    await post_exotel(client, missed_call_form("shared-sid", to=EXOPHONE))
    await post_exotel(
        client,
        passthru_form("shared-sid", status="completed", to="+918042222222", caller="+919822222222"),
    )
    calls = await tel.calls()
    assert len(calls) == 1 and calls[0].business_id == tel.business_id
    async with tel.maker() as s:
        assert (
            await s.scalars(select(Lead).where(Lead.business_id == uuid.UUID(other["id"])))
        ).all() == []
    events = {e.error for e in await tel.events()}
    assert "call_id_conflict" in events


# --------------------------------------------------------------------------- privacy


async def test_stored_events_contain_no_phone_numbers_and_logs_never_show_them(
    client, tel, caplog
) -> None:  # type: ignore[no-untyped-def]
    caplog.set_level(logging.DEBUG)
    await tel.confirm_consent(client)
    await post_exotel(client, missed_call_form("sid-priv", caller="09876543210"))
    await post_exotel(client, missed_call_form("sid-priv", caller="09876543210"))  # duplicate path
    await post_exotel(client, missed_call_form("sid-x"), token="wrong")  # rejected path
    await post_exotel(client, missed_call_form("sid-unknown", to="+918099999999"))  # ignored path
    for event in await tel.events():
        blob = str(event.payload)
        assert "9876543210" not in blob and "8041234567" not in blob
    assert caplog.records
    for record in caplog.records:
        rendered = " ".join([record.getMessage(), *(str(v) for v in record.__dict__.values())])
        for forbidden in ("9876543210", "8041234567", TOKEN):
            assert forbidden not in rendered, (forbidden, record.getMessage())


async def test_the_webhook_response_reveals_nothing_about_customers(client, tel) -> None:  # type: ignore[no-untyped-def]
    resp = await post_exotel(client, missed_call_form("sid-1"))
    assert set(resp.json()) == {"status", "events"} and "9876543210" not in resp.text


# ------------------------------------------- the business layer is provider-neutral


async def test_a_completely_different_provider_flows_through_the_same_business_layer(
    client, tel, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    """The 'mock' adapter speaks JSON and authenticates with a header. Same events, same outcome:
    proof that nothing Exotel-specific lives in the route or the business layer."""
    enable_telephony(
        monkeypatch, telephony_mock_secret=__import__("pydantic").SecretStr("mock-secret-value")
    )
    await tel.add_number("+918077777777", provider="mock")
    hdr = {"X-Mock-Secret": "mock-secret-value"}
    body = {
        "call_id": "m-1",
        "from": "9876543210",
        "to": "08077777777",
        "direction": "inbound",
        "status": "no_answer",
    }
    resp = await client.post("/api/webhooks/telephony/mock", json=body, headers=hdr)
    assert resp.status_code == 200
    (call,) = await tel.calls()
    assert (call.provider, call.status, call.is_missed, call.from_phone) == (
        "mock",
        "no_answer",
        True,
        CALLER,
    )
    assert len(await tel.leads()) == 1
    assert (
        await client.post(
            "/api/webhooks/telephony/mock", json=body, headers={"X-Mock-Secret": "no"}
        )
    ).status_code == 401
    assert (await client.get("/api/webhooks/telephony/mock", headers=hdr)).status_code == 405
    assert (
        await client.post("/api/webhooks/telephony/mock", json=[{"nope": 1}], headers=hdr)
    ).status_code == 400
    # a batch of two events
    batch = [
        dict(body, call_id="m-2"),
        dict(body, call_id="m-3", caller="x", **{"from": "anonymous"}),
    ]
    assert (await client.post("/api/webhooks/telephony/mock", json=batch, headers=hdr)).json()[
        "events"
    ] == 2


async def test_the_mock_provider_is_disabled_without_its_secret_and_in_production(
    client, tel, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    assert (
        await client.post("/api/webhooks/telephony/mock", json={}, headers={"X-Mock-Secret": "x"})
    ).status_code == 503
    enable_telephony(
        monkeypatch,
        telephony_mock_secret=__import__("pydantic").SecretStr("s"),
        app_env="production",
    )
    assert (
        await client.post("/api/webhooks/telephony/mock", json={}, headers={"X-Mock-Secret": "s"})
    ).status_code == 503
