"""POST /api/webhooks/razorpay: the ONLY way payment/subscription status changes.

Order of checks (cheapest and least revealing first):
  1. the receiver has its webhook secret   2. body size   3. X-Razorpay-Signature over the RAW bytes
  (HMAC-SHA256 with the webhook secret, constant time)   4. JSON   5. the event is applied
  idempotently (``x-razorpay-event-id`` is unique per event).
An unsigned or wrongly signed request is refused before anything is parsed or stored: there is no
other route, header, field or role that can mark a subscription paid.
"""

import hashlib
import json
import logging

from fastapi import APIRouter, Request

from app.api.deps import SessionDep, SettingsDep
from app.core.errors import AppError
from app.integrations.billing.razorpay import (
    EVENT_ID_HEADER,
    SIGNATURE_HEADER,
    parse_webhook_event,
    verify_webhook_signature,
)
from app.services.billing.webhooks import process_event

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/webhooks", tags=["webhooks"])

MAX_BODY_BYTES = 1_000_000


async def _read_body(request: Request) -> bytes:
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_BODY_BYTES:
        raise AppError(413, "payload_too_large", "Request body too large")
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_BODY_BYTES:
            raise AppError(413, "payload_too_large", "Request body too large")
        chunks.append(chunk)
    return b"".join(chunks)


@router.post("/razorpay", include_in_schema=False)
async def receive(request: Request, session: SessionDep, settings: SettingsDep) -> dict[str, str]:
    secret = settings.razorpay_webhook_secret
    if secret is None:
        logger.error("razorpay_webhook_not_configured")
        raise AppError(503, "webhook_not_configured", "Webhook receiver is not configured")

    body = await _read_body(request)
    if not verify_webhook_signature(
        secret.get_secret_value(), body, request.headers.get(SIGNATURE_HEADER)
    ):
        logger.warning("razorpay_signature_rejected")
        raise AppError(401, "invalid_signature", "Invalid webhook signature")

    try:
        payload = json.loads(body)
    except (ValueError, RecursionError):
        raise AppError(400, "invalid_json", "Body is not valid JSON") from None
    event = parse_webhook_event(payload)
    if event is None:
        return {
            "status": "ignored"
        }  # authentic but not an event we understand: never a retry storm

    # The unique-per-event id is the idempotency key. Without it, identical bodies are still
    # recognised as the same delivery.
    event_id = (request.headers.get(EVENT_ID_HEADER) or "").strip()[
        :200
    ] or "body:" + hashlib.sha256(body).hexdigest()
    outcome = await process_event(session, settings, event_id, event)
    return {"status": outcome.status}
