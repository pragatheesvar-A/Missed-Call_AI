"""The Exotel adapter: authentication, reading the documented payload shapes, and the optional
check against Exotel's Call Details API (mocked HTTP; no network, no account)."""

import httpx
import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.integrations.telephony import exotel
from app.integrations.telephony.base import (
    CallStatus,
    VerificationError,
    WebhookAuthError,
    WebhookParseError,
    WebhookRequest,
)

TOKEN = "exotel-unit-token-not-a-real-credential"


def settings(**over) -> Settings:  # type: ignore[no-untyped-def]
    base = {
        "_env_file": None,
        "database_url": "postgresql://u:p@h/d",
        "supabase_jwt_secret": "x" * 32,
        "exotel_webhook_token": TOKEN,
    }
    base.update(over)
    return Settings(**base)


def req(query=None, form=None, json_body=None, ip="203.0.113.7", method="POST") -> WebhookRequest:  # type: ignore[no-untyped-def]
    return WebhookRequest(
        method=method,
        headers={},
        query={"token": TOKEN, **(query or {})},
        form=form or {},
        json_body=json_body,
        client_ip=ip,
    )


# ----------------------------------------------------------------------- authentication


def test_the_right_token_authenticates() -> None:
    exotel.ExotelProvider(settings()).authenticate(req())


@pytest.mark.parametrize("token", [None, "", "wrong", TOKEN + "x", TOKEN[:-1], TOKEN.upper()])
def test_a_missing_or_wrong_token_is_rejected(token) -> None:  # type: ignore[no-untyped-def]
    request = req()
    request.query = {} if token is None else {"token": token}  # type: ignore[assignment]
    with pytest.raises(WebhookAuthError) as caught:
        exotel.ExotelProvider(settings()).authenticate(request)
    assert caught.value.reason == "bad_token"


def test_the_previous_token_still_works_during_rotation() -> None:
    s = settings(exotel_webhook_token_previous="old-rotated-token-still-accepted")
    provider = exotel.ExotelProvider(s)
    provider.authenticate(req())
    provider.authenticate(req(query={"token": "old-rotated-token-still-accepted"}))
    with pytest.raises(WebhookAuthError):
        provider.authenticate(req(query={"token": "some-third-token"}))


def test_without_a_configured_token_nothing_authenticates_not_even_an_empty_one() -> None:
    provider = exotel.ExotelProvider(settings(exotel_webhook_token=""))
    assert not provider.is_configured()
    request = req()
    request.query = {"token": ""}  # type: ignore[assignment]
    with pytest.raises(WebhookAuthError):
        provider.authenticate(request)


def test_the_ip_allowlist_is_enforced_on_top_of_the_token() -> None:
    provider = exotel.ExotelProvider(settings(exotel_allowed_ips="203.0.113.0/24, 198.51.100.9"))
    provider.authenticate(req(ip="203.0.113.200"))
    provider.authenticate(req(ip="198.51.100.9"))
    for bad in ("203.0.114.1", "198.51.100.10", "10.0.0.1"):
        with pytest.raises(WebhookAuthError) as caught:
            provider.authenticate(req(ip=bad))
        assert caught.value.reason == "ip_not_allowed"
    for unusable in (None, "", "not-an-ip"):
        with pytest.raises(WebhookAuthError) as caught:
            provider.authenticate(req(ip=unusable))
        assert caught.value.reason == "no_client_ip"


def test_a_valid_ip_does_not_replace_the_token() -> None:
    provider = exotel.ExotelProvider(settings(exotel_allowed_ips="203.0.113.0/24"))
    request = req(ip="203.0.113.5")
    request.query = {}  # type: ignore[assignment]
    with pytest.raises(WebhookAuthError):
        provider.authenticate(request)


def test_ipv6_allowlist_entries_work() -> None:
    provider = exotel.ExotelProvider(settings(exotel_allowed_ips="2001:db8::/32"))
    provider.authenticate(req(ip="2001:db8::1234"))
    with pytest.raises(WebhookAuthError):
        provider.authenticate(req(ip="2001:db9::1"))


# --------------------------------------------------------------------------- parsing


def parse(**kwargs):  # type: ignore[no-untyped-def]
    return exotel.ExotelProvider(settings()).parse(req(**kwargs))


def test_the_documented_missed_call_webhook_is_read_as_an_inbound_missed_call() -> None:
    # Exactly the fields Exotel documents for its Missed Call feature.
    (event,) = parse(
        form={
            "CallSid": "abc123",
            "From": "+919876543210",
            "To": "+918047000000",
            "Status": "missed-call",
            "DateCreated": "2026-09-20 10:00:00",
        }
    )
    assert (event.provider, event.call_id, event.event_id) == (
        "exotel",
        "abc123",
        "abc123:missed-call",
    )
    assert event.status is CallStatus.MISSED and event.is_missed and event.direction == "inbound"
    assert (event.caller, event.called, event.raw_status) == (
        "+919876543210",
        "+918047000000",
        "missed-call",
    )


def test_passthru_style_parameters_are_understood() -> None:
    (event,) = parse(
        form={
            "CallSid": "sid-9",
            "CallFrom": "09876543210",
            "CallTo": "08047000000",
            "Direction": "incoming",
            "CallStatus": "no-answer",
            "DialCallDuration": "0",
            "CurrentTime": "2026-09-20 10:00:00",
        }
    )
    assert event.status is CallStatus.NO_ANSWER and event.is_missed
    assert event.direction == "inbound" and event.duration_seconds == 0
    assert (event.caller, event.called) == ("09876543210", "08047000000")  # raw: normalised later


@pytest.mark.parametrize(
    ("word", "status", "missed"),
    [
        ("missed-call", CallStatus.MISSED, True),
        ("no-answer", CallStatus.NO_ANSWER, True),
        ("busy", CallStatus.BUSY, True),
        ("completed", CallStatus.COMPLETED, False),
        ("failed", CallStatus.FAILED, False),
        ("NO-ANSWER", CallStatus.NO_ANSWER, True),  # case-insensitive
    ],
)
def test_documented_status_words(word, status, missed) -> None:  # type: ignore[no-untyped-def]
    (event,) = parse(
        form={
            "CallSid": "s1",
            "From": "+919876543210",
            "To": "+918047000000",
            "Status": word,
            "Direction": "inbound",
        }
    )
    assert event.status is status and event.is_missed is missed


@pytest.mark.parametrize(
    "word", ["client-hangup", "canceled", "in-progress", "ringing", "weird", "", "queued"]
)
def test_undocumented_status_words_are_never_treated_as_missed(word: str) -> None:
    (event,) = parse(
        form={
            "CallSid": "s1",
            "From": "+919876543210",
            "To": "+918047000000",
            "CallStatus": word,
            "Direction": "incoming",
        }
    )
    assert event.status is CallStatus.UNKNOWN and not event.is_missed


def test_call_type_alone_never_decides_anything() -> None:
    # "client-hangup" appears in Exotel examples but its meaning is not documented.
    (event,) = parse(
        form={
            "CallSid": "s1",
            "From": "+919876543210",
            "To": "+91804",
            "CallType": "client-hangup",
            "Direction": "incoming",
        }
    )
    assert event.status is CallStatus.UNKNOWN


@pytest.mark.parametrize(
    ("direction", "expected"),
    [
        ("incoming", "inbound"),
        ("inbound", "inbound"),
        ("Inbound", "inbound"),
        ("outgoing", "outbound"),
        ("outbound-api", "outbound"),
        ("outbound-dial", "outbound"),
        ("sideways", "unknown"),
    ],
)
def test_direction_words(direction: str, expected: str) -> None:
    (event,) = parse(form={"CallSid": "s1", "Status": "no-answer", "Direction": direction})
    assert event.direction == expected


def test_a_missed_call_without_direction_is_inbound_but_other_statuses_are_not_guessed() -> None:
    assert parse(form={"CallSid": "s1", "Status": "missed-call"})[0].direction == "inbound"
    assert parse(form={"CallSid": "s1", "Status": "no-answer"})[0].direction == "unknown"


def test_a_redelivered_callback_has_the_same_event_id_and_a_new_status_has_a_new_one() -> None:
    a = parse(form={"CallSid": "s1", "Status": "missed-call"})[0]
    b = parse(form={"CallSid": "s1", "Status": "missed-call"})[0]
    c = parse(form={"CallSid": "s1", "Status": "completed"})[0]
    assert a.event_id == b.event_id != c.event_id and a.call_id == c.call_id


def test_query_string_and_json_bodies_are_accepted_and_the_token_is_not_treated_as_data() -> None:
    (from_query,) = parse(
        query={"CallSid": "q1", "From": "+919876543210", "To": "+91804", "Status": "missed-call"},
        method="GET",
    )
    assert from_query.call_id == "q1" and from_query.caller == "+919876543210"
    (from_json,) = parse(
        json_body={
            "CallSid": "j1",
            "From": "+919876543210",
            "To": "+91804",
            "Status": "busy",
            "Direction": "incoming",
        }
    )
    assert from_json.status is CallStatus.BUSY
    assert TOKEN not in repr(from_query) and TOKEN not in repr(from_json)


@pytest.mark.parametrize("sid", [None, "", "  ", "has space", "semi;colon", "x" * 129, "../etc"])
def test_a_missing_or_malformed_call_sid_is_a_parse_error(sid) -> None:  # type: ignore[no-untyped-def]
    form = {"Status": "missed-call", "From": "+919876543210"}
    if sid is not None:
        form["CallSid"] = sid
    with pytest.raises(WebhookParseError):
        parse(form=form)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("17", 17), ("0", 0), ("abc", None), ("-5", None), ("", None), ("999999999", 86400)],
)
def test_duration_is_parsed_defensively(raw: str, expected: int | None) -> None:
    (event,) = parse(form={"CallSid": "s1", "Status": "completed", "DialCallDuration": raw})
    assert event.duration_seconds == expected


# -------------------------------------------------------------- Call Details verification


CALL_OK = {
    "Call": {
        "Sid": "abc123",
        "From": "09876543210",
        "To": "08047000000",
        "Status": "completed",
        "Direction": "inbound",
        "Duration": "0",
    }
}


def verifier(handler, **over):  # type: ignore[no-untyped-def]
    s = settings(
        exotel_verify_with_api=True,
        exotel_api_key="key",
        exotel_api_token="secret-token",
        exotel_account_sid="acme1",
        exotel_api_subdomain="api.in.exotel.com",
        **over,
    )
    return exotel.ExotelProvider(s, httpx.AsyncClient(transport=httpx.MockTransport(handler)))


async def event_for(provider: exotel.ExotelProvider, call_id="abc123"):  # type: ignore[no-untyped-def]
    return provider.parse(
        req(
            form={
                "CallSid": call_id,
                "From": "+919876543210",
                "To": "+918047000000",
                "Status": "missed-call",
            }
        )
    )[0]


async def test_verification_is_a_noop_unless_enabled() -> None:
    provider = exotel.ExotelProvider(settings())  # no HTTP client: any request would fail loudly
    await provider.verify(await event_for(provider))


async def test_verification_asks_exotel_about_the_call_with_basic_auth() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"], seen["auth"] = str(request.url), request.headers["authorization"]
        return httpx.Response(200, json=CALL_OK)

    provider = verifier(handler)
    await provider.verify(await event_for(provider))
    assert seen["url"] == "https://api.in.exotel.com/v1/Accounts/acme1/Calls/abc123.json"
    import base64

    assert seen["auth"] == "Basic " + base64.b64encode(b"key:secret-token").decode()


@pytest.mark.parametrize(
    ("status", "body", "reason", "transient"),
    [
        (404, None, "call_not_found", False),
        (401, None, "api_credentials_rejected", True),
        (403, None, "api_credentials_rejected", True),
        (429, None, "api_unavailable_429", True),
        (500, None, "api_unavailable_500", True),
        (503, None, "api_unavailable_503", True),
        (400, None, "api_status_400", False),
        (200, {"Call": {"Sid": "someone-else"}}, "call_mismatch", False),
        (200, {"unexpected": True}, "call_mismatch", False),
        (200, ["not", "a", "dict"], "call_mismatch", False),
        (
            200,
            {"Call": {"Sid": "abc123", "From": "+919000000000", "To": "08047000000"}},
            "call_mismatch",
            False,
        ),  # different caller
        (
            200,
            {"Call": {"Sid": "abc123", "From": "09876543210", "To": "+919111111111"}},
            "call_mismatch",
            False,
        ),  # different number dialled
    ],
)
async def test_verification_failures_are_classified(status, body, reason, transient) -> None:  # type: ignore[no-untyped-def]
    def handler(request: httpx.Request) -> httpx.Response:
        return (
            httpx.Response(status, json=body)
            if body is not None
            else httpx.Response(status, text="x")
        )

    provider = verifier(handler)
    with pytest.raises(VerificationError) as caught:
        await provider.verify(await event_for(provider))
    assert (caught.value.reason, caught.value.transient) == (reason, transient)


async def test_verification_tolerates_number_format_differences_between_callback_and_api() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=CALL_OK)  # 09876543210 vs +919876543210

    provider = verifier(handler)
    await provider.verify(await event_for(provider))


async def test_verification_network_errors_are_transient_and_leak_nothing() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timed out reaching https://key:secret-token@api.in.exotel.com/")

    provider = verifier(handler)
    with pytest.raises(VerificationError) as caught:
        await provider.verify(await event_for(provider))
    assert caught.value.transient and "secret-token" not in str(caught.value)


# ------------------------------------------------------------------- configuration checks


def test_verify_with_api_requires_api_credentials() -> None:
    with pytest.raises(ValueError, match="EXOTEL_VERIFY_WITH_API"):
        settings(exotel_verify_with_api=True)


@pytest.mark.parametrize("bad", ["not an ip", "300.1.1.1", "1.2.3.4/99", "1.2.3.4;rm"])
def test_the_ip_allowlist_must_contain_valid_addresses(bad: str) -> None:
    with pytest.raises(ValueError, match="EXOTEL_ALLOWED_IPS"):
        settings(exotel_allowed_ips=bad)


@pytest.mark.parametrize("bad", ["", "a b", "evil.com/../x", "api.exotel.com;x"])
def test_the_api_subdomain_must_look_like_a_host(bad: str) -> None:
    with pytest.raises(ValueError):
        settings(exotel_api_subdomain=bad)


def test_production_rules() -> None:
    with pytest.raises(ValueError, match="at least 24"):
        settings(app_env="production", exotel_webhook_token="short")
    with pytest.raises(ValueError, match="TELEPHONY_MOCK_SECRET"):
        settings(app_env="production", telephony_mock_secret="anything")
    with pytest.raises(ValueError, match="exotel.com"):
        settings(
            app_env="production",
            exotel_verify_with_api=True,
            exotel_api_key="k",
            exotel_api_token="t",
            exotel_account_sid="s",
            exotel_api_subdomain="attacker.example",
        )
    ok = settings(app_env="production", exotel_webhook_token="x" * 32)
    assert ok.exotel_configured and isinstance(ok.exotel_webhook_token, SecretStr)


def test_blank_credentials_count_as_unset() -> None:
    s = settings(exotel_webhook_token="  ", exotel_api_key="", exotel_api_token=" ")
    assert not s.exotel_configured and s.exotel_api_key is None and s.exotel_api_token is None
