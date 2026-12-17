"""Connecting a WhatsApp number to a business: roles, validation, tenant isolation, no secrets."""

import uuid

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.db.models import MessagingChannel
from tests.factories import add_member
from tests.whatsapp_helpers import (
    ACCESS_TOKEN,
    API,
    APP_SECRET,
    PHONE_NUMBER_ID,
    VERIFY_TOKEN,
    enable_whatsapp,
)

BODY = {
    "phone_number_id": PHONE_NUMBER_ID,
    "display_phone": "+919876500000",
    "templates": {
        "missed_call_greeting": {
            "name": "missed_call_v1",
            "language": "en",
            "params": ["business_name"],
        },
        "reengagement": {
            "name": "follow_up_v1",
            "language": "en_GB",
            "params": ["customer_name", "message_text"],
        },
    },
}


@pytest.fixture
async def biz(client, make_user, onboard, monkeypatch):  # type: ignore[no-untyped-def]
    enable_whatsapp(monkeypatch)
    owner = await make_user("owner")
    return owner, await onboard(owner, "CoolAir Services")


async def test_status_reports_configuration_without_revealing_any_secret(client, biz) -> None:  # type: ignore[no-untyped-def]
    owner, _ = biz
    resp = await client.get(f"{API}/integrations/whatsapp", headers=owner.headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data == {
        "provider": "whatsapp_cloud",
        "enabled": True,
        "credentials_configured": True,
        "api_version": "v25.0",
        "webhook_path": "/api/webhooks/whatsapp",
        "channel": None,
    }
    for secret in (ACCESS_TOKEN, APP_SECRET, VERIFY_TOKEN):
        assert secret not in resp.text
    assert (await client.get(f"{API}/integrations/whatsapp")).status_code == 401


async def test_status_says_when_the_server_is_not_set_up(client, biz, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    owner, _ = biz
    monkeypatch.setattr(get_settings(), "whatsapp_access_token", None)
    monkeypatch.setattr(get_settings(), "messaging_provider", "simulated")
    data = (await client.get(f"{API}/integrations/whatsapp", headers=owner.headers)).json()
    assert (
        data["enabled"] is False
        and data["credentials_configured"] is False
        and data["provider"] == "simulated"
    )


async def test_an_owner_connects_a_number_and_reads_it_back(client, biz, db) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    resp = await client.put(
        f"{API}/integrations/whatsapp/channel", json=BODY, headers=owner.headers
    )
    assert resp.status_code == 200
    channel = resp.json()
    assert channel["phone_number_id"] == PHONE_NUMBER_ID and channel["status"] == "active"
    assert channel["templates"]["reengagement"]["language"] == "en_GB"
    status = (await client.get(f"{API}/integrations/whatsapp", headers=owner.headers)).json()
    assert status["channel"]["id"] == channel["id"]

    row = await db.scalar(select(MessagingChannel))
    assert row.business_id == uuid.UUID(business["id"]) and row.provider == "whatsapp_cloud"
    assert row.credentials_encrypted is None  # credentials are environment variables, never stored


async def test_saving_again_updates_the_same_channel(client, biz, db) -> None:  # type: ignore[no-untyped-def]
    owner, _ = biz
    first = (
        await client.put(f"{API}/integrations/whatsapp/channel", json=BODY, headers=owner.headers)
    ).json()
    changed = {**BODY, "phone_number_id": "222333444555666", "templates": {}}
    second = (
        await client.put(
            f"{API}/integrations/whatsapp/channel", json=changed, headers=owner.headers
        )
    ).json()
    assert second["id"] == first["id"] and second["phone_number_id"] == "222333444555666"
    assert second["templates"] == {}
    assert len((await db.scalars(select(MessagingChannel))).all()) == 1


async def test_saving_clears_an_earlier_credential_error(client, biz, db) -> None:  # type: ignore[no-untyped-def]
    owner, _ = biz
    await client.put(f"{API}/integrations/whatsapp/channel", json=BODY, headers=owner.headers)
    channel = await db.scalar(select(MessagingChannel))
    channel.status, channel.last_error = "error", "WhatsApp error 190"
    await db.commit()
    resp = await client.put(
        f"{API}/integrations/whatsapp/channel", json=BODY, headers=owner.headers
    )
    assert resp.json()["status"] == "active" and resp.json()["last_error"] is None


async def test_a_number_cannot_be_claimed_by_two_businesses(
    client, biz, make_user, onboard
) -> None:  # type: ignore[no-untyped-def]
    owner, _ = biz
    assert (
        await client.put(f"{API}/integrations/whatsapp/channel", json=BODY, headers=owner.headers)
    ).status_code == 200
    rival = await make_user("rival")
    await onboard(rival, "Rival Repairs")
    resp = await client.put(
        f"{API}/integrations/whatsapp/channel", json=BODY, headers=rival.headers
    )
    assert resp.status_code == 409 and resp.json()["error"]["code"] == "number_in_use"
    # ...and the rival can neither see nor remove the owner's channel
    assert (await client.get(f"{API}/integrations/whatsapp", headers=rival.headers)).json()[
        "channel"
    ] is None
    await client.delete(f"{API}/integrations/whatsapp/channel", headers=rival.headers)
    assert (await client.get(f"{API}/integrations/whatsapp", headers=owner.headers)).json()[
        "channel"
    ] is not None


async def test_only_owners_and_admins_can_change_the_channel(client, biz, db, make_user) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    agent = await make_user("agent")
    await add_member(db, uuid.UUID(business["id"]), agent.id, "agent")
    assert (
        await client.put(f"{API}/integrations/whatsapp/channel", json=BODY, headers=agent.headers)
    ).status_code == 403
    assert (
        await client.delete(f"{API}/integrations/whatsapp/channel", headers=agent.headers)
    ).status_code == 403
    assert (
        await client.get(f"{API}/integrations/whatsapp", headers=agent.headers)
    ).status_code == 200  # may view


async def test_disconnecting_removes_the_channel_and_is_idempotent(client, biz, db) -> None:  # type: ignore[no-untyped-def]
    owner, _ = biz
    await client.put(f"{API}/integrations/whatsapp/channel", json=BODY, headers=owner.headers)
    assert (
        await client.delete(f"{API}/integrations/whatsapp/channel", headers=owner.headers)
    ).status_code == 204
    assert (
        await client.delete(f"{API}/integrations/whatsapp/channel", headers=owner.headers)
    ).status_code == 204
    assert (await db.scalars(select(MessagingChannel))).all() == []


@pytest.mark.parametrize(
    "patch",
    [
        {"phone_number_id": "not-digits"},
        {"phone_number_id": "12"},
        {"phone_number_id": "1" * 30},
        {"display_phone": "9876500000"},  # not E.164
        {"access_token": "EAAxxxx"},  # credentials are never accepted through the API
        {"templates": {"missed_call_greeting": {"name": "Has Spaces", "language": "en"}}},
        {"templates": {"missed_call_greeting": {"name": "ok_name", "language": "english"}}},
        {
            "templates": {
                "missed_call_greeting": {
                    "name": "ok_name",
                    "language": "en",
                    "params": ["password"],
                }
            }
        },
        {"templates": {"unknown_template": {"name": "ok_name", "language": "en"}}},
        {"templates": {"missed_call_greeting": {"name": "ok_name", "language": "en", "extra": 1}}},
    ],
)
async def test_invalid_channel_input_is_rejected(client, biz, patch, db) -> None:  # type: ignore[no-untyped-def]
    owner, _ = biz
    resp = await client.put(
        f"{API}/integrations/whatsapp/channel", json={**BODY, **patch}, headers=owner.headers
    )
    assert resp.status_code == 422
    assert (await db.scalars(select(MessagingChannel))).all() == []


async def test_the_browser_may_call_put_across_origins(client, biz) -> None:  # type: ignore[no-untyped-def]
    """The settings page saves the channel with PUT; a CORS preflight for it must be allowed."""
    resp = await client.options(
        f"{API}/integrations/whatsapp/channel",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "PUT",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )
    assert resp.status_code == 200 and "PUT" in resp.headers["access-control-allow-methods"]


# --------------------------------------------------- a business cannot switch on someone else's number


async def test_in_production_a_connection_waits_for_the_operator_and_carries_no_traffic(
    client, biz, db, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    owner, _ = biz
    monkeypatch.setattr(get_settings(), "whatsapp_channel_approval", True)
    resp = await client.put(
        f"{API}/integrations/whatsapp/channel", json=BODY, headers=owner.headers
    )
    assert resp.status_code == 200 and resp.json()["status"] == "pending"

    # editing the templates of the SAME number keeps whatever state it has
    row = await db.scalar(select(MessagingChannel))
    row.status = "active"  # the operator approved it (scripts.whatsapp_channels approve)
    await db.commit()
    edited = {**BODY, "templates": {}}
    again = await client.put(
        f"{API}/integrations/whatsapp/channel", json=edited, headers=owner.headers
    )
    assert again.json()["status"] == "active"

    # but pointing the connection at a DIFFERENT number sends it back to the operator
    other = {**BODY, "phone_number_id": "999888777666555"}
    moved = await client.put(
        f"{API}/integrations/whatsapp/channel", json=other, headers=owner.headers
    )
    assert moved.json()["status"] == "pending"


async def test_without_approval_required_a_connection_is_active_at_once(
    client, biz, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    owner, _ = biz
    monkeypatch.setattr(get_settings(), "whatsapp_channel_approval", False)
    resp = await client.put(
        f"{API}/integrations/whatsapp/channel", json=BODY, headers=owner.headers
    )
    assert resp.json()["status"] == "active"


def test_approval_is_required_in_production_unless_explicitly_overridden() -> None:
    from app.core.config import Settings

    base = {"database_url": "postgresql://x:y@h/db", "supabase_jwt_secret": "s" * 40}
    assert (
        Settings(_env_file=None, app_env="development", **base).whatsapp_channel_approval_required
        is False
    )  # type: ignore[call-arg]
    assert (
        Settings(_env_file=None, app_env="production", **base).whatsapp_channel_approval_required
        is True
    )  # type: ignore[call-arg]
    assert (
        Settings(_env_file=None, app_env="production", whatsapp_channel_approval=False, **base)  # type: ignore[call-arg]
    ).whatsapp_channel_approval_required is False


async def test_the_operator_script_lists_approves_and_disables(
    client, biz, engine, monkeypatch, capsys
) -> None:  # type: ignore[no-untyped-def]
    import argparse

    from sqlalchemy.ext.asyncio import async_sessionmaker

    import scripts.whatsapp_channels as tool

    owner, _ = biz
    monkeypatch.setattr(get_settings(), "whatsapp_channel_approval", True)
    monkeypatch.setattr(
        tool, "get_sessionmaker", lambda: async_sessionmaker(engine, expire_on_commit=False)
    )
    channel = (
        await client.put(f"{API}/integrations/whatsapp/channel", json=BODY, headers=owner.headers)
    ).json()
    assert channel["status"] == "pending"

    def args(command: str, channel_id: str | None = None) -> argparse.Namespace:
        return argparse.Namespace(command=command, channel_id=channel_id)

    assert await tool.run(args("list")) == 0
    listing = capsys.readouterr().out
    assert channel["id"] in listing and "pending" in listing and "CoolAir Services" in listing
    assert ACCESS_TOKEN not in listing and APP_SECRET not in listing

    assert await tool.run(args("approve", channel["id"])) == 0
    status = (await client.get(f"{API}/integrations/whatsapp", headers=owner.headers)).json()
    assert status["channel"]["status"] == "active"
    assert await tool.run(args("disable", channel["id"])) == 0
    status = (await client.get(f"{API}/integrations/whatsapp", headers=owner.headers)).json()
    assert status["channel"]["status"] == "disabled"

    assert await tool.run(args("approve", "not-a-uuid")) == 2
    assert await tool.run(args("approve", str(uuid.uuid4()))) == 1
