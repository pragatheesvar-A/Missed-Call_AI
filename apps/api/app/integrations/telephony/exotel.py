"""Exotel adapter (India).

Verified against Exotel's developer documentation (developer.exotel.com, September 2026):

  * Missed Call webhook: HTTP POST, ``application/x-www-form-urlencoded``, parameters ``CallSid``,
    ``From`` (the caller), ``To`` (the ExoPhone), ``Status`` = ``missed-call`` and ``DateCreated``.
    A missed call is "a call that is disconnected before being answered".
  * Passthru applet requests (GET or POST) carry ``CallSid``, ``CallFrom``, ``CallTo``,
    ``Direction`` (``incoming``/``outgoing``), ``CurrentTime``, ``DialWhomNumber`` and further
    fields; call status words documented by the Call Details API are ``completed``, ``failed``,
    ``busy`` and ``no-answer`` (Direction there: ``inbound``, ``outbound-api``, ``outbound-dial``).
  * Callbacks are NOT signed. Exotel's guidance: use HTTPS, verify the source IP ranges (published
    by Exotel support, not in the docs) and never rely on a hard-to-guess URL alone. So this adapter
    layers a secret URL token, an optional IP allowlist and an optional check of each call against
    the Call Details API (``GET https://{subdomain}/v1/Accounts/{sid}/Calls/{CallSid}.json``, HTTP
    Basic auth, response wrapped in ``{"Call": {...}}``).
  * Retries may deliver the same event more than once; dedupe on ``CallSid``.

Deliberately NOT relied on because the docs do not define them: the value set of ``CallType`` /
``CallStatus`` beyond the words above (a ``CallType`` of ``client-hangup`` is seen in examples but
its meaning is not documented) and the time zone of Exotel's timestamps (we use receipt time).
Any status word not listed in :data:`STATUS_MAP` becomes ``UNKNOWN`` and is never a missed call.
"""

import hmac
import ipaddress
import logging
import re
from collections.abc import Mapping
from typing import Any

import httpx

from app.core.config import Settings
from app.core.phone import normalize_phone
from app.integrations.telephony.base import (
    CallEvent,
    CallStatus,
    Direction,
    VerificationError,
    WebhookAuthError,
    WebhookParseError,
    WebhookRequest,
)

logger = logging.getLogger(__name__)

NAME = "exotel"
TOKEN_PARAM = "token"  # noqa: S105 - the name of the query parameter, not a secret

STATUS_MAP: dict[str, CallStatus] = {
    "missed-call": CallStatus.MISSED,  # the documented Missed Call webhook
    "no-answer": CallStatus.NO_ANSWER,
    "busy": CallStatus.BUSY,
    "completed": CallStatus.COMPLETED,
    "failed": CallStatus.FAILED,
}
_INBOUND = frozenset({"incoming", "inbound"})
_OUTBOUND = frozenset({"outgoing", "outbound", "outbound-api", "outbound-dial"})
_SID = re.compile(r"^[A-Za-z0-9_.:\-]{1,128}$")


def _first(params: Mapping[str, str], *keys: str) -> str | None:
    for key in keys:
        value = params.get(key)
        if value is not None and value.strip():
            return value.strip()
    return None


class ExotelProvider:
    name = NAME
    allows_get = True  # Passthru applets can be configured to use GET

    def __init__(self, settings: Settings, http: httpx.AsyncClient | None = None) -> None:
        self._s = settings
        self._http = http

    def is_configured(self) -> bool:
        return self._s.exotel_webhook_token is not None

    # ------------------------------------------------------------------ authentication

    def authenticate(self, request: WebhookRequest) -> None:
        tokens = [
            t.get_secret_value()
            for t in (self._s.exotel_webhook_token, self._s.exotel_webhook_token_previous)
            if t is not None
        ]
        supplied = request.query.get(TOKEN_PARAM, "")
        # Compare against every configured token (no early exit) in constant time.
        matched = False
        for token in tokens:
            matched |= hmac.compare_digest(supplied.encode(), token.encode())
        if not tokens or not supplied or not matched:
            raise WebhookAuthError("bad_token")
        self._check_ip(request.client_ip)

    def _check_ip(self, client_ip: str | None) -> None:
        allowed = self._s.exotel_allowed_ips
        if not allowed:
            return  # allowlisting is optional; the token is still required
        try:
            ip = ipaddress.ip_address(client_ip or "")
        except ValueError:
            raise WebhookAuthError("no_client_ip") from None
        if not any(ip in ipaddress.ip_network(net, strict=False) for net in allowed):
            raise WebhookAuthError("ip_not_allowed")

    # ---------------------------------------------------------------------------- parsing

    def parse(self, request: WebhookRequest) -> list[CallEvent]:
        params: dict[str, str] = {k: v for k, v in request.query.items() if k != TOKEN_PARAM}
        if isinstance(request.json_body, dict):
            params.update({str(k): str(v) for k, v in request.json_body.items() if v is not None})
        params.update(request.form)

        call_sid = _first(params, "CallSid", "Sid")
        if call_sid is None or not _SID.match(call_sid):
            raise WebhookParseError("CallSid is missing or malformed")

        raw_status = (_first(params, "Status", "CallStatus") or "").lower()
        status = STATUS_MAP.get(raw_status, CallStatus.UNKNOWN)

        raw_direction = (_first(params, "Direction") or "").lower()
        direction: Direction
        if raw_direction in _INBOUND:
            direction = "inbound"
        elif raw_direction in _OUTBOUND:
            direction = "outbound"
        elif not raw_direction and raw_status == "missed-call":
            direction = "inbound"  # the Missed Call feature only exists for calls TO an ExoPhone
        else:
            direction = "unknown"

        return [
            CallEvent(
                provider=NAME,
                event_id=f"{call_sid}:{raw_status or 'none'}",  # a redelivery repeats this exactly
                call_id=call_sid,
                direction=direction,
                status=status,
                raw_status=raw_status[:50],
                caller=_first(params, "From", "CallFrom"),
                called=_first(params, "To", "CallTo"),
                duration_seconds=_duration(_first(params, "DialCallDuration", "Duration")),
            )
        ]

    # ------------------------------------------------------- optional check with Exotel

    async def verify(self, event: CallEvent) -> None:
        """Confirm the call exists at Exotel and matches the callback (guards against forged
        callbacks when IP allowlisting is impractical). No-op unless EXOTEL_VERIFY_WITH_API."""
        if not self._s.exotel_verify_with_api:
            return
        call = await self._get_call(event.call_id)
        _require_same_number(call.get("From"), event.caller, self._s.telephony_default_region)
        _require_same_number(call.get("To"), event.called, self._s.telephony_default_region)

    async def fetch_event(self, call_sid: str) -> CallEvent:
        """The current state of a call as Exotel's Call Details API reports it, as a neutral event.

        Used to learn the outcome of calls whose callback did not carry one. Documented fields only:
        ``Sid``, ``Status`` (queued, ringing, in-progress, completed, failed, busy, no-answer),
        ``Direction`` (inbound, outbound-dial, outbound-api), ``From``, ``To``, ``Duration``. A status
        that is not final (queued, ringing, in-progress) becomes UNKNOWN, which is never a missed call.
        """
        call = await self._get_call(call_sid)
        raw_status = str(call.get("Status") or "").lower()
        raw_direction = str(call.get("Direction") or "").lower()
        direction: Direction = (
            "inbound"
            if raw_direction in _INBOUND
            else "outbound"
            if raw_direction in _OUTBOUND
            else "unknown"
        )
        duration = call.get("Duration")
        return CallEvent(
            provider=NAME,
            event_id=f"{call_sid}:{raw_status or 'none'}",  # the same id a callback with this status uses
            call_id=call_sid,
            direction=direction,
            status=STATUS_MAP.get(raw_status, CallStatus.UNKNOWN),
            raw_status=raw_status[:50],
            caller=call.get("From") if isinstance(call.get("From"), str) else None,
            called=call.get("To") if isinstance(call.get("To"), str) else None,
            duration_seconds=_duration(str(duration)) if duration is not None else None,
        )

    async def _get_call(self, call_sid: str) -> dict[str, Any]:
        """``GET https://{subdomain}/v1/Accounts/{sid}/Calls/{CallSid}.json`` (HTTP Basic auth) and
        the ``Call`` object of the answer. Raises :class:`VerificationError`."""
        s = self._s
        if not (s.exotel_api_key and s.exotel_api_token and s.exotel_account_sid):
            raise VerificationError(
                "api_credentials_missing", transient=True
            )  # settings validation prevents this
        host = s.exotel_api_subdomain
        scheme = (
            "http"
            if (not s.is_production and host.startswith(("127.0.0.1", "localhost")))
            else "https"
        )
        url = f"{scheme}://{host}/v1/Accounts/{s.exotel_account_sid}/Calls/{call_sid}.json"
        auth = (s.exotel_api_key.get_secret_value(), s.exotel_api_token.get_secret_value())
        try:
            if self._http is not None:
                response = await self._http.get(
                    url, auth=auth, timeout=s.exotel_api_timeout_seconds
                )
            else:
                async with httpx.AsyncClient(timeout=s.exotel_api_timeout_seconds) as client:
                    response = await client.get(url, auth=auth)
        except httpx.HTTPError as exc:
            raise VerificationError(f"network_{type(exc).__name__}", transient=True) from None

        if response.status_code == 404:
            raise VerificationError("call_not_found", transient=False)
        if response.status_code in (401, 403):
            logger.error("exotel_api_credentials_rejected")  # our configuration is wrong
            raise VerificationError("api_credentials_rejected", transient=True)
        if response.status_code == 429 or response.status_code >= 500:
            raise VerificationError(f"api_unavailable_{response.status_code}", transient=True)
        if response.status_code != 200:
            raise VerificationError(f"api_status_{response.status_code}", transient=False)
        try:
            call = response.json().get("Call")
        except (ValueError, AttributeError):
            call = None
        if not isinstance(call, dict) or call.get("Sid") != call_sid:
            raise VerificationError("call_mismatch", transient=False)
        return call


def _require_same_number(reported: Any, claimed: str | None, region: str) -> None:
    """Both numbers, when both are present and valid, must be the same subscriber."""
    a = normalize_phone(reported if isinstance(reported, str) else None, default_region=region)
    b = normalize_phone(claimed, default_region=region)
    if a is not None and b is not None and a.e164 != b.e164:
        raise VerificationError("call_mismatch", transient=False)


def _duration(value: str | None) -> int | None:
    if value is None or not value.isdigit():
        return None
    return min(int(value), 86_400)
