"""WhatsApp Cloud API webhook receiver (Meta).

GET  /api/webhooks/whatsapp   verification handshake (hub.mode / hub.verify_token / hub.challenge)
POST /api/webhooks/whatsapp   inbound messages and delivery statuses

POST order of checks, cheapest and least revealing first:
  1. the receiver is enabled and has its App Secret  2. body size  3. X-Hub-Signature-256 over the
  raw bytes (constant-time)  4. JSON  5. parse (malformed items are skipped, never fatal).
Only then is anything stored. The reply is always 200 for an authentic payload, because Meta
re-delivers anything else for up to 7 days; the AI turn and the reply's delivery run after the
response so Meta is never kept waiting on the model.
"""

import hmac
import json
import logging
from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import SettingsDep
from app.core.config import Settings
from app.core.errors import AppError
from app.db.session import get_session_factory
from app.integrations.calendar.factory import CalendarProviderFactory, get_calendar_factory
from app.integrations.llm.base import LLMClient
from app.integrations.llm.factory import get_llm_resolver_fast as get_llm_resolver
from app.integrations.messaging.base import MessagingProvider
from app.integrations.messaging.factory import get_messaging_provider
from app.integrations.messaging.whatsapp_cloud import (
    SIGNATURE_HEADER,
    parse_webhook,
    verify_signature,
)
from app.services.messaging.dispatcher import dispatch_due
from app.services.messaging.whatsapp_inbound import TurnWork, record_webhook, run_turn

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


@router.get("/whatsapp", response_class=PlainTextResponse)
async def verify(
    settings: SettingsDep,
    mode: Annotated[str | None, Query(alias="hub.mode", max_length=32)] = None,
    token: Annotated[str | None, Query(alias="hub.verify_token", max_length=512)] = None,
    challenge: Annotated[
        str | None, Query(alias="hub.challenge", max_length=128, pattern=r"^[A-Za-z0-9_-]+$")
    ] = None,
) -> PlainTextResponse:
    expected = settings.whatsapp_verify_token
    if expected is None:
        logger.error("whatsapp_verify_not_configured")
        raise AppError(503, "webhook_not_configured", "Webhook receiver is not configured")
    supplied_ok = token is not None and hmac.compare_digest(
        token.encode(), expected.get_secret_value().encode()
    )
    if mode != "subscribe" or not supplied_ok or challenge is None:
        logger.warning("whatsapp_verify_rejected", extra={"mode_ok": mode == "subscribe"})
        raise AppError(403, "verification_failed", "Verification failed")
    return PlainTextResponse(challenge)  # Meta expects the challenge echoed back as the body


@router.post("/whatsapp")
async def receive(
    request: Request,
    background: BackgroundTasks,
    settings: SettingsDep,
    maker: Annotated[async_sessionmaker[AsyncSession], Depends(get_session_factory)],
    llm_resolver: Annotated[Callable[[], LLMClient], Depends(get_llm_resolver)],
    calendar: Annotated[CalendarProviderFactory, Depends(get_calendar_factory)],
    provider: Annotated[MessagingProvider, Depends(get_messaging_provider)],
) -> dict[str, str]:
    secret = settings.whatsapp_app_secret
    if settings.messaging_provider != "whatsapp_cloud" or secret is None:
        logger.error("whatsapp_webhook_not_configured")
        raise AppError(503, "webhook_not_configured", "Webhook receiver is not configured")

    body = await _read_body(request)
    if not verify_signature(secret.get_secret_value(), body, request.headers.get(SIGNATURE_HEADER)):
        logger.warning("whatsapp_signature_rejected")
        raise AppError(401, "invalid_signature", "Invalid webhook signature")

    try:
        payload = json.loads(body)
    except (ValueError, RecursionError):
        raise AppError(400, "invalid_json", "Body is not valid JSON") from None

    parsed = parse_webhook(payload)
    recorded = await record_webhook(maker, parsed)
    logger.info(
        "whatsapp_webhook_received",
        extra={
            "messages": recorded.messages_new,
            "duplicates": recorded.duplicates,
            "ignored": recorded.ignored,
            "statuses_applied": recorded.statuses_applied,
            "statuses_parked": recorded.statuses_parked,
        },
    )
    if recorded.messages_new:  # a turn to run and/or a reply (or notice) to send
        background.add_task(
            _follow_up, maker, settings, llm_resolver, calendar, provider, recorded.work
        )
    return {"status": "ok"}


async def _follow_up(
    maker: async_sessionmaker[AsyncSession],
    settings: Settings,
    llm_resolver: Callable[[], LLMClient],
    calendar: CalendarProviderFactory,
    provider: MessagingProvider,
    work: list[TurnWork],
) -> None:
    """After the 200: run the assistant on each new message, then send what it queued."""
    llm: LLMClient | None = None
    if work:
        try:
            from app.integrations.llm.factory import (
                AINotConfigured,  # local import to avoid circular
            )

            llm = llm_resolver()
        except AINotConfigured:
            llm = None
        except Exception:
            logger.exception("whatsapp_llm_resolver_failed")
            llm = None
    for item in work:
        await run_turn(maker, settings, llm, calendar, item)
    try:
        await dispatch_due(maker, provider, settings, limit=10)
    except Exception:
        # The background worker will pick the queued messages up; nothing is lost.
        logger.exception("whatsapp_dispatch_kick_failed")
