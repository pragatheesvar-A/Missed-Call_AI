"""A vendor-neutral JSON telephony provider for automated tests and local experiments.

It exists to show (and test) that the webhook route and the business layer work for any adapter that
implements :class:`TelephonyProvider`. Enabled only when TELEPHONY_MOCK_SECRET is set, never in
production. Body: ``{"call_id", "event_id"?, "from", "to", "direction", "status", "duration"?}`` with
``status`` one of the :class:`CallStatus` values; authenticated by the ``X-Mock-Secret`` header.
"""

import hmac
from typing import Any

from app.core.config import Settings
from app.integrations.telephony.base import (
    CallEvent,
    CallStatus,
    VerificationError,
    WebhookAuthError,
    WebhookParseError,
    WebhookRequest,
)

NAME = "mock"


class MockTelephonyProvider:
    name = NAME
    allows_get = False

    def __init__(self, settings: Settings) -> None:
        self._s = settings
        self.verify_error: VerificationError | None = None  # tests can make verification fail

    def is_configured(self) -> bool:
        return self._s.telephony_mock_secret is not None and not self._s.is_production

    def authenticate(self, request: WebhookRequest) -> None:
        secret = self._s.telephony_mock_secret
        supplied = request.headers.get("x-mock-secret", "")
        if secret is None or not hmac.compare_digest(
            supplied.encode(), secret.get_secret_value().encode()
        ):
            raise WebhookAuthError("bad_secret")

    def parse(self, request: WebhookRequest) -> list[CallEvent]:
        data: Any = request.json_body
        items = data if isinstance(data, list) else [data]
        events: list[CallEvent] = []
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get("call_id"), str):
                raise WebhookParseError("call_id is required")
            try:
                status = CallStatus(str(item.get("status", "unknown")))
            except ValueError:
                status = CallStatus.UNKNOWN
            direction = item.get("direction", "inbound")
            duration = item.get("duration")
            events.append(
                CallEvent(
                    provider=NAME,
                    event_id=str(item.get("event_id") or f"{item['call_id']}:{status.value}"),
                    call_id=item["call_id"],
                    direction=direction if direction in ("inbound", "outbound") else "unknown",
                    status=status,
                    raw_status=str(item.get("status", ""))[:50],
                    caller=item.get("from"),
                    called=item.get("to"),
                    duration_seconds=duration if isinstance(duration, int) else None,
                )
            )
        return events

    async def verify(self, event: CallEvent) -> None:
        if self.verify_error is not None:
            raise self.verify_error
