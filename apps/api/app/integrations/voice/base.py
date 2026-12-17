"""The contract between voice (AI receptionist / IVR) providers and the business layer.

A call arrives as vendor webhook events, like a telephony callback (see
``app.integrations.telephony``), but a live call also needs the backend to take actions mid-call -
transcribe what the customer said, speak a reply, transfer to a human, end the call - the way a
messaging provider takes send actions (see ``app.integrations.messaging``). This module borrows the
event-parsing shape of the first and the retryable-error vocabulary of the second, because a voice
adapter genuinely needs both halves.

Everything after this layer - which business was called, whose turn it is in the conversation, what
the AI actually says - lives in ``app.services.voice`` (a later phase) and never mentions a vendor.
Adding a real provider means adding one adapter here; nothing else changes.

No real voice vendor is chosen yet (Phase B). Only this contract and a deterministic mock
implementation exist so the rest of the system can be built and tested against a stable interface.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Literal, Protocol


class VoiceCallStatus(StrEnum):
    """The telephony-level status of the call leg. Analogous to
    ``app.integrations.telephony.base.CallStatus`` but kept separate: a voice call's status
    vocabulary includes AI-specific outcomes (TRANSFERRED) that a plain missed-call webhook has no
    use for, and the two integration families are free to evolve independently."""

    RINGING = "ringing"
    IN_PROGRESS = "in_progress"  # connected; the AI is (or should be) talking with the customer
    COMPLETED = "completed"  # ended normally
    NO_ANSWER = "no_answer"  # rang out
    BUSY = "busy"  # the business's line was busy
    FAILED = "failed"  # the call could not be set up (a network fault, not a hang-up)
    TRANSFERRED = "transferred"  # handed off to a human and that leg is now live
    UNKNOWN = "unknown"  # a status word we do not know: recorded, never treated as a real outcome


# A call in one of these states will not produce any further events; the orchestration layer
# (a later phase) can close out the call record once it sees one of these.
TERMINAL_CALL_STATUSES: frozenset[VoiceCallStatus] = frozenset(
    {
        VoiceCallStatus.COMPLETED,
        VoiceCallStatus.NO_ANSWER,
        VoiceCallStatus.BUSY,
        VoiceCallStatus.FAILED,
        VoiceCallStatus.TRANSFERRED,
    }
)

Direction = Literal["inbound", "outbound", "unknown"]


class VoiceEventType(StrEnum):
    """What kind of call-control event a webhook callback carries."""

    CALL_STARTED = "call_started"  # the call connected; the AI should greet the customer
    SPEECH = "speech"  # the customer said something (as text, raw audio, or both - see VoiceEvent)
    SILENCE = "silence"  # the customer said nothing within the provider's listen window
    CALL_ENDED = "call_ended"  # the call leg ended; see ``status`` for why


@dataclass(frozen=True)
class VoiceEvent:
    """One vendor-neutral call-control event.

    Some providers transcribe customer speech themselves and hand it over as ``speech_text``;
    others hand raw audio and expect the backend to call :meth:`VoiceProvider.speech_to_text`
    itself, via ``speech_audio``/``speech_audio_encoding``. Either shape (or, for a bundled
    provider, both at once) is valid; a ``SPEECH`` event with neither is a parse error, not a
    silent no-op, so callers do not have to guess.
    """

    provider: str
    event_id: str  # identifies THIS callback; the same callback redelivered has the same id
    call_id: str  # identifies the call; several callbacks may share it
    event_type: VoiceEventType
    status: VoiceCallStatus
    raw_status: str  # the provider's own word (kept for support, never interpreted)
    direction: Direction
    caller: str | None  # as the provider sent it; the business layer normalises it
    called: str | None  # the business number that was dialled, as sent
    speech_text: str | None = None  # already-transcribed customer speech, if the provider does that
    speech_audio: bytes | None = None  # raw customer audio, if the provider hands that instead
    # e.g. "audio/wav;rate=8000"; required when speech_audio is set
    speech_audio_encoding: str | None = None
    duration_seconds: int | None = None

    @property
    def is_terminal(self) -> bool:
        return self.status in TERMINAL_CALL_STATUSES


@dataclass
class WebhookRequest:
    """A provider callback reduced to what an adapter may need, whatever the web framework.

    Identical shape to ``app.integrations.telephony.base.WebhookRequest``, duplicated rather than
    imported so the voice and telephony integration families never depend on each other.
    """

    method: str
    headers: Mapping[str, str]  # keys lower-cased
    query: Mapping[str, str]
    form: Mapping[str, str] = field(default_factory=dict)
    json_body: Any = None
    body: bytes = b""
    client_ip: str | None = None  # already resolved through trusted proxies


class WebhookAuthError(Exception):
    """The request is not provably from the provider. ``reason`` is for our logs only: callers
    always receive the same generic 401."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class WebhookParseError(Exception):
    """An authentic request whose content we cannot use (missing/garbled fields)."""


ErrorKind = Literal[
    "rate_limited",  # slow down and retry
    "transient",  # provider/network trouble; retry
    "auth",  # credentials rejected; retry later
    "not_configured",  # this capability has no credentials on the server
    "invalid_request",  # our request was malformed (bad audio encoding, empty text, ...)
    "unsupported_language",  # the provider cannot speak/transcribe the requested language
    "call_not_active",  # the call already ended or was never live (cannot speak/transfer/end it)
    "unknown",
]
_RETRYABLE: frozenset[str] = frozenset({"rate_limited", "transient"})


class VoiceProviderError(Exception):
    """A speak / transcribe / transfer / end-call action failed. ``str(exc)`` is safe to log and
    store: it never contains audio bytes or transcript text."""

    def __init__(
        self,
        message: str,
        *,
        kind: ErrorKind,
        code: int | None = None,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.code = code
        self.retry_after = retry_after

    @property
    def retryable(self) -> bool:
        return self.kind in _RETRYABLE


@dataclass(frozen=True)
class SpeechToTextResult:
    text: str
    confidence: float | None = None  # 0..1, when the provider reports one
    language: str | None = None  # the language the provider detected/used, if it says


@dataclass(frozen=True)
class TextToSpeechResult:
    audio: bytes
    audio_encoding: str  # e.g. "audio/wav;rate=8000"; how ``audio`` is encoded


@dataclass(frozen=True)
class TransferResult:
    """Only ever returned once the provider has confirmed the transfer actually happened. A
    provider that cannot confirm raises :class:`VoiceProviderError` instead of guessing - the
    business layer must never tell a customer they were transferred when they were not."""

    transferred: bool
    target: str  # who the call was transferred to (a phone number or an operator label)
    provider_ref: str | None = None  # the provider's own id for the transfer leg, if it has one


class VoiceProvider(Protocol):
    name: str
    allows_get: bool  # some vendors call webhooks with GET

    def is_configured(self) -> bool:
        """False -> the endpoint answers 503 for this provider (fail closed)."""
        ...

    def authenticate(self, request: WebhookRequest) -> None:
        """Raise :class:`WebhookAuthError` unless the request is provably from the provider."""
        ...

    def parse(self, request: WebhookRequest) -> list[VoiceEvent]:
        """Raise :class:`WebhookParseError` if the payload is unusable."""
        ...

    async def speech_to_text(
        self, audio: bytes, *, encoding: str, language: str = "en"
    ) -> SpeechToTextResult:
        """Transcribe customer audio. Raise :class:`VoiceProviderError` on failure. A provider that
        always hands back already-transcribed text in :attr:`VoiceEvent.speech_text` may still
        implement this (e.g. for text explicitly re-checked) or raise ``kind="not_configured"``."""
        ...

    async def text_to_speech(
        self, text: str, *, voice: str | None = None, language: str = "en"
    ) -> TextToSpeechResult:
        """Turn the AI's reply into audio for the provider to play into the call. Raise
        :class:`VoiceProviderError` on failure (including an unsupported ``language``)."""
        ...

    async def transfer_call(self, call_id: str, *, target: str) -> TransferResult:
        """Hand the live call off to a human. Raise :class:`VoiceProviderError` if the transfer
        could not be confirmed - never return a result claiming success in that case."""
        ...

    async def end_call(self, call_id: str, *, reason: str = "completed") -> None:
        """End the call leg. Raise :class:`VoiceProviderError` on failure."""
        ...
