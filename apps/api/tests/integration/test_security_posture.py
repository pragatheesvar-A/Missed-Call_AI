"""The API's security posture, checked against the real assembled application."""

import re
import uuid

import httpx
import pytest
from fastapi import FastAPI

from app.core.config import get_settings
from app.main import create_app
from tests.conftest import make_token

API = "/api/v1"

# Routes that are reachable without a user token, on purpose, and why.
PUBLIC_V1 = {
    # Google redirects the browser here; the request is authenticated by a signed, expiring `state`.
    ("GET", f"{API}/integrations/google/callback"),
}


def _fill(path: str) -> str:
    return re.sub(r"\{[^}]+\}", str(uuid.uuid4()), path)


def _v1_routes(app: FastAPI) -> list[tuple[str, str]]:
    """Every operation the API declares (from the OpenAPI schema, which sees through nested routers)."""
    paths = app.openapi()["paths"]
    return sorted(
        (method.upper(), path)
        for path, operations in paths.items()
        if path.startswith(API)
        for method in operations
        if method.upper() not in {"HEAD", "OPTIONS"}
    )


async def test_every_v1_route_rejects_a_request_without_a_token(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    routes = _v1_routes(app)
    assert len(routes) > 40, "route discovery looks broken"  # 56 operations at the time of writing
    open_routes = []
    for method, path in routes:
        if (method, path) in PUBLIC_V1:
            continue
        resp = await client.request(method, _fill(path), json={})
        if resp.status_code != 401:
            open_routes.append((method, path, resp.status_code))
    assert open_routes == []


@pytest.mark.parametrize(
    "authorization",
    ["", "Bearer", "Bearer not-a-jwt", "Basic abc", "bearer " + "x" * 40],
)
async def test_malformed_credentials_are_401_not_500(
    client: httpx.AsyncClient, authorization: str
) -> None:
    resp = await client.get(f"{API}/leads", headers={"Authorization": authorization})
    assert resp.status_code == 401


async def test_tokens_that_are_forged_expired_or_for_another_audience_are_rejected(
    client: httpx.AsyncClient,
) -> None:
    from datetime import timedelta

    uid = uuid.uuid4()
    bad = {
        "wrong secret": make_token(uid, secret="another-secret-another-secret-32bytes"),
        "expired": make_token(uid, expires_in=timedelta(hours=-1)),
        "wrong audience": make_token(uid, audience="service_role"),
        "no subject": make_token(uid, include_sub=False),
    }
    for name, token in bad.items():
        resp = await client.get(f"{API}/leads", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 401, name


async def test_alg_none_tokens_are_rejected(client: httpx.AsyncClient) -> None:
    import base64
    import json

    def b64(obj: dict[str, object]) -> str:
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).rstrip(b"=").decode()

    token = f"{b64({'alg': 'none', 'typ': 'JWT'})}.{b64({'sub': str(uuid.uuid4()), 'aud': 'authenticated'})}."
    resp = await client.get(f"{API}/leads", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 401


# ------------------------------------------------------------------------------- headers, CORS


async def test_responses_carry_security_headers_and_no_framework_banner(
    client: httpx.AsyncClient,
) -> None:
    for path in ("/healthz", f"{API}/leads"):
        r = await client.get(path)
        assert r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["x-frame-options"] == "DENY"
        assert "server" not in r.headers
    assert (await client.get(f"{API}/leads")).headers["cache-control"] == "no-store"


async def test_cors_allows_the_configured_origin_only_and_never_credentials(
    client: httpx.AsyncClient,
) -> None:
    ok = await client.options(
        f"{API}/leads",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization",
        },
    )
    assert ok.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert "access-control-allow-credentials" not in ok.headers
    evil = await client.options(
        f"{API}/leads",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
    )
    assert "access-control-allow-origin" not in evil.headers
    # A simple (non-preflight) request from a foreign origin gets no CORS grant either.
    simple = await client.get("/healthz", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in simple.headers


async def test_docs_and_openapi_are_not_exposed_in_production(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@db.example.com/x?sslmode=require")
    monkeypatch.setenv("CORS_ORIGINS", "https://app.example.com")
    monkeypatch.setenv("FRONTEND_URL", "https://app.example.com")
    monkeypatch.setenv("WEBHOOK_SIGNING_SECRET", "")
    monkeypatch.setenv("EXOTEL_WEBHOOK_TOKEN", "")
    get_settings.cache_clear()
    try:
        prod = create_app(get_settings())
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=prod), base_url="http://t"
        ) as c:
            for path in ("/docs", "/openapi.json", "/redoc"):
                assert (await c.get(path)).status_code == 404, path
            hsts = (await c.get("/healthz")).headers
            assert "max-age=" in hsts["strict-transport-security"]
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


# ------------------------------------------------------------------------- limits and hygiene


async def test_an_oversized_request_body_is_rejected(client: httpx.AsyncClient) -> None:
    limit = get_settings().max_request_body_bytes
    resp = await client.post(
        f"{API}/businesses",
        content=b"{" + b"a" * (limit + 10) + b"}",
        headers={"Content-Type": "application/json"},
    )
    assert resp.status_code == 413 and resp.json()["error"]["code"] == "payload_too_large"


async def test_sensitive_endpoints_are_rate_limited_per_client(
    client: httpx.AsyncClient, make_user
) -> None:  # type: ignore[no-untyped-def]
    user = await make_user("spammer")
    limit = get_settings().rate_limit_sensitive_per_minute
    codes = []
    for i in range(limit + 3):
        r = await client.post(
            f"{API}/businesses",
            json={"name": f"B{i}", "industry": "ac_service"},
            headers=user.headers,
        )
        codes.append(r.status_code)
    assert codes[-1] == 429 and codes[-2] == 429 and codes[-3] == 429
    assert 429 not in codes[:limit]
    blocked = await client.post(f"{API}/businesses", json={}, headers=user.headers)
    assert blocked.status_code == 429 and int(blocked.headers["retry-after"]) >= 1


@pytest.mark.parametrize("endpoint", ["suggest-reply", "reply"])
async def test_the_reply_and_ai_draft_endpoints_are_rate_limited(
    client: httpx.AsyncClient, make_user, endpoint: str
) -> None:  # type: ignore[no-untyped-def]
    """An AI draft spends money and a reply messages a customer: neither may be hammered by one client."""
    user = await make_user("hammer")
    limit = get_settings().rate_limit_sensitive_per_minute
    unknown = "00000000-0000-0000-0000-000000000000"
    codes = [
        (
            await client.post(
                f"{API}/conversations/{unknown}/{endpoint}",
                json={"body": "hi"},
                headers=user.headers,
            )
        ).status_code
        for _ in range(limit + 2)
    ]
    assert codes[-1] == 429
    assert 429 not in codes[:limit]


async def test_unexpected_errors_do_not_leak_internals(
    app: FastAPI, client: httpx.AsyncClient, make_user
) -> None:  # type: ignore[no-untyped-def]
    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("password=hunter2 in /srv/app/secret.py")

    resp = await client.get("/boom")
    assert resp.status_code == 500
    text = resp.text
    assert "hunter2" not in text and "secret.py" not in text and "Traceback" not in text
    assert resp.json()["error"]["code"] == "internal_error"


async def test_validation_errors_do_not_echo_secrets_or_stack_traces(
    client: httpx.AsyncClient, make_user
) -> None:  # type: ignore[no-untyped-def]
    user = await make_user("v")
    resp = await client.post(
        f"{API}/businesses", json={"name": 123, "industry": {"x": 1}}, headers=user.headers
    )
    assert resp.status_code == 422 and "Traceback" not in resp.text


async def test_request_ids_are_sanitised_and_returned(client: httpx.AsyncClient) -> None:
    good = await client.get("/healthz", headers={"X-Request-Id": "abc-123"})
    assert good.headers["x-request-id"] == "abc-123"
    for hostile in ("a\r\nSet-Cookie: x=1", "<script>alert(1)</script>", "x" * 500):
        try:
            r = await client.get("/healthz", headers={"X-Request-Id": hostile})
        except httpx.InvalidURL:  # the client refuses header injection outright
            continue
        assert r.headers["x-request-id"] != hostile and "set-cookie" not in r.headers


async def test_health_and_readiness(client: httpx.AsyncClient) -> None:
    assert (await client.get("/healthz")).json() == {"status": "ok"}
    ready = await client.get("/readyz")
    assert ready.status_code == 200 and ready.json() == {"status": "ready"}


async def test_readiness_reports_503_without_leaking_when_the_database_is_down(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Broken:
        def connect(self) -> "Broken":
            raise ConnectionError("could not connect to 10.0.0.5 as postgres")

    monkeypatch.setattr("app.main.get_engine", lambda: Broken())
    r = await client.get("/readyz")
    assert (
        r.status_code == 503 and "10.0.0.5" not in r.text and r.json() == {"status": "unavailable"}
    )


async def test_sql_metacharacters_are_data_not_code(client: httpx.AsyncClient, make_user) -> None:  # type: ignore[no-untyped-def]
    user = await make_user("sqli")
    name = "Robert'); DROP TABLE businesses;--"
    resp = await client.post(
        f"{API}/businesses", json={"name": name, "industry": "ac_service"}, headers=user.headers
    )
    assert resp.status_code == 201 and resp.json()["name"] == name
    listing = await client.get(
        f"{API}/leads", params={"search": "' OR 1=1 --"}, headers=user.headers
    )
    assert listing.status_code in (200, 422)
    me = await client.get(f"{API}/businesses/current", headers=user.headers)
    assert me.status_code == 200 and me.json()["name"] == name


async def test_stored_markup_is_returned_as_inert_json(
    client: httpx.AsyncClient, make_user
) -> None:  # type: ignore[no-untyped-def]
    """The API never renders HTML: it returns JSON with a JSON content type, so a script in a lead's
    name cannot execute from an API response. The web app renders text through React, which escapes."""
    user = await make_user("xss")
    payload = "<img src=x onerror=alert(1)>"
    resp = await client.post(
        f"{API}/businesses", json={"name": payload, "industry": "ac_service"}, headers=user.headers
    )
    assert resp.headers["content-type"].startswith("application/json")
    assert resp.headers["x-content-type-options"] == "nosniff"
