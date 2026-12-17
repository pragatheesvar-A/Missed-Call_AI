"""HTTP-level protections, as small pure-ASGI middlewares (no request buffering, streaming-safe):

* :class:`SecurityHeadersMiddleware` - hardening headers on every response.
* :class:`BodyLimitMiddleware`       - rejects oversized request bodies before any handler reads them.
* :class:`RateLimitMiddleware`       - per-client sliding-window limits with stricter buckets for
  costly or sensitive endpoints, and generous ones for provider webhooks.

Rate limiting is **per process** (in memory). That is correct for one API instance and a useful
brake for a few; with several instances each keeps its own counters, so put a shared limiter (an edge
WAF or Redis) in front before scaling out. Client identity comes from ``X-Forwarded-For`` only for the
number of reverse proxies declared in ``TRUSTED_PROXY_HOPS`` (the entry that many places from the
right), never from client-controlled values.
"""

import json
import logging
import re
import time
from collections import deque
from collections.abc import Awaitable, Callable, MutableMapping
from dataclasses import dataclass
from typing import Any

from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger(__name__)

Scope_ = MutableMapping[str, Any]


def client_ip(scope: Scope_, trusted_hops: int) -> str:
    """The caller's address, believing ``X-Forwarded-For`` only for ``trusted_hops`` proxies."""
    if trusted_hops > 0:
        for name, value in scope.get("headers", []):
            if name == b"x-forwarded-for":
                parts = [p.strip() for p in value.decode("latin-1").split(",") if p.strip()]
                if len(parts) >= trusted_hops:
                    return str(parts[-trusted_hops])
                break
    client = scope.get("client")
    return str(client[0]) if client else "unknown"


async def _json_response(
    send: Send, status: int, code: str, message: str, extra: list[tuple[bytes, bytes]] | None = None
) -> None:
    body = json.dumps({"error": {"code": code, "message": message}}).encode()
    headers = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode()),
        *(extra or []),
    ]
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


# ------------------------------------------------------------------------------ security headers


class SecurityHeadersMiddleware:
    """Adds the standard hardening headers. The API returns JSON only, so its CSP forbids everything
    (``default-src 'none'``): if an error page were ever reflected into a browser it could not run
    script or be framed. HSTS is sent only in production (where the platform serves HTTPS)."""

    def __init__(self, app: ASGIApp, *, production: bool) -> None:
        self.app = app
        self._headers: list[tuple[bytes, bytes]] = [
            (b"x-content-type-options", b"nosniff"),
            (b"x-frame-options", b"DENY"),
            (b"referrer-policy", b"no-referrer"),
            (b"permissions-policy", b"camera=(), microphone=(), geolocation=(), payment=()"),
            (b"cross-origin-opener-policy", b"same-origin"),
        ]
        if production:
            self._headers += [
                (b"content-security-policy", b"default-src 'none'; frame-ancestors 'none'"),
                (b"strict-transport-security", b"max-age=63072000; includeSubDomains; preload"),
            ]

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                present = {k.lower() for k, _ in headers}
                for name, value in self._headers:
                    if name not in present:
                        headers.append((name, value))
                if path.startswith("/api/") and b"cache-control" not in present:
                    headers.append(
                        (b"cache-control", b"no-store")
                    )  # tenant data must not be cached
                headers = [(k, v) for k, v in headers if k.lower() != b"server"]
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_headers)


# ------------------------------------------------------------------------------------ body limit


class BodyLimitMiddleware:
    """413 for a request body larger than ``max_bytes``, whether declared in Content-Length or not."""

    def __init__(self, app: ASGIApp, *, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        for name, value in scope.get("headers", []):
            if name == b"content-length" and value.isdigit() and int(value) > self.max_bytes:
                await _json_response(send, 413, "payload_too_large", "Request body too large")
                return

        received = 0
        rejected = False  # we already answered 413; anything the app sends afterwards is dropped
        started = False

        async def limited_receive() -> Message:
            nonlocal received, rejected
            message = await receive()
            if message["type"] == "http.request" and not rejected:
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    # A body with no (or a false) Content-Length: answer now and make the handler see a
                    # disconnect, so it can never act on a truncated body.
                    rejected = True
                    if not started:
                        await _json_response(
                            send, 413, "payload_too_large", "Request body too large"
                        )
                    return {"type": "http.disconnect"}
            return message

        async def guarded_send(message: Message) -> None:
            nonlocal started
            if rejected:
                return
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, guarded_send)
        except Exception:
            if not rejected:  # the disconnect we caused surfaces as an error inside the handler
                raise


# ------------------------------------------------------------------------------------ rate limit


@dataclass(frozen=True)
class Rule:
    name: str
    pattern: re.Pattern[str]
    limit: int  # requests
    window: float  # seconds
    methods: frozenset[str] | None = None  # None = any method


class SlidingWindowLimiter:
    """Timestamps per key, pruned as they age out. Memory is bounded: past ``max_keys`` idle keys
    are dropped, and if the table is still full new keys are let through (fail open) rather than
    letting a flood of distinct clients turn the limiter itself into the outage."""

    def __init__(self, clock: Callable[[], float] = time.monotonic, max_keys: int = 50_000) -> None:
        self._hits: dict[str, deque[float]] = {}
        self._clock = clock
        self._max_keys = max_keys
        self._ops = 0

    def hit(self, key: str, limit: int, window: float) -> tuple[bool, float]:
        """Record a request. Returns (allowed, seconds until a slot frees up)."""
        now = self._clock()
        self._ops += 1
        if self._ops % 2_000 == 0 or len(self._hits) > self._max_keys:
            self._prune(now, window)
        bucket = self._hits.get(key)
        if bucket is None:
            if len(self._hits) > self._max_keys:
                logger.warning("rate_limiter_full")
                return True, 0.0
            bucket = self._hits[key] = deque()
        while bucket and bucket[0] <= now - window:
            bucket.popleft()
        if len(bucket) >= limit:
            return False, max(0.0, bucket[0] + window - now)
        bucket.append(now)
        return True, 0.0

    def _prune(self, now: float, window: float) -> None:
        horizon = now - max(window, 3_600.0)
        for k in [k for k, v in self._hits.items() if not v or v[-1] <= horizon]:
            del self._hits[k]


def default_rules(general: int, sensitive: int, webhook: int) -> list[Rule]:
    def rx(p: str) -> re.Pattern[str]:
        return re.compile(p)

    writes = frozenset({"POST", "PUT", "PATCH", "DELETE"})
    return [
        Rule("webhook", rx(r"^/api/webhooks/"), webhook, 60.0),
        # Costly or account-changing actions: onboarding, billing changes, integration connects, and the
        # two that spend money or message customers (an AI draft, a reply).
        Rule(
            "sensitive",
            rx(
                r"^/api/v1/(billing/(subscribe|change-plan|cancel)|businesses|"
                r"integrations/(google/connect|calendar/connect-mock|whatsapp/channel|telephony/(number|consent))|"
                r"messages/[^/]+/retry|conversations/[^/]+/(reply|suggest-reply)|dev/)"
            ),
            sensitive,
            60.0,
            writes,
        ),
        Rule("api", rx(r"^/api/"), general, 60.0),
    ]


class RateLimitMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        *,
        rules: list[Rule],
        trusted_hops: int,
        limiter: SlidingWindowLimiter | None = None,
    ) -> None:
        self.app = app
        self.rules = rules
        self.trusted_hops = trusted_hops
        self.limiter = limiter or SlidingWindowLimiter()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("method") == "OPTIONS":  # CORS preflights are free
            await self.app(scope, receive, send)
            return
        path, method = scope.get("path", ""), scope.get("method", "GET")
        for rule in self.rules:
            if rule.pattern.match(path) and (rule.methods is None or method in rule.methods):
                ip = client_ip(scope, self.trusted_hops)
                allowed, retry = self.limiter.hit(f"{rule.name}:{ip}", rule.limit, rule.window)
                if not allowed:
                    logger.warning(
                        "rate_limited",
                        extra={
                            "rule": rule.name,
                            "path_group": path.split("/")[2] if path.count("/") >= 2 else path,
                        },
                    )
                    wait = str(max(1, int(retry) + 1)).encode()
                    await _json_response(
                        send,
                        429,
                        "rate_limited",
                        "Too many requests. Please slow down.",
                        [(b"retry-after", wait)],
                    )
                    return
                break  # the first matching rule decides
        await self.app(scope, receive, send)


AsyncApp = Callable[[Scope, Receive, Send], Awaitable[None]]
