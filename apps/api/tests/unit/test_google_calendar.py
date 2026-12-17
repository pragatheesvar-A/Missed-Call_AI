"""The Google adapter against a mock HTTP transport (no network, no Google account), plus the
encryption used for stored refresh tokens and the OAuth state."""

import json
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from cryptography.fernet import Fernet

from app.core import crypto
from app.core.config import get_settings
from app.integrations.calendar import google
from app.integrations.calendar.base import CalendarError
from app.integrations.calendar.google import GoogleCalendarProvider

START = datetime(2026, 9, 22, 3, 30, tzinfo=UTC)
END = datetime(2026, 9, 22, 4, 30, tzinfo=UTC)
SECRET = "client-secret-value"
REFRESH = "1//refresh-token-value"


class Recorder:
    def __init__(self, handler) -> None:  # type: ignore[no-untyped-def]
        self.requests: list[httpx.Request] = []
        self._handler = handler

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.host == "oauth2.googleapis.com":
            return httpx.Response(200, json={"access_token": "ya29.token", "expires_in": 3600})
        return self._handler(request)

    def api_calls(self) -> list[httpx.Request]:
        return [r for r in self.requests if r.url.host == "www.googleapis.com"]


def provider(handler) -> tuple[GoogleCalendarProvider, Recorder]:  # type: ignore[no-untyped-def]
    recorder = Recorder(handler)
    http = httpx.AsyncClient(transport=httpx.MockTransport(recorder))
    return GoogleCalendarProvider(
        client_id="cid", client_secret=SECRET, refresh_token=REFRESH, http=http
    ), recorder


def events_response(items: list[dict], next_page: str | None = None) -> httpx.Response:  # type: ignore[type-arg]
    body: dict = {"items": items}  # type: ignore[type-arg]
    if next_page:
        body["nextPageToken"] = next_page
    return httpx.Response(200, json=body)


# ------------------------------------------------------------------ list_busy


async def test_list_busy_reads_events_and_skips_ones_that_do_not_block() -> None:
    items = [
        {
            "id": "e1",
            "start": {"dateTime": "2026-09-22T10:00:00+05:30"},
            "end": {"dateTime": "2026-09-22T11:00:00+05:30"},
        },
        {
            "id": "e2",
            "status": "cancelled",
            "start": {"dateTime": "2026-09-22T12:00:00Z"},
            "end": {"dateTime": "2026-09-22T13:00:00Z"},
        },
        {
            "id": "e3",
            "transparency": "transparent",
            "start": {"dateTime": "2026-09-22T12:00:00Z"},
            "end": {"dateTime": "2026-09-22T13:00:00Z"},
        },
        {
            "id": "e4",
            "attendees": [{"self": True, "responseStatus": "declined"}],
            "start": {"dateTime": "2026-09-22T12:00:00Z"},
            "end": {"dateTime": "2026-09-22T13:00:00Z"},
        },
        {
            "id": "e5",
            "start": {"date": "2026-09-23"},
            "end": {"date": "2026-09-24"},
        },  # all-day in the business zone
    ]
    p, rec = provider(lambda _r: events_response(items))
    busy = await p.list_busy(calendar_id="primary", start=START, end=END, tz="Asia/Kolkata")
    assert [b.event_id for b in busy] == ["e1", "e5"]
    assert busy[0].start == datetime(2026, 9, 22, 4, 30, tzinfo=UTC)
    # an all-day event blocks the whole LOCAL day (00:00 IST = 18:30Z the day before)
    assert busy[1].start == datetime(2026, 9, 22, 18, 30, tzinfo=UTC) and busy[1].end == datetime(
        2026, 9, 23, 18, 30, tzinfo=UTC
    )
    call = rec.api_calls()[0]
    assert call.url.path == "/calendar/v3/calendars/primary/events"
    assert (
        call.url.params["singleEvents"] == "true"
        and call.headers["Authorization"] == "Bearer ya29.token"
    )


async def test_list_busy_follows_pagination() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("pageToken") == "p2":
            return events_response(
                [
                    {
                        "id": "b",
                        "start": {"dateTime": "2026-09-22T05:00:00Z"},
                        "end": {"dateTime": "2026-09-22T06:00:00Z"},
                    }
                ]
            )
        return events_response(
            [
                {
                    "id": "a",
                    "start": {"dateTime": "2026-09-22T03:00:00Z"},
                    "end": {"dateTime": "2026-09-22T04:00:00Z"},
                }
            ],
            next_page="p2",
        )

    p, _ = provider(handler)
    assert [
        b.event_id for b in await p.list_busy(calendar_id="primary", start=START, end=END, tz="UTC")
    ] == ["a", "b"]


# ------------------------------------------------------------------ create / update / delete


async def test_create_event_sends_our_id_time_zone_and_details() -> None:
    p, rec = provider(
        lambda r: httpx.Response(200, json={"id": "abc123", "htmlLink": "https://cal/abc123"})
    )
    event = await p.create_event(
        calendar_id="primary",
        event_id="abc123",
        summary="AC repair - Priya",
        description="Phone: +1555",
        location="Indiranagar",
        start=START,
        end=END,
        timezone="Asia/Kolkata",
    )
    assert (event.id, event.html_link) == ("abc123", "https://cal/abc123")
    request = rec.api_calls()[0]
    body = json.loads(request.content)
    assert request.method == "POST" and request.url.path == "/calendar/v3/calendars/primary/events"
    assert (
        body["id"] == "abc123"
        and body["summary"] == "AC repair - Priya"
        and body["location"] == "Indiranagar"
    )
    assert body["start"] == {"dateTime": "2026-09-22T09:00:00+05:30", "timeZone": "Asia/Kolkata"}
    assert body["end"]["dateTime"] == "2026-09-22T10:00:00+05:30"


async def test_creating_an_event_that_already_exists_is_treated_as_success() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(
                409, json={"error": {"code": 409, "errors": [{"reason": "duplicate"}]}}
            )
        return httpx.Response(200, json={"id": "abc123", "htmlLink": "https://cal/abc123"})

    p, rec = provider(handler)
    event = await p.create_event(
        calendar_id="primary",
        event_id="abc123",
        summary="s",
        description="d",
        location=None,
        start=START,
        end=END,
        timezone="UTC",
    )
    assert event.id == "abc123" and [r.method for r in rec.api_calls()] == ["POST", "GET"]


async def test_update_event_patches_only_the_times() -> None:
    p, rec = provider(lambda r: httpx.Response(200, json={"id": "abc123"}))
    await p.update_event(
        calendar_id="primary", event_id="abc123", start=START, end=END, timezone="Asia/Kolkata"
    )
    request = rec.api_calls()[0]
    assert request.method == "PATCH" and request.url.path.endswith("/events/abc123")
    assert set(json.loads(request.content)) == {"start", "end"}


async def test_delete_event_treats_already_gone_as_success() -> None:
    for status in (204, 404, 410):
        p, _ = provider(lambda r, s=status: httpx.Response(s))
        await p.delete_event(calendar_id="primary", event_id="abc123")


# ------------------------------------------------------------------ errors and retries


@pytest.mark.parametrize(
    ("status", "body", "kind", "retryable"),
    [
        (403, {"error": {"errors": [{"reason": "rateLimitExceeded"}]}}, "rate_limited", True),
        (403, {"error": {"errors": [{"reason": "forbidden"}]}}, "forbidden", False),
        (404, {}, "not_found", False),
        (400, {}, "api_error", False),
    ],
)
async def test_http_errors_map_to_stable_kinds(
    status: int, body: dict, kind: str, retryable: bool
) -> None:  # type: ignore[type-arg]
    p, _ = provider(lambda r: httpx.Response(status, json=body))
    with pytest.raises(CalendarError) as exc:
        await p.update_event(
            calendar_id="primary", event_id="x", start=START, end=END, timezone="UTC"
        )
    assert (exc.value.kind, exc.value.retryable) == (kind, retryable)


async def test_server_errors_are_retried_once_then_reported() -> None:
    p, rec = provider(lambda r: httpx.Response(503))
    with pytest.raises(CalendarError) as exc:
        await p.list_busy(calendar_id="primary", start=START, end=END, tz="UTC")
    assert exc.value.kind == "api_error" and exc.value.retryable
    assert len(rec.api_calls()) == 2


async def test_a_transient_failure_followed_by_success_recovers() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(500) if calls["n"] == 1 else events_response([])

    p, _ = provider(handler)
    assert await p.list_busy(calendar_id="primary", start=START, end=END, tz="UTC") == []


async def test_timeouts_and_network_errors_are_retryable_calendar_errors() -> None:
    def timeout(_r: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    def refused(_r: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    for handler, kind in ((timeout, "timeout"), (refused, "connection")):
        p, _ = provider(handler)
        with pytest.raises(CalendarError) as exc:
            await p.create_event(
                calendar_id="primary",
                event_id="x",
                summary="s",
                description="d",
                location=None,
                start=START,
                end=END,
                timezone="UTC",
            )
        assert exc.value.kind == kind and exc.value.retryable


async def test_a_stale_access_token_is_refreshed_once() -> None:
    state = {"api": 0, "tokens": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        state["api"] += 1
        return httpx.Response(401) if state["api"] == 1 else events_response([])

    recorder = Recorder(handler)
    inner = recorder.__call__

    def counting(request: httpx.Request) -> httpx.Response:
        if request.url.host == "oauth2.googleapis.com":
            state["tokens"] += 1
        return inner(request)

    http = httpx.AsyncClient(transport=httpx.MockTransport(counting))
    p = GoogleCalendarProvider(
        client_id="cid", client_secret=SECRET, refresh_token=REFRESH, http=http
    )
    assert await p.list_busy(calendar_id="primary", start=START, end=END, tz="UTC") == []
    assert state["tokens"] == 2  # initial + forced refresh after the 401


async def test_revoked_access_is_reported_as_auth_revoked_without_leaking_secrets() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "invalid", "detail": f"{SECRET} {REFRESH}"})

    p, _ = provider(handler)
    with pytest.raises(CalendarError) as exc:
        await p.list_busy(calendar_id="primary", start=START, end=END, tz="UTC")
    assert exc.value.kind == "auth_revoked" and not exc.value.retryable
    assert SECRET not in str(exc.value) and REFRESH not in str(exc.value)


async def test_refresh_token_rejected_by_google_is_auth_revoked() -> None:
    http = httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda r: httpx.Response(400, json={"error": "invalid_grant"})
        )
    )
    p = GoogleCalendarProvider(
        client_id="cid", client_secret=SECRET, refresh_token=REFRESH, http=http
    )
    with pytest.raises(CalendarError) as exc:
        await p.list_busy(calendar_id="primary", start=START, end=END, tz="UTC")
    assert exc.value.kind == "auth_revoked"


async def test_the_refresh_request_carries_the_credentials_in_the_body_not_the_url() -> None:
    p, rec = provider(lambda r: events_response([]))
    await p.list_busy(calendar_id="primary", start=START, end=END, tz="UTC")
    token_request = next(r for r in rec.requests if r.url.host == "oauth2.googleapis.com")
    form = parse_qs(token_request.content.decode())
    assert form["grant_type"] == ["refresh_token"] and form["refresh_token"] == [REFRESH]
    assert SECRET not in str(token_request.url) and REFRESH not in str(token_request.url)


# ------------------------------------------------------------------ OAuth helpers


def test_authorization_url_requests_offline_access_and_least_privilege_scopes() -> None:
    url = google.build_auth_url(
        client_id="cid", redirect_uri="https://api.example/cb", state="STATE"
    )
    query = parse_qs(urlparse(url).query)
    assert urlparse(url).netloc == "accounts.google.com"
    assert (
        query["access_type"] == ["offline"]
        and query["prompt"] == ["consent"]
        and query["state"] == ["STATE"]
    )
    scopes = query["scope"][0].split()
    assert "https://www.googleapis.com/auth/calendar.events" in scopes
    assert (
        "https://www.googleapis.com/auth/calendar" not in scopes
    )  # not the broad full-access scope


async def test_code_exchange_returns_refresh_token_and_email() -> None:
    import base64

    claims = (
        base64.urlsafe_b64encode(json.dumps({"email": "owner@shop.example"}).encode())
        .decode()
        .rstrip("=")
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"refresh_token": REFRESH, "id_token": f"x.{claims}.y"})

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    assert await google.exchange_code(
        code="c", client_id="cid", client_secret=SECRET, redirect_uri="r", http=http
    ) == (REFRESH, "owner@shop.example")


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(400, json={"error": "invalid_grant"}),
        httpx.Response(200, json={"access_token": "only"}),
    ],
)
async def test_code_exchange_failures(response: httpx.Response) -> None:
    http = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: response))
    with pytest.raises(CalendarError):
        await google.exchange_code(
            code="c", client_id="cid", client_secret=SECRET, redirect_uri="r", http=http
        )


# ------------------------------------------------------------------ encryption


def test_tokens_are_encrypted_at_rest_and_round_trip() -> None:
    cipher = crypto.encrypt_text(REFRESH)
    assert REFRESH not in cipher and crypto.decrypt_text(cipher) == REFRESH
    assert crypto.encrypt_text(REFRESH) != cipher  # fresh IV every time


def test_tampered_or_foreign_ciphertext_is_rejected() -> None:
    cipher = crypto.encrypt_text("secret")
    with pytest.raises(crypto.CryptoError):
        crypto.decrypt_text(cipher[:-4] + "AAAA")
    other = Fernet(Fernet.generate_key()).encrypt(b"secret").decode()
    with pytest.raises(crypto.CryptoError):
        crypto.decrypt_text(other)


def test_sealed_state_is_tamper_proof_and_expires() -> None:
    sealed = crypto.seal({"b": "biz-1"})
    assert crypto.unseal(sealed, ttl_seconds=60) == {"b": "biz-1"}
    with pytest.raises(crypto.CryptoError):
        crypto.unseal(sealed[:-3] + "xyz", ttl_seconds=60)
    with pytest.raises(crypto.CryptoError):
        crypto.unseal(sealed, ttl_seconds=-1)  # already expired


def test_missing_encryption_key_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "encryption_key", None)
    with pytest.raises(crypto.EncryptionNotConfigured):
        crypto.encrypt_text("x")
