"""POST /api/webhooks/missed-call — receiver for the simulated telephony provider.

Order of checks (cheapest and least revealing first):
  1. receiver configured?  2. body size  3. signature + timestamp  4. JSON  5. schema  6. business.
An unauthenticated caller can therefore never learn anything about the payload schema or which
businesses exist.
"""

import json
import logging

from fastapi import APIRouter, Request
from pydantic import ValidationError

from app.api.deps import SessionDep, SettingsDep
from app.core.errors import AppError
from app.integrations.telephony.simulated import (
    SIGNATURE_HEADER,
    TIMESTAMP_HEADER,
    SignatureError,
    verify,
)
from app.schemas.webhooks import MissedCallResult, MissedCallWebhook
from app.services.missed_calls import process_missed_call

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/webhooks", tags=["webhooks"])

MAX_BODY_BYTES = 16 * 1024


async def _read_body(request: Request) -> bytes:
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_BODY_BYTES:
        raise AppError(413, "payload_too_large", "Request body too large")
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():  # enforce the limit even without a Content-Length
        size += len(chunk)
        if size > MAX_BODY_BYTES:
            raise AppError(413, "payload_too_large", "Request body too large")
        chunks.append(chunk)
    return b"".join(chunks)


@router.post("/missed-call", response_model=MissedCallResult)
async def missed_call(
    request: Request, session: SessionDep, settings: SettingsDep
) -> MissedCallResult:
    secret = settings.webhook_signing_secret
    if secret is None:
        logger.error("missed_call_webhook_not_configured")
        raise AppError(503, "webhook_not_configured", "Webhook receiver is not configured")

    body = await _read_body(request)

    try:
        verify(
            secret.get_secret_value(),
            timestamp_header=request.headers.get(TIMESTAMP_HEADER),
            signature_header=request.headers.get(SIGNATURE_HEADER),
            body=body,
            tolerance_seconds=settings.webhook_timestamp_tolerance_seconds,
        )
    except SignatureError as exc:
        logger.warning("missed_call_signature_rejected", extra={"reason": exc.reason})
        raise AppError(401, "invalid_signature", "Invalid webhook signature") from None

    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        raise AppError(400, "invalid_json", "Body is not valid JSON") from None

    try:
        event = MissedCallWebhook.model_validate(data)
    except ValidationError as exc:
        # Field names and messages only; never echo submitted values.
        details = [
            {"field": ".".join(str(p) for p in e["loc"]), "message": e["msg"]} for e in exc.errors()
        ]
        logger.warning(
            "missed_call_invalid_payload", extra={"fields": [d["field"] for d in details]}
        )
        raise AppError(422, "validation_error", "Invalid payload", details=details) from None

    return await process_missed_call(session, event)
