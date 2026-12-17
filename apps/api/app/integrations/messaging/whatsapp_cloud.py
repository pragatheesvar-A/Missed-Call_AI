"""WhatsApp Business Platform (Cloud API) adapter.

Every endpoint, field and error code below comes from Meta's official documentation
(developers.facebook.com/documentation/business-messaging/whatsapp, checked September 2026):

  * send:      POST {base}/{version}/{phone_number_id}/messages   (Bearer access token)
               body: messaging_product, recipient_type, to, type, text.{preview_url, body}
               response: messages[0].id
  * webhooks:  GET verification with hub.mode / hub.verify_token / hub.challenge;
               POST payloads signed as X-Hub-Signature-256: sha256=<HMAC-SHA256(app secret, payload)>;
               entry[].changes[].value with field "messages" holding metadata.phone_number_id,
               messages[] (from, id, timestamp, type, text.body) and statuses[]
               (id, status, timestamp, recipient_id, errors[].{code,title,message,error_data,href}).
  * errors:    the error-code table (rate limits 4/80007/130429/131056, 131047 window closed,
               190 token expired, 132000/132001/132012 templates, ...) drives the retry decisions.

NOT verified against the live docs (their pages returned HTTP 500 to our fetch tool): the exact
JSON of a *template* send (``template.name``, ``template.language.code``,
``template.components[].parameters[]``). It is isolated in :func:`template_payload`; confirm it with
scripts/whatsapp_smoke_test.py against your Meta test number before relying on templates.
"""

import hashlib
import hmac
import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.integrations.messaging.base import ErrorKind, MessagingError, SendResult

logger = logging.getLogger(__name__)

SIGNATURE_HEADER = "X-Hub-Signature-256"
_SIGNATURE_PREFIX = "sha256="

# code -> (kind, static description). Descriptions are ours, so Meta's free text (which can echo
# request details) is never stored. Codes and retryability are from Meta's error-code reference.
_ERRORS: dict[int, tuple[ErrorKind, str]] = {
    190: ("auth", "Access token expired or invalid"),
    1: ("transient", "Invalid request or possible server error"),
    2: ("transient", "Temporary downtime or overload"),
    4: ("rate_limited", "App API call rate limit reached"),
    80007: ("rate_limited", "WhatsApp Business Account rate limit reached"),
    130429: ("rate_limited", "Cloud API message throughput reached"),
    131056: ("rate_limited", "Too many messages to this recipient recently"),
    100: ("invalid_request", "Unsupported or invalid parameter"),
    131008: ("invalid_request", "Required parameter missing"),
    131009: ("invalid_request", "Parameter value invalid"),
    131026: ("invalid_recipient", "Recipient is not reachable on WhatsApp"),
    131047: ("window_closed", "More than 24 hours since the customer last replied"),
    131048: ("policy", "Sending restricted: too many messages blocked or flagged"),
    131049: ("policy", "Blocked by WhatsApp to maintain healthy engagement"),
    131050: ("policy", "Recipient opted out of these messages"),
    368: ("policy", "WhatsApp Business Account restricted or disabled"),
    132000: ("template", "Template parameter count mismatch"),
    132001: ("template", "Template does not exist or is not approved"),
    132012: ("template", "Template parameters formatted incorrectly"),
    133010: ("invalid_request", "Sender phone number is not registered"),
}


def classify_error(
    status_code: int, body: Any, headers: httpx.Headers | None = None
) -> MessagingError:
    """Turn an HTTP error response into a :class:`MessagingError` (never containing message text)."""
    error = body.get("error") if isinstance(body, dict) else None
    code = error.get("code") if isinstance(error, dict) else None
    code = code if isinstance(code, int) else None
    retry_after: float | None = None
    if headers is not None:
        raw = headers.get("retry-after", "")
        if raw.replace(".", "", 1).isdigit():
            retry_after = min(float(raw), 3600.0)

    if code in _ERRORS:
        kind, text = _ERRORS[code]
        return MessagingError(
            f"WhatsApp error {code}: {text}", kind=kind, code=code, retry_after=retry_after
        )
    if status_code == 429:
        kind, text = "rate_limited", "Too many requests"
    elif status_code == 401:
        kind, text = "auth", "Unauthorized"
    elif status_code >= 500:
        kind, text = "transient", "WhatsApp service error"
    elif status_code >= 400:
        kind, text = "unknown", "Request rejected"
    else:
        kind, text = "unknown", "Unexpected response"
    suffix = f" (code {code})" if code is not None else ""
    return MessagingError(
        f"HTTP {status_code}: {text}{suffix}", kind=kind, code=code, retry_after=retry_after
    )


# ------------------------------------------------------------------------------ payloads


def text_payload(to: str, body: str) -> dict[str, Any]:
    return {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": to,
        "type": "text",
        "text": {"preview_url": False, "body": body},
    }


def template_payload(
    to: str, name: str, language: str, body_params: Sequence[str]
) -> dict[str, Any]:
    """UNVERIFIED shape: see the module docstring."""
    template: dict[str, Any] = {"name": name, "language": {"code": language}}
    if body_params:
        template["components"] = [
            {"type": "body", "parameters": [{"type": "text", "text": p} for p in body_params]}
        ]
    return {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": to,
        "type": "template",
        "template": template,
    }


# ------------------------------------------------------------------------------- provider


class WhatsAppCloudProvider:
    name = "whatsapp_cloud"

    def __init__(
        self,
        *,
        access_token: str,
        api_version: str,
        api_base: str,
        timeout: float,
        http: httpx.AsyncClient | None = None,
    ) -> None:
        self._token = access_token
        self._version = api_version
        self._base = api_base.rstrip("/")
        self._timeout = timeout
        self._http = http

    async def send_text(self, *, sender_id: str, to: str, body: str) -> SendResult:
        return await self._post(sender_id, text_payload(to, body))

    async def send_template(
        self, *, sender_id: str, to: str, name: str, language: str, body_params: Sequence[str]
    ) -> SendResult:
        return await self._post(sender_id, template_payload(to, name, language, body_params))

    async def _post(self, sender_id: str, payload: dict[str, Any]) -> SendResult:
        url = f"{self._base}/{self._version}/{sender_id}/messages"
        headers = {"Authorization": f"Bearer {self._token}"}
        try:
            if self._http is not None:
                response = await self._http.post(
                    url, json=payload, headers=headers, timeout=self._timeout
                )
            else:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    response = await client.post(url, json=payload, headers=headers)
        except httpx.HTTPError as exc:
            # No response (timeout, connection reset, DNS...). Type name only: exception text can
            # contain the URL.
            raise MessagingError(
                f"Network error talking to WhatsApp ({type(exc).__name__})", kind="transient"
            ) from None

        try:
            body: Any = response.json()
        except ValueError:
            body = None
        if response.status_code >= 400:
            error = classify_error(response.status_code, body, response.headers)
            logger.warning(
                "whatsapp_send_failed",
                extra={
                    "status": response.status_code,
                    "code": error.code,
                    "kind": error.kind,
                    "fbtrace_id": _trace_id(body),
                },
            )
            raise error
        messages = body.get("messages") if isinstance(body, dict) else None
        first = messages[0] if isinstance(messages, list) and messages else None
        message_id = first.get("id") if isinstance(first, dict) else None
        if not isinstance(message_id, str) or not message_id:
            raise MessagingError(
                "WhatsApp accepted the request but returned no message id", kind="unknown"
            )
        return SendResult(message_id)


def _trace_id(body: Any) -> str | None:
    error = body.get("error") if isinstance(body, dict) else None
    trace = error.get("fbtrace_id") if isinstance(error, dict) else None
    return trace if isinstance(trace, str) and len(trace) <= 64 else None


# ------------------------------------------------------------------- webhook: verification


def verify_signature(app_secret: str, body: bytes, header: str | None) -> bool:
    """``X-Hub-Signature-256: sha256=<hex>`` over the raw request body, keyed with the App Secret."""
    if not header or not header.startswith(_SIGNATURE_PREFIX):
        return False
    supplied = header[len(_SIGNATURE_PREFIX) :].strip().lower()
    expected = hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, supplied)  # constant time


def sign(app_secret: str, body: bytes) -> str:
    """The header value Meta would send (used by tests and the local simulator)."""
    return _SIGNATURE_PREFIX + hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()


# --------------------------------------------------------------------- webhook: parsing

_DIGITS = re.compile(r"^\d{5,20}$")


@dataclass(frozen=True)
class InboundMessage:
    id: str
    phone_number_id: str
    from_wa_id: str  # digits, country code first (e.g. 919876543210)
    timestamp: int
    type: str  # text, image, audio, button, interactive, reaction, unsupported, ...
    text: str | None


@dataclass(frozen=True)
class StatusUpdate:
    id: str  # the wamid of the message we sent
    phone_number_id: str
    status: str  # sent | delivered | read | failed | played
    timestamp: int
    error_code: int | None = None
    error_title: str | None = None


@dataclass
class ParsedWebhook:
    messages: list[InboundMessage] = field(default_factory=list)
    statuses: list[StatusUpdate] = field(default_factory=list)


def _int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def parse_webhook(payload: Any) -> ParsedWebhook:
    """Extract messages and statuses. Malformed entries are skipped, never fatal: Meta retries a
    non-200 for days, so one odd item must not make the whole delivery fail."""
    parsed = ParsedWebhook()
    if not isinstance(payload, dict) or payload.get("object") != "whatsapp_business_account":
        return parsed
    for entry in payload.get("entry") or []:
        for change in (entry.get("changes") or []) if isinstance(entry, dict) else []:
            if not isinstance(change, dict) or change.get("field") != "messages":
                continue
            value = change.get("value")
            if not isinstance(value, dict):
                continue
            metadata = value.get("metadata")
            phone_number_id = (
                metadata.get("phone_number_id") if isinstance(metadata, dict) else None
            )
            if not isinstance(phone_number_id, str) or not _DIGITS.match(phone_number_id):
                continue
            for item in value.get("messages") or []:
                message = _parse_message(item, phone_number_id)
                if message is not None:
                    parsed.messages.append(message)
            for item in value.get("statuses") or []:
                status = _parse_status(item, phone_number_id)
                if status is not None:
                    parsed.statuses.append(status)
    return parsed


def _parse_message(item: Any, phone_number_id: str) -> InboundMessage | None:
    if not isinstance(item, dict):
        return None
    message_id, sender, kind = item.get("id"), item.get("from"), item.get("type")
    timestamp = _int(item.get("timestamp"))
    if not (isinstance(message_id, str) and isinstance(sender, str) and isinstance(kind, str)):
        return None
    if not message_id or len(message_id) > 255 or not _DIGITS.match(sender) or timestamp is None:
        return None
    text = None
    if kind == "text":
        text_obj = item.get("text")
        body = text_obj.get("body") if isinstance(text_obj, dict) else None
        text = body if isinstance(body, str) else None
    return InboundMessage(message_id, phone_number_id, sender, timestamp, kind[:40], text)


def _parse_status(item: Any, phone_number_id: str) -> StatusUpdate | None:
    if not isinstance(item, dict):
        return None
    message_id, status = item.get("id"), item.get("status")
    timestamp = _int(item.get("timestamp"))
    if (
        not (isinstance(message_id, str) and isinstance(status, str) and message_id)
        or timestamp is None
    ):
        return None
    if len(message_id) > 255 or status not in {"sent", "delivered", "read", "failed", "played"}:
        return None
    code, title = None, None
    errors = item.get("errors")
    if isinstance(errors, list) and errors and isinstance(errors[0], dict):
        code = _int(errors[0].get("code"))
        raw = errors[0].get("title")
        title = raw[:200] if isinstance(raw, str) else None
    return StatusUpdate(message_id, phone_number_id, status, timestamp, code, title)
