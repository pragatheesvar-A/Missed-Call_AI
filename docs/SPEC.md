# MissedCall AI: Product & Technical Specification

Version 1.0 · Status: built and tested locally; **not deployed, no live provider account exercised** (see §11).

## 1. Purpose

Local service businesses (AC repair, plumbing, electrical, appliance repair) lose jobs when they miss a phone call
while on a job. MissedCall AI turns every missed call into a lead and a booking:

```
missed call → lead → WhatsApp message → AI conversation → qualification → appointment → owner notified → dashboard
```

It also publishes an opt-in **public service directory** where customers find providers by trade and city.

## 2. Users

| Persona | Goal | Surfaces |
|---|---|---|
| **Business owner / admin** | Never lose a lead; see what the AI did; take over any chat | Dashboard (`/dashboard`, `/leads`, `/conversations`, `/appointments`, `/calls`, `/analytics`, `/settings`, `/billing`) |
| **Staff member** | Handle leads and chats | Same app, role-limited (`business_members.role`) |
| **End customer (caller)** | Get a quick answer and a time slot | WhatsApp only (no account) |
| **Directory visitor / customer account** | Find a trusted nearby provider and contact them | `/services`, `/services/{city}/{service}`, `/business/{slug}` |
| **Platform operator** | Approve numbers, run the service | Operator scripts in `apps/api/scripts` |

## 3. Functional requirements

### 3.1 Missed-call capture
- FR-1 Accept a missed-call event from a telephony provider (Exotel adapter) or a generic signed webhook (`POST /api/webhooks/missed-call`); create or reuse a customer and lead; idempotent per call id.
- FR-2 A business's phone number is **pending until the operator approves it**.
- FR-3 The automatic WhatsApp follow-up is sent **only if the owner confirmed caller consent**.

### 3.2 AI conversation
- FR-4 The assistant greets the caller on WhatsApp, asks name, service, location and preferred time, and extracts those fields.
- FR-5 Guardrails: never states prices or availability, never claims a booking the calendar has not confirmed, hands over to a person when unsure. The owner can take over any chat; the assistant stays off until handed back.
- FR-6 Owner can reply from the app (honours WhatsApp opt-out and the 24-hour window) and request a *suggested reply* (never sent automatically).

### 3.3 Qualification
- FR-7 Each lead has a score (0–100), a stage (NEW, CONTACTED, QUALIFIED, UNQUALIFIED, URGENT, NEEDS_HUMAN, BOOKING_REQUESTED, BOOKED, CLOSED) and reasons, computed **only by explicit backend rules** (`services/qualification.py`). The AI extracts facts; it does not score.

### 3.4 Appointments
- FR-8 Offer up to five slots from working hours (business timezone), the connected calendar and held appointments.
- FR-9 Tell the customer "booked" **only after the calendar confirms**; on failure mark the appointment `failed`, release the slot, and tell the customer a person will follow up.
- FR-10 Owner can book, reschedule, cancel; *auto-confirm* off by default (customer picks become "awaiting approval").

### 3.5 Owner dashboard
- FR-11 KPIs, lead funnel, missed-calls-per-day, *Do this now* ranked actions, estimated revenue recovered (needs owner's average job value), weekday×hour missed-call heatmap with a rule-based suggestion.
- FR-12 First-run checklist (services, AI on, WhatsApp, phone, calendar), live notifications, global search (`/` focuses it), **CSV export of leads**, one-click WhatsApp/Call from a lead.

### 3.6 Public directory
- FR-13 A business may enable a public listing; it is auto-approved in development and gets a unique URL slug (`/business/{slug}`).
- FR-14 Visitors browse by service and city, sort by distance, view hours/services, and call or WhatsApp. Reviews are displayed per listing.
- FR-15 Customers can create an account (`/services/signup`) with email OTP verification; this flow never enters business onboarding.

### 3.7 Billing
- FR-16 Plans **Starter ₹2,999 · Growth ₹5,999 · Pro ₹9,999 / month**, 14-day trial without a card, defined once in `apps/api/app/billing/plans.py`.
- FR-17 Razorpay Subscriptions. **The browser is never trusted for payment**: only a webhook with a verified HMAC signature changes a subscription. A lapsed subscription still records new calls as leads but pauses replies and follow-ups.

### 3.8 Privacy & compliance
- FR-18 Owner can erase a customer; opt-out is honoured; audit trail of sensitive actions; data-retention purge script.

## 4. Architecture

```
Next.js 16 (Vercel) ──REST + Supabase Auth JWT──▶ FastAPI ──▶ Supabase Postgres (+ Auth)
                                                     ▲   │
 Exotel / WhatsApp Cloud API / Razorpay ──webhooks───┘   └──▶ Anthropic Claude · Google Calendar · WhatsApp send
```

- **Frontend** `apps/web`: Next.js App Router, TypeScript, Tailwind, SWR; per-request nonce CSP in `src/proxy.ts`.
- **Backend** `apps/api`: FastAPI, async SQLAlchemy 2 + asyncpg, Pydantic v2. Layers: `api/` (routers) → `services/` (rules) → `integrations/` (provider adapters behind interfaces: LLM, messaging, telephony, calendar, billing) → `db/models`.
- **Database** `supabase/migrations/` (SQL is the source of truth; 26 migrations). Row-level tenant isolation: every query is filtered by the caller's `business_id`.
- **Sessions:** one `AsyncSession` per request; writes must `commit()` explicitly, anything uncommitted is rolled back. A session must never run statements concurrently.

## 5. Data model (21 tables)

`businesses`, `business_members`, `business_settings`, `business_phone_numbers`, `customers`, `customer_profiles`, `calls`, `leads`, `conversations`, `messages`, `messaging_channels`, `appointments`, `calendar_connections`, `notifications`, `audit_events`, `webhook_events`, `subscriptions`, `payments`, `invoices`, `usage_counters`, `public_listings` (+ `business_reviews`, immutable, `created_at` only).

## 6. API surface

- **Authenticated** `/api/v1/*` (Bearer Supabase JWT, optional `X-Business-Id`): `me`, `customer`, `settings`, `leads`, `conversations`, `dashboard`, `insights`, `qualification`, `appointments`, `integrations`, `whatsapp`, `telephony`, `voice`, `billing`, `audit`, `notifications`, `privacy`, `listing`, and `dev` (dev only).
- **Public** `/api/public/*`: `plans`, `directory`, `business/{slug}`, `business/{slug}/reviews`.
- **Webhooks** `/api/webhooks/*`: `missed-call`, `telephony` (Exotel), `whatsapp` (GET verify + POST), `razorpay`, `voice`. All verify a signature or token.
- Errors use one envelope: `{"error": {"code", "message"}}`.

Interactive docs: `http://localhost:8010/docs` when running locally.

## 7. Integrations

| Provider | Role | Default in dev |
|---|---|---|
| Anthropic Claude | Conversation + suggested replies | Scripted fake in tests; `scripts.fake_anthropic_api` locally |
| WhatsApp Cloud API (Meta) | Customer messaging | `MESSAGING_PROVIDER=simulated`; `scripts.fake_graph_api` |
| Exotel | Missed-call events | Simulator script |
| Google Calendar | Availability + booking | Mock calendar provider |
| Razorpay | Subscriptions | `scripts.fake_razorpay_api` |
| Google Maps | Directory map + geocoding | Optional key |

## 8. Non-functional requirements

- **Security:** secrets only in `apps/api/.env` (git-ignored); CSP without `unsafe-inline` scripts; rate limits; body-size limits; HMAC/ token verification on every webhook; refresh tokens encrypted at rest; `npm run check:secrets` verifies no backend secret reaches the browser bundle. See `docs/SECURITY_AUDIT.md`.
- **Reliability:** idempotent webhooks; provider failures never lose a lead; DB command timeout and pool pre-ping.
- **Accessibility / responsive:** axe checks in unit tests; layouts verified at 390 px and 1366 px.
- **Observability:** structured logs, request ids, optional error monitoring (`docs/ALERTS.md`).

## 9. Environments & configuration

Local: Docker Desktop + Supabase CLI (ports 56321/56322), API on **8010**, web on **3000**. Variables are documented in `apps/api/.env.example` and `apps/web/.env.example`. Production targets: Supabase (DB/Auth), Render (`render.yaml`, API), Vercel (web); see `docs/PRODUCTION.md`.

## 10. Acceptance & test strategy

- Backend: pytest (~1,400 tests, real Postgres `missedcall_test`, provider fakes). Frontend: vitest (~380 tests), `tsc`, ESLint. CI: `.github/workflows/ci.yml`.
- End-to-end checked in a real browser: signup → onboarding → demo data → simulate missed call → AI greeting → owner reply; public directory → business page → customer signup + OTP.

## 11. Known limits (honest status)

- Nothing deployed; **no live WhatsApp, Exotel, Razorpay or Google Calendar account has been exercised end-to-end**.
- Directory listings auto-approve in development; production needs an admin approval step.
- Google Maps shows a blank map until `GOOGLE_MAPS_*` keys are configured.
- Open security findings (trial abuse, MFA, DB role hardening) are listed in `docs/SECURITY_AUDIT.md`.

## 12. Further reading

[ARCHITECTURE.md](ARCHITECTURE.md) · [PRODUCTION.md](PRODUCTION.md) · [WHATSAPP_PRODUCTION.md](WHATSAPP_PRODUCTION.md) · [TELEPHONY_PRODUCTION.md](TELEPHONY_PRODUCTION.md) · [PAYMENTS_AUDIT.md](PAYMENTS_AUDIT.md) · [SECURITY_AUDIT.md](SECURITY_AUDIT.md) · [SAMPLE_CONVERSATIONS.md](SAMPLE_CONVERSATIONS.md) · [ALERTS.md](ALERTS.md)
