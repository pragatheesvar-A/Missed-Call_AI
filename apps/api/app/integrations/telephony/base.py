"""The contract between telephony providers and the business layer.

A provider adapter knows one vendor's webhook: how to authenticate it and how to read it. It turns
that into vendor-neutral :class:`CallEvent` objects. Everything after that (finding the business,
detecting a missed call, idempotency, creating the lead, the WhatsApp follow-up) lives in
``app.services.telephony`` and never mentions a vendor. Adding a provider means adding one adapter.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Literal, Protocol


class CallStatus(StrEnum):
    RINGING = "ringing"
    ANSWERED = "answered"  # connected and still in progress
    COMPLETED = "completed"  # connected and ended normally
    MISSED = "missed"  # disconnected before anyone answered
    NO_ANSWER = "no_answer"  # rang out
    BUSY = "busy"  # the business's line was busy
    FAILED = "failed"  # the call could not be set up (a network fault, not a missed call)
    UNKNOWN = "unknown"  # a status word we do not know: recorded, never treated as missed


# Only these mean "a customer tried to reach the business and nobody picked up".
MISSED_STATUSES: frozenset[CallStatus] = frozenset(
    {CallStatus.MISSED, CallStatus.NO_ANSWER, CallStatus.BUSY}
)
TERMINAL_STATUSES: frozenset[CallStatus] = MISSED_STATUSES | {
    CallStatus.COMPLETED,
    CallStatus.FAILED,
}

Direction = Literal["inbound", "outbound", "unknown"]


@dataclass(frozen=True)
class CallEvent:
    provider: str
    event_id: str  # identifies THIS callback; the same callback redelivered has the same id
    call_id: str  # identifies the call; several callbacks may share it
    direction: Direction
    status: CallStatus
    raw_status: str  # the provider's own word (kept for support, never interpreted)
    caller: str | None  # as the provider sent it; the business layer normalises it
    called: str | None  # the business number that was dialled, as sent
    duration_seconds: int | None = None

    @property
    def is_missed(self) -> bool:
        return self.status in MISSED_STATUSES


@dataclass
class WebhookRequest:
    """A provider callback reduced to what an adapter may need, whatever the web framework."""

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


class VerificationError(Exception):
    """The provider's own API disagrees with (or could not confirm) the callback.

    ``transient`` means "we could not tell" (network, rate limit, our credentials): the webhook
    answers 503 so the provider can retry, rather than dropping a possible real customer.
    """

    def __init__(self, reason: str, *, transient: bool) -> None:
        super().__init__(reason)
        self.reason = reason
        self.transient = transient


class TelephonyProvider(Protocol):
    name: str
    allows_get: bool  # some vendors call webhooks with GET

    def is_configured(self) -> bool:
        """False -> the endpoint answers 503 for this provider (fail closed)."""
        ...

    def authenticate(self, request: WebhookRequest) -> None:
        """Raise :class:`WebhookAuthError` unless the request is provably from the provider."""
        ...

    def parse(self, request: WebhookRequest) -> list[CallEvent]:
        """Raise :class:`WebhookParseError` if the payload is unusable."""
        ...

    async def verify(self, event: CallEvent) -> None:
        """Optional second check against the provider's API. Raise :class:`VerificationError`."""
        ...
