"""Connecting a calendar: Google OAuth (with the token exchange mocked) and the dev mock."""

import uuid
from urllib.parse import parse_qs, urlparse

import pytest
from sqlalchemy import select

from app.core import crypto
from app.core.config import get_settings
from app.db.models import CalendarConnection
from app.integrations.calendar import google
from app.integrations.calendar.base import CalendarError
from tests.factories import add_member

API = "/api/v1"
REFRESH = "1//super-secret-refresh-token"


@pytest.fixture
async def biz(make_user, onboard):  # type: ignore[no-untyped-def]
    owner = await make_user("owner")
    return owner, await onboard(owner, "CoolAir Services")


def stub_exchange(monkeypatch: pytest.MonkeyPatch, *, error: bool = False) -> dict:  # type: ignore[type-arg]
    seen: dict = {}  # type: ignore[type-arg]

    async def fake(**kwargs):  # type: ignore[no-untyped-def]
        seen.update(kwargs)
        if error:
            raise CalendarError("bad code", kind="auth_revoked")
        return REFRESH, "owner@shop.example"

    monkeypatch.setattr(google, "exchange_code", fake)
    return seen


async def test_status_before_and_after_connecting(client, biz) -> None:  # type: ignore[no-untyped-def]
    owner, _ = biz
    status = (await client.get(f"{API}/integrations/calendar", headers=owner.headers)).json()
    assert status["connected"] is False and status["google_configured"] is True
    assert status["configured_provider"] == "google" and status["mock_available"] is False
    assert (await client.get(f"{API}/integrations/calendar")).status_code == 401


async def test_connect_returns_a_google_consent_url_with_a_signed_state(client, biz) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    resp = await client.post(f"{API}/integrations/google/connect", headers=owner.headers)
    assert resp.status_code == 200
    url = urlparse(resp.json()["url"])
    query = parse_qs(url.query)
    assert url.netloc == "accounts.google.com" and query["client_id"] == ["test-client-id"]
    assert query["access_type"] == ["offline"]
    claims = crypto.unseal(query["state"][0], ttl_seconds=60)
    assert claims["b"] == business["id"]
    assert "test-client-secret" not in resp.text  # the client secret never leaves the server


async def test_connect_is_admin_only_and_needs_server_configuration(
    client, biz, db, make_user, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    agent = await make_user("agent")
    await add_member(db, uuid.UUID(business["id"]), agent.id, "agent")
    assert (
        await client.post(f"{API}/integrations/google/connect", headers=agent.headers)
    ).status_code == 403
    assert (
        await client.delete(f"{API}/integrations/calendar", headers=agent.headers)
    ).status_code == 403
    monkeypatch.setattr(get_settings(), "google_client_id", None)
    resp = await client.post(f"{API}/integrations/google/connect", headers=owner.headers)
    assert resp.status_code == 503 and resp.json()["error"]["code"] == "google_not_configured"


async def test_callback_stores_the_refresh_token_encrypted_and_redirects(
    client, biz, db, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    seen = stub_exchange(monkeypatch)
    state = crypto.seal({"b": business["id"], "u": str(owner.id)})
    resp = await client.get(
        f"{API}/integrations/google/callback", params={"code": "auth-code", "state": state}
    )
    assert (
        resp.status_code == 302
        and resp.headers["location"] == "http://localhost:3000/settings?calendar=connected"
    )
    assert seen["code"] == "auth-code" and seen["client_id"] == "test-client-id"

    conn = await db.scalar(select(CalendarConnection))
    assert (
        conn.provider == "google"
        and conn.status == "active"
        and conn.account_email == "owner@shop.example"
    )
    assert conn.refresh_token_encrypted and REFRESH not in conn.refresh_token_encrypted
    assert crypto.decrypt_text(conn.refresh_token_encrypted) == REFRESH

    status = (await client.get(f"{API}/integrations/calendar", headers=owner.headers)).json()
    assert status["connected"] and status["account_email"] == "owner@shop.example"
    assert REFRESH not in str(status) and "refresh" not in " ".join(
        status
    )  # never returned to the browser


async def test_reconnecting_replaces_the_stored_connection(client, biz, db, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    stub_exchange(monkeypatch)
    for _ in range(2):
        state = crypto.seal({"b": business["id"], "u": str(owner.id)})
        await client.get(
            f"{API}/integrations/google/callback", params={"code": "c", "state": state}
        )
    assert len((await db.scalars(select(CalendarConnection))).all()) == 1


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"code": "c"},
        {"state": "x"},
        {"code": "c", "state": "forged-state"},
        {"error": "access_denied", "state": "x"},
    ],
)
async def test_callback_rejects_missing_or_forged_state(
    client, biz, db, monkeypatch, params
) -> None:  # type: ignore[no-untyped-def]
    seen = stub_exchange(monkeypatch)
    resp = await client.get(f"{API}/integrations/google/callback", params=params)
    assert resp.status_code == 302 and resp.headers["location"].endswith("/settings?calendar=error")
    assert (
        seen == {} and (await db.scalars(select(CalendarConnection))).all() == []
    )  # never even called Google


async def test_an_expired_or_tampered_state_cannot_attach_a_calendar(
    client, biz, db, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    stub_exchange(monkeypatch)
    good = crypto.seal({"b": business["id"], "u": str(owner.id)})
    tampered = good[:-6] + ("AAAAAA" if not good.endswith("AAAAAA") else "BBBBBB")
    resp = await client.get(
        f"{API}/integrations/google/callback", params={"code": "c", "state": tampered}
    )
    assert resp.headers["location"].endswith("calendar=error")
    monkeypatch.setattr("app.api.v1.integrations.STATE_TTL_SECONDS", -1)  # everything is expired
    resp = await client.get(
        f"{API}/integrations/google/callback", params={"code": "c", "state": good}
    )
    assert resp.headers["location"].endswith("calendar=error")
    assert (await db.scalars(select(CalendarConnection))).all() == []


async def test_a_failed_code_exchange_connects_nothing(client, biz, db, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    stub_exchange(monkeypatch, error=True)
    state = crypto.seal({"b": business["id"], "u": str(owner.id)})
    resp = await client.get(
        f"{API}/integrations/google/callback", params={"code": "bad", "state": state}
    )
    assert resp.headers["location"].endswith("calendar=error")
    assert (await db.scalars(select(CalendarConnection))).all() == []


async def test_disconnect_removes_the_connection(client, biz, db, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    stub_exchange(monkeypatch)
    await client.get(
        f"{API}/integrations/google/callback",
        params={"code": "c", "state": crypto.seal({"b": business["id"], "u": str(owner.id)})},
    )
    assert (
        await client.delete(f"{API}/integrations/calendar", headers=owner.headers)
    ).status_code == 204
    assert (await client.get(f"{API}/integrations/calendar", headers=owner.headers)).json()[
        "connected"
    ] is False
    assert (
        await client.delete(f"{API}/integrations/calendar", headers=owner.headers)
    ).status_code == 204  # idempotent


async def test_one_business_cannot_use_anothers_connect_flow(
    client, biz, make_user, onboard, db, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    other = await make_user("other")
    other_biz = await onboard(other, "Rival")
    stub_exchange(monkeypatch)
    await client.get(
        f"{API}/integrations/google/callback",
        params={"code": "c", "state": crypto.seal({"b": other_biz["id"], "u": str(other.id)})},
    )
    assert (await client.get(f"{API}/integrations/calendar", headers=other.headers)).json()[
        "connected"
    ] is True
    assert (await client.get(f"{API}/integrations/calendar", headers=owner.headers)).json()[
        "connected"
    ] is False


async def test_the_mock_calendar_can_only_be_connected_in_development_mock_mode(
    client, biz, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    owner, _ = biz
    assert (
        await client.post(f"{API}/integrations/calendar/connect-mock", headers=owner.headers)
    ).status_code == 404
    monkeypatch.setattr(get_settings(), "calendar_provider", "mock")
    resp = await client.post(f"{API}/integrations/calendar/connect-mock", headers=owner.headers)
    assert (
        resp.status_code == 200
        and resp.json()["provider"] == "mock"
        and resp.json()["connected"] is True
    )
    monkeypatch.setattr(get_settings(), "app_env", "production")
    assert (
        await client.post(f"{API}/integrations/calendar/connect-mock", headers=owner.headers)
    ).status_code == 404


def test_production_refuses_the_mock_calendar() -> None:
    from app.core.config import Settings

    with pytest.raises(ValueError, match="mock"):
        Settings(
            _env_file=None,
            app_env="production",
            calendar_provider="mock",
            database_url="postgresql://u:p@h/d",
            supabase_jwt_secret="x" * 32,
        )  # type: ignore[call-arg]


def test_factory_builds_a_google_provider_from_a_stored_encrypted_token() -> None:
    from app.integrations.calendar.factory import default_calendar_factory
    from app.integrations.calendar.google import GoogleCalendarProvider
    from app.integrations.calendar.mock import SHARED_MOCK

    real = CalendarConnection(
        provider="google", refresh_token_encrypted=crypto.encrypt_text(REFRESH)
    )
    assert isinstance(default_calendar_factory(real), GoogleCalendarProvider)
    assert default_calendar_factory(CalendarConnection(provider="mock")) is SHARED_MOCK
    with pytest.raises(CalendarError, match="not connected"):
        default_calendar_factory(
            CalendarConnection(provider="google", refresh_token_encrypted=None)
        )
    with pytest.raises(CalendarError, match="unreadable"):
        default_calendar_factory(
            CalendarConnection(provider="google", refresh_token_encrypted="not-a-token")
        )
