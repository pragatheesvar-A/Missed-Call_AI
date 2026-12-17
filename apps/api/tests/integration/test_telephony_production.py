"""Production hardening for real missed calls: a business cannot claim someone else's number, and calls whose
outcome the callback did not carry are settled from Exotel's Call Details API."""

import argparse
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

import scripts.telephony_numbers as tool
from app.core.config import get_settings
from app.db.models import BusinessPhoneNumber, Call
from app.integrations.telephony.exotel import ExotelProvider
from app.services.telephony.reconcile import reconcile_calls
from tests.telephony_helpers import (
    API,
    CALLER,
    EXOPHONE,
    Tel,
    enable_telephony,
    passthru_form,
    post_exotel,
)

NUMBER = f"{API}/integrations/telephony/number"


@pytest.fixture
async def biz(client, engine, make_user, onboard) -> Tel:  # type: ignore[no-untyped-def]
    owner = await make_user("owner")
    business = await onboard(owner, "CoolAir Services")
    return Tel(owner, uuid.UUID(business["id"]), engine)


# ------------------------------------------------- a business cannot switch on someone else's number


async def test_in_production_a_new_number_is_pending_and_receives_no_calls(
    client, biz, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(get_settings(), "telephony_number_approval", True)
    resp = await client.put(NUMBER, json={"phone": "080 4123 4567"}, headers=biz.owner.headers)
    assert resp.status_code == 200 and resp.json()["status"] == "pending"

    # a real missed call to that ExoPhone is acknowledged and ignored: no call, no lead, no customer
    hit = await post_exotel(
        client, {"CallSid": "x1", "From": CALLER, "To": EXOPHONE, "Status": "missed-call"}
    )
    assert hit.status_code == 200
    assert await biz.leads() == [] and await biz.customers() == []
    (event,) = await biz.events()
    assert event.error == "unknown_number"


async def test_renaming_an_approved_number_keeps_it_live_but_changing_it_needs_approval_again(
    client, biz, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(get_settings(), "telephony_number_approval", True)
    first = (await client.put(NUMBER, json={"phone": EXOPHONE}, headers=biz.owner.headers)).json()
    async with biz.maker() as s:
        await s.execute(
            update(BusinessPhoneNumber).values(status="active")
        )  # the operator approved it
        await s.commit()
    renamed = (
        await client.put(
            NUMBER, json={"phone": EXOPHONE, "label": "Front desk"}, headers=biz.owner.headers
        )
    ).json()
    assert renamed["id"] == first["id"] and renamed["status"] == "active"
    moved = (
        await client.put(NUMBER, json={"phone": "+918044455566"}, headers=biz.owner.headers)
    ).json()
    assert moved["status"] == "pending"


async def test_without_approval_required_a_number_is_active_at_once(
    client, biz, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(get_settings(), "telephony_number_approval", False)
    resp = await client.put(NUMBER, json={"phone": EXOPHONE}, headers=biz.owner.headers)
    assert resp.json()["status"] == "active"


async def test_the_operator_script_lists_approves_and_disables_numbers(
    client, biz, engine, monkeypatch, capsys
) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(get_settings(), "telephony_number_approval", True)
    monkeypatch.setattr(
        tool, "get_sessionmaker", lambda: async_sessionmaker(engine, expire_on_commit=False)
    )
    number = (await client.put(NUMBER, json={"phone": EXOPHONE}, headers=biz.owner.headers)).json()

    def args(command: str, number_id: str | None = None) -> argparse.Namespace:
        return argparse.Namespace(command=command, number_id=number_id)

    assert await tool.run(args("list")) == 0
    listing = capsys.readouterr().out
    assert number["id"] in listing and "pending" in listing and EXOPHONE in listing
    assert "CoolAir Services" in listing

    assert await tool.run(args("approve", number["id"])) == 0
    hit = await post_exotel(
        client, {"CallSid": "x2", "From": CALLER, "To": EXOPHONE, "Status": "missed-call"}
    )
    assert hit.status_code == 200 and len(await biz.leads()) == 1  # approved: the call now counts
    assert await tool.run(args("disable", number["id"])) == 0
    async with biz.maker() as s:
        assert (await s.scalar(select(BusinessPhoneNumber.status))) == "disabled"
    assert await tool.run(args("approve", "nope")) == 2
    assert await tool.run(args("approve", str(uuid.uuid4()))) == 1


# ------------------------------------------------- outcome from Exotel's Call Details API


@pytest.fixture
async def live(client, biz, monkeypatch) -> Tel:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(get_settings(), "telephony_number_approval", False)
    await client.put(NUMBER, json={"phone": EXOPHONE}, headers=biz.owner.headers)
    enable_telephony(
        monkeypatch,
        exotel_reconcile_calls=True,
        exotel_api_key=SecretStr("key"),
        exotel_api_token=SecretStr("tok"),
        exotel_account_sid="acme1",
    )
    return biz


class Details:
    """A stand-in for Exotel's Call Details API."""

    def __init__(self) -> None:
        self.status = "no-answer"
        self.direction = "inbound"
        self.http_status = 200
        self.requests: list[str] = []

    def client(self) -> httpx.AsyncClient:
        def handler(request: httpx.Request) -> httpx.Response:
            sid = request.url.path.rsplit("/", 1)[-1].removesuffix(".json")
            self.requests.append(sid)
            return httpx.Response(
                self.http_status,
                json={
                    "Call": {
                        "Sid": sid,
                        "Status": self.status,
                        "Direction": self.direction,
                        "From": "09876543210",
                        "To": "08041234567",
                        "Duration": "0",
                    }
                },
            )

        return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def age_calls(tel: Tel, seconds: int) -> None:
    moment = datetime.now(UTC) - timedelta(seconds=seconds)
    async with tel.maker() as s:
        await s.execute(update(Call).values(created_at=moment, last_event_at=moment))
        await s.commit()


async def rounds(tel: Tel, details: Details, *, ago: int = 120) -> dict[str, int]:
    """Make the recorded calls old enough, then run one reconcile round against the fake Exotel."""
    await age_calls(tel, ago)
    adapter = ExotelProvider(get_settings(), details.client())
    return await reconcile_calls(tel.maker, get_settings(), adapter)


async def test_a_passthru_call_nobody_answered_becomes_a_lead_once_exotel_says_so(
    client, live
) -> None:  # type: ignore[no-untyped-def]
    # The Passthru applet reports who called and which number was dialled, but not the outcome.
    resp = await post_exotel(client, passthru_form("pt-1", status="", direction="incoming"))
    assert resp.status_code == 200
    (call,) = await live.calls()
    assert call.status == "unknown" and not call.is_missed and await live.leads() == []

    details = Details()
    counts = await rounds(live, details)
    assert counts["checked"] == 1 and counts["applied"] == 1 and details.requests == ["pt-1"]
    (call,) = await live.calls()
    assert (call.status, call.is_missed, call.direction) == ("no_answer", True, "inbound")
    (lead,) = await live.leads()
    assert lead.source == "missed_call" and call.lead_id == lead.id

    again = await rounds(live, details)  # a settled call is never looked up again
    assert again["checked"] == 0 and details.requests == ["pt-1"]


async def test_a_call_that_was_answered_never_becomes_a_lead(client, live) -> None:  # type: ignore[no-untyped-def]
    await post_exotel(client, passthru_form("pt-2", status="", direction="incoming"))
    details = Details()
    details.status = "completed"
    await rounds(live, details)
    (call,) = await live.calls()
    assert (call.status, call.is_missed) == ("completed", False) and await live.leads() == []


async def test_a_status_that_is_not_final_changes_nothing_and_is_asked_again_later(
    client, live
) -> None:  # type: ignore[no-untyped-def]
    await post_exotel(client, passthru_form("pt-3", status="", direction="incoming"))
    details = Details()
    details.status = "in-progress"
    await rounds(live, details)
    (call,) = await live.calls()
    assert call.status == "unknown" and await live.leads() == []
    details.status = "busy"
    await rounds(live, details)  # a later round settles it
    (call,) = await live.calls()
    assert (call.status, call.is_missed) == ("busy", True)


async def test_an_outbound_call_is_never_a_missed_call(client, live) -> None:  # type: ignore[no-untyped-def]
    await post_exotel(client, passthru_form("pt-4", status="", direction="incoming"))
    details = Details()
    details.direction = "outbound-dial"
    await rounds(live, details)
    assert await live.leads() == []


async def test_a_callback_and_the_lookup_for_the_same_status_make_one_lead(client, live) -> None:  # type: ignore[no-untyped-def]
    await post_exotel(client, passthru_form("pt-5", status="", direction="incoming"))
    await post_exotel(
        client, passthru_form("pt-5", status="no-answer")
    )  # the callback arrives after all
    assert len(await live.leads()) == 1
    details = Details()
    await rounds(live, details)  # nothing left open: not even asked
    assert details.requests == [] and len(await live.leads()) == 1


async def test_when_exotel_is_unavailable_nothing_is_lost_and_the_next_round_retries(
    client, live
) -> None:  # type: ignore[no-untyped-def]
    await post_exotel(client, passthru_form("pt-6", status="", direction="incoming"))
    details = Details()
    details.http_status = 503
    counts = await rounds(live, details)
    assert counts["unavailable"] == 1 and await live.leads() == []
    details.http_status = 200
    await rounds(live, details)
    assert len(await live.leads()) == 1


async def test_too_new_and_too_old_calls_are_left_alone(client, live) -> None:  # type: ignore[no-untyped-def]
    await post_exotel(client, passthru_form("pt-7", status="", direction="incoming"))
    details = Details()
    fresh = await rounds(live, details, ago=5)  # still ringing, most likely
    assert fresh["checked"] == 0
    stale = await rounds(live, details, ago=3 * 3600)  # too old to be worth asking
    assert stale["checked"] == 0 and details.requests == []


async def test_a_number_reading_we_misunderstood_ends_as_unknown_not_as_a_wrong_lead(
    client, live
) -> None:  # type: ignore[no-untyped-def]
    """If Exotel reported the ExoPhone in From and the caller in To, the business lookup fails safely."""
    await post_exotel(client, passthru_form("pt-8", status="", direction="incoming"))

    def swapped(request: httpx.Request) -> httpx.Response:
        call = {
            "Sid": "pt-8",
            "Status": "no-answer",
            "Direction": "inbound",
            "From": "08041234567",
            "To": "09876543210",
        }
        return httpx.Response(200, json={"Call": call})

    await age_calls(live, 120)
    adapter = ExotelProvider(
        get_settings(), httpx.AsyncClient(transport=httpx.MockTransport(swapped))
    )
    await reconcile_calls(live.maker, get_settings(), adapter)
    assert await live.leads() == []
