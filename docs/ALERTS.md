# Phase 15 — Alert Rules Reference

## Overview
Structured alerts powered by `app.core.observability` — all derived from log query patterns.
Add these queries to Datadog Monitors, CloudWatch Log Metric Filters, or Grafana Loki alerts.

## Critical Alerts (Page On-Call Immediately)

### 1. AI Repeated Failure
- **Query**: `event:ai.repeated_failure_alert`
- **Threshold**: ≥ 1 occurrence in 5 minutes
- **Action**: Check Anthropic API status; verify API key; review recent prompt logs.

### 2. Messaging Worker Queue Stuck
- **Query**: `event:worker.queue_stuck_alert oldest_age_minutes:>15`
- **Threshold**: ≥ 1 occurrence in 10 minutes
- **Action**: Check worker process health; verify DB connectivity; inspect messaging dispatch loop.

### 3. Database Health Failure
- **Query**: `event:db.health_fail`
- **Threshold**: ≥ 3 occurrences in 2 minutes
- **Action**: Check Supabase status; verify DATABASE_URL connection pool; check PgBouncer.

---

## High Severity Alerts (Respond Within 30 Minutes)

### 4. High Webhook Signature Failure Rate
- **Query**: `event:webhook.signature_fail provider:*`
- **Threshold**: ≥ 10 occurrences per minute per provider
- **Action**: Verify provider webhook secret matches; check for replay attacks; review IP allowlist.

### 5. Razorpay Billing Webhook Failures
- **Query**: `event:billing.webhook_fail`
- **Threshold**: ≥ 3 failures in 5 minutes
- **Action**: Confirm `RAZORPAY_WEBHOOK_SECRET` is correct; verify Razorpay IP range; check idempotency table.

### 6. Calendar OAuth Failures
- **Query**: `event:calendar.oauth_fail`
- **Threshold**: ≥ 5 occurrences in 10 minutes
- **Action**: Google OAuth tokens may be expired/revoked; prompt business owner to re-connect calendar.

### 7. WhatsApp Send Failures
- **Query**: `event:whatsapp.send_fail`
- **Threshold**: ≥ 20 per 5 minutes
- **Action**: Check Meta WhatsApp Business API status; verify access token is not expired.

---

## Warning Alerts (Review During Business Hours)

### 8. AI Guardrail Violations (Frequent)
- **Query**: `event:ai.guardrail_violation`
- **Threshold**: ≥ 50 per hour per `business_id`
- **Action**: Review system prompt for the affected business; check for prompt injection attempts.

### 9. Authentication Failure Spike
- **Query**: `event:api.auth_failure`
- **Threshold**: ≥ 100 per 5 minutes from a single source IP
- **Action**: May indicate brute-force; review rate limiting; consider blocking source IP at edge.

### 10. WhatsApp Rate Limiting
- **Query**: `event:whatsapp.rate_limited`
- **Threshold**: ≥ 10 per hour
- **Action**: Reduce messaging batch size; implement backoff; review Meta tier limits.

### 11. Billing Quota Exceeded
- **Query**: `event:billing.quota_exceeded metric:*`
- **Threshold**: ≥ 1 occurrence (alert immediately to prompt upgrade)
- **Action**: Notify business owner via email/dashboard; show upgrade CTA.

---

## Health Check Endpoints

| Endpoint | Purpose | Expected Response |
|:---|:---|:---|
| `GET /healthz` | Liveness probe (process alive) | `{"status":"ok"}` HTTP 200 |
| `GET /readyz` | Readiness probe (DB connection) | `{"status":"ready"}` HTTP 200 |

---

## Log Field Conventions

Every observability event includes these standard structured fields:

| Field | Type | Description |
|:---|:---|:---|
| `event` | string | Machine-readable event name from `Evt` enum |
| `level` | string | Log level: INFO / WARNING / ERROR / CRITICAL |
| `ts` | ISO-8601 | UTC timestamp |
| `business_id` | UUID | Tenant identifier for correlation (never customer PII) |
| `request_id` | string | Per-request correlation ID from `X-Request-Id` header |
| `duration_ms` | float | Wall-clock time of the operation in milliseconds |

## Privacy Guarantees

The following are **NEVER** logged:
- Customer phone numbers (scrubbed to `[number]` via `scrub_text`)
- Customer email addresses (scrubbed to `[email]`)
- API keys, OAuth tokens, webhook secrets, payment secrets
- OTPs, passwords, or authentication credentials
- WhatsApp message body text
- AI prompt/response content
