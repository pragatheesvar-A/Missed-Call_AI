"""The VoiceProvider abstraction and its deterministic mock adapter (Phase B).

No real voice vendor exists yet: these tests only prove that the contract in
app.integrations.voice.base and the mock implementation in app.integrations.voice.mock behave
correctly on their own, the way test_google_calendar.py exercises the calendar adapter and
telephony's own tests exercise MockTelephonyProvider. Nothing here touches the database, the AI
engine, leads, conversations or appointments - those are later phases.
"""

import pytest

from app.core.config import Settings
from app.integrations.voice.base import (
    VoiceCallStatus,
    VoiceEventType,
    VoiceProviderError,
    WebhookAuthError,
    WebhookParseError,
    WebhookRequest,
)
from app.integrations.voice.factory import build_provider
from app.integrations.voice.mock import MOCK_ENCODING, MockVoiceProvider

SECRET = "voice-test-secret-not-a-real-credential"  # noqa: S105


def make_settings(**kw: object) -> Settings:
    base: dict[str, object] = {
        "database_url": "postgresql://u:p@localhost/db",
        "supabase_jwt_secret": "x" * 32,
        "voice_mock_secret": SECRET,
    }
    return Settings(_env_file=None, **{**base, **kw})  # type: ignore[arg-type]


def req(
    body: object,
    *,
    secret: str | None = SECRET,
    headers: dict[str, str] | None = None,
) -> WebhookRequest:
    h = dict(headers or {})
    if secret is not None:
        h["x-mock-secret"] = secret
    return WebhookRequest(method="POST", headers=h, query={}, json_body=body)


# ------------------------------------------------------------------ factory / provider creation


def test_factory_builds_the_mock_provider_by_name() -> None:
    provider = build_provider("mock", make_settings())
    assert provider is not None
    assert provider.name == "mock"
    assert provider.allows_get is False


def test_factory_returns_none_for_an_unknown_provider_name() -> None:
    assert build_provider("some-future-vendor", make_settings()) is None


def test_is_configured_requires_the_mock_secret() -> None:
    assert MockVoiceProvider(make_settings()).is_configured() is True
    assert MockVoiceProvider(make_settings(voice_mock_secret=None)).is_configured() is False


def test_is_configured_is_false_in_production_even_with_a_secret() -> None:
    settings = make_settings(app_env="production")
    assert MockVoiceProvider(settings).is_configured() is False


# ------------------------------------------------------------------------- authenticate


def test_authenticate_accepts_the_correct_secret() -> None:
    provider = MockVoiceProvider(make_settings())
    provider.authenticate(req({"call_id": "c1", "status": "ringing"}))  # does not raise


def test_authenticate_rejects_a_wrong_secret() -> None:
    provider = MockVoiceProvider(make_settings())
    with pytest.raises(WebhookAuthError):
        provider.authenticate(req({"call_id": "c1"}, secret="wrong"))


def test_authenticate_rejects_a_missing_header() -> None:
    provider = MockVoiceProvider(make_settings())
    with pytest.raises(WebhookAuthError):
        provider.authenticate(req({"call_id": "c1"}, secret=None))


def test_authenticate_rejects_everything_when_not_configured() -> None:
    provider = MockVoiceProvider(make_settings(voice_mock_secret=None))
    with pytest.raises(WebhookAuthError):
        provider.authenticate(req({"call_id": "c1"}))


# ------------------------------------------------------------------------------- parse: valid


def test_parse_infers_call_started_from_ringing_status() -> None:
    [event] = MockVoiceProvider(make_settings()).parse(
        req({"call_id": "c1", "from": "+919876543210", "to": "+918041234567", "status": "ringing"})
    )
    assert event.event_type is VoiceEventType.CALL_STARTED
    assert event.status is VoiceCallStatus.RINGING
    assert event.call_id == "c1"
    assert event.direction == "inbound"  # the default when not supplied
    assert event.is_terminal is False


def test_parse_reads_an_explicit_speech_event_with_text() -> None:
    [event] = MockVoiceProvider(make_settings()).parse(
        req(
            {
                "call_id": "c1",
                "status": "in_progress",
                "event_type": "speech",
                "speech_text": "My AC isn't cooling",
            }
        )
    )
    assert event.event_type is VoiceEventType.SPEECH
    assert event.speech_text == "My AC isn't cooling"


def test_parse_infers_call_ended_from_a_terminal_status() -> None:
    [event] = MockVoiceProvider(make_settings()).parse(
        req({"call_id": "c1", "status": "completed", "duration": 42})
    )
    assert event.event_type is VoiceEventType.CALL_ENDED
    assert event.is_terminal is True
    assert event.duration_seconds == 42


def test_parse_accepts_a_batch_of_events() -> None:
    events = MockVoiceProvider(make_settings()).parse(
        req(
            [
                {"call_id": "c1", "status": "ringing"},
                {"call_id": "c1", "status": "completed"},
            ]
        )
    )
    assert [e.status for e in events] == [VoiceCallStatus.RINGING, VoiceCallStatus.COMPLETED]


def test_parse_falls_back_to_unknown_status_for_an_unrecognised_word() -> None:
    [event] = MockVoiceProvider(make_settings()).parse(
        req({"call_id": "c1", "status": "some-vendor-specific-word"})
    )
    assert event.status is VoiceCallStatus.UNKNOWN
    assert event.raw_status == "some-vendor-specific-word"
    assert event.is_terminal is False  # an unrecognised status is never treated as a real outcome


# ----------------------------------------------------------------------------- parse: invalid


def test_parse_rejects_a_missing_call_id() -> None:
    with pytest.raises(WebhookParseError):
        MockVoiceProvider(make_settings()).parse(req({"status": "ringing"}))


def test_parse_rejects_a_non_object_item() -> None:
    with pytest.raises(WebhookParseError):
        MockVoiceProvider(make_settings()).parse(req(["not-a-dict"]))


def test_parse_rejects_a_speech_event_with_no_text() -> None:
    with pytest.raises(WebhookParseError):
        MockVoiceProvider(make_settings()).parse(
            req({"call_id": "c1", "status": "in_progress", "event_type": "speech"})
        )


def test_parse_rejects_an_unknown_event_type() -> None:
    with pytest.raises(WebhookParseError):
        MockVoiceProvider(make_settings()).parse(
            req({"call_id": "c1", "status": "ringing", "event_type": "not-a-real-type"})
        )


# --------------------------------------------------------------------------- speech_to_text


async def test_speech_to_text_decodes_the_mock_audio_deterministically() -> None:
    provider = MockVoiceProvider(make_settings())
    result = await provider.speech_to_text(
        b"My AC isn't cooling", encoding=MOCK_ENCODING, language="en"
    )
    assert result.text == "My AC isn't cooling"
    assert result.confidence == 1.0
    assert result.language == "en"


async def test_speech_to_text_rejects_an_unsupported_encoding() -> None:
    provider = MockVoiceProvider(make_settings())
    with pytest.raises(VoiceProviderError) as exc:
        await provider.speech_to_text(b"\x00\x01", encoding="audio/wav;rate=8000")
    assert exc.value.kind == "invalid_request"
    assert exc.value.retryable is False


async def test_speech_to_text_rejects_empty_audio() -> None:
    provider = MockVoiceProvider(make_settings())
    with pytest.raises(VoiceProviderError):
        await provider.speech_to_text(b"   ", encoding=MOCK_ENCODING)


async def test_speech_to_text_raises_the_error_a_test_installs() -> None:
    provider = MockVoiceProvider(make_settings())
    provider.stt_error = VoiceProviderError("provider is down", kind="transient")
    with pytest.raises(VoiceProviderError) as exc:
        await provider.speech_to_text(b"hello", encoding=MOCK_ENCODING)
    assert exc.value.retryable is True


# --------------------------------------------------------------------------- text_to_speech


async def test_text_to_speech_encodes_the_reply_deterministically() -> None:
    provider = MockVoiceProvider(make_settings())
    result = await provider.text_to_speech("Thanks Rahul, checking availability now.")
    assert result.audio == b"Thanks Rahul, checking availability now."
    assert result.audio_encoding == MOCK_ENCODING


async def test_text_to_speech_rejects_empty_text() -> None:
    provider = MockVoiceProvider(make_settings())
    with pytest.raises(VoiceProviderError) as exc:
        await provider.text_to_speech("   ")
    assert exc.value.kind == "invalid_request"


async def test_text_to_speech_raises_the_error_a_test_installs() -> None:
    provider = MockVoiceProvider(make_settings())
    provider.tts_error = VoiceProviderError("rate limited", kind="rate_limited", retry_after=2.0)
    with pytest.raises(VoiceProviderError) as exc:
        await provider.text_to_speech("hello")
    assert exc.value.retry_after == 2.0


# ----------------------------------------------------------------------------- transfer_call


async def test_transfer_call_succeeds_and_is_recorded() -> None:
    provider = MockVoiceProvider(make_settings())
    result = await provider.transfer_call("c1", target="+919000000000")
    assert result.transferred is True
    assert result.target == "+919000000000"
    assert result.provider_ref == "mock-xfer-c1"
    assert provider.transfers == [result]


async def test_transfer_call_rejects_an_empty_target() -> None:
    provider = MockVoiceProvider(make_settings())
    with pytest.raises(VoiceProviderError):
        await provider.transfer_call("c1", target="")
    assert provider.transfers == []  # a rejected transfer is never recorded as having happened


async def test_transfer_call_never_claims_success_when_the_provider_fails() -> None:
    provider = MockVoiceProvider(make_settings())
    provider.transfer_error = VoiceProviderError("no agent available", kind="call_not_active")
    with pytest.raises(VoiceProviderError):
        await provider.transfer_call("c1", target="+919000000000")
    assert provider.transfers == []


# ---------------------------------------------------------------------------------- end_call


async def test_end_call_is_recorded() -> None:
    provider = MockVoiceProvider(make_settings())
    await provider.end_call("c1", reason="customer_hung_up")
    assert provider.ended_calls == [("c1", "customer_hung_up")]


async def test_end_call_raises_the_error_a_test_installs() -> None:
    provider = MockVoiceProvider(make_settings())
    provider.end_call_error = VoiceProviderError("already ended", kind="call_not_active")
    with pytest.raises(VoiceProviderError):
        await provider.end_call("c1")
    assert provider.ended_calls == []
