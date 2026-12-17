# MissedCall AI

> An AI receptionist for local service businesses. When a customer calls and nobody picks up, MissedCall AI
> messages them on WhatsApp, qualifies the job, books the appointment and tells the owner, all in seconds.

```
missed call → lead → WhatsApp → AI conversation → qualification → appointment → owner notification → dashboard
```

**Status:** all planned phases (1-10) are built and pass their checks locally. Nothing is deployed, and no live
provider account (WhatsApp, Exotel, Razorpay, Google Calendar) has been exercised end-to-end. See
[docs/PRODUCTION.md](docs/PRODUCTION.md) for what is proven and what is not.

**Full specification:** [docs/SPEC.md](docs/SPEC.md) · **Architecture:** [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)

## Features

| Area | What it does |
|---|---|
| Missed-call capture | Exotel / signed webhook creates a lead; idempotent; consent-gated follow-up |
| AI conversation | Claude replies on WhatsApp, extracts name / service / location / time; never invents prices or bookings |
| Qualification | Deterministic 0-100 score, stage and reasons (rules in code, not the AI) |
| Appointments | Slots from working hours + calendar; "booked" only after the calendar confirms |
| Owner dashboard | KPIs, funnel, *do this now* actions, revenue recovered, missed-hours heatmap, CSV export, take-over and reply |
| Public directory | Opt-in listings, search by trade and city, business profile pages, reviews, customer accounts |
| Billing | Starter / Growth / Pro, 14-day trial, Razorpay subscriptions verified by signed webhooks |
| Privacy & security | Tenant isolation, audit trail, opt-out, customer erasure, strict CSP, rate limits |

## Tech stack

- **Web:** Next.js 16 (App Router), TypeScript, Tailwind, SWR, vitest
- **API:** FastAPI, async SQLAlchemy 2 + asyncpg, Pydantic v2, pytest
- **Data/Auth:** Supabase (Postgres + GoTrue); SQL migrations are the schema source of truth
- **Integrations:** Anthropic Claude, WhatsApp Cloud API, Exotel, Google Calendar, Razorpay, Google Maps
- **Deploy targets:** Vercel (web), Render (`render.yaml`, API), Supabase

## Quick start (Windows / macOS / Linux)

Prerequisites: Node 20+, Python 3.11+, Docker Desktop (running).

```bash
git clone https://github.com/pragatheesvar-A/Missed-Call_AI.git && cd Missed-Call_AI

# 1. Database + auth
npx supabase start                      # note the keys it prints

# 2. API  (http://localhost:8010, docs at /docs)
cd apps/api
python -m venv .venv && .venv/Scripts/activate      # macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env                    # PowerShell: Copy-Item .env.example .env  (then fill the values below)
python -m uvicorn app.main:app --reload --port 8010

# 3. Web  (http://localhost:3000)
cd ../web
npm install
cp .env.example .env.local              # set the Supabase URL/key and NEXT_PUBLIC_API_BASE_URL=http://localhost:8010
npm run dev
```

Open http://localhost:3000, sign up, finish onboarding, then use **Load demo data** and **Test missed call**.
Verification emails in local development are read in the Supabase inbox at http://127.0.0.1:56324.
Detailed `.env` values, optional fake providers (WhatsApp, Razorpay, Anthropic) and per-feature walkthroughs follow below.

## Repository layout

```
apps/web      Next.js dashboard, public directory and marketing pages
apps/api      FastAPI: REST API, webhooks, services, provider adapters, operator scripts
supabase/     SQL migrations and local stack config
docs/         SPEC, architecture, production, security, payments, WhatsApp, telephony
infra/ n8n/   Deployment helpers and workflow exports
.github/      CI workflow
```

## Documentation index

[SPEC](docs/SPEC.md) · [Architecture](docs/ARCHITECTURE.md) · [Production guide](docs/PRODUCTION.md) ·
[WhatsApp](docs/WHATSAPP_PRODUCTION.md) · [Telephony](docs/TELEPHONY_PRODUCTION.md) · [Payments audit](docs/PAYMENTS_AUDIT.md) ·
[Security audit](docs/SECURITY_AUDIT.md) · [Alerts](docs/ALERTS.md) · [Sample conversations](docs/SAMPLE_CONVERSATIONS.md)

## Contributing notes

- Never commit `.env` files (they are git-ignored). Keep real keys out of `.env.example`.
- One `AsyncSession` cannot run concurrent statements: do not `asyncio.gather` queries on the same session, and `commit()` explicitly after writes.
- Run `ruff check`, `pytest`, `npm run typecheck`, `npm run lint` and `npm test` before opening a PR. Do not run two `pytest` sessions at once (they share the `missedcall_test` database).

---

# Detailed guides

## Run it locally

Prerequisites: Node 20+, Python 3.11+, Docker Desktop (running).

```bash
# 1. Local Supabase (Postgres + Auth). Applies supabase/migrations automatically.
npx supabase start          # first run pulls images; prints the API URL, anon key and JWT secret
```

```bash
# 2. Backend
cd apps/api
python -m venv .venv && .venv/Scripts/activate      # Linux/macOS: source .venv/bin/activate
pip install -e ".[dev]"
# Create apps/api/.env from .env.example ONCE (PowerShell: Copy-Item .env.example .env). Do NOT repeat: it overwrites your values.
uvicorn app.main:app --reload --port 8010    # 8000 is blocked/used on some Windows machines (WinError 10013)
```

`apps/api/.env` for the local stack:

```
DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:56322/postgres
SUPABASE_URL=http://127.0.0.1:56321
SUPABASE_JWT_SECRET=<JWT_SECRET from `supabase start`>
WEBHOOK_SIGNING_SECRET=<python -c "import secrets; print(secrets.token_urlsafe(32))">
CORS_ORIGINS=http://localhost:3000
```

```bash
# 3. Frontend
cd apps/web
npm install
# Create apps/web/.env.local from .env.example once: NEXT_PUBLIC_SUPABASE_URL / _ANON_KEY from `supabase start`,
# NEXT_PUBLIC_API_BASE_URL=http://localhost:8010, NEXT_PUBLIC_ENABLE_DEV_TOOLS=true
npm run dev                  # http://localhost:3000
```


Sign up at http://localhost:3000, create your business, then use **Load demo data** or **Simulate missed call**.

### Try the missed-call webhook

```bash
cd apps/api
python -m scripts.simulate_missed_call --business-id <your business id> --url http://localhost:8010
python -m scripts.simulate_missed_call --business-id <id> --call-id sim_1 --url http://localhost:8010   # run twice -> "duplicate"
python -m scripts.simulate_missed_call --business-id <id> --print-curl                                 # show a curl command
```

Your business id is shown at the bottom of the *Business profile* card in Settings.

## Try the AI assistant (Phase 3)

Add your key to `apps/api/.env` (backend only, never the frontend): `ANTHROPIC_API_KEY=sk-ant-...` (optional `ANTHROPIC_MODEL`, default `claude-opus-5`), then **restart the API** (`--reload` does not watch `.env`). Check it: `python -m scripts.check_ai --live`. No key yet? `python -m scripts.fake_anthropic_api` is a keyword-based stand-in (not Claude) for testing the wiring; its header explains how to point the API at it.

```bash
cd apps/api
python -m scripts.chat_with_assistant --business-id <your business id>     # chat as the customer in the terminal
```
Or in the dashboard: use **Test missed call**, open the new conversation, and type in the **Dev tool: reply as the customer** box. The assistant's reply, the lead fields it extracted, and any "needs a person" flag appear immediately.
Without a key the AI endpoint answers `503 ai_not_configured`. Sample conversations: [docs/SAMPLE_CONVERSATIONS.md](docs/SAMPLE_CONVERSATIONS.md).

## Lead qualification (Phase 4)

Every lead has a **score (0-100)**, a **stage** (NEW, CONTACTED, QUALIFIED, UNQUALIFIED, URGENT, NEEDS_HUMAN, BOOKING_REQUESTED, BOOKED, CLOSED) and a list of **reasons**, shown on the lead page ("Why this score?" / "How scoring works") and in the leads list. They come only from explicit backend rules in `apps/api/app/services/qualification.py`; the AI only extracts facts. The score measures how complete and serviceable a request is, never whether the customer will buy. After upgrading, recalculate existing leads once with `POST /api/v1/qualification/recompute` (or the *Recalculate* button on a lead).

## Appointment booking (Phase 5)

Qualified leads can book a visit. The backend checks availability (your working hours in your time zone, your calendar, and appointments already held), offers up to five times, and creates the appointment. **The customer is told it is booked only after the calendar has confirmed the event** - if the calendar fails, the appointment is marked `failed`, the slot is released, and the customer is told a person will follow up.

Test it without a Google account (mock calendar):

1. In `apps/api/.env` set `CALENDAR_PROVIDER=mock` and `ENCRYPTION_KEY=` (see `.env.example`), restart the API.
2. Settings -> **Calendar** -> *Connect test calendar*. Set working hours in Settings (e.g. Mon-Fri 09:00-17:00).
3. Dashboard -> *Simulate missed call*; in the conversation reply as the customer with your name, service, address, a date and time, and "please book a visit". The assistant qualifies the lead, then the backend posts numbered times ("1. Thu 24 Sep, 10:00 ..."). Reply `2` (or `10am`, `Thursday`) and you get the confirmation. Check **Appointments**.
4. From a lead page you can also book, reschedule or cancel by hand. With *Auto-confirm appointments* off (default) a customer's pick becomes **Awaiting approval** until you approve it.

Real Google Calendar: create an OAuth client (Web application), enable the Calendar API, add `GOOGLE_REDIRECT_URI` as an authorised redirect URI, set `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `ENCRYPTION_KEY`, `CALENDAR_PROVIDER=google`, then *Connect Google Calendar* in Settings. The app requests only `calendar.events`; the refresh token is stored encrypted and never sent to the browser. Automated tests use the mock provider and a mocked HTTP transport; **the live Google flow has not been exercised against a real account** until you do the steps above.

## WhatsApp (Phase 7)

The assistant can talk to customers on real WhatsApp through Meta's **WhatsApp Business Platform (Cloud API)**. Nothing about it is required for local development: the default `MESSAGING_PROVIDER=simulated` keeps every message inside the app, exactly as before.

**Develop and test first, with no Meta account** (fake Graph API + signed webhook simulator):

1. In `apps/api/.env` set `MESSAGING_PROVIDER=whatsapp_cloud`, `WHATSAPP_API_BASE=http://localhost:8020`, and any values for `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_APP_SECRET`, `WHATSAPP_VERIFY_TOKEN` (for example `fake-local-token`, `local-app-secret`, `local-verify-token`). Restart the API.
2. In a second terminal: `python -m scripts.fake_graph_api --port 8020 --webhook-url http://localhost:8010/api/webhooks/whatsapp`
3. Settings -> **WhatsApp**: enter any numeric *Phone number ID* (e.g. `123456789012345`) and a greeting template name (e.g. `missed_call_v1`), *Connect number*.
4. Dashboard -> *Simulate missed call*. The opening message goes out through the fake Graph API and its ticks move Sending -> Sent -> Delivered -> Read (the fake sends signed status webhooks back).
5. Simulate the customer replying: `python -m scripts.simulate_whatsapp_webhook --phone-number-id 123456789012345 --from 919812345678 --text "My AC is not cooling"` (needs `ANTHROPIC_API_KEY` for the assistant to answer; without it the message is kept and the conversation is flagged for a person). `--verify` runs the GET handshake; `--status delivered --message-id ...` sends a status. Sending the same `--message-id` twice shows idempotency. `--fail-rate 0.3` on the fake makes it answer rate-limit errors so you can watch retries.

**Real WhatsApp:** follow [docs/WHATSAPP_PRODUCTION.md](docs/WHATSAPP_PRODUCTION.md): the audit, required credentials and variables, the webhook URL, exact Meta setup steps, operator approval of each business's number (`python -m scripts.whatsapp_channels`) and the test procedure. Production messaging is never switched on by itself: `MESSAGING_PROVIDER` stays `simulated` until you change it by hand. Verify your token/number before wiring anything else: `python -m scripts.whatsapp_smoke_test --phone-number-id <ID> --to +91XXXXXXXXXX --text "hi"`.

## Real missed calls with Exotel (Phase 8)

A customer rings your Exotel number and nobody answers: Exotel calls a webhook, the backend records the call, creates (or reuses) the lead, and - **only if you have confirmed caller consent** - queues the WhatsApp opening message (Phase 7) that starts the AI conversation. Everything Exotel-specific lives in one adapter (`integrations/telephony/exotel.py`); the rest is provider-neutral.

**Try it locally without an Exotel account:**

1. In `apps/api/.env` set `EXOTEL_WEBHOOK_TOKEN` to any long random string and restart the API (`npx supabase migration up` first if you have not run the Phase 8 migration).
2. Settings -> **Phone & missed calls**: enter a number (any format, e.g. `080 4123 4567`) and *Connect number*.
3. Simulate Exotel: `python -m scripts.simulate_exotel_webhook --to 08041234567 --caller 09876543210`. A lead appears; the call log under the card shows "No message: caller consent not confirmed".
4. Confirm consent in the same card (it asks how callers are told and agree), simulate another call from a different number (`--caller 09123456780`): the follow-up is queued (and sent if WhatsApp is configured - see the Phase 7 section; with `MESSAGING_PROVIDER=simulated` it stays in the app).
5. Send the same `--call-sid` twice to see idempotency; `--wrong-token` returns 401; `--style passthru --status no-answer` uses Passthru-style fields.

**Real Exotel:** see `docs/ARCHITECTURE.md` section 19 for exactly what to configure, what Exotel documents and what it does not, and the India compliance points to check before you switch automatic follow-up on.

## Billing (Phase 9)

Three plans (Starter, Growth, Pro), a 14-day free trial with no card, and Razorpay Subscriptions (cards, UPI AutoPay, eMandate). **Prices, limits, features and billing rules are defined once, in `apps/api/app/billing/plans.py`** (launch prices: Starter ₹2,999, Growth ₹5,999, Pro ₹9,999 a month). The API serves them (`GET /api/v1/billing/plans` when signed in, `GET /api/public/plans` for the public `/pricing` page); the web app and the Razorpay plans are built from that, and a test fails if a price appears anywhere else.

**The rule that matters:** the browser is never trusted for payment. Checkout's success callback is ignored; only a Razorpay webhook whose `X-Razorpay-Signature` verifies (HMAC-SHA256 of the raw body with `RAZORPAY_WEBHOOK_SECRET`) can change a subscription's status or plan.

Try it without a Razorpay account:

1. `apps/api/.env`: `RAZORPAY_API_BASE=http://localhost:8030`, `RAZORPAY_KEY_ID=rzp_test_local`, `RAZORPAY_KEY_SECRET=local-secret`, `RAZORPAY_WEBHOOK_SECRET=local-webhook-secret`, `RAZORPAY_PLAN_ID_STARTER=plan_local_starter`, `RAZORPAY_PLAN_ID_GROWTH=plan_local_growth`, `RAZORPAY_PLAN_ID_PRO=plan_local_pro`. Restart the API (run `npx supabase migration up` first).
2. `python -m scripts.fake_razorpay_api --port 8030 --webhook-url http://localhost:8010/api/webhooks/razorpay`
3. Billing page -> *Subscribe to Growth*. Nothing changes (status stays "trial"): payment is only real when the webhook says so. Simulate the customer paying: `curl -X POST http://localhost:8030/_pay/<subscription id>` (the id is in the fake's log / the API response). The page updates to Active, and Payments and Invoices fill in. `/_fail/<id>` simulates a failed renewal; `/_cancel_now/<id>` a cancellation.
4. Watch limits: calendar booking needs Growth, a custom assistant persona needs Pro; the assistant stops replying when the month's reply allowance is used up; a lapsed subscription still saves new calls as leads but pauses replies and follow-ups.

## Owner insights and replying (added after Phase 10)

Four features built on data the app already stores (migration `20260921000014` adds the optional average job value):

* **Do this now** (dashboard, `GET /api/v1/insights/actions`): urgent leads, customers waiting for a person, appointments awaiting approval, qualified leads not yet booked and customers gone quiet for 24 h, ranked by fixed rules (one item per customer), each linking to where to act.
* **Revenue recovered** (dashboard, `GET /api/v1/insights/revenue`): booked and completed jobs from missed calls times the *average job value* the owner sets in Settings. It is labelled an estimate, separates confirmed from booked, and shows no rupee figure until a value is set.
* **When you miss calls** (analytics, `GET /api/v1/insights/missed-hours`): a weekday x hour heatmap in the business's time zone, plus a rule-based suggestion (for example "Saturday 10:00-12:00, you are closed then"). Nothing is advised from fewer than 5 calls.
* **Reply from the app** (`POST /api/v1/conversations/{id}/reply`) and **suggested reply** (`POST .../suggest-reply`): before this the owner had no way to answer a customer from the app. A reply is queued like any outbound message, honours WhatsApp opt-out and the 24-hour window, and takes the conversation over (the assistant stays off until handback). "Suggest a reply" asks the assistant for a draft that goes through the same guardrails (no prices, no booking claims, no links), costs one assistant reply from the monthly allowance, and is **never sent or stored**: the owner edits it and presses Send.

## Real missed calls (Exotel)

[docs/TELEPHONY_PRODUCTION.md](docs/TELEPHONY_PRODUCTION.md): what Exotel documents (and does not), the audit of the whole missed-call to WhatsApp to AI chain, required credentials and variables, the webhook URL, a numbered manual checklist and the test procedure. A business's number stays **pending** until the operator approves it (`python -m scripts.telephony_numbers`). No credential is connected by default.

## Payment and security audits

* [docs/PAYMENTS_AUDIT.md](docs/PAYMENTS_AUDIT.md): answers to "which provider, which variables, which webhook, which events, duplicates, status updates, failed / cancelled / expired, can anyone use paid features for free", the findings, and a step-by-step production payment checklist. No payment was made to produce it.
* [docs/SECURITY_AUDIT.md](docs/SECURITY_AUDIT.md): what was checked for customers' safety, what was fixed, and the open findings (trial abuse, MFA, audit trail, database role) with what to do about each.

## Production readiness (Phase 10)

**Read `docs/PRODUCTION.md`**: architecture, environment variables, deployment commands (Supabase, Render via `render.yaml`, Vercel), migrations and backups, test/security/monitoring/launch checklists and cost estimates. It also lists what is **not** proven: nothing has been deployed or run against live provider accounts, so the project is not declared production-ready. Operator scripts (from `apps/api`): `python -m scripts.check_production_config`, `scripts.smoke_test <url>`, `scripts.perf_check`, `scripts.purge_old_data`.

## Local Supabase ports

Windows can reserve ranges of ports (including Supabase's default 54321-54329 and, after some reboots, 55270-55769), which makes Docker fail with "access permissions" errors. This project's local Supabase therefore uses **56321** (API), **56322** (Postgres) and 5632x for the rest (see `supabase/config.toml`). If you change them, update `DATABASE_URL`/`SUPABASE_URL` in `apps/api/.env`, `NEXT_PUBLIC_SUPABASE_URL` in `apps/web/.env.local`, and `TEST_DATABASE_URL`.

## Tests and checks

```bash
# Backend (needs the local Supabase Postgres running; uses a throwaway database `missedcall_test`)
cd apps/api
pytest                        # ~1,400+ tests; none call Anthropic (the model is a scripted fake)
ruff check . && ruff format --check .
mypy app scripts

# Frontend
cd apps/web
npm test                      # vitest (~370+ tests, incl. axe accessibility checks)
npm run typecheck
npm run lint
npm run build && npm run check:secrets     # also verifies no backend secret reached the browser bundle
```

`TEST_DATABASE_URL` overrides the test database (its name must end in `_test`; it is dropped and rebuilt on every run).
