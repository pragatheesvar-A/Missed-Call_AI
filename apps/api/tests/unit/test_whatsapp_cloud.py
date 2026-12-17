"""The WhatsApp Cloud API adapter, tested against a mocked HTTP transport (no network, no account)."""

import json

import httpx
import pytest

from app.core.config import Settings
from app.integrations.messaging import whatsapp_cloud as wa
from app.integrations.messaging.base import MessagingError
from tests.whatsapp_helpers import (
    ACCESS_TOKEN,
    APP_SECRET,
    PHONE_NUMBER_ID,
    inbound_payload,
    status_payload,
)

TO = "+919876543210"


def provider(handler, **kwargs):  # type: ignore[no-untyped-def]
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return wa.WhatsAppCloudProvider(
        access_token=ACCESS_TOKEN,
        api_version="v25.0",
        api_base="https://graph.facebook.com",
        timeout=5,
        http=http,
        **kwargs,
    )


# ------------------------------------------------------------------------------ sending


async def test_text_send_uses_the_documented_endpoint_headers_and_body() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "messaging_product": "whatsapp",
                "contacts": [{"input": TO, "wa_id": "919876543210"}],
                "messages": [{"id": "wamid.ABC"}],
            },
        )

    result = await provider(handler).send_text(sender_id=PHONE_NUMBER_ID, to=TO, body="Hello there")
    assert result.provider_message_id == "wamid.ABC"
    assert seen["url"] == f"https://graph.facebook.com/v25.0/{PHONE_NUMBER_ID}/messages"
    assert seen["auth"] == f"Bearer {ACCESS_TOKEN}"
    assert seen["body"] == {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": TO,
        "type": "text",
        "text": {"preview_url": False, "body": "Hello there"},
    }


async def test_template_send_payload_shape() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"messages": [{"id": "wamid.T1"}]})

    await provider(handler).send_template(
        sender_id=PHONE_NUMBER_ID,
        to=TO,
        name="missed_call_v1",
        language="en",
        body_params=["CoolAir"],
    )
    body = seen["body"]
    assert isinstance(body, dict)
    assert body["type"] == "template"
    assert body["template"] == {
        "name": "missed_call_v1",
        "language": {"code": "en"},
        "components": [{"type": "body", "parameters": [{"type": "text", "text": "CoolAir"}]}],
    }


async def test_template_without_parameters_has_no_components() -> None:
    body = wa.template_payload(TO, "hello", "en", [])
    assert "components" not in body["template"]


@pytest.mark.parametrize(
    ("status", "body", "kind", "retryable"),
    [
        (400, {"error": {"code": 190, "message": "Access Token Expired"}}, "auth", True),
        (429, {"error": {"code": 130429}}, "rate_limited", True),
        (400, {"error": {"code": 80007}}, "rate_limited", True),
        (400, {"error": {"code": 131056}}, "rate_limited", True),
        (400, {"error": {"code": 4}}, "rate_limited", True),
        (500, {"error": {"code": 2}}, "transient", True),
        (400, {"error": {"code": 131047}}, "window_closed", False),
        (400, {"error": {"code": 131026}}, "invalid_recipient", False),
        (400, {"error": {"code": 132001}}, "template", False),
        (400, {"error": {"code": 132000}}, "template", False),
        (400, {"error": {"code": 132012}}, "template", False),
        (400, {"error": {"code": 131050}}, "policy", False),
        (400, {"error": {"code": 368}}, "policy", False),
        (400, {"error": {"code": 100}}, "invalid_request", False),
        (503, None, "transient", True),  # HTTP-level fallbacks when there is no usable body
        (429, None, "rate_limited", True),
        (401, None, "auth", True),
        (404, {"error": {"code": "not-an-int"}}, "unknown", False),
    ],
)
async def test_error_codes_are_classified_from_metas_reference(
    status, body, kind, retryable
) -> None:  # type: ignore[no-untyped-def]
    def handler(request: httpx.Request) -> httpx.Response:
        return (
            httpx.Response(status, json=body)
            if body is not None
            else httpx.Response(status, text="<html>")
        )

    with pytest.raises(MessagingError) as caught:
        await provider(handler).send_text(sender_id=PHONE_NUMBER_ID, to=TO, body="x")
    assert caught.value.kind == kind
    assert caught.value.retryable is retryable


async def test_retry_after_header_is_honoured_and_capped() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": {"code": 130429}}, headers={"Retry-After": "90"})

    with pytest.raises(MessagingError) as caught:
        await provider(handler).send_text(sender_id=PHONE_NUMBER_ID, to=TO, body="x")
    assert caught.value.retry_after == 90.0

    def huge(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "999999"})

    with pytest.raises(MessagingError) as capped:
        await provider(huge).send_text(sender_id=PHONE_NUMBER_ID, to=TO, body="x")
    assert capped.value.retry_after == 3600.0


async def test_errors_never_contain_message_text_phone_numbers_or_tokens() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={
                "error": {
                    "code": 131026,
                    "message": "Message undeliverable",
                    "error_data": {"details": "Recipient +919876543210 said: secret words"},
                }
            },
        )

    with pytest.raises(MessagingError) as caught:
        await provider(handler).send_text(sender_id=PHONE_NUMBER_ID, to=TO, body="secret words")
    text = str(caught.value)
    assert "919876543210" not in text and "secret words" not in text and ACCESS_TOKEN not in text


async def test_network_failures_are_transient_and_do_not_leak_the_url() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout(
            "timed out talking to https://graph.facebook.com/v25.0/109876543210987/messages"
        )

    with pytest.raises(MessagingError) as caught:
        await provider(handler).send_text(sender_id=PHONE_NUMBER_ID, to=TO, body="x")
    assert caught.value.kind == "transient" and caught.value.retryable
    assert "graph.facebook.com" not in str(caught.value) and PHONE_NUMBER_ID not in str(
        caught.value
    )


async def test_a_success_without_a_message_id_is_not_treated_as_sent() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"messaging_product": "whatsapp", "messages": []})

    with pytest.raises(MessagingError) as caught:
        await provider(handler).send_text(sender_id=PHONE_NUMBER_ID, to=TO, body="x")
    assert caught.value.kind == "unknown" and not caught.value.retryable


# --------------------------------------------------------------------- signatures


def test_signature_round_trip_and_rejections() -> None:
    body = b'{"object":"whatsapp_business_account"}'
    header = wa.sign(APP_SECRET, body)
    assert header.startswith("sha256=")
    assert wa.verify_signature(APP_SECRET, body, header)
    assert wa.verify_signature(
        APP_SECRET, body, header.upper().replace("SHA256=", "sha256=")
    )  # hex case
    assert not wa.verify_signature(APP_SECRET, body + b" ", header)  # body changed
    assert not wa.verify_signature("another-secret", body, header)
    assert not wa.verify_signature(APP_SECRET, body, None)
    assert not wa.verify_signature(APP_SECRET, body, "")
    assert not wa.verify_signature(
        APP_SECRET, body, header.removeprefix("sha256=")
    )  # prefix missing
    assert not wa.verify_signature(APP_SECRET, body, "sha1=" + header[7:])
    assert not wa.verify_signature(APP_SECRET, body, "sha256=")


def test_signature_is_over_the_raw_bytes_including_unicode() -> None:
    body = json.dumps({"text": "नमस्ते, AC ठीक नहीं है"}, ensure_ascii=False).encode()
    assert wa.verify_signature(APP_SECRET, body, wa.sign(APP_SECRET, body))


# ------------------------------------------------------------------------- parsing


def test_parse_inbound_text_message() -> None:
    parsed = wa.parse_webhook(inbound_payload("नमस्ते", message_id="wamid.X1"))
    assert len(parsed.messages) == 1 and not parsed.statuses
    m = parsed.messages[0]
    assert (m.id, m.from_wa_id, m.type, m.text, m.phone_number_id) == (
        "wamid.X1",
        "919876543210",
        "text",
        "नमस्ते",
        PHONE_NUMBER_ID,
    )


def test_parse_status_with_error() -> None:
    parsed = wa.parse_webhook(
        status_payload("wamid.S1", "failed", error_code=131047, timestamp=1_780_000_000)
    )
    s = parsed.statuses[0]
    assert (s.id, s.status, s.timestamp, s.error_code) == (
        "wamid.S1",
        "failed",
        1_780_000_000,
        131047,
    )


@pytest.mark.parametrize(
    "bad", [None, [], "x", 5, {}, {"object": "page"}, {"object": "whatsapp_business_account"}]
)
def test_parse_ignores_payloads_that_are_not_whatsapp_messages(bad) -> None:  # type: ignore[no-untyped-def]
    parsed = wa.parse_webhook(bad)
    assert not parsed.messages and not parsed.statuses


def test_parse_skips_malformed_items_but_keeps_good_ones() -> None:
    good = inbound_payload("hi", message_id="wamid.GOOD")
    value = good["entry"][0]["changes"][0]["value"]
    value["messages"] = [
        "not-a-dict",
        {"id": "wamid.NOFROM", "type": "text", "timestamp": "1"},
        {
            "id": "wamid.BADFROM",
            "from": "abc",
            "type": "text",
            "timestamp": "1",
            "text": {"body": "x"},
        },
        {"id": "wamid.BADTS", "from": "919876543210", "type": "text", "timestamp": "soon"},
        *value["messages"],
    ]
    value["statuses"] = [{"id": "s", "status": "exploded", "timestamp": "1"}, 7]
    parsed = wa.parse_webhook(good)
    assert [m.id for m in parsed.messages] == ["wamid.GOOD"]
    assert parsed.statuses == []


def test_parse_only_reads_the_messages_field() -> None:
    payload = inbound_payload("hi")
    payload["entry"][0]["changes"][0]["field"] = "account_update"
    assert not wa.parse_webhook(payload).messages


def test_parse_non_text_types_carry_no_text() -> None:
    payload = inbound_payload(
        None, kind="image", extra={"image": {"id": "media-1", "mime_type": "image/jpeg"}}
    )
    m = wa.parse_webhook(payload).messages[0]
    assert m.type == "image" and m.text is None


def test_parse_requires_a_numeric_phone_number_id() -> None:
    assert not wa.parse_webhook(inbound_payload("hi", phone_number_id="../etc")).messages


# ------------------------------------------------------------------------- settings


def _settings(**over):  # type: ignore[no-untyped-def]
    base = {
        "_env_file": None,
        "database_url": "postgresql://u:p@h/d",
        "supabase_jwt_secret": "x" * 32,
    }
    base.update(over)
    return Settings(**base)


def test_production_whatsapp_needs_every_credential() -> None:
    with pytest.raises(ValueError, match="WHATSAPP_ACCESS_TOKEN"):
        _settings(app_env="production", messaging_provider="whatsapp_cloud")
    ok = _settings(
        app_env="production",
        messaging_provider="whatsapp_cloud",
        whatsapp_access_token="t",
        whatsapp_app_secret="s",
        whatsapp_verify_token="v",
    )
    assert ok.whatsapp_configured


def test_production_requires_https_api_base() -> None:
    with pytest.raises(ValueError, match="https"):
        _settings(
            app_env="production",
            messaging_provider="whatsapp_cloud",
            whatsapp_access_token="t",
            whatsapp_app_secret="s",
            whatsapp_verify_token="v",
            whatsapp_api_base="http://localhost:8020",
        )


@pytest.mark.parametrize("version", ["25.0", "v25", "v25.0.1", "latest", ""])
def test_api_version_must_look_like_vNN_N(version: str) -> None:
    with pytest.raises(ValueError, match="WHATSAPP_API_VERSION"):
        _settings(whatsapp_api_version=version)


def test_blank_credentials_count_as_unset_and_simulated_is_the_default() -> None:
    s = _settings(whatsapp_access_token="  ", whatsapp_app_secret="")
    assert s.messaging_provider == "simulated"
    assert s.whatsapp_access_token is None and not s.whatsapp_configured
