"""POST|GET /api/webhooks/telephony/{provider}: the receiver for every telephony vendor.

This module knows nothing about any vendor. The adapter named in the URL authenticates and reads
the request; :func:`app.services.telephony.call_events.handle_call_event` does the business logic.

Order of checks (cheapest and least revealing first):
  1. provider known / configured / method allowed   2. body size   3. the adapter's authentication
  4. the adapter's parsing   5. the adapter's optional check with the vendor's API   6. business logic.
An unauthenticated caller learns nothing about payload formats or which numbers exist. An
authenticated callback always gets 200 (a call we cannot use is recorded and ignored), except when we
could not confirm it with the vendor (503, so the vendor retries) or the database failed (5xx).
"""

import json
import logging
from typing import Annotated
from urllib.parse import parse_qsl

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import SessionDep, SettingsDep
from app.core.config import Settings
from app.core.errors import AppError
from app.db.session import get_session_factory
from app.integrations.messaging.base import MessagingProvider
from app.integrations.messaging.factory import get_optional_messaging_provider
from app.integrations.telephony.base import (
    VerificationError,
    WebhookAuthError,
    WebhookParseError,
    WebhookRequest,
)
from app.integrations.telephony.factory import build_provider, get_telephony_http_client
from app.services.messaging.dispatcher import dispatch_due
from app.services.telephony.call_events import CallOutcome, handle_call_event

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/webhooks", tags=["webhooks"])

MAX_BODY_BYTES = 64 * 1024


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


def client_ip(request: Request, trusted_hops: int) -> str | None:
    """The caller's address. X-Forwarded-For is only believed for the number of reverse proxies
    that are ours (``trusted_hops``): the entry that many places from the right is the address our
    outermost trusted proxy saw. Anything to its left is client-controlled and ignored."""
    if trusted_hops > 0:
        parts = [
            p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()
        ]
        if len(parts) >= trusted_hops:
            return parts[-trusted_hops]
    return request.client.host if request.client else None


def _to_webhook_request(request: Request, body: bytes, settings: Settings) -> WebhookRequest:
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    form: dict[str, str] = {}
    json_body: object = None
    if body:
        try:
            if content_type == "application/json":
                json_body = json.loads(body)
            else:  # form-encoded is the default for telephony vendors
                form = dict(parse_qsl(body.decode("utf-8"), keep_blank_values=True))
        except (ValueError, RecursionError):
            raise AppError(400, "invalid_body", "The request body could not be read") from None
    return WebhookRequest(
        method=request.method,
        headers={k.lower(): v for k, v in request.headers.items()},
        query=dict(request.query_params),
        form=form,
        json_body=json_body,
        body=body,
        client_ip=client_ip(request, settings.telephony_trusted_proxy_hops),
    )


@router.api_route("/telephony/{provider}", methods=["GET", "POST"], include_in_schema=False)
async def receive(
    provider: str,
    request: Request,
    background: BackgroundTasks,
    session: SessionDep,
    settings: SettingsDep,
    maker: Annotated[async_sessionmaker[AsyncSession], Depends(get_session_factory)],
    http: Annotated[httpx.AsyncClient | None, Depends(get_telephony_http_client)],
    messaging: Annotated[MessagingProvider | None, Depends(get_optional_messaging_provider)],
) -> dict[str, object]:
    adapter = build_provider(provider, settings, http)
    if adapter is None:
        raise AppError(404, "unknown_provider", "Unknown telephony provider")
    if not adapter.is_configured():
        logger.error("telephony_webhook_not_configured", extra={"provider": provider})
        raise AppError(503, "webhook_not_configured", "Webhook receiver is not configured")
    if request.method == "GET" and not adapter.allows_get:
        raise AppError(405, "method_not_allowed", "Use POST")

    body = await _read_body(request)
    webhook_request = _to_webhook_request(request, body, settings)
    try:
        adapter.authenticate(webhook_request)
    except WebhookAuthError as exc:
        logger.warning(
            "telephony_auth_rejected", extra={"provider": provider, "reason": exc.reason}
        )
        raise AppError(401, "invalid_webhook", "Invalid webhook") from None
    try:
        events = adapter.parse(webhook_request)
    except WebhookParseError as exc:
        logger.warning(
            "telephony_payload_rejected", extra={"provider": provider, "reason": str(exc)}
        )
        raise AppError(400, "invalid_payload", "The payload could not be used") from None

    outcomes: list[CallOutcome] = []
    for event in events:
        try:
            await adapter.verify(event)
        except VerificationError as exc:
            logger.warning(
                "telephony_verification_failed",
                extra={"provider": provider, "reason": exc.reason, "transient": exc.transient},
            )
            if exc.transient:  # we could not tell: let the vendor retry rather than lose a customer
                raise AppError(503, "verification_unavailable", "Please retry") from None
            raise AppError(401, "invalid_webhook", "Invalid webhook") from None
        outcomes.append(await handle_call_event(session, event, settings))

    if any(o.followup == "queued" for o in outcomes) and messaging is not None:
        background.add_task(_kick_dispatch, maker, settings, messaging)
    return {"status": "ok", "events": len(outcomes)}


async def _kick_dispatch(
    maker: async_sessionmaker[AsyncSession], settings: Settings, messaging: MessagingProvider
) -> None:
    """Send the queued WhatsApp opening right away (the worker would within seconds anyway)."""
    try:
        await dispatch_due(maker, messaging, settings, limit=5)
    except Exception:
        logger.exception("telephony_dispatch_kick_failed")
