"""In-memory messaging provider: what automated tests (and offline development) send through.

It records every send and can be told to fail, so retry/rate-limit/window behaviour is testable
without a WhatsApp account or network.
"""

import itertools
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass, field

from app.integrations.messaging.base import MessagingError, SendResult


@dataclass
class SentMessage:
    sender_id: str
    to: str
    kind: str  # "text" | "template"
    body: str = ""
    template: str | None = None
    language: str | None = None
    params: tuple[str, ...] = ()
    provider_message_id: str = ""


@dataclass
class MockMessagingProvider:
    name: str = "mock"
    sent: list[SentMessage] = field(default_factory=list)
    # Errors (or None for "succeed") consumed one per send, oldest first.
    script: deque[MessagingError | None] = field(default_factory=deque)
    _ids: "itertools.count[int]" = field(default_factory=lambda: itertools.count(1))

    def fail_next(self, *errors: MessagingError | None) -> None:
        self.script.extend(errors)

    def _take(self) -> None:
        if self.script:
            error = self.script.popleft()
            if error is not None:
                raise error

    def _record(self, message: SentMessage) -> SendResult:
        message.provider_message_id = f"wamid.MOCK{next(self._ids):06d}"
        self.sent.append(message)
        return SendResult(message.provider_message_id)

    async def send_text(self, *, sender_id: str, to: str, body: str) -> SendResult:
        self._take()
        return self._record(SentMessage(sender_id=sender_id, to=to, kind="text", body=body))

    async def send_template(
        self,
        *,
        sender_id: str,
        to: str,
        name: str,
        language: str,
        body_params: Sequence[str],
    ) -> SendResult:
        self._take()
        return self._record(
            SentMessage(
                sender_id=sender_id,
                to=to,
                kind="template",
                template=name,
                language=language,
                params=tuple(body_params),
            )
        )
