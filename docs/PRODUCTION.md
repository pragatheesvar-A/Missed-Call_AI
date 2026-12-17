# MissedCall AI: production guide (Phase 10)

> **Status: NOT launched, and not declared production-ready.** Everything that can be checked on a
> development machine has been checked and passes (section 5). Nothing has been deployed, no live provider
> account has been used, and no third-party security test has been done. Section 10 lists exactly what is
> unproven. Do the launch checklist (section 9) before taking a real customer's money or messages.

Nothing here is legal advice (WhatsApp/telemarketing consent, DPDP Act, GST invoicing): get it reviewed.

See also `docs/TELEPHONY_PRODUCTION.md` (missed-call audit, setup and test procedure), `docs/WHATSAPP_PRODUCTION.md` (WhatsApp audit, setup and test procedure), `docs/PAYMENTS_AUDIT.md` (payment integration audit and production payment checklist) and `docs/SECURITY_AUDIT.md`.

---

## 1. Production architecture

```
                      ┌───────────────────────── Vercel (Next.js 16, apps/web) ─────────────────────────┐
 Owner's browser ───► │ proxy.ts: session refresh + per-request CSP nonce · every page rendered on demand │
                      └──────────────────────────────────────────────────────────────────────────────────┘
        │  Supabase JS (login only, anon key)                │ Bearer JWT (never a cookie: no CSRF surface)
        ▼                                                    ▼
 Supabase Auth  ◄── JWT verify (JWKS / secret) ──  Render web service (FastAPI, apps/api, ONE instance)
                                                    body limit → rate limit → CORS → security headers
                                                    routers: /api/v1 (JWT + tenant + role) · /api/webhooks (signature/token)
                                                    in-process: WhatsApp delivery worker
        ▲  ▲  ▲                                          │            │             │              │
 Meta WhatsApp │  Exotel (call events, URL token)        ▼            ▼             ▼              ▼
 (HMAC sig)    Razorpay (HMAC sig, event id)      Supabase Postgres  Anthropic   Google Calendar  Razorpay API
                                                    (RLS on every    (Claude)    (OAuth, tokens   (subscriptions)
                                                     table, 001–015)              encrypted)
                        Render cron (daily): scripts/purge_old_data.py → Postgres
```

Trust boundaries and what guards each:

| Boundary | Control |
|---|---|
| Browser → API | Supabase JWT (audience, expiry, signature; `alg=none` rejected), tenant resolved from membership, role check per route, CORS allow-list, rate limit, 1 MB body limit |
| Provider → API | Meta: `X-Hub-Signature-256` HMAC over the raw body. Razorpay: HMAC-SHA256 + `x-razorpay-event-id` idempotency + ordering guards. Exotel (no signature exists): secret URL token (rotatable) + optional IP allow-list + optional Call Details API check |
| API → DB | Every query scoped by `business_id`; RLS on all 16 tables as a second wall (for direct PostgREST access); `statement_timeout`-style `command_timeout` 30 s |
| Customer text → model | Treated as data; output guardrails; per-conversation flood guard, turn cap, token cap; human hand-off |
| Secrets | Environment variables on Render/Vercel only. Google refresh tokens encrypted (Fernet). `check:secrets` scans the web build for leaks |

Single instance on purpose: the rate limiter is in-process memory and the delivery worker runs in the API
process. Scaling out needs a shared limiter first (section 10).

---

## 2. Environment variable checklist

`python -m scripts.check_production_config --env-file <file>` validates these (same gate the API runs at boot;
it **refuses to start** on an error). `render.yaml` prompts for every `sync: false` value.

### API (Render)

| Variable | Required | Notes |
|---|---|---|
| `APP_ENV=production` | yes | Enables the boot gate, JSON logs, HSTS/CSP, hides `/docs` |
| `DATABASE_URL` | yes | Supabase connection string, **must** end `?sslmode=require`. Render is IPv4-only: use the pooler string unless you buy Supabase's IPv4 add-on (verify current guidance in Supabase docs) |
| `SUPABASE_URL` | yes | Verifies asymmetric JWTs (JWKS). `SUPABASE_JWT_SECRET` also accepted for legacy HS256 |
| `CORS_ORIGINS`, `FRONTEND_URL` | yes | `https://` only, no localhost, no `*` |
| `ENCRYPTION_KEY` | yes (calendar) | Fernet key. **Never change once tokens are stored**; back it up separately |
| `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL` | yes | Model is a cost decision (section 8) |
| `MESSAGING_PROVIDER=whatsapp_cloud` + `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_APP_SECRET`, `WHATSAPP_VERIFY_TOKEN` | yes | System-user token, not the 24 h test token |
| `EXOTEL_WEBHOOK_TOKEN` (≥ 24 chars), `EXOTEL_ALLOWED_IPS`, `EXOTEL_API_SUBDOMAIN` | if Exotel | Ask Exotel support for their source IPs |
| `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`, `RAZORPAY_PLAN_ID_STARTER/GROWTH/PRO` | yes | Webhook secret ≠ key secret. Plan ids from `python -m scripts.sync_razorpay_plans --create` |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI` | if calendar | Redirect must be registered in Google Cloud |
| `TRUSTED_PROXY_HOPS=1`, `TELEPHONY_TRUSTED_PROXY_HOPS=1` | yes | Render's edge is one proxy. Wrong values break rate limits and IP allow-lists |
| `BILLING_ENFORCED=true` | yes | The API refuses `false` in production |
| `SENTRY_DSN` | recommended | Off if unset. Events are scrubbed (see section 6) |
| `PYTHON_VERSION` (Render) | yes | Fully qualified, e.g. `3.13.5` |
| Leave **unset**: `WEBHOOK_SIGNING_SECRET`, `TELEPHONY_MOCK_SECRET`, `N8N_*`, `STRIPE_*` | | Dev/legacy; the first two are warned about / refused |

### Web (Vercel)

| Variable | Notes |
|---|---|
| `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY` | Public by design. Never put a service-role key here |
| `NEXT_PUBLIC_API_BASE_URL` | `https://<render-host>`; also feeds the CSP `connect-src` |
| `NEXT_PUBLIC_ENABLE_DEV_TOOLS=false` | The API refuses dev endpoints in production regardless |

---

## 3. Deployment commands

Order matters: database → API → web → provider webhooks → verify.

```bash
# 0. Gate (from apps/api). Use a copy of your production values in a file that is NOT committed.
python -m scripts.check_production_config --env-file prod.env        # exit 1 = fix first

# 1. Database (Supabase). Create the project (same region as Render), then from the repo root:
npx supabase login
npx supabase link --project-ref <ref>
npx supabase db push --dry-run        # shows which of 001–015 would run
npx supabase db push                  # applies them, in order

# 2. API on Render: New → Blueprint → select this repo (render.yaml). Fill the prompted secrets.
#    Start command is already set: uvicorn app.main:app --host 0.0.0.0 --port $PORT --no-proxy-headers --no-server-header

# 3. Web on Vercel: Import the repo, Root Directory = apps/web, framework Next.js, add the 4 env vars, Deploy.
#    (CLI alternative: cd apps/web && vercel link && vercel --prod)

# 4. Razorpay plans, once, then paste the printed ids into Render
python -m scripts.sync_razorpay_plans --create

# 5. Point the providers at the API
#    Meta:     callback  https://<api>/api/webhooks/whatsapp            verify token = WHATSAPP_VERIFY_TOKEN
#    Exotel:   https://<api>/api/webhooks/telephony/exotel?token=<EXOTEL_WEBHOOK_TOKEN>
#    Razorpay: https://<api>/api/webhooks/razorpay   (events listed in apps/api/.env.example)
#    Supabase Auth: Site URL = web URL; add <web>/auth/callback to redirect URLs
#    Supabase Auth email (REQUIRED, or new owners never get their verification code): Supabase's
#      built-in sender is for testing only (tight hourly limit, and it may only deliver to your own team's
#      addresses; check current Supabase docs). Dashboard -> Authentication -> Emails -> SMTP Settings:
#      host/port/user/password from your email provider (Resend, Brevo, Amazon SES...), sender
#      no-reply@<your domain> on a domain verified with that provider (SPF/DKIM), sender name "MissedCall AI".
#      Then paste supabase/templates/confirmation.html and recovery.html into Authentication -> Emails ->
#      Templates, and match the local auth settings: confirm email ON, OTP length 6, OTP expiry 600 s,
#      minimum password 10 with lower+upper+digits. Test by signing up with a real inbox you own.
#    Google:   add GOOGLE_REDIRECT_URI as an authorised redirect

# 6. Verify the live deployment (read-only)
python -m scripts.smoke_test https://<api> --origin https://<web>
```

Rollback: Render → previous deploy → Rollback. Web: Vercel → previous deployment → Promote. **Migrations have
no "down"**: roll the database forward with a fix, or restore a backup (section 4).

---

## 4. Database migration and backup instructions

* Files: `supabase/migrations/20260920000001` … `20260921000015`. Plain SQL, applied in filename order, each once.
  `013` only adds indexes (`create index if not exists`), so it is safe to re-run. `014` adds one nullable column
  (`business_settings.average_job_value_paise`, `add column if not exists`), also safe to re-run.
* **Before every production migration**: take a backup, and apply it to a staging project (or a Supabase branch)
  first. The test suite rebuilds a scratch database from these same files on every run, so they are known to apply
  cleanly to an empty database. That is **not** the same as applying to a database with data.
* Supabase's own backups: daily, 7-day retention on Pro; point-in-time recovery is a paid add-on
  (prices in section 8). Whether your plan includes what you need is something to confirm in your dashboard.
* Extra logical backup (recommended before risky changes), from a machine with `pg_dump` 17:

  ```bash
  pg_dump "$DIRECT_DATABASE_URL" --schema=public -Fc -f missedcall-$(date +%F).dump
  ```

* **Restore drill (performed locally, 21 Sep 2026)**: a dump of the dev database (`public` + `auth`) was restored
  into a brand-new database and compared with the source. Recovered: all rows (64 leads, 128 messages), all 16
  RLS policies, RLS enabled on every table, and the appointment **exclusion constraint** (the anti-double-booking
  guarantee). What the drill found, and what to do about it:
  1. The exclusion constraint needs the `btree_gist` extension. **Create it in the target first**
     (`create schema extensions; create extension btree_gist with schema extensions;`), otherwise `pg_restore`
     prints an error, carries on, and you silently lose the constraint. Use `--exit-on-error` so it cannot.
  2. Restore into an empty database: `drop schema public cascade;` first, do not use `--clean`.
  3. Do not try to restore Supabase's managed `auth` schema yourself (it needs Supabase's internal roles and
     fails on `ALTER DEFAULT PRIVILEGES`). Recover auth users with Supabase's backups/PITR.
  4. After any restore run the schema audit: `pytest tests/integration/test_schema_audit.py` against it (set
     `TEST_DATABASE_URL`; note it rebuilds a `*_test` database, so point it at a scratch one).
  What was **not** tested: restoring from Supabase's own hosted backups or PITR.
* Retention: `scripts/purge_old_data.py` (daily cron) deletes webhook-ledger rows older than 90 days and call-log
  rows older than 730 days. Conversations are kept until the owner erases a customer:
  `DELETE /api/v1/privacy/customers/{id}` (admin only; removes lead, conversation, messages, appointments and the
  call-log rows for that number). It does not delete events already in the owner's Google Calendar.

Query performance (`python -m scripts.perf_check`, throwaway DB, 20,000 leads and 100,000 messages in the largest
tenant, 50,000 ledger rows): all ten hot queries ≤ 3.9 ms; lead list 0.09 ms; duplicate-webhook check 0.01 ms.
The two slowest are per-tenant counts (~2.5–3.9 ms) and the free-text search is business-scoped `ILIKE`
(0.6 ms here, but it scans that tenant's leads, so revisit if one tenant reaches hundreds of thousands).
Synthetic data on a laptop: treat as "no obvious index gaps", not as a capacity promise.

---

## 5. Testing checklist

| Check | Command | Result on 21 Sep 2026 |
|---|---|---|
| API lint / format | `cd apps/api && ruff check . && ruff format --check .` | pass |
| API types (strict) | `mypy app scripts` | pass, 137 files |
| API unit + integration + API + workflow tests | `pytest -q` (needs local Postgres: `npx supabase start`) | **1169 passed, 0 failed** |
| Web types / lint | `cd apps/web && npm run typecheck && npm run lint` | pass |
| Web unit + a11y tests | `npm test` | 136 passed (14 files) |
| Web production build | `npm run build` | pass; all pages dynamic (needed for CSP nonces) |
| Secret leakage in web bundle | `npm run check:secrets` | pass |
| Dependency audit (API runtime pins) | `pip-audit -r requirements.txt --strict` | no known vulnerabilities |
| Dependency audit (web, production) | `npm audit --omit=dev` | 0 vulnerabilities |
| Query performance | `python -m scripts.perf_check` | pass (section 4) |
| Post-deploy smoke | `python -m scripts.smoke_test <api-url>` | script verified locally (16/21 in dev mode, the 5 misses were the production-only checks and unconfigured providers, all explained); **not run against a real deployment** |

Coverage of the areas you listed: unit (guardrails, prompts, phone, billing, adapters, HTTP security, prod
config), integration/API (every phase), critical workflows (`test_critical_workflows.py`: missed call → WhatsApp
opener → customer reply → AI reply → dashboard; provider retries never duplicate; tenant isolation; forged
webhooks; AI outage), schema audit (`test_schema_audit.py`), security posture (`test_security_posture.py`),
AI safety (`test_ai_safety.py`), privacy (`test_privacy.py`). Earlier phases also ran real-server end-to-end
drivers against fake Meta/Exotel/Razorpay servers. **No browser end-to-end suite exists** (no Playwright/Cypress):
a headless Edge load of `/login` under the production CSP showed no violations, and that is the extent of it.

CI: `.github/workflows/ci.yml` runs all of the above except perf/smoke. It has **never run on GitHub**.

---

## 6. Security checklist

Verified by an automated test (file in `apps/api/tests` or `apps/web/tests`):

- [x] Every `/api/v1` operation (discovered from the OpenAPI schema; more than 40) rejects a request with no token (the callback for Google's
      redirect is the one deliberate exception, authenticated by a signed `state`): `test_security_posture`
- [x] Forged, expired, wrong-audience, no-subject and `alg=none` JWTs → 401
- [x] Tenant isolation: another business gets 404 on leads, conversations, erasure, etc.; role checks (agent cannot
      erase / change billing): `test_tenancy_and_roles`, `test_privacy`, `test_critical_workflows`
- [x] Webhooks: bad/missing signatures rejected and store nothing (Meta, Razorpay, Exotel); duplicates ignored;
      out-of-order Razorpay events guarded
- [x] Payment status is changed only by a verified webhook, never by the browser
- [x] Security headers on every response; HSTS + lock-down CSP in production; `Cache-Control: no-store` on `/api/`;
      no `Server` banner; `/docs` and `/openapi.json` hidden in production
- [x] CORS: only the configured origins, no credentials; foreign origin gets nothing
- [x] Body-size limit (413) including chunked bodies with no `Content-Length` (a real bug found and fixed in
      Phase 10: such a body used to be truncated and processed)
- [x] Rate limiting: general / sensitive-write / webhook buckets, `Retry-After`, spoofed `X-Forwarded-For` cannot
      evade it behind the declared proxy count
- [x] SQL injection: SQLAlchemy bound parameters; metacharacter input stored as data. XSS: API returns JSON only;
      React escapes; nonce-based CSP with no inline/eval scripts (checked in a running production build)
- [x] CSRF: not applicable to bearer-token auth (no auth cookies on the API; CORS credentials off)
- [x] Errors do not leak internals (500s, validation, readiness)
- [x] Prompt-injection: customer text never enters the system prompt; replies containing leaked instructions, links,
      e-mails or requests for OTP/card/Aadhaar/UPI PIN are blocked and corrected; repeated failure → human
- [x] AI cost/abuse: per-minute flood guard, turn cap, output-token cap, oversized-message refusal, plan quotas
- [x] DB: RLS on all tables, no `anon` privileges, no client writes, primary keys, business_id FK with cascade,
      every FK indexed, definer functions pin `search_path`
- [x] Monitoring privacy: real Sentry pipeline test shows no phone numbers, e-mails or stack-frame local variables
      leave the process (Phase 10 found the SDK sent frame locals by default; now disabled and scrubbed)
- [x] Production boot gate refuses unsafe config (localhost/`http` origins, no TLS DB, missing Razorpay plan ids …)

**Not verified / your job before launch:**

- [ ] Real accounts: Meta, Exotel, Razorpay, Google, Anthropic, Supabase Auth email settings
- [ ] Razorpay Checkout under the CSP (`*.razorpay.com` allowed from community reports, not Razorpay docs); the
      app falls back to Razorpay's hosted page if the script is blocked
- [ ] Use a dedicated least-privilege Postgres role for `DATABASE_URL`, not `postgres` (the API scopes by tenant
      in code; RLS only protects direct PostgREST access). Not implemented or tested
- [ ] Supabase Auth hardening: email confirmation on, password policy, decide whether open sign-up is wanted
- [ ] Independent penetration test; the rate limiter is per process; WAF/DDoS protection is Render/Vercel's, unreviewed
- [ ] Secret rotation runbook exercised (Exotel token rotation is supported and tested; others are manual)
- [ ] Legal: WhatsApp opt-in basis, DPDP notice/retention, GST invoices (not implemented), Terms/Privacy pages (drafts built at `/terms` and `/privacy`: NOT reviewed by a lawyer; name the operating company, jurisdiction and contact before launch)

---

## 7. Monitoring checklist

- [ ] Uptime monitor on `GET https://<api>/readyz` (checks the database) every 1–5 min; Render's own health check
      uses `/healthz` (liveness) on purpose so a database blip does not restart the service
- [ ] Sentry (or similar) via `SENTRY_DSN`; alert on new issues and error-rate spikes
- [ ] Render: log stream/drain (JSON lines with `request_id`), alerts on deploy failure and restarts
- [ ] Anthropic Console: set a monthly spend limit and an alert; watch the model actually used
- [ ] Razorpay dashboard: webhook delivery failures and failed payments; Meta: webhook errors and template status;
      Exotel: callback failures
- [ ] Supabase: database CPU, disk, connection count, backup status
- [ ] Web: Vercel deployment/error logs

Operational queries (run in the Supabase SQL editor; all columns exist in the schema):

```sql
-- Webhooks that failed in the last hour
select provider, event_type, error, received_at from webhook_events
 where status = 'failed' and received_at > now() - interval '1 hour' order by received_at desc;
-- Outbound messages stuck in the queue
select id, business_id, created_at, next_attempt_at from messages
 where direction = 'outbound' and status = 'queued' and created_at < now() - interval '10 minutes';
-- Messages that failed to send today
select error_code, count(*) from messages where status = 'failed' and created_at > now() - interval '1 day' group by 1;
-- Conversations waiting for a human
select business_id, count(*) from conversations where needs_human group by 1;
-- Real AI cost inputs: average tokens per generated reply, last 7 days
select count(*) replies,
       round(avg((ai_metadata->>'input_tokens')::int)) avg_in,
       round(avg((ai_metadata->>'output_tokens')::int)) avg_out,
       round(avg((ai_metadata->>'cache_read_tokens')::int)) avg_cached
  from messages where sender_type = 'ai' and ai_metadata ? 'input_tokens' and created_at > now() - interval '7 days';
```

---

## 8. Estimated recurring infrastructure cost

Prices were read from vendors' pages on 21 Sep 2026 unless marked. **Unverified** = a third-party summary or no
public number. USD; convert at the current rate (not looked up).

| Item | Monthly | Source / status |
|---|---|---|
| Vercel Pro (1 seat). Hobby is "personal, non-commercial use", so a paid product needs Pro | $20 | vercel.com/pricing |
| Render web service, Starter (0.5 CPU / 512 MB) | $7 | **Unverified**: third-party summary; Render's page did not render |
| Render cron job (daily purge) | small | **Unverified**: check Render's cron minimum |
| Supabase Pro (8 GB DB, 250 GB egress, 100k MAU, 7-day daily backups) | $25 | supabase.com/pricing |
| Supabase compute add-ons: Micro $10, Small $15, Medium $60 | 0–15 | listed as add-ons; whether Pro's included credit covers Micro is **unverified** |
| Supabase PITR add-on (7-day) | $100 | supabase.com/pricing. Optional but is the real "restore to 10 minutes ago" |
| Error tracking, uptime monitor, domain | ~0–10 | **Unverified**: free tiers exist; not looked up |
| **Fixed floor** | **≈ $52–$60** (≈ $150+ with PITR) | |

Usage-based (scales with customers):

| Item | Rate | Note |
|---|---|---|
| Claude API | Opus 5 **$5 / $25** per MTok in/out; Sonnet 5 **$2 / $10**; Haiku 4.5 $1 / $5; cache reads 0.1× | platform.claude.com pricing. The code default is `claude-opus-5` |
| WhatsApp Business Platform | per delivered message by category; **customer-service replies inside 24 h of the customer's message are free** | Meta's page shows no India rate without its calculator: **unverified**. The missed-call opener is a *template*, which is paid |
| Razorpay | 2% per domestic transaction + 18% GST on that fee (as shown); card subscriptions "0.9% + platform fees"; UPI AutoPay / eMandate "on request" | razorpay.com/pricing: confirm your recurring rate in writing |
| Exotel | number rental + per-minute | Not public (sales quote): **unverified** |

**Read this before launch: AI cost can exceed revenue at full plan usage.** Each plan caps AI replies per
month (`app/billing/plans.py`: Starter 500, Growth 3,000, Pro 15,000). The launch prices are ₹2,999 / ₹5,999 /
₹9,999 a month (about $35 / $70 / $118 at an assumed ~₹85 per US dollar, which you should replace with the
current rate). Using an **assumed, not measured** ~4k input + ~1k output tokens per reply:

| Model | ≈ cost per reply | Starter at 500 | Growth at 3,000 | Pro at 15,000 |
|---|---|---|---|---|
| claude-opus-5 | $0.045 | ≈ $22 | ≈ $135 | ≈ $675 |
| claude-sonnet-5 | $0.018 | ≈ $9 | ≈ $54 | ≈ $270 |

A trial has its own allowances (30 leads, 200 assistant replies, 1 number: `TRIAL_LIMITS` in `plans.py`), so its worst case is about $9 on Opus and $4 on Sonnet, not the Pro figures below.

At full quota: Starter is covered on either model; **Growth is covered only on Sonnet, and Pro is not covered
on either** (before Razorpay fees and GST, which come on top of the price). Real tenants rarely hit quota, and
prompt caching (already on) cuts input cost, but the Growth and Pro reply quotas are a business risk until you
have real numbers: run the token-usage query in section 7 during your pilot, then lower the quotas (or raise
the prices) in `plans.py`, the single place they live. Whether prices are quoted with or without GST is also
unresolved, and is not encoded anywhere: Razorpay charges exactly the amount in the catalogue.

---

## 9. Launch checklist

Blockers: do all of these; several need your accounts and cannot be done from this repository.

- [ ] Pilot with 1–3 friendly businesses on **Razorpay test mode + a WhatsApp test number**, watching section 7
- [ ] `scripts.check_production_config` → OK; `scripts.smoke_test` against the deployed API → all PASS
- [ ] Supabase: project in the right region, backups confirmed, PITR decided, auth email/password settings set,
      a staging project used for the first `db push`
- [ ] Real prices and quotas chosen from measured token usage (section 8), Razorpay plans re-synced
- [ ] WhatsApp: business verified, message templates (`missed_call_v1`, `follow_up_v1` in the fixtures) **submitted
      and approved by Meta**. The template JSON shape is unverified against a live account
- [ ] Exotel number/flow live, IP allow-list obtained; each business's caller-consent attestation understood
      (auto follow-up stays off until they attest)
- [ ] Razorpay live keys + webhook secret; one real end-to-end payment, failure and cancellation checked
- [ ] Google OAuth consent screen (calendar scope may need Google verification for public use; unchecked)
- [ ] Legal: have a lawyer review the draft `/terms` and `/privacy` pages (add company name, address, courts, grievance contact under the DPDP Act), decide the GST invoice approach, set `NEXT_PUBLIC_SUPPORT_EMAIL`
- [ ] Monitoring and alerts from section 7 wired and tested by causing a failure
- [ ] One person can find and act on: a failed deploy, a stuck queue, a leaked secret (rotate: `ENCRYPTION_KEY`
      needs a re-encrypt plan because stored tokens become unreadable)
- [ ] Decide scale-out plan before a second API instance (section 10)

---

## 10. Known limitations and unproven items

1. **Nothing has run in production**: no Render/Vercel/Supabase deployment, no CI run on GitHub, no live Meta,
   Exotel, Razorpay, Google or Anthropic calls in this phase's testing (providers are mocked/faked).
2. **Rate limiting is per process.** With more than one instance each keeps its own counters. Add a shared
   limiter (Redis or an edge WAF) before scaling out; the delivery worker also assumes one instance.
3. **No browser E2E suite**; accessibility checked by axe-core in jsdom (colour contrast is not checked there).
4. **Pricing/cost numbers** in section 8 marked unverified are exactly that; token cost is an assumption.
5. WhatsApp template JSON, Razorpay retry policy details and the Razorpay Checkout CSP host list are unverified
   against live accounts/official docs.
6. **GST-compliant invoicing and a formal data-processing agreement: not built.** Terms and Privacy pages exist as drafts only (not legal advice, not lawyer-reviewed).
7. `vitest` (dev-only) has 2 moderate advisories; fixing means a breaking major upgrade, deferred.
8. Backups: a logical restore was drilled locally; Supabase-hosted backup/PITR restore was not.
9. `DATABASE_URL` should use a least-privilege role; not implemented.
10. Dependencies are pinned to what the tests ran (Python 3.13); `uvloop` is not pinned, so uvicorn uses asyncio's
    default loop (fine, slightly slower).
11. **Owner insights and replying** (added later; see README): rules and endpoints are covered by unit and
    integration tests and were checked in a real browser, but the suggested reply has only run against the
    keyword fake, never real Claude, so draft *quality* is unknown (the guardrails are tested, tone is not).
    `suggest-reply` has no per-user rate limit beyond the monthly assistant-reply allowance, and each call
    spends one of those replies. An owner reply is delivered by the WhatsApp dispatcher, so it is subject to
    the 24-hour window and template rules like every other message; this has not run against live WhatsApp.
    The revenue figure is an estimate from one owner-entered average, not measured revenue.
12. Windows can reserve the local Supabase ports again after a reboot (it happened at 55270-55769); the project
    now uses 56320-56329. If Docker reports "ports are not available", see the README's local ports note.

## Appendix: what Phase 10 found and fixed

| Finding | Fix |
|---|---|
| No CSP/HSTS on the web app; a naive nonce CSP would have **blocked all scripts** because pages were prerendered (only visible in a real build) | Per-request nonce CSP in `proxy.ts`; root layout awaits `connection()`; verified 13/13 scripts nonced in a running build |
| No rate limiting, body limit, secure headers, DB timeouts on the API | `app/core/http_security.py`, pool/timeout settings |
| Chunked oversized bodies were truncated then processed | Middleware now answers 413 and aborts the handler |
| Sentry would have sent stack-frame local variables (customer messages, numbers) | Disabled + scrubbed; tested through the real SDK |
| 12 foreign keys without an index | Migration 013 + a schema-audit test that fails on any new one |
| Model could echo instructions, links, or ask for OTP/card/Aadhaar | New output guardrails + tests |
| No per-conversation flood control on the model | `ai_max_inbound_per_minute` guard |
| No way to erase a customer or purge old data | Erasure endpoint, retention script |
| `requirements.txt` was a UTF-16 dev-environment freeze | Clean pinned runtime file, verified by installing in a fresh venv |
| No CI / deploy config | `ci.yml`, `render.yaml` (untested on the platforms) |
| Restore silently drops the double-booking constraint without `btree_gist` | Runbook in section 4 |
