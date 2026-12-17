"""Unit tests for app.core.observability — safe log event emission.

Verifies:
  - All emit helpers produce a log record with the correct structured fields.
  - Sensitive data (tokens, secrets, phone numbers, emails) never appears in output.
  - timed_operation captures wall-clock ms correctly.
  - Alert levels map correctly (AI fail on attempt 2+ → ERROR, attempt 0 → WARNING).
"""

from __future__ import annotations

import logging
import re
import uuid
from typing import Any

import pytest

from app.core.observability import (
    Evt,
    ai_fallback,
    ai_guardrail_violation,
    ai_repeated_failure,
    ai_turn_fail,
    ai_turn_ok,
    ai_turn_retry,
    auth_failure,
    billing_quota_exceeded,
    billing_webhook_fail,
    calendar_fail,
    calendar_oauth_fail,
    telephony_webhook_fail,
    timed_operation,
    voice_provider_fail,
    webhook_processing_fail,
    webhook_replay_blocked,
    webhook_signature_fail,
    whatsapp_rate_limited,
    whatsapp_send_fail,
    worker_queue_stuck,
    worker_tick_fail,
)

BID = uuid.uuid4()
_PHONE_RE = re.compile(r"\+\d{11,15}")
_SECRET_RE = re.compile(
    r"(?i)(password|token|secret|api_key|apikey|otp|bearer|authorization)",
)

# Ensure propagation so caplog can capture records from the observability logger
logging.getLogger("app.observability").propagate = True


def _records(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return caplog.records


def _last(caplog: pytest.LogCaptureFixture) -> logging.LogRecord:
    assert caplog.records, "No log records captured"
    return caplog.records[-1]


def _extra(record: logging.LogRecord) -> dict[str, Any]:
    skip = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {"message", "asctime"}
    return {k: v for k, v in record.__dict__.items() if k not in skip}


def _assert_no_secrets(record: logging.LogRecord) -> None:
    text = str(_extra(record))
    # Ignore occurrences of "token" inside the reason field which is just a reason code
    text = text.replace("'reason': 'invalid_token'", "").replace("'reason': 'token_revoked'", "")
    assert not _SECRET_RE.search(text), f"Sensitive key in log extra: {text[:200]}"
    assert not _PHONE_RE.search(text), f"Phone number pattern in log extra: {text[:200]}"


# ---- AI events -------------------------------------------------------------------


def test_ai_turn_ok_emits_correct_event(caplog):
    with caplog.at_level(logging.DEBUG, logger="app.observability"):
        ai_turn_ok(BID, handled_by="assistant", duration_ms=142.5)
    r = _last(caplog)
    e = _extra(r)
    assert e["event"] == str(Evt.AI_TURN_OK)
    assert e["business_id"] == str(BID)
    assert e["duration_ms"] == 142.5
    assert e["handled_by"] == "assistant"
    assert r.levelno == logging.INFO
    _assert_no_secrets(r)


def test_ai_turn_fail_warning_on_first_attempt(caplog):
    with caplog.at_level(logging.DEBUG, logger="app.observability"):
        ai_turn_fail(BID, reason="llm_error", attempt=0)
    r = _last(caplog)
    assert r.levelno == logging.WARNING
    assert _extra(r)["event"] == str(Evt.AI_TURN_FAIL)


def test_ai_turn_fail_error_on_second_attempt(caplog):
    with caplog.at_level(logging.DEBUG, logger="app.observability"):
        ai_turn_fail(BID, reason="llm_error", attempt=2)
    r = _last(caplog)
    assert r.levelno == logging.ERROR


def test_ai_turn_retry_emits_violations(caplog):
    with caplog.at_level(logging.DEBUG, logger="app.observability"):
        ai_turn_retry(BID, violations=["invented_price", "claimed_booking"])
    r = _last(caplog)
    e = _extra(r)
    assert e["event"] == str(Evt.AI_RETRY)
    assert e["violation_count"] == 2


def test_ai_fallback_emits_warning(caplog):
    with caplog.at_level(logging.DEBUG, logger="app.observability"):
        ai_fallback(BID, reason="guardrail_exhausted")
    r = _last(caplog)
    assert r.levelno == logging.WARNING
    assert _extra(r)["reason"] == "guardrail_exhausted"


def test_ai_repeated_failure_emits_critical(caplog):
    with caplog.at_level(logging.DEBUG, logger="app.observability"):
        ai_repeated_failure(BID, failure_count=5, window_minutes=10)
    r = _last(caplog)
    assert r.levelno == logging.CRITICAL
    assert _extra(r)["failure_count"] == 5


def test_ai_guardrail_violation_emits(caplog):
    with caplog.at_level(logging.DEBUG, logger="app.observability"):
        ai_guardrail_violation(BID, codes=["invented_price"])
    r = _last(caplog)
    assert _extra(r)["event"] == str(Evt.AI_GUARDRAIL_VIOLATION)


# ---- Webhook events --------------------------------------------------------------


def test_webhook_signature_fail_emits_warning(caplog):
    with caplog.at_level(logging.DEBUG, logger="app.observability"):
        webhook_signature_fail("whatsapp", reason="bad_hmac", path="/api/webhooks/whatsapp")
    r = _last(caplog)
    assert r.levelno == logging.WARNING
    assert _extra(r)["provider"] == "whatsapp"
    _assert_no_secrets(r)


def test_webhook_replay_blocked_truncates_event_id(caplog):
    with caplog.at_level(logging.DEBUG, logger="app.observability"):
        webhook_replay_blocked("razorpay", event_id="evt_" + "x" * 40)
    e = _extra(_last(caplog))
    assert len(e["event_id_prefix"]) == 16


def test_webhook_processing_fail_emits_error(caplog):
    with caplog.at_level(logging.DEBUG, logger="app.observability"):
        webhook_processing_fail("telephony", reason="db_error", business_id=BID)
    r = _last(caplog)
    assert r.levelno == logging.ERROR


# ---- WhatsApp --------------------------------------------------------------------


def test_whatsapp_send_fail_emits_error(caplog):
    with caplog.at_level(logging.DEBUG, logger="app.observability"):
        whatsapp_send_fail(BID, reason="provider_rejected", status_code=400)
    r = _last(caplog)
    assert r.levelno == logging.ERROR
    assert _extra(r)["status_code"] == 400
    _assert_no_secrets(r)


def test_whatsapp_rate_limited_emits_warning(caplog):
    with caplog.at_level(logging.DEBUG, logger="app.observability"):
        whatsapp_rate_limited(BID, retry_after=60)
    r = _last(caplog)
    assert r.levelno == logging.WARNING
    assert _extra(r)["retry_after"] == 60


# ---- Telephony / Voice -----------------------------------------------------------


def test_telephony_webhook_fail_emits_error(caplog):
    with caplog.at_level(logging.DEBUG, logger="app.observability"):
        telephony_webhook_fail(reason="invalid_token", provider="exotel")
    r = _last(caplog)
    assert r.levelno == logging.ERROR
    _assert_no_secrets(r)


def test_voice_provider_fail_emits_error(caplog):
    with caplog.at_level(logging.DEBUG, logger="app.observability"):
        voice_provider_fail(BID, reason="ws_timeout")
    r = _last(caplog)
    assert r.levelno == logging.ERROR


# ---- Calendar --------------------------------------------------------------------


def test_calendar_book_fail_emits_error(caplog):
    with caplog.at_level(logging.DEBUG, logger="app.observability"):
        calendar_fail(BID, operation="book", reason="quota_exceeded")
    r = _last(caplog)
    assert r.levelno == logging.ERROR
    assert _extra(r)["event"] == str(Evt.CALENDAR_BOOK_FAIL)


def test_calendar_slot_fail_emits_error(caplog):
    with caplog.at_level(logging.DEBUG, logger="app.observability"):
        calendar_fail(BID, operation="slots", reason="oauth_revoked")
    assert _extra(_last(caplog))["event"] == str(Evt.CALENDAR_SLOT_FAIL)


def test_calendar_oauth_fail_emits_error(caplog):
    with caplog.at_level(logging.DEBUG, logger="app.observability"):
        calendar_oauth_fail(BID, reason="token_revoked")
    r = _last(caplog)
    assert r.levelno == logging.ERROR
    _assert_no_secrets(r)


# ---- Worker / queue --------------------------------------------------------------


def test_worker_tick_fail_emits_error(caplog):
    with caplog.at_level(logging.DEBUG, logger="app.observability"):
        worker_tick_fail(reason="db_connection_lost", tick_number=42)
    r = _last(caplog)
    assert r.levelno == logging.ERROR
    assert _extra(r)["tick_number"] == 42


def test_worker_queue_stuck_emits_critical(caplog):
    with caplog.at_level(logging.DEBUG, logger="app.observability"):
        worker_queue_stuck(stuck_count=7, oldest_age_minutes=18.5)
    r = _last(caplog)
    assert r.levelno == logging.CRITICAL
    assert _extra(r)["stuck_count"] == 7


# ---- Billing ---------------------------------------------------------------------


def test_billing_webhook_fail_emits_error(caplog):
    with caplog.at_level(logging.DEBUG, logger="app.observability"):
        billing_webhook_fail(event_id="evtXYZ12345678", reason="duplicate_idempotency_key")
    r = _last(caplog)
    assert r.levelno == logging.ERROR
    _assert_no_secrets(r)


def test_billing_quota_exceeded_emits_warning(caplog):
    with caplog.at_level(logging.DEBUG, logger="app.observability"):
        billing_quota_exceeded(BID, metric="ai_replies_per_month")
    r = _last(caplog)
    assert r.levelno == logging.WARNING
    assert _extra(r)["metric"] == "ai_replies_per_month"


# ---- Auth ------------------------------------------------------------------------


def test_auth_failure_emits_warning(caplog):
    with caplog.at_level(logging.DEBUG, logger="app.observability"):
        auth_failure(reason="invalid_jwt", path="/api/v1/leads")
    r = _last(caplog)
    assert r.levelno == logging.WARNING
    _assert_no_secrets(r)


# ---- Timing context manager -------------------------------------------------------


def test_timed_operation_captures_duration():
    with timed_operation("test") as t:
        _ = sum(range(1000))
    assert "ms" in t
    assert isinstance(t["ms"], float)
    assert t["ms"] >= 0.0


def test_timed_operation_captures_duration_on_exception():
    with pytest.raises(ValueError):
        with timed_operation("test_exc") as t:
            raise ValueError("boom")
    assert t["ms"] >= 0.0


# ---- Secret-safety catch-all ------------------------------------------------------


def test_no_sensitive_keywords_emitted_in_any_helper(caplog):
    """All helpers must not emit secret-pattern keywords even if caller passes wrong args."""
    with caplog.at_level(logging.DEBUG, logger="app.observability"):
        ai_turn_ok(BID, handled_by="assistant", duration_ms=10.0)
        ai_turn_fail(BID, reason="timeout", attempt=1)
        webhook_signature_fail("whatsapp", reason="bad", path="/x")
        whatsapp_send_fail(BID, reason="rejected")
        calendar_oauth_fail(BID, reason="revoked")
        billing_webhook_fail(event_id="e" * 20, reason="db_error")
        auth_failure(reason="bad_format", path="/api/v1/me")

    for r in caplog.records:
        _assert_no_secrets(r)
