import asyncio
from datetime import timedelta

import httpx

from tests.conftest import make_token

API = "/api/v1"


async def test_health_and_readiness(client: httpx.AsyncClient) -> None:
    assert (await client.get("/healthz")).json() == {"status": "ok"}
    ready = await client.get("/readyz")
    assert ready.status_code == 200
    assert ready.json() == {"status": "ready"}


async def test_request_id_is_echoed_or_replaced(client: httpx.AsyncClient) -> None:
    ok = await client.get("/healthz", headers={"X-Request-Id": "abc-123"})
    assert ok.headers["x-request-id"] == "abc-123"
    hostile = await client.get("/healthz", headers={"X-Request-Id": "a b\tc<script>"})
    assert hostile.headers["x-request-id"] != "a b\tc<script>"


async def test_protected_routes_require_a_token(client: httpx.AsyncClient) -> None:
    for path in ("/me", "/leads", "/conversations", "/settings", "/dashboard/summary"):
        resp = await client.get(f"{API}{path}")
        assert resp.status_code == 401, path
        assert resp.headers["www-authenticate"] == "Bearer"
        assert resp.json()["error"]["code"] == "unauthorized"


async def test_bad_tokens_are_rejected(client: httpx.AsyncClient, make_user) -> None:  # type: ignore[no-untyped-def]
    user = await make_user("u")
    bad = {
        "expired": make_token(user.id, expires_in=timedelta(minutes=-1)),
        "wrong_secret": make_token(user.id, secret="another-secret-another-secret-0000"),
        "wrong_audience": make_token(user.id, audience="anon"),
        "garbage": "nope",
    }
    for name, token in bad.items():
        resp = await client.get(f"{API}/me", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 401, name


async def test_me_works_before_onboarding(client: httpx.AsyncClient, make_user) -> None:  # type: ignore[no-untyped-def]
    user = await make_user("fresh")
    resp = await client.get(f"{API}/me", headers=user.headers)
    assert resp.status_code == 200
    assert resp.json()["memberships"] == []
    assert resp.json()["user"]["email"] == user.email


async def test_business_routes_403_until_onboarded(client: httpx.AsyncClient, make_user) -> None:  # type: ignore[no-untyped-def]
    user = await make_user("fresh")
    resp = await client.get(f"{API}/leads", headers=user.headers)
    assert resp.status_code == 403
    assert resp.json()["error"]["code"] == "no_business"


async def test_onboarding_creates_business_owner_membership_and_settings(  # type: ignore[no-untyped-def]
    client: httpx.AsyncClient, make_user
) -> None:
    user = await make_user("owner")
    resp = await client.post(
        f"{API}/businesses",
        json={
            "name": "CoolAir",
            "industry": "ac_service",
            "owner_phone": "+919876543210",
            "timezone": "Asia/Kolkata",
        },
        headers=user.headers,
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["owner_email"] == user.email  # defaulted from the account

    me = (await client.get(f"{API}/me", headers=user.headers)).json()
    assert me["memberships"][0]["role"] == "owner"
    assert me["memberships"][0]["business_id"] == body["id"]

    settings = (await client.get(f"{API}/settings", headers=user.headers)).json()
    assert settings["timezone"] == "Asia/Kolkata"
    assert settings["ai_enabled"] is True
    assert "mon" in settings["working_hours"]


async def test_second_business_is_refused(client: httpx.AsyncClient, make_user, onboard) -> None:  # type: ignore[no-untyped-def]
    user = await make_user("owner")
    await onboard(user)
    resp = await client.post(
        f"{API}/businesses", json={"name": "Again", "industry": "other"}, headers=user.headers
    )
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "business_exists"


async def test_concurrent_onboarding_creates_exactly_one_business(  # type: ignore[no-untyped-def]
    client: httpx.AsyncClient, make_user
) -> None:
    user = await make_user("racer")
    payload = {"name": "Race", "industry": "plumbing"}
    results = await asyncio.gather(
        *(client.post(f"{API}/businesses", json=payload, headers=user.headers) for _ in range(4))
    )
    assert sorted(r.status_code for r in results) == [201, 409, 409, 409]
    me = (await client.get(f"{API}/me", headers=user.headers)).json()
    assert len(me["memberships"]) == 1


async def test_onboarding_validation(client: httpx.AsyncClient, make_user) -> None:  # type: ignore[no-untyped-def]
    user = await make_user("owner")
    resp = await client.post(
        f"{API}/businesses",
        json={
            "name": "",
            "industry": "bogus",
            "owner_phone": "12345",
            "timezone": "Mars/Base",
            "x": 1,
        },
        headers=user.headers,
    )
    assert resp.status_code == 422
    fields = {d["field"] for d in resp.json()["error"]["details"]}
    assert {"name", "industry", "owner_phone", "timezone", "x"} <= fields
    # submitted values are never echoed back
    assert "12345" not in resp.text and "Mars/Base" not in resp.text


async def test_token_for_deleted_user_cannot_onboard(client: httpx.AsyncClient) -> None:
    import uuid

    ghost = uuid.uuid4()
    resp = await client.post(
        f"{API}/businesses",
        json={"name": "Ghost", "industry": "other"},
        headers={"Authorization": f"Bearer {make_token(ghost)}"},
    )
    assert resp.status_code == 401


async def test_update_business_profile(client: httpx.AsyncClient, make_user, onboard) -> None:  # type: ignore[no-untyped-def]
    user = await make_user("owner")
    await onboard(user)
    resp = await client.patch(
        f"{API}/businesses/current",
        json={"name": "Renamed", "owner_phone": "+14155550123"},
        headers=user.headers,
    )
    assert resp.status_code == 200
    assert resp.json()["name"] == "Renamed"
    assert (
        await client.patch(f"{API}/businesses/current", json={"name": None}, headers=user.headers)
    ).status_code == 422


async def test_cors_only_allows_configured_origin(client: httpx.AsyncClient) -> None:
    ok = await client.options(
        f"{API}/me",
        headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "GET"},
    )
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:3000"
    evil = await client.options(
        f"{API}/me",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
    )
    assert "access-control-allow-origin" not in evil.headers
