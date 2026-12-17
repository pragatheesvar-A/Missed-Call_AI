"""The contract every messaging provider implements, and the error vocabulary around it."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

ErrorKind = Literal[
    "rate_limited",  # slow down and retry
    "transient",  # provider/network trouble; retry
    "auth",  # credentials rejected (e.g. expired token); retry later, channel marked 'error'
    "window_closed",  # outside the 24 h customer-service window: only a template may be sent
    "invalid_recipient",  # not a WhatsApp user / unreachable
    "template",  # template missing, unapproved or wrongly parameterised
    "policy",  # blocked/restricted/opted out: retrying cannot help
    "opted_out",  # the customer asked us to stop: never send (no person needs alerting)
    "invalid_request",  # our request was wrong
    "unknown",
]
_RETRYABLE: frozenset[str] = frozenset({"rate_limited", "transient", "auth"})


class MessagingError(Exception):
    """A send failed. ``str(exc)`` is safe to store and show to the owner: it never contains
    message text or phone numbers."""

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
class SendResult:
    provider_message_id: str


class MessagingProvider(Protocol):
    name: str

    async def send_text(self, *, sender_id: str, to: str, body: str) -> SendResult:
        """Free-form text. Only valid inside the customer-service window."""
        ...

    async def send_template(
        self,
        *,
        sender_id: str,
        to: str,
        name: str,
        language: str,
        body_params: Sequence[str],
    ) -> SendResult:
        """An approved template, with positional body parameters."""
        ...
