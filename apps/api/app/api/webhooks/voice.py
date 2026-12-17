"""POST|GET /api/webhooks/voice/{provider}: the receiver for every AI voice provider.

Mirrors ``app.api.webhooks.telephony`` in shape (body-size check, provider lookup, authentication,
parsing, business logic per event) but delegates to
``app.services.voice.call_events.handle_voice_event`` for call/tenant bookkeeping and, for any
event that carries customer speech, to ``app.services.voice.turns.run_voice_turn`` - which calls
the existing AI engine (``app.services.ai.engine.handle_customer_message``), unmodified. Kept as
its own self-contained module rather than importing from ``telephony.py``, the same way
``whatsapp.py`` and ``razorpay.py`` each own their body-reading helper independently - the webhook
modules in this codebase do not depend on one another.

This module knows nothing about any vendor; only "mock" exists (Phase B/C/D). The turn itself runs
synchronously in the request, unlike WhatsApp's backgrounded turn: a live call has someone waiting
on the line, so there is no "answer 200 now, reply later" option here.
"""

import base64
import json
import logging
from collections.abc import Callable
from typing import Annotated
from urllib.parse import parse_qsl

from fastapi import APIRouter, Depends, Request

from app.api.deps import SessionDep, SettingsDep
from app.core.config import Settings
from app.core.errors import AppError
from app.integrations.calendar.factory import CalendarProviderFactory, get_calendar_factory
from app.integrations.llm.base import LLMClient
from app.integrations.llm.factory import get_llm_resolver_fast as get_llm_resolver
from app.integrations.voice.base import (
    VoiceEventType,
    VoiceProviderError,
    WebhookAuthError,
    WebhookParseError,
    WebhookRequest,
)
from app.integrations.voice.factory import build_provider
from app.services.voice.call_events import VoiceCallOutcome, handle_voice_event
from app.services.voice.turns import VoiceTurnError, run_voice_turn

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


def _client_ip(request: Request, trusted_hops: int) -> str | None:
    """Same trusted-proxy resolution as ``app.api.webhooks.telephony.client_ip``, kept local so
    this module has no import-time dependency on the telephony webhook."""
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
            else:  # form-encoded, in case a future vendor needs it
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
        # No voice-specific proxy-hop setting exists yet (only "mock" needs no IP check); reuse
        # the generic trusted_proxy_hops used elsewhere, rather than add config nothing reads yet.
        client_ip=_client_ip(request, settings.trusted_proxy_hops),
    )


@router.api_route("/voice/{provider}", methods=["GET", "POST"], include_in_schema=False)
async def receive(
    provider: str,
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    llm_resolver: Annotated[Callable[[], LLMClient], Depends(get_llm_resolver)],
    calendar_factory: Annotated[CalendarProviderFactory, Depends(get_calendar_factory)],
) -> dict[str, object]:
    adapter = build_provider(provider, settings)
    if adapter is None:
        raise AppError(404, "unknown_provider", "Unknown voice provider")
    if not adapter.is_configured():
        logger.error("voice_webhook_not_configured", extra={"provider": provider})
        raise AppError(503, "webhook_not_configured", "Webhook receiver is not configured")
    if request.method == "GET" and not adapter.allows_get:
        raise AppError(405, "method_not_allowed", "Use POST")

    body = await _read_body(request)
    webhook_request = _to_webhook_request(request, body, settings)
    try:
        adapter.authenticate(webhook_request)
    except WebhookAuthError as exc:
        logger.warning("voice_auth_rejected", extra={"provider": provider, "reason": exc.reason})
        raise AppError(401, "invalid_webhook", "Invalid webhook") from None
    try:
        events = adapter.parse(webhook_request)
    except WebhookParseError as exc:
        logger.warning("voice_payload_rejected", extra={"provider": provider, "reason": str(exc)})
        raise AppError(400, "invalid_payload", "The payload could not be used") from None

    outcomes: list[VoiceCallOutcome] = []
    turns: list[dict[str, object]] = []
    for event in events:
        try:
            outcome = await handle_voice_event(session, event, settings)
        except VoiceProviderError as exc:
            # Nothing in Phase C's parse/call-lifecycle path raises this; guarded so a provider
            # action called from there fails the same way telephony's verify() does.
            logger.warning(
                "voice_provider_action_failed",
                extra={"provider": provider, "kind": exc.kind, "reason": str(exc)},
            )
            if exc.retryable:
                raise AppError(503, "voice_provider_unavailable", "Please retry") from None
            raise AppError(
                502, "voice_provider_error", "The voice provider rejected the request"
            ) from None
        outcomes.append(outcome)

        # Speech is the only event type that reaches the AI engine (Phase D). Everything else -
        # call started/ended, silence - is pure call-lifecycle bookkeeping, already done above.
        if event.event_type is not VoiceEventType.SPEECH or outcome.conversation_id is None:
            continue
        if outcome.business_id is None or outcome.call_id is None:
            continue  # pragma: no cover - always set alongside conversation_id
        try:
            llm = llm_resolver()
        except Exception:  # AINotConfigured or similar: run_voice_turn records it and hands off
            llm = None
        try:
            turn = await run_voice_turn(
                session,
                adapter,
                llm,
                settings,
                business_id=outcome.business_id,
                conversation_id=outcome.conversation_id,
                call_id=outcome.call_id,
                speech_text=event.speech_text,
                speech_audio=event.speech_audio,
                speech_audio_encoding=event.speech_audio_encoding,
                calendar_factory=calendar_factory,
            )
        except VoiceTurnError as exc:
            logger.warning("voice_turn_skipped", extra={"provider": provider, "reason": exc.reason})
            turns.append({"call_id": event.call_id, "error": exc.reason})
            continue
        # The audio itself (a base64 payload with its encoding) is a placeholder shape: how a real
        # vendor actually wants the spoken reply delivered (embedded here vs. pushed via its own
        # control API) is an open decision from Phase A, not resolved by choosing a mock provider.
        turns.append(
            {
                "call_id": event.call_id,
                "transcript": turn.transcript,
                "reply_text": turn.reply_text,
                "reply_messages": turn.reply_messages,
                "reply_audio_encoding": (
                    turn.reply_audio.audio_encoding if turn.reply_audio else None
                ),
                "reply_audio_base64": (
                    base64.b64encode(turn.reply_audio.audio).decode("ascii")
                    if turn.reply_audio
                    else None
                ),
                "needs_human": turn.needs_human,
                "handled_by": turn.handled_by,
                "transfer": (
                    {
                        "attempted": turn.transfer.attempted,
                        "transferred": turn.transfer.transferred,
                        "reason": turn.transfer.reason,
                    }
                    if turn.transfer is not None
                    else None
                ),
            }
        )
    return {"status": "ok", "events": len(outcomes), "turns": turns}
