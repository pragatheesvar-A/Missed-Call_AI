"""Structured observability helpers: metric event emission and safe alert logging.

Rules:
  - NEVER log passwords, tokens, API keys, OTPs, OAuth secrets, or payment secrets.
  - Log business_id / request_id for correlation — never raw customer PII.
  - Use structured key=value extras so log aggregators (Datadog, Loki, CloudWatch) can filter.
  - Every metric event is a single logger.info/warning/error call with a machine-readable ``event``
    key, so you can build dashboards or alerts from log queries without a separate metrics SDK.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Generator
from contextlib import contextmanager
from enum import StrEnum
from typing import Any
from uuid import UUID

logger = logging.getLogger("app.observability")


# --------------------------------------------------------------------------- event taxonomy


class AlertLevel(StrEnum):
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


# High-signal event names consumed by log-based alerts (Datadog Monitors / CloudWatch Alarms).
# Keep names stable: renaming breaks existing alert queries.
class Evt(StrEnum):
    # Health
    DB_HEALTH_OK = "db.health_ok"
    DB_HEALTH_FAIL = "db.health_fail"

    # API-level
    API_ERROR_RATE_HIGH = "api.error_rate_high"
    AUTH_FAILURE = "api.auth_failure"

    # AI / LLM
    AI_TURN_OK = "ai.turn_ok"
    AI_TURN_FAIL = "ai.turn_fail"
    AI_RETRY = "ai.turn_retry"
    AI_FALLBACK = "ai.turn_fallback"
    AI_GUARDRAIL_VIOLATION = "ai.guardrail_violation"
    AI_REPEATED_FAILURE = "ai.repeated_failure_alert"

    # Webhooks
    WEBHOOK_SIGNATURE_FAIL = "webhook.signature_fail"
    WEBHOOK_REPLAY_BLOCKED = "webhook.replay_blocked"
    WEBHOOK_PARSE_FAIL = "webhook.parse_fail"
    WEBHOOK_PROCESSING_FAIL = "webhook.processing_fail"

    # WhatsApp
    WHATSAPP_SEND_OK = "whatsapp.send_ok"
    WHATSAPP_SEND_FAIL = "whatsapp.send_fail"
    WHATSAPP_RATE_LIMITED = "whatsapp.rate_limited"
    WHATSAPP_OPT_OUT = "whatsapp.customer_opt_out"

    # Telephony / Voice
    TELEPHONY_MISSED_CALL = "telephony.missed_call"
    TELEPHONY_WEBHOOK_FAIL = "telephony.webhook_fail"
    VOICE_CALL_START = "voice.call_start"
    VOICE_CALL_END = "voice.call_end"
    VOICE_PROVIDER_FAIL = "voice.provider_fail"
    VOICE_HUMAN_TRANSFER = "voice.human_transfer"

    # Calendar / Google
    CALENDAR_SLOT_OK = "calendar.slot_ok"
    CALENDAR_SLOT_FAIL = "calendar.slot_fail"
    CALENDAR_BOOK_OK = "calendar.book_ok"
    CALENDAR_BOOK_FAIL = "calendar.book_fail"
    CALENDAR_OAUTH_FAIL = "calendar.oauth_fail"

    # Background worker / queue
    WORKER_TICK_OK = "worker.tick_ok"
    WORKER_TICK_FAIL = "worker.tick_fail"
    WORKER_BATCH_SENT = "worker.batch_sent"
    WORKER_QUEUE_STUCK = "worker.queue_stuck_alert"

    # Billing
    BILLING_WEBHOOK_OK = "billing.webhook_ok"
    BILLING_WEBHOOK_FAIL = "billing.webhook_fail"
    BILLING_QUOTA_EXCEEDED = "billing.quota_exceeded"


# --------------------------------------------------------------------------- emit helpers


def _emit(
    level: AlertLevel,
    event: Evt | str,
    *,
    business_id: UUID | str | None = None,
    request_id: str | None = None,
    duration_ms: float | None = None,
    **extra: Any,
) -> None:
    """Single entry point for all observability events. Never accepts raw secrets."""
    payload: dict[str, Any] = {"event": str(event)}
    if business_id is not None:
        payload["business_id"] = str(business_id)
    if request_id is not None:
        payload["request_id"] = request_id
    if duration_ms is not None:
        payload["duration_ms"] = round(duration_ms, 2)
    payload.update(extra)

    match level:
        case AlertLevel.INFO:
            logger.info(str(event), extra=payload)
        case AlertLevel.WARNING:
            logger.warning(str(event), extra=payload)
        case AlertLevel.ERROR:
            logger.error(str(event), extra=payload)
        case AlertLevel.CRITICAL:
            logger.critical(str(event), extra=payload)


# --------------------------------------------------------------------------- public surface


def ai_turn_ok(business_id: UUID, *, handled_by: str, duration_ms: float) -> None:
    _emit(
        AlertLevel.INFO,
        Evt.AI_TURN_OK,
        business_id=business_id,
        handled_by=handled_by,
        duration_ms=duration_ms,
    )


def ai_turn_fail(business_id: UUID, *, reason: str, attempt: int) -> None:
    level = AlertLevel.WARNING if attempt < 2 else AlertLevel.ERROR
    _emit(level, Evt.AI_TURN_FAIL, business_id=business_id, reason=reason, attempt=attempt)


def ai_turn_retry(business_id: UUID, *, violations: list[str]) -> None:
    _emit(
        AlertLevel.WARNING,
        Evt.AI_RETRY,
        business_id=business_id,
        violation_count=len(violations),
        violations=violations[:5],
    )


def ai_fallback(business_id: UUID, *, reason: str) -> None:
    """Emitted when the AI could not produce a valid reply and a canned response was used."""
    _emit(AlertLevel.WARNING, Evt.AI_FALLBACK, business_id=business_id, reason=reason)


def ai_guardrail_violation(business_id: UUID, *, codes: list[str]) -> None:
    _emit(
        AlertLevel.WARNING,
        Evt.AI_GUARDRAIL_VIOLATION,
        business_id=business_id,
        violation_codes=codes,
    )


def ai_repeated_failure(business_id: UUID, *, failure_count: int, window_minutes: int) -> None:
    """High-signal alert: AI has failed repeatedly for the same business in a short window."""
    _emit(
        AlertLevel.CRITICAL,
        Evt.AI_REPEATED_FAILURE,
        business_id=business_id,
        failure_count=failure_count,
        window_minutes=window_minutes,
    )


def webhook_signature_fail(provider: str, *, reason: str, path: str) -> None:
    _emit(
        AlertLevel.WARNING, Evt.WEBHOOK_SIGNATURE_FAIL, provider=provider, reason=reason, path=path
    )


def webhook_replay_blocked(provider: str, *, event_id: str) -> None:
    _emit(
        AlertLevel.WARNING,
        Evt.WEBHOOK_REPLAY_BLOCKED,
        provider=provider,
        event_id_prefix=event_id[:16],
    )


def webhook_processing_fail(provider: str, *, reason: str, business_id: UUID | None = None) -> None:
    _emit(
        AlertLevel.ERROR,
        Evt.WEBHOOK_PROCESSING_FAIL,
        provider=provider,
        reason=reason,
        business_id=business_id,
    )


def whatsapp_send_fail(business_id: UUID, *, reason: str, status_code: int | None = None) -> None:
    _emit(
        AlertLevel.ERROR,
        Evt.WHATSAPP_SEND_FAIL,
        business_id=business_id,
        reason=reason,
        status_code=status_code,
    )


def whatsapp_rate_limited(business_id: UUID, *, retry_after: int) -> None:
    _emit(
        AlertLevel.WARNING,
        Evt.WHATSAPP_RATE_LIMITED,
        business_id=business_id,
        retry_after=retry_after,
    )


def telephony_webhook_fail(*, reason: str, provider: str) -> None:
    _emit(AlertLevel.ERROR, Evt.TELEPHONY_WEBHOOK_FAIL, provider=provider, reason=reason)


def voice_provider_fail(business_id: UUID, *, reason: str) -> None:
    _emit(AlertLevel.ERROR, Evt.VOICE_PROVIDER_FAIL, business_id=business_id, reason=reason)


def calendar_fail(business_id: UUID, *, operation: str, reason: str) -> None:
    evt = Evt.CALENDAR_BOOK_FAIL if operation == "book" else Evt.CALENDAR_SLOT_FAIL
    _emit(AlertLevel.ERROR, evt, business_id=business_id, operation=operation, reason=reason)


def calendar_oauth_fail(business_id: UUID, *, reason: str) -> None:
    _emit(AlertLevel.ERROR, Evt.CALENDAR_OAUTH_FAIL, business_id=business_id, reason=reason)


def worker_tick_fail(*, reason: str, tick_number: int) -> None:
    _emit(AlertLevel.ERROR, Evt.WORKER_TICK_FAIL, reason=reason, tick_number=tick_number)


def worker_queue_stuck(*, stuck_count: int, oldest_age_minutes: float) -> None:
    """Alert: messages pending for too long — worker may be stalled."""
    _emit(
        AlertLevel.CRITICAL,
        Evt.WORKER_QUEUE_STUCK,
        stuck_count=stuck_count,
        oldest_age_minutes=round(oldest_age_minutes, 1),
    )


def billing_webhook_fail(*, event_id: str, reason: str) -> None:
    _emit(AlertLevel.ERROR, Evt.BILLING_WEBHOOK_FAIL, event_id_prefix=event_id[:16], reason=reason)


def billing_quota_exceeded(business_id: UUID, *, metric: str) -> None:
    _emit(AlertLevel.WARNING, Evt.BILLING_QUOTA_EXCEEDED, business_id=business_id, metric=metric)


def auth_failure(*, reason: str, path: str) -> None:
    """401/403 events — high rate indicates brute-force or misconfigured client."""
    _emit(AlertLevel.WARNING, Evt.AUTH_FAILURE, reason=reason, path=path)


# --------------------------------------------------------------------------- timing context manager


@contextmanager
def timed_operation(name: str) -> Generator[dict[str, float], None, None]:
    """Context manager that measures wall-clock duration of any block.

    Usage::

        with timed_operation("ai_turn") as t:
            result = await call_model(...)
        # t["ms"] is available after the block
    """
    state: dict[str, float] = {}
    start = time.perf_counter()
    try:
        yield state
    finally:
        state["ms"] = round((time.perf_counter() - start) * 1000, 2)
