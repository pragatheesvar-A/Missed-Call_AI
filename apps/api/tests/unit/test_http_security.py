"""Security headers, body limits and rate limiting, tested on a tiny ASGI app (no database)."""

import httpx
import pytest
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse
from starlette.routing import Route

from app.core.http_security import (
    BodyLimitMiddleware,
    RateLimitMiddleware,
    Rule,
    SecurityHeadersMiddleware,
    SlidingWindowLimiter,
    client_ip,
    default_rules,
)


async def echo(request: Request) -> JSONResponse:
    return JSONResponse({"bytes": len(await request.body())})


async def ok(_: Request) -> PlainTextResponse:
    return PlainTextResponse("ok", headers={"server": "leaky/1.0"})


def build(*middleware: tuple[type, dict]) -> Starlette:  # type: ignore[type-arg]
    routes = [
        Route("/api/v1/x", ok, methods=["GET", "POST"]),
        Route("/api/v1/billing/subscribe", ok, methods=["GET", "POST"]),
        Route("/api/webhooks/p", ok, methods=["POST"]),
        Route("/echo", echo, methods=["POST"]),
        Route("/plain", ok),
    ]
    app = Starlette(routes=routes)
    for cls, kwargs in middleware:
        app.add_middleware(cls, **kwargs)
    return app


def client_for(app: Starlette, **kw: object) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, **kw), base_url="http://t")  # type: ignore[arg-type]


# --------------------------------------------------------------------------- security headers


async def test_every_response_carries_the_hardening_headers() -> None:
    app = build((SecurityHeadersMiddleware, {"production": False}))
    async with client_for(app) as c:
        r = await c.get("/plain")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert "camera=()" in r.headers["permissions-policy"]
    assert "server" not in r.headers  # the framework banner is dropped
    assert "strict-transport-security" not in r.headers  # HSTS is only sent in production


async def test_production_adds_hsts_and_a_lockdown_csp_and_api_responses_are_not_cached() -> None:
    app = build((SecurityHeadersMiddleware, {"production": True}))
    async with client_for(app) as c:
        api, other = await c.get("/api/v1/x"), await c.get("/plain")
    assert "max-age=63072000" in api.headers["strict-transport-security"]
    assert api.headers["content-security-policy"].startswith("default-src 'none'")
    assert api.headers["cache-control"] == "no-store"
    assert "cache-control" not in other.headers  # only /api/ tenant data is marked no-store


# ------------------------------------------------------------------------------- body limit


async def test_a_declared_oversize_body_is_rejected_with_413_before_the_handler_runs() -> None:
    app = build((BodyLimitMiddleware, {"max_bytes": 100}))
    async with client_for(app) as c:
        big = await c.post("/echo", content=b"x" * 101)
        small = await c.post("/echo", content=b"x" * 100)
    assert big.status_code == 413 and big.json()["error"]["code"] == "payload_too_large"
    assert small.status_code == 200 and small.json() == {"bytes": 100}


async def test_a_streamed_body_without_content_length_is_also_limited() -> None:
    app = build((BodyLimitMiddleware, {"max_bytes": 100}))

    async def chunks():  # type: ignore[no-untyped-def]
        for _ in range(5):
            yield b"y" * 40

    async with client_for(app) as c:
        r = await c.post("/echo", content=chunks())  # chunked: no Content-Length
    assert r.status_code == 413


# ------------------------------------------------------------------------------- rate limiter


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_the_sliding_window_allows_the_limit_then_blocks_then_recovers() -> None:
    clock = Clock()
    limiter = SlidingWindowLimiter(clock=clock)
    assert all(limiter.hit("k", 3, 60)[0] for _ in range(3))
    allowed, retry = limiter.hit("k", 3, 60)
    assert not allowed and 0 < retry <= 60
    clock.now += 61
    assert limiter.hit("k", 3, 60)[0]  # the window slid past the old hits


def test_keys_are_independent() -> None:
    limiter = SlidingWindowLimiter(clock=Clock())
    assert limiter.hit("a", 1, 60)[0] and not limiter.hit("a", 1, 60)[0]
    assert limiter.hit("b", 1, 60)[0]


def test_the_limiter_cannot_grow_without_bound_and_fails_open_when_full() -> None:
    limiter = SlidingWindowLimiter(clock=Clock(), max_keys=10)
    for i in range(50):
        assert limiter.hit(f"k{i}", 1, 60)[
            0
        ]  # a flood of distinct clients is never refused by the table
    assert len(limiter._hits) <= 12


def _limited_app(hops: int = 0, limiter: SlidingWindowLimiter | None = None) -> Starlette:
    return build(
        (
            RateLimitMiddleware,
            {
                "rules": default_rules(general=5, sensitive=2, webhook=8),
                "trusted_hops": hops,
                "limiter": limiter,
            },
        )
    )


async def test_the_general_limit_returns_429_with_retry_after() -> None:
    async with client_for(_limited_app()) as c:
        codes = [(await c.get("/api/v1/x")).status_code for _ in range(7)]
        blocked = await c.get("/api/v1/x")
    assert codes == [200] * 5 + [429] * 2
    assert blocked.headers["retry-after"].isdigit() and int(blocked.headers["retry-after"]) >= 1
    assert blocked.json()["error"]["code"] == "rate_limited"


async def test_sensitive_writes_have_a_tighter_limit_than_reads() -> None:
    async with client_for(_limited_app()) as c:
        writes = [(await c.post("/api/v1/billing/subscribe")).status_code for _ in range(4)]
        read = await c.get("/api/v1/billing/subscribe")  # reads only see the general limit
    assert writes == [200, 200, 429, 429] and read.status_code == 200


async def test_webhooks_have_their_own_bucket() -> None:
    async with client_for(_limited_app()) as c:
        for _ in range(5):
            await c.get("/api/v1/x")
        assert (await c.get("/api/v1/x")).status_code == 429  # the api bucket is exhausted...
        assert (
            await c.post("/api/webhooks/p")
        ).status_code == 200  # ...a provider's webhook is not


async def test_options_preflights_and_non_api_paths_are_never_limited() -> None:
    async with client_for(_limited_app()) as c:
        for _ in range(20):
            assert (await c.get("/plain")).status_code == 200
            assert (await c.options("/api/v1/x")).status_code != 429


async def test_a_spoofed_forwarded_for_header_does_not_evade_the_limit_behind_one_proxy() -> None:
    # One trusted proxy: it appends the real client as the LAST entry; anything before is client-supplied.
    async with client_for(_limited_app(hops=1)) as c:
        codes = []
        for i in range(7):
            r = await c.get("/api/v1/x", headers={"x-forwarded-for": f"10.9.9.{i}, 203.0.113.7"})
            codes.append(r.status_code)
    assert codes == [200] * 5 + [429] * 2


async def test_different_real_clients_have_different_buckets() -> None:
    async with client_for(_limited_app(hops=1)) as c:
        for _ in range(5):
            await c.get("/api/v1/x", headers={"x-forwarded-for": "203.0.113.7"})
        assert (
            await c.get("/api/v1/x", headers={"x-forwarded-for": "203.0.113.7"})
        ).status_code == 429
        assert (
            await c.get("/api/v1/x", headers={"x-forwarded-for": "203.0.113.8"})
        ).status_code == 200


@pytest.mark.parametrize(
    ("headers", "hops", "expected"),
    [
        ([], 0, "9.9.9.9"),
        ([(b"x-forwarded-for", b"1.1.1.1")], 0, "9.9.9.9"),  # ignored when no proxy is trusted
        ([(b"x-forwarded-for", b"1.1.1.1")], 1, "1.1.1.1"),
        ([(b"x-forwarded-for", b"6.6.6.6, 1.1.1.1")], 1, "1.1.1.1"),  # spoofed prefix ignored
        ([(b"x-forwarded-for", b"6.6.6.6, 1.1.1.1, 2.2.2.2")], 2, "1.1.1.1"),
        (
            [(b"x-forwarded-for", b"1.1.1.1")],
            3,
            "9.9.9.9",
        ),  # fewer entries than proxies: do not trust
        ([], 1, "9.9.9.9"),
    ],
)
def test_client_ip_trusts_only_the_declared_number_of_proxies(headers, hops, expected) -> None:  # type: ignore[no-untyped-def]
    assert client_ip({"headers": headers, "client": ("9.9.9.9", 1234)}, hops) == expected


def test_a_rule_can_be_restricted_to_methods() -> None:
    rule = default_rules(1, 1, 1)[1]
    assert isinstance(rule, Rule) and rule.name == "sensitive"
    assert rule.methods == frozenset({"POST", "PUT", "PATCH", "DELETE"})
    for path in (
        "/api/v1/businesses",
        "/api/v1/billing/cancel",
        "/api/v1/messages/abc/retry",
        "/api/v1/integrations/telephony/consent",
    ):
        assert rule.pattern.match(path), path
    assert not rule.pattern.match("/api/v1/leads")
