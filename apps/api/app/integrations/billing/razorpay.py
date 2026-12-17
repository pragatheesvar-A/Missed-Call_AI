"""Razorpay Subscriptions adapter.

Verified against Razorpay's documentation (razorpay.com/docs, September 2026):
  * POST /v1/subscriptions   plan_id + total_count required; start_at (future Unix time) is how a
    trial is expressed; notes <= 15 pairs; response has id, status, short_url (the hosted
    authorisation page), current_start/current_end, has_scheduled_changes...
  * PATCH /v1/subscriptions/{id}   plan_id + schedule_change_at ("now" | "cycle_end"); only for
    subscriptions in authenticated/active state, and NOT when the payment mode is UPI or eMandate.
  * POST /v1/subscriptions/{id}/cancel   cancel_at_cycle_end.
  * POST /v1/plans   period + interval + item.{name, amount (paise), currency}.
  * Webhooks: X-Razorpay-Signature = HMAC-SHA256(webhook secret, RAW body) (hex); the header
    x-razorpay-event-id is unique per event; events can arrive out of order; subscription states are
    created, authenticated, active, pending, halted, cancelled, completed, expired.
  * HTTP Basic auth with key_id:key_secret.

NOT verified against the docs (say so, do not rely on it): the exact JSON envelope of an API error
(handled defensively: any non-2xx is classified from its HTTP status; the body is only mined for a
short description), the webhook retry policy, proration on an immediate plan change, and the minimum
gap Razorpay requires for a future ``start_at``.
"""

import hashlib
import hmac
import logging
from dataclasses import dataclass
from typing import Any, Literal

import httpx

logger = logging.getLogger(__name__)

SIGNATURE_HEADER = "X-Razorpay-Signature"
EVENT_ID_HEADER = "x-razorpay-event-id"

ErrorKind = Literal["bad_request", "auth", "not_found", "rate_limited", "unavailable", "unknown"]


class BillingProviderError(Exception):
    """A Razorpay call failed. ``str(exc)`` is safe to log; it never contains credentials."""

    def __init__(self, message: str, *, kind: ErrorKind, status_code: int | None = None) -> None:
        super().__init__(message)
        self.kind = kind
        self.status_code = status_code


# ---------------------------------------------------------------------------- webhook signature


def sign_webhook(secret: str, body: bytes) -> str:
    """What Razorpay would send in X-Razorpay-Signature (used by tests and the local simulator)."""
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def verify_webhook_signature(secret: str, body: bytes, header: str | None) -> bool:
    """HMAC-SHA256 of the raw body keyed with the webhook secret, compared in constant time."""
    if not header:
        return False
    return hmac.compare_digest(sign_webhook(secret, body), header.strip().lower())


# ------------------------------------------------------------------------------------- client


def _classify(status: int) -> ErrorKind:
    if status == 401 or status == 403:
        return "auth"
    if status == 404:
        return "not_found"
    if status == 429:
        return "rate_limited"
    if status >= 500:
        return "unavailable"
    if 400 <= status < 500:
        return "bad_request"
    return "unknown"


@dataclass
class RazorpayClient:
    key_id: str
    key_secret: str
    api_base: str = "https://api.razorpay.com"
    timeout: float = 15.0
    http: httpx.AsyncClient | None = None

    async def _request(
        self, method: str, path: str, body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        url = f"{self.api_base.rstrip('/')}{path}"
        auth = (self.key_id, self.key_secret)
        try:
            if self.http is not None:
                response = await self.http.request(
                    method, url, json=body, auth=auth, timeout=self.timeout
                )
            else:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    response = await client.request(method, url, json=body, auth=auth)
        except httpx.HTTPError as exc:  # type name only: exception text can contain the URL
            raise BillingProviderError(
                f"Network error talking to Razorpay ({type(exc).__name__})", kind="unavailable"
            ) from None
        try:
            data: Any = response.json()
        except ValueError:
            data = None
        if response.status_code >= 400:
            error = data.get("error") if isinstance(data, dict) else None
            description = error.get("description") if isinstance(error, dict) else None
            text = description[:200] if isinstance(description, str) else "request rejected"
            logger.warning(
                "razorpay_request_failed",
                extra={
                    "status": response.status_code,
                    "path": path.split("/")[2] if path.count("/") >= 2 else path,
                },
            )
            raise BillingProviderError(
                f"Razorpay {response.status_code}: {text}",
                kind=_classify(response.status_code),
                status_code=response.status_code,
            )
        if not isinstance(data, dict):
            raise BillingProviderError(
                "Razorpay returned an unreadable response",
                kind="unknown",
                status_code=response.status_code,
            )
        return data

    async def create_subscription(
        self, *, plan_id: str, total_count: int, notes: dict[str, str], start_at: int | None = None
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "plan_id": plan_id,
            "total_count": total_count,
            "customer_notify": True,
            "notes": notes,
        }
        if start_at is not None:
            body["start_at"] = start_at  # a future start is how a trial is expressed
        data = await self._request("POST", "/v1/subscriptions", body)
        if not isinstance(data.get("id"), str) or not data["id"].startswith("sub_"):
            raise BillingProviderError("Razorpay did not return a subscription id", kind="unknown")
        return data

    async def update_subscription(
        self, subscription_id: str, *, plan_id: str, schedule_change_at: Literal["now", "cycle_end"]
    ) -> dict[str, Any]:
        return await self._request(
            "PATCH",
            f"/v1/subscriptions/{subscription_id}",
            {"plan_id": plan_id, "schedule_change_at": schedule_change_at, "customer_notify": True},
        )

    async def cancel_subscription(
        self, subscription_id: str, *, cancel_at_cycle_end: bool = True
    ) -> dict[str, Any]:
        return await self._request(
            "POST",
            f"/v1/subscriptions/{subscription_id}/cancel",
            {"cancel_at_cycle_end": 1 if cancel_at_cycle_end else 0},
        )

    async def create_plan(
        self,
        *,
        name: str,
        amount: int,
        currency: str,
        period: str,
        interval: int,
        description: str,
        notes: dict[str, str],
    ) -> dict[str, Any]:
        return await self._request(
            "POST",
            "/v1/plans",
            {
                "period": period,
                "interval": interval,
                "item": {
                    "name": name,
                    "amount": amount,
                    "currency": currency,
                    "description": description,
                },
                "notes": notes,
            },
        )


# ------------------------------------------------------------------------------ webhook payloads


@dataclass
class WebhookEvent:
    name: str  # e.g. "subscription.charged"
    created_at: int | None  # the event's own Unix time (ordering guard)
    subscription: dict[str, Any] | None
    payment: dict[str, Any] | None
    invoice: dict[str, Any] | None


def _entity(container: Any, key: str) -> dict[str, Any] | None:
    inner = container.get(key) if isinstance(container, dict) else None
    entity = inner.get("entity") if isinstance(inner, dict) else None
    return entity if isinstance(entity, dict) else None


def parse_webhook_event(payload: Any) -> WebhookEvent | None:
    """Read ``event``, ``created_at`` and the subscription/payment/invoice entities. None if it is
    not shaped like a Razorpay event."""
    if not isinstance(payload, dict) or not isinstance(payload.get("event"), str):
        return None
    body = payload.get("payload")
    created = payload.get("created_at")
    return WebhookEvent(
        name=payload["event"][:100],
        created_at=created if isinstance(created, int) else None,
        subscription=_entity(body, "subscription"),
        payment=_entity(body, "payment"),
        invoice=_entity(body, "invoice"),
    )
