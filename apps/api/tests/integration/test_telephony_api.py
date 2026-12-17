"""Telephony management: the business's number, the consent confirmation, the call log."""

import uuid

import pytest
from pydantic import SecretStr
from sqlalchemy import select, text

from app.core.config import get_settings
from app.db.models import BusinessPhoneNumber, BusinessSettings
from tests.factories import add_member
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

NUMBER = f"{API}/integrations/telephony/number"
CONSENT = f"{API}/integrations/telephony/consent"
STATUS = f"{API}/integrations/telephony"
BASIS = "Callers hear a notice about the WhatsApp follow-up when they ring"


@pytest.fixture
async def biz(client, engine, make_user, onboard):  # type: ignore[no-untyped-def]
    owner = await make_user("owner")
    business = await onboard(owner, "CoolAir Services")
    return Tel(owner, uuid.UUID(business["id"]), engine)


# ----------------------------------------------------------------------------- status


async def test_status_lists_providers_numbers_and_consent_without_any_secret(client, biz) -> None:  # type: ignore[no-untyped-def]
    resp = await client.get(STATUS, headers=biz.owner.headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["providers"] == [
        {
            "name": "exotel",
            "configured": True,
            "webhook_path": "/api/webhooks/telephony/exotel",
            "ip_allowlist": False,
            "api_verification": False,
        }
    ]
    assert data["numbers"] == [] and data["consent"] == {
        "confirmed": False,
        "confirmed_at": None,
        "basis": None,
    }
    assert data["default_region"] == "IN"
    assert TOKEN not in resp.text
    assert (await client.get(STATUS)).status_code == 401


async def test_status_reflects_server_configuration(client, biz, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    enable_telephony(
        monkeypatch,
        exotel_webhook_token=None,
        exotel_allowed_ips=["10.0.0.0/8"],
        telephony_mock_secret=SecretStr("m"),
    )
    data = (await client.get(STATUS, headers=biz.owner.headers)).json()
    exotel = data["providers"][0]
    assert exotel["configured"] is False and exotel["ip_allowlist"] is True
    assert [p["name"] for p in data["providers"]] == ["exotel", "mock"]
    monkeypatch.setattr(get_settings(), "app_env", "production")
    assert [
        p["name"] for p in (await client.get(STATUS, headers=biz.owner.headers)).json()["providers"]
    ] == ["exotel"]


# ----------------------------------------------------------------------------- numbers


@pytest.mark.parametrize(
    "raw", ["080 4123 4567", "08041234567", "+91 80 4123 4567", "918041234567", "0091-80-41234567"]
)
async def test_the_number_is_stored_normalised_whatever_way_it_is_typed(client, biz, raw) -> None:  # type: ignore[no-untyped-def]
    resp = await client.put(
        NUMBER, json={"phone": raw, "label": "Main line"}, headers=biz.owner.headers
    )
    assert resp.status_code == 200
    assert (
        resp.json()["phone"] == EXOPHONE
        and resp.json()["label"] == "Main line"
        and resp.json()["status"] == "active"
    )


async def test_saving_again_replaces_the_providers_number_instead_of_adding_one(
    client, biz
) -> None:  # type: ignore[no-untyped-def]
    first = (await client.put(NUMBER, json={"phone": EXOPHONE}, headers=biz.owner.headers)).json()
    second = (
        await client.put(NUMBER, json={"phone": "+918042222222"}, headers=biz.owner.headers)
    ).json()
    assert second["id"] == first["id"] and second["phone"] == "+918042222222"
    assert len((await client.get(STATUS, headers=biz.owner.headers)).json()["numbers"]) == 1


async def test_only_the_first_number_of_a_business_is_primary(client, biz, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import app.services.billing.entitlements as entitlements
    from app.billing.plans import Limits

    enable_telephony(monkeypatch, telephony_mock_secret=SecretStr("m"))
    # A trial allows one number; this test is about which of two numbers is primary, so allow two.
    monkeypatch.setattr(entitlements, "TRIAL_LIMITS", Limits(30, 200, 2))
    await client.put(NUMBER, json={"phone": EXOPHONE}, headers=biz.owner.headers)
    resp = await client.put(
        NUMBER, json={"phone": "+918043333333", "provider": "mock"}, headers=biz.owner.headers
    )
    assert resp.status_code == 200
    async with biz.maker() as s:
        rows = (
            await s.scalars(select(BusinessPhoneNumber).order_by(BusinessPhoneNumber.created_at))
        ).all()
        assert [r.is_primary for r in rows] == [True, False]


@pytest.mark.parametrize("bad", ["", "abc", "12345", "anonymous", "+91 98765", "0" * 20, "x" * 41])
async def test_an_invalid_number_is_rejected(client, biz, bad) -> None:  # type: ignore[no-untyped-def]
    resp = await client.put(NUMBER, json={"phone": bad}, headers=biz.owner.headers)
    assert resp.status_code == 422
    assert (await client.get(STATUS, headers=biz.owner.headers)).json()["numbers"] == []


async def test_unknown_fields_and_providers_are_rejected(client, biz) -> None:  # type: ignore[no-untyped-def]
    assert (
        await client.put(
            NUMBER, json={"phone": EXOPHONE, "provider": "acme"}, headers=biz.owner.headers
        )
    ).status_code == 422
    assert (
        await client.put(
            NUMBER, json={"phone": EXOPHONE, "api_token": "x"}, headers=biz.owner.headers
        )
    ).status_code == 422
    resp = await client.put(
        NUMBER, json={"phone": EXOPHONE, "provider": "mock"}, headers=biz.owner.headers
    )
    assert (
        resp.status_code == 422 and resp.json()["error"]["code"] == "unknown_provider"
    )  # mock is off here


async def test_a_number_cannot_be_claimed_by_two_businesses(
    client, biz, make_user, onboard
) -> None:  # type: ignore[no-untyped-def]
    await client.put(NUMBER, json={"phone": EXOPHONE}, headers=biz.owner.headers)
    rival = await make_user("rival")
    await onboard(rival, "Rival Repairs")
    resp = await client.put(
        NUMBER, json={"phone": "080-4123-4567"}, headers=rival.headers
    )  # same number, other format
    assert resp.status_code == 409 and resp.json()["error"]["code"] == "number_in_use"
    assert (await client.get(STATUS, headers=rival.headers)).json()["numbers"] == []


async def test_only_owners_and_admins_change_numbers_and_consent(
    client, biz, db, make_user
) -> None:  # type: ignore[no-untyped-def]
    agent = await make_user("agent")
    await add_member(db, biz.business_id, agent.id, "agent")
    assert (
        await client.put(NUMBER, json={"phone": EXOPHONE}, headers=agent.headers)
    ).status_code == 403
    assert (
        await client.put(CONSENT, json={"basis": BASIS}, headers=agent.headers)
    ).status_code == 403
    assert (await client.delete(CONSENT, headers=agent.headers)).status_code == 403
    assert (await client.get(STATUS, headers=agent.headers)).status_code == 200  # may view
    assert (await client.get(f"{API}/calls", headers=agent.headers)).status_code == 200


async def test_delete_removes_only_your_own_number(client, biz, make_user, onboard) -> None:  # type: ignore[no-untyped-def]
    number = (await client.put(NUMBER, json={"phone": EXOPHONE}, headers=biz.owner.headers)).json()
    rival = await make_user("rival")
    await onboard(rival, "Rival Repairs")
    assert (
        await client.delete(f"{NUMBER}/{number['id']}", headers=rival.headers)
    ).status_code == 204
    assert (
        len((await client.get(STATUS, headers=biz.owner.headers)).json()["numbers"]) == 1
    )  # untouched
    assert (
        await client.delete(f"{NUMBER}/{number['id']}", headers=biz.owner.headers)
    ).status_code == 204
    assert (await client.get(STATUS, headers=biz.owner.headers)).json()["numbers"] == []
    assert (
        await client.delete(f"{NUMBER}/{uuid.uuid4()}", headers=biz.owner.headers)
    ).status_code == 204  # idempotent


async def test_after_the_number_is_removed_calls_to_it_are_ignored(client, biz) -> None:  # type: ignore[no-untyped-def]
    number = (await client.put(NUMBER, json={"phone": EXOPHONE}, headers=biz.owner.headers)).json()
    await client.delete(f"{NUMBER}/{number['id']}", headers=biz.owner.headers)
    await post_exotel(client, missed_call_form("sid-1"))
    assert await biz.calls() == [] and await biz.leads() == []


# ------------------------------------------------------------------------------ consent


async def test_confirming_consent_records_who_and_how_and_can_be_withdrawn(client, biz) -> None:  # type: ignore[no-untyped-def]
    resp = await client.put(CONSENT, json={"basis": BASIS}, headers=biz.owner.headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["confirmed"] is True and data["basis"] == BASIS and data["confirmed_at"]
    status = (await client.get(STATUS, headers=biz.owner.headers)).json()["consent"]
    assert status == data
    async with biz.maker() as s:
        row = await s.get(BusinessSettings, biz.business_id)
        assert row.followup_consent_confirmed_by == biz.owner.id
    withdrawn = (await client.delete(CONSENT, headers=biz.owner.headers)).json()
    assert withdrawn == {"confirmed": False, "confirmed_at": None, "basis": None}


@pytest.mark.parametrize("basis", ["", "short", "x" * 501, None])
async def test_consent_needs_a_meaningful_description(client, biz, basis) -> None:  # type: ignore[no-untyped-def]
    resp = await client.put(CONSENT, json={"basis": basis}, headers=biz.owner.headers)
    assert resp.status_code == 422
    assert (await client.get(STATUS, headers=biz.owner.headers)).json()["consent"][
        "confirmed"
    ] is False


async def test_consent_is_per_business(client, biz, make_user, onboard) -> None:  # type: ignore[no-untyped-def]
    await client.put(CONSENT, json={"basis": BASIS}, headers=biz.owner.headers)
    rival = await make_user("rival")
    await onboard(rival, "Rival Repairs")
    assert (await client.get(STATUS, headers=rival.headers)).json()["consent"]["confirmed"] is False


async def test_the_database_refuses_a_half_recorded_consent(biz) -> None:  # type: ignore[no-untyped-def]
    async with biz.maker() as s:
        with pytest.raises(Exception, match="check"):
            await s.execute(
                text("update business_settings set followup_consent_confirmed_at = now()")
            )
            await s.commit()


# ---------------------------------------------------------------------------- call log


async def _register(client, biz) -> None:  # type: ignore[no-untyped-def]
    await client.put(NUMBER, json={"phone": EXOPHONE}, headers=biz.owner.headers)


async def test_the_call_log_lists_calls_newest_first_with_paging_and_a_missed_filter(
    client, biz
) -> None:  # type: ignore[no-untyped-def]
    await _register(client, biz)
    await post_exotel(client, missed_call_form("m-1"))
    await post_exotel(client, passthru_form("a-1", status="completed", DialCallDuration="30"))
    await post_exotel(client, missed_call_form("m-2", caller="+919811111111"))

    everything = (await client.get(f"{API}/calls", headers=biz.owner.headers)).json()
    assert everything["total"] == 3 and [c["is_missed"] for c in everything["items"]] == [
        True,
        False,
        True,
    ]
    first = everything["items"][0]
    assert (
        first["from_phone"] == "+919811111111"
        and first["to_phone"] == EXOPHONE
        and first["provider"] == "exotel"
    )
    assert first["followup_status"] == "skipped_consent_not_confirmed" and first["lead_id"]
    assert "token" not in str(first).lower()

    missed = (
        await client.get(f"{API}/calls", params={"missed_only": True}, headers=biz.owner.headers)
    ).json()
    assert missed["total"] == 2 and all(c["is_missed"] for c in missed["items"])
    page = (
        await client.get(
            f"{API}/calls", params={"limit": 1, "offset": 1}, headers=biz.owner.headers
        )
    ).json()
    assert (
        page["total"] == 3 and len(page["items"]) == 1 and page["items"][0]["status"] == "completed"
    )
    assert (
        await client.get(f"{API}/calls", params={"limit": 0}, headers=biz.owner.headers)
    ).status_code == 422
    assert (
        await client.get(f"{API}/calls", params={"limit": 101}, headers=biz.owner.headers)
    ).status_code == 422


async def test_the_call_log_never_shows_another_businesss_calls(
    client, biz, make_user, onboard
) -> None:  # type: ignore[no-untyped-def]
    await _register(client, biz)
    await post_exotel(client, missed_call_form("m-1"))
    rival = await make_user("rival")
    await onboard(rival, "Rival Repairs")
    seen = (await client.get(f"{API}/calls", headers=rival.headers)).json()
    assert seen["total"] == 0 and seen["items"] == []
    assert (await client.get(f"{API}/calls")).status_code == 401


async def test_the_caller_number_stored_on_a_call_is_e164(client, biz) -> None:  # type: ignore[no-untyped-def]
    await _register(client, biz)
    await post_exotel(client, missed_call_form("m-1", caller="09876543210"))
    (call,) = (await client.get(f"{API}/calls", headers=biz.owner.headers)).json()["items"]
    assert call["from_phone"] == CALLER


async def test_a_trial_may_connect_only_its_one_number(client, biz, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    enable_telephony(monkeypatch, telephony_mock_secret=SecretStr("m"))
    first = await client.put(NUMBER, json={"phone": EXOPHONE}, headers=biz.owner.headers)
    assert first.status_code == 200
    second = await client.put(
        NUMBER, json={"phone": "+918043333333", "provider": "mock"}, headers=biz.owner.headers
    )
    assert second.status_code == 402 and second.json()["error"]["code"] == "plan_limit_reached"
    assert "trial allows 1 phone number" in second.json()["error"]["message"]
