"""A vendor-neutral JSON voice provider for automated tests and local experiments.

It exists to show (and test) that a voice webhook route and the business layer would work for any
adapter implementing :class:`VoiceProvider`, before a real vendor is chosen. Enabled only when
VOICE_MOCK_SECRET is set, never in production. Every action is deterministic and makes no network
call: "speech" is plain UTF-8 text carried as bytes (never real audio codecs), so tests can assert
on exact input/output without decoding anything.

Webhook body: ``{"call_id", "event_id"?, "from", "to", "direction"?, "status", "event_type"?,
"speech_text"?, "duration"?}`` with ``status`` one of the :class:`VoiceCallStatus` values;
authenticated by the ``X-Mock-Secret`` header (same pattern as
``app.integrations.telephony.mock.MockTelephonyProvider``).
"""

import hmac
from typing import Any

from app.core.config import Settings
from app.integrations.voice.base import (
    SpeechToTextResult,
    TextToSpeechResult,
    TransferResult,
    VoiceCallStatus,
    VoiceEvent,
    VoiceEventType,
    VoiceProviderError,
    WebhookAuthError,
    WebhookParseError,
    WebhookRequest,
)

NAME = "mock"
MOCK_ENCODING = "text/plain;mock=1"  # "audio" in this adapter is just UTF-8 text, never real audio


class MockVoiceProvider:
    name = NAME
    allows_get = False

    def __init__(self, settings: Settings) -> None:
        self._s = settings
        # Tests flip these to make a specific action fail, exactly like
        # MockTelephonyProvider.verify_error.
        self.stt_error: VoiceProviderError | None = None
        self.tts_error: VoiceProviderError | None = None
        self.transfer_error: VoiceProviderError | None = None
        self.end_call_error: VoiceProviderError | None = None
        # Recorded actions, for tests to assert on without a database.
        self.transfers: list[TransferResult] = []
        self.ended_calls: list[tuple[str, str]] = []  # (call_id, reason)

    def is_configured(self) -> bool:
        return self._s.voice_mock_secret is not None and not self._s.is_production

    # ------------------------------------------------------------------ authentication

    def authenticate(self, request: WebhookRequest) -> None:
        secret = self._s.voice_mock_secret
        supplied = request.headers.get("x-mock-secret", "")
        if secret is None or not hmac.compare_digest(
            supplied.encode(), secret.get_secret_value().encode()
        ):
            raise WebhookAuthError("bad_secret")

    # ---------------------------------------------------------------------------- parsing

    def parse(self, request: WebhookRequest) -> list[VoiceEvent]:
        data: Any = request.json_body
        items = data if isinstance(data, list) else [data]
        events: list[VoiceEvent] = []
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get("call_id"), str):
                raise WebhookParseError("call_id is required")
            try:
                status = VoiceCallStatus(str(item.get("status", "unknown")))
            except ValueError:
                status = VoiceCallStatus.UNKNOWN

            raw_event_type = item.get("event_type")
            try:
                event_type = (
                    VoiceEventType(str(raw_event_type))
                    if raw_event_type is not None
                    else _infer_event_type(status)
                )
            except ValueError:
                raise WebhookParseError(f"unknown event_type: {raw_event_type!r}") from None

            speech_text = item.get("speech_text")
            if speech_text is not None and not isinstance(speech_text, str):
                raise WebhookParseError("speech_text must be a string")
            if event_type is VoiceEventType.SPEECH and not speech_text:
                raise WebhookParseError("speech_text is required for a speech event")

            direction = item.get("direction", "inbound")
            duration = item.get("duration")
            events.append(
                VoiceEvent(
                    provider=NAME,
                    event_id=str(item.get("event_id") or f"{item['call_id']}:{status.value}"),
                    call_id=item["call_id"],
                    event_type=event_type,
                    status=status,
                    raw_status=str(item.get("status", ""))[:50],
                    direction=direction if direction in ("inbound", "outbound") else "unknown",
                    caller=item.get("from"),
                    called=item.get("to"),
                    speech_text=speech_text,
                    duration_seconds=duration if isinstance(duration, int) else None,
                )
            )
        return events

    # -------------------------------------------------------------------------- actions

    async def speech_to_text(
        self, audio: bytes, *, encoding: str, language: str = "en"
    ) -> SpeechToTextResult:
        if self.stt_error is not None:
            raise self.stt_error
        if encoding != MOCK_ENCODING:
            raise VoiceProviderError(f"unsupported encoding {encoding!r}", kind="invalid_request")
        try:
            text = audio.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise VoiceProviderError(
                "audio is not valid mock text", kind="invalid_request"
            ) from exc
        if not text.strip():
            raise VoiceProviderError("empty audio", kind="invalid_request")
        return SpeechToTextResult(text=text, confidence=1.0, language=language)

    async def text_to_speech(
        self, text: str, *, voice: str | None = None, language: str = "en"
    ) -> TextToSpeechResult:
        if self.tts_error is not None:
            raise self.tts_error
        if not text.strip():
            raise VoiceProviderError("empty text", kind="invalid_request")
        return TextToSpeechResult(audio=text.encode("utf-8"), audio_encoding=MOCK_ENCODING)

    async def transfer_call(self, call_id: str, *, target: str) -> TransferResult:
        if self.transfer_error is not None:
            raise self.transfer_error
        if not call_id:
            raise VoiceProviderError("call_id is required", kind="invalid_request")
        if not target.strip():
            raise VoiceProviderError("transfer target is required", kind="invalid_request")
        result = TransferResult(
            transferred=True, target=target, provider_ref=f"mock-xfer-{call_id}"
        )
        self.transfers.append(result)
        return result

    async def end_call(self, call_id: str, *, reason: str = "completed") -> None:
        if self.end_call_error is not None:
            raise self.end_call_error
        if not call_id:
            raise VoiceProviderError("call_id is required", kind="invalid_request")
        self.ended_calls.append((call_id, reason))


def _infer_event_type(status: VoiceCallStatus) -> VoiceEventType:
    """When the caller does not say which kind of event this is, infer the obvious one from the
    status word, so the smallest possible test payload (just call_id + status) still parses."""
    if status is VoiceCallStatus.RINGING:
        return VoiceEventType.CALL_STARTED
    if status in (
        VoiceCallStatus.COMPLETED,
        VoiceCallStatus.NO_ANSWER,
        VoiceCallStatus.BUSY,
        VoiceCallStatus.FAILED,
        VoiceCallStatus.TRANSFERRED,
    ):
        return VoiceEventType.CALL_ENDED
    if status is VoiceCallStatus.IN_PROGRESS:
        return VoiceEventType.SILENCE  # connected, no explicit event type: assume nothing was said
    return VoiceEventType.CALL_STARTED
