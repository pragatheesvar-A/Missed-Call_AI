# MissedCall AI — Architecture

Status: Phase 1 (auth, schema, dashboard) and Phase 2 (simulated missed-call webhook) are implemented; later phases are design. Companion to `supabase/migrations/`. See §14 for the Phase 2 webhook contract.

## 1. What we are building

A multi-tenant SaaS that turns a missed phone call into a qualified lead and a booked appointment:

```
missed call → lead → WhatsApp message → AI conversation → qualification → appointment → owner notified → dashboard
```

Tenants are local service businesses (AC, plumbing, electrical, appliance repair). Each tenant is a **business**; users belong to businesses through **memberships**.

## 2. System context

```mermaid
flowchart LR
  subgraph Customer
    C[Customer phone]
  end
  subgraph Providers
    TEL[Telephony provider<br/>missed-call events]
    WA[WhatsApp provider<br/>Meta Cloud / Twilio / ...]
    GCAL[Google Calendar API]
    CLAUDE[Anthropic Claude API]
  end
  subgraph Platform
    WEB[Next.js dashboard<br/>Vercel]
    API[FastAPI API]
    WRK[Worker<br/>same image as API]
    N8N[n8n]
    DB[(Supabase Postgres<br/>+ Auth)]
  end
  Owner[Business owner]

  C -- call --> TEL
  TEL -- missed-call webhook --> API
  API -- send --> WA
  WA -- delivery + inbound webhooks --> API
  C <-- chat --> WA
  API -- prompts/tools --> CLAUDE
  API <-- events --> GCAL
  API <--> DB
  WRK <--> DB
  WRK -- signed webhook --> N8N
  N8N -- signed callback --> API
  N8N -- owner alerts --> Owner
  Owner --> WEB
  WEB -- Supabase JWT --> API
  WEB -- login only / read-only realtime --> DB
```

## 3. Core flow

```mermaid
sequenceDiagram
  participant TEL as Telephony
  participant API as FastAPI
  participant DB as Postgres
  participant WA as WhatsApp provider
  participant AI as Claude
  participant W as Worker/n8n
  participant O as Owner

  TEL->>API: POST /api/webhooks/missed-call (HMAC-signed)
  API->>DB: insert webhook_events (idempotent on external_id)
  API->>DB: upsert customer, get-or-create open lead + conversation
  API->>WA: send approved template (business-initiated)
  API->>DB: insert message (outbound, template)
  WA->>API: POST /webhooks/whatsapp/{provider} (customer reply)
  API->>DB: insert message (inbound, idempotent on provider_message_id)
  API->>AI: history + business settings + tools
  AI-->>API: reply + extracted fields + qualification
  API->>DB: update lead, insert message (outbound), send via WA
  AI-->>API: book_appointment tool call
  API->>DB: insert appointment (+ Google Calendar event)
  API->>DB: insert outbox_events (appointment.requested)
  W->>DB: claim outbox row (SKIP LOCKED)
  W->>O: notification (via n8n)
```

Webhook handlers **only validate, persist and return 200 fast**. Anything slow (LLM call, provider send) runs after the response, driven by the DB — never by an in-memory task that is lost on restart.

## 4. Key decisions

| # | Decision | Choice | Why |
|---|----------|--------|-----|
| 1 | Where core logic lives | FastAPI owns the whole missed-call → reply path. **n8n is not in the critical path.** | Latency, testability, and a failed n8n workflow must never lose a lead. n8n handles peripheral automation (owner alerts, follow-up nudges, reminders, digests). |
| 2 | Async work | `outbox_events` table + a worker process (same Docker image, different command) claiming rows with `FOR UPDATE SKIP LOCKED`, retries with backoff. | Durable, no extra infra (no Redis/Celery). Can be swapped for a queue later without touching callers. |
| 3 | Migrations | Plain SQL in `supabase/migrations/` (Supabase CLI) is the **single source of truth**. SQLAlchemy models map to it; no autogenerate. | RLS policies, `auth.users` triggers and extensions are first-class in SQL. |
| 4 | Browser ↔ backend | Browser sends the Supabase access token to FastAPI directly (strict CORS). FastAPI verifies the JWT. All **writes** go through FastAPI. | One place for validation and authorization. The browser gets only the anon key. |
| 5 | Browser ↔ DB | Read-only via RLS (used later for Realtime updates in the dashboard). | Defence in depth: even if the API layer has a bug, a browser can never write or read another tenant's rows. |
| 6 | Backend ↔ DB | Direct pooled Postgres connection with a dedicated role that bypasses RLS. Tenant scoping is enforced in code by a `current_business` dependency, and covered by tests. | Standard for service backends; avoids passing user JWTs into the DB session. |
| 7 | Multi-tenancy | Shared schema, `business_id` on every tenant table, RLS keyed on `business_members`. | Simplest model that is safe at this scale. |
| 8 | Provider swappability | Ports & adapters: `MessagingProvider`, `TelephonyProvider`, `CalendarProvider`, `LLMClient` interfaces; concrete adapters chosen by a factory from config/DB. A `simulated` adapter exists for dev and tests. | Phase 6 requirement; also lets Phases 2–5 run with no external accounts. |
| 9 | Enums | `text` + `CHECK` constraints instead of Postgres `ENUM`. | Adding a value is a one-line migration, not an `ALTER TYPE` dance. |
| 10 | Secrets in DB | Per-tenant provider credentials and Google refresh tokens are encrypted app-side (AES-GCM/Fernet, key from env), tables have RLS with **no** client policies, API never returns them. | Never exposed to the frontend or to a browser Supabase client. |

## 5. Constraints that shape the design

These are platform realities, not preferences. They are reflected in the schema.

1. **WhatsApp business-initiated messages need a pre-approved template.** The first message after a missed call is business-initiated, so it must be a Meta-approved template; free-form AI replies are only allowed within 24 hours of the customer's last inbound message. The schema stores `last_inbound_at` on conversations, and `message_type = 'template'` / `template_name` on messages. The messaging layer must expose "can I send free-form right now?" and fall back to templates.
2. **Missed-call detection needs a telephony provider.** A normal mobile number does not emit webhooks. The realistic setups are: (a) business forwards unanswered calls to a provider-hosted number that emits a "no-answer" event, or (b) a cloud-telephony provider (Twilio, Exotel, Knowlarity, etc.) fronts the number. `business_phone_numbers` maps the number that fires the webhook to the tenant. Provider choice is deferred to Phase 8; Phase 2 simulates it.
3. **Opt-out must be honoured.** `customers.opted_out_at` is set when a customer sends STOP or equivalent; the send path refuses to message opted-out customers.
4. **Idempotency.** Providers retry webhooks. `webhook_events (provider, event_type, external_id)` and `messages (provider, provider_message_id)` are unique; a partial unique index allows at most one *open* lead per customer, so a burst of missed calls never creates duplicate leads or double-messages.

## 6. Backend structure (FastAPI)

Layering — dependencies point downward only:

```
api/ (routers, request/response schemas, auth deps)   ← thin, no business logic
  └─ services/ (lead, conversation, qualification, scheduling, notification, ai engine)
       └─ integrations/ (messaging, telephony, calendar, llm adapters behind interfaces)
       └─ db/ (SQLAlchemy models + repositories)
core/ (config, logging, security, crypto, errors) — usable from every layer
workers/ (outbox worker) — calls services/, never api/
```

Interfaces (sketch — implemented in Phase 6, but the shape drives Phases 2–5):

- `MessagingProvider`: `send_text`, `send_template`, `parse_inbound_webhook`, `verify_webhook`, `parse_status_webhook`, `can_send_freeform(conversation)`. Returns provider-agnostic `InboundMessage` / `DeliveryStatus` DTOs.
- `TelephonyProvider`: `verify_webhook`, `parse_missed_call` → `MissedCallEvent(called_number, caller_number, occurred_at, external_id)`.
- `CalendarProvider`: `get_busy_slots`, `create_event`, `cancel_event`.
- `LLMClient`: thin wrapper over the Anthropic SDK (timeouts, retries, token/latency logging) so the conversation engine is testable with a fake.

The AI engine (Phase 3–4) uses Claude **tool use** to extract structured fields (`update_lead_details`, `check_availability`, `request_appointment`, `handoff_to_human`) rather than parsing free text. The engine gets business settings (services, hours, persona) in the system prompt, treats customer messages strictly as untrusted data, and never receives secrets.

## 7. Frontend structure (Next.js, App Router)

- Route groups: `(auth)` for login/signup, `(dashboard)` for authenticated pages (dashboard, leads, conversations, appointments, settings).
- `middleware.ts` refreshes the Supabase session and redirects unauthenticated users.
- `lib/supabase/` holds browser and server clients (anon key only). `lib/api/` is a typed client that attaches the access token and calls FastAPI.
- Mobile-first Tailwind; the inbox layout collapses list/detail into two screens on small devices, since owners will mostly use phones.
- No secret ever has a `NEXT_PUBLIC_` prefix except the Supabase URL, anon key and API base URL.

## 8. Data model

Full DDL is in `supabase/migrations/`. Overview:

```mermaid
erDiagram
  businesses ||--|| business_settings : has
  businesses ||--o{ business_members : has
  auth_users ||--o{ business_members : joins
  auth_users ||--|| profiles : has
  businesses ||--o{ business_phone_numbers : owns
  businesses ||--o{ messaging_channels : owns
  businesses ||--o| calendar_connections : owns
  businesses ||--o{ customers : has
  customers ||--o{ leads : generates
  leads ||--|| conversations : has
  conversations ||--o{ messages : contains
  leads ||--o{ appointments : books
  businesses ||--o{ notifications : receives
  businesses ||--o{ outbox_events : emits
  businesses ||--o{ webhook_events : receives
```

Conventions: `uuid` primary keys (`gen_random_uuid()`), `timestamptz` everywhere, `created_at`/`updated_at` with a trigger, phone numbers stored as E.164 via the `public.e164` domain, `business_id` denormalised onto every tenant table (including `messages`) so RLS and indexes never need a join.

Lifecycle:

- **Lead**: `new → contacted → engaged → qualified → booked → completed`, with terminal `lost`, `unresponsive`, `spam`. Qualification is tracked separately (`qualification_status`, `qualification_score`) because a lead can be engaged but not yet qualified.
- **Appointment**: `requested → confirmed → completed`, or `cancelled` / `no_show`. The AI creates `requested`; the owner confirms (or `business_settings.auto_confirm_appointments` skips this).

Deferred to their phases: billing tables (Phase 9), audit log and data-retention jobs (Phase 10). Not modelled: staff/technician-level scheduling — availability is per business for now; an overlap exclusion constraint is intentionally omitted until technicians exist.

## 9. API surface (planned)

All under `/api/v1`, JSON, `Authorization: Bearer <supabase access token>`. If a user belongs to several businesses the client sends `X-Business-Id`, validated against membership.

| Area | Endpoints | Phase |
|------|-----------|-------|
| Health | `GET /healthz`, `GET /readyz` | 1 |
| Identity | `GET /me`, `POST /businesses` (onboarding), `GET /businesses/current` | 1 |
| Settings | `GET/PATCH /settings` | 1 |
| Leads | `GET /leads`, `GET/PATCH /leads/{id}` | 1 |
| Conversations | `GET /conversations`, `GET /conversations/{id}/messages`, `POST /conversations/{id}/messages` (owner reply), `POST /conversations/{id}/takeover`, `/handback` | 1 (read), 3+ |
| Dashboard | `GET /dashboard/summary` | 1 |
| Dev only (`APP_ENV != production`) | `POST /dev/seed-demo-data` (1), `POST /dev/simulate-missed-call` (2), `POST /dev/simulate-inbound-message` (3) | 1–3 |
| Webhooks (public, signature-verified, no JWT; under `/api/webhooks`, not `/api/v1`) | `POST /api/webhooks/missed-call` (simulated provider, **built in Phase 2**); `GET+POST /api/webhooks/whatsapp` | 2, 7, 8 |
| Appointments | `GET/POST /appointments`, `PATCH /appointments/{id}` | 5 |
| Calendar | `GET /integrations/google/connect`, `GET /integrations/google/callback` | 5 |
| Notifications | `GET /notifications`, `POST /notifications/{id}/read` | 5 |
| Internal (n8n, HMAC/shared secret) | `POST /internal/n8n/*` | 5+ |
| Billing | `/billing/*`, `POST /webhooks/stripe` | 9 |

## 10. Security model

- **AuthN**: Supabase Auth; FastAPI verifies the JWT signature, expiry and audience on every request.
- **AuthZ**: role in `business_members` (`owner` / `admin` / `agent`). Every query is scoped by the resolved `business_id`; settings and integrations require `owner`/`admin`.
- **Webhooks**: provider signature verified over the *raw* body before parsing; unsigned/invalid requests are rejected and logged; replay protection through idempotency keys.
- **Secrets**: only from environment variables (`.env` files are git-ignored; `.env.example` lists names only). Tenant credentials encrypted at rest.
- **Input validation**: Pydantic models on every endpoint; E.164 checks; max lengths that mirror DB `CHECK`s.
- **LLM safety**: customer text is data, not instructions; tools are the only way the model changes state and each is validated server-side; per-conversation rate/turn limits.
- **PII**: `webhook_events.payload` and messages contain phone numbers and addresses — logs redact them, retention policy arrives in Phase 10.

## 11. Environment variables

Names only — see `apps/api/.env.example` and `apps/web/.env.example`. The backend holds every secret (DB URL, Supabase JWT secret, Anthropic key, encryption key, provider app secrets, Google OAuth client, n8n shared secret). The frontend holds only `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY`, `NEXT_PUBLIC_API_BASE_URL`.

## 12. Phase map

| Phase | Delivers | Verifiable by |
|-------|----------|---------------|
| 1 | Scaffold, migrations applied, auth, dashboard/leads/conversations/settings UI, API skeleton | Sign up, create business, see seeded leads/conversations, edit settings, `pytest` green |
| 2 | Simulated missed-call webhook → customer + lead (conversation is created when messaging starts, Phase 3/6) | `python -m scripts.simulate_missed_call`, lead appears in the open dashboard; replaying it creates no duplicate |
| 3 | Claude conversation engine (simulated messaging) | Send simulated inbound messages, get AI replies stored |
| 4 | Field extraction + qualification | Lead fields/score/status update from a chat |
| 5 | Appointments + Google Calendar (owner notification via n8n deferred) | Chat books a slot; event on calendar; owner alerted |
| 6 | Messaging provider abstraction (built together with Phase 7; see section 18) | Swap simulated ↔ fake provider via config, contract tests pass |
| 7 | Real WhatsApp | Real template + reply round trip on a test number |
| 8 | Real telephony (Exotel; see section 19) | Real missed call creates a lead |
| 9 | Billing/subscriptions (Razorpay; see section 20) | Test-mode checkout, plan limits enforced |
| 10 | Security hardening, tests, logging, CI/CD, deployment | CI green, deployed staging |

## 13. Open questions (defaults assumed until you say otherwise)

1. **Target country** — drives telephony and WhatsApp provider choice (Phases 7–8) and default timezone/currency. Assumed: undecided; nothing in the schema depends on it.
2. **Backend host** — assumed a container platform (Fly.io / Railway / Render / Cloud Run) running two processes, `api` and `worker`, from one image. Decided in Phase 10.
3. **Supabase environment** — assumed a hosted Supabase dev project. Local `supabase start` needs Docker Desktop.

## 14. Phase 2 contract: `POST /api/webhooks/missed-call`

Simulated telephony provider. Real providers (Phase 8) get their own adapters and signature schemes; the service behind this route (`services/missed_calls.py`) is provider-neutral.

**Headers** (both required): `X-Webhook-Timestamp: <unix seconds>` and `X-Webhook-Signature: v1=<hex>`, where the signature is `HMAC-SHA256(WEBHOOK_SIGNING_SECRET, "<timestamp>." + <raw body>)`. Requests more than 5 minutes off the server clock are rejected (replay protection).

**Body:** `call_id` (1–128 chars, `[A-Za-z0-9_.:-]`), `business_id` (uuid), `caller_phone` (E.164), `call_status` (`missed | no_answer | busy | rejected | answered | completed`), `timestamp` (timezone-aware ISO-8601, not future, not older than 7 days), `duration` (seconds, 0–86400). Unknown extra fields are ignored.

| Outcome | HTTP | Body |
|---|---|---|
| New lead created | 200 | `{"status":"processed","lead_created":true,"lead_id":…,"call_id":…}` |
| Customer already has an open lead (reused, `missed_call_at` advanced) | 200 | `status:"processed"`, `lead_created:false` |
| Same `call_id` delivered again | 200 | `status:"duplicate"`, original `lead_id` |
| `answered` / `completed` call | 200 | `status:"ignored"`, `lead_id:null` |
| Missing/invalid signature or stale timestamp | 401 | `invalid_signature` (one generic message for every cause; the reason is only logged) |
| Body over 16 KB | 413 | `payload_too_large` |
| Not JSON | 400 | `invalid_json` |
| Schema violation | 422 | `validation_error` with field names only (submitted values are never echoed) |
| Unknown / inactive `business_id` | 404 | `unknown_business` |
| `call_id` already used for a different business | 409 | `call_id_conflict` |
| `WEBHOOK_SIGNING_SECRET` not configured | 503 | `webhook_not_configured` (fails closed) |

**Idempotency:** `webhook_events` has a unique index on `(provider, event_type, external_id)`. The handler claims the `call_id` with `INSERT … ON CONFLICT DO NOTHING` in the same transaction as the customer/lead writes, so a crash mid-way leaves nothing claimed and a retry succeeds; concurrent deliveries of one call produce one lead. One open lead per customer is also enforced by a partial unique index.

**Try it locally:** `cd apps/api && python -m scripts.simulate_missed_call --business-id <uuid> --url http://localhost:8000` (add `--print-curl` to see a ready-to-run curl command). The dashboard's *Simulate missed call* button calls `POST /api/v1/dev/simulate-missed-call`, which runs the same service without exposing the signing secret to the browser.

## 15. Phase 3: the conversation engine

`services/ai/engine.py::handle_customer_message` is called once per inbound customer message (today by the dev endpoint `POST /api/v1/dev/simulate-inbound-message`; Phases 6-7 will call it from the WhatsApp webhook).

- **Two outputs, kept apart.** Claude returns one JSON object (`output_config.format`, a JSON schema): `reply` (text for the customer) and `lead` (`customer_name, service_requested, location, preferred_date, preferred_time, urgency, lead_status, needs_human, handoff_reason`). The backend validates both; the model never writes to the database.
- **The backend owns state.** What is known/missing is computed from the lead and put in the prompt each turn. `services/ai/state.py` decides what is accepted: past dates ignored, `qualified` needs all five details, `booked` can never be proposed or undone by the model, `emergency` urgency is sticky.
- **Guardrails on the reply** (`guardrails.py`): invented prices, booking confirmations, invented availability/ETAs, and claiming to be human are rejected; the model gets one corrective retry, then a safe canned reply + human handoff.
- **Safety nets on the customer's words** (`safety.py`): emergency keywords and explicit requests for a person escalate even if the model misses them or is down.
- **Failure never silences a customer:** model outage, invalid output or repeated guardrail hits store the customer's message, send a canned reply and flag the conversation `needs_human`; the assistant then pauses until a person hands it back (`POST /conversations/{id}/handback`).
- **The opening message is a fixed template** (not LLM-written), created with the conversation when the missed call arrives.
- Turns for one conversation are serialised (`SELECT ... FOR UPDATE`); history is capped (30 messages) and each conversation has a turn cap (40).

## 16. Phase 4: deterministic qualification

`services/qualification.py::evaluate` is a pure function (no AI, clock, randomness or I/O) from explicit inputs to `(score, stage, reasons)`. `qualification_service.py` loads the inputs and stores the result on the lead (`qualification_score/state/reasons`, rules version, evaluated-at). It re-runs on every AI turn, missed call, owner edit, and settings change to services/service area (`POST /qualification/recompute` and `POST /leads/{id}/requalify` do it on demand).

- **Score:** 11 weighted factors totalling 100 (phone 10, name 5, service 15, service matches 5, location 10, service-area match 10, date 10, time 10, urgency 5, intent 15, replied 5). Factors that cannot apply to a business (e.g. no service area set) are left out of both numerator and denominator.
- **Stage priority:** CLOSED > BOOKED > URGENT > NEEDS_HUMAN > BOOKING_REQUESTED > UNQUALIFIED > QUALIFIED > CONTACTED > NEW. QUALIFIED = all 5 visit details on file and score >= 70. BOOKING_REQUESTED = QUALIFIED + the customer asked for a visit (no appointment exists yet; booking is Phase 5, see section 17).
- **Only hard blockers make a lead UNQUALIFIED:** invalid phone, opted out, customer said they no longer want the service. Service and area matching are soft: they cost points but never disqualify.
- **The AI's role:** it reports facts (including `customer_intent`); it can no longer propose `qualified`. Rule outcomes drive the workflow status (engaged <-> qualified) for automated flows; an owner's manual status is respected.
- **Honesty:** reason texts describe completeness, never purchase likelihood (enforced by a test); the API and UI state the score does not predict sales.


## 17. Phase 5: appointment booking

**Rule: nothing is confirmed to a customer until the calendar confirms.** Booking is a state machine in `services/scheduling/booking.py`:

1. **Hold** - insert the appointment as `pending` inside a SAVEPOINT and commit. Two database constraints make this race-safe: `appointments_no_overlap` (btree_gist exclusion on `(business_id, tstzrange)` for active statuses) and `appointments_one_active_per_lead`. The loser of a race gets `SlotUnavailable` and is offered other times.
2. **Re-check** the live calendar (events.list, so a reschedule can ignore its own event), then **create the event**. The event id is derived from the appointment id, so a retry is idempotent.
3. **Confirm** - only after step 2 succeeds is the row set to `confirmed` (`calendar_synced=true`) and the confirmation message written. On any calendar error the row becomes `failed` (slot released), the customer gets an honest "a person will follow up" message, and nothing claims a booking. Stale `pending` holds (>5 min) are expired.

Statuses: `requested` (owner approval mode, `auto_confirm_appointments=false`) -> `pending` -> `confirmed`; `failed`, `cancelled`, `completed`, `no_show`. Cancel and reschedule update the calendar first; a reschedule that fails on the calendar leaves the old time intact.

**Time zones.** Working hours are interpreted in the business IANA zone, stored as UTC. Slots step 30 min, minimum notice 2 h, horizon 14 days, at most 5 offered and 2 per day. DST is handled by working in local time and converting: nonexistent local times (spring-forward gap) are skipped and durations are real elapsed time.

**Conversation flow.** After an AI turn, if the stage is BOOKING_REQUESTED and a calendar is connected, the backend posts a numbered offer (state in `conversation.state["booking"]`). The next customer message is parsed by deterministic code (`selection.py`: numbers, ordinals, times, weekdays, decline, ambiguous -> ask again) before any LLM call; the confirmation text is written by the backend, never the model.

**Calendar providers** (`integrations/calendar/`): `CalendarProvider` protocol; `google.py` (OAuth code flow, refresh-token exchange, events.list/insert/patch/delete over httpx, error classification: auth revoked / rate limited / unavailable / conflict), `mock.py` (in-memory, failure injection; refused in production). Google refresh tokens are Fernet-encrypted (`ENCRYPTION_KEY`); the OAuth `state` is a sealed, 10-minute token binding the callback to a business. Scope: `calendar.events` only.

**API** (`/api/v1`): `GET /availability`, `GET/POST /appointments`, `POST /appointments/{id}/{confirm,reschedule,cancel}`, `GET /integrations/calendar`, `POST /integrations/google/connect`, `GET /integrations/google/callback`, `DELETE /integrations/calendar`, `POST /integrations/calendar/connect-mock` (dev only). Connect/disconnect are owner/admin only.

**Not in Phase 5:** WhatsApp/telephony delivery of these messages (they are stored as simulated messages), owner notifications via n8n, and recurring or multi-technician scheduling.

**Owner notifications (added in Phase 10 after end-to-end testing found the step missing):** in-app only. Rows in `notifications` are written at: new lead (`lead.new`), qualified (`lead.qualified`), emergency (`lead.urgent`), customer waiting for a person (`conversation.needs_human`), appointment requested/booked by the assistant, customer cancelled, and customer asked for a different time. `GET /api/v1/notifications`, `POST /notifications/{id}/read`, `POST /notifications/read-all`; the web app's bell shows them. Read state is shared by the team. Failure to write one never affects the conversation. Sending alerts to the owner's WhatsApp/e-mail is still not built.


## 18. Phase 7: WhatsApp (Cloud API) and the messaging layer

**Sources.** Every endpoint, field and error code was checked against Meta's official docs (developers.facebook.com/documentation/business-messaging/whatsapp) in September 2026: `POST https://graph.facebook.com/{version}/{phone_number_id}/messages` with a Bearer token; verification `GET` with `hub.mode=subscribe`, `hub.verify_token`, `hub.challenge`; `X-Hub-Signature-256: sha256=<HMAC-SHA256(app secret, raw body)>`; webhook `entry[].changes[].value` (`field: "messages"`) with `metadata.phone_number_id`, `messages[]`, `statuses[]`; the error-code table. **Not verifiable at the time** (Meta's pages returned HTTP 500): the exact JSON for *sending a template* (`template.name`, `template.language.code`, `template.components[].parameters[]`). It is isolated in `template_payload()` and marked UNVERIFIED; confirm it with `scripts/whatsapp_smoke_test.py --template` on Meta's test number.

**Provider layer** (`integrations/messaging/`): `MessagingProvider` (send_text, send_template) -> `MessagingError(kind, code, retry_after)`. Implementations: `simulated` (default; nothing leaves the app), `mock` (tests: records sends, scripted failures) and `whatsapp_cloud`. `MESSAGING_PROVIDER` selects; production refuses `whatsapp_cloud` without all three credentials or with a non-https API base.

**Outbox.** With `whatsapp_cloud`, every outbound message (AI reply, booking confirmation, notice) is written as a `messages` row with `status='queued'`. `services/messaging/dispatcher.py` claims due rows with `FOR UPDATE SKIP LOCKED` (lock held until the result is committed: two workers never send one message twice), and only after the provider accepts it sets `status='sent'` and stores the `wamid`. The worker runs inside the API (`MESSAGING_DISPATCHER_ENABLED`) or standalone (`python -m app.workers.messaging`); webhooks also trigger an immediate send.

**Rules the dispatcher enforces.** 24-hour customer-service window: free text only if the customer last messaged < 24 h ago; otherwise the channel's `reengagement` template, else the message fails as `window_closed` without calling Meta. The business-initiated opening after a missed call is always a template (`missed_call_greeting`); if it is not configured the message fails visibly and the conversation is flagged for a person. The lead becomes `contacted` only when a message really went out.

**Retries and rate limits.** Retryable: rate limits (4, 80007, 130429, 131056, HTTP 429), provider trouble (1, 2, 5xx, network/timeouts) and rejected credentials (190/401; the channel is marked `error` until a send succeeds). Backoff 30 s, 2 min, 10 min, 30 min, 2 h (doubled for rate limits, `Retry-After` honoured), max `MESSAGING_MAX_ATTEMPTS` (5); then `failed` with the reason and the conversation flagged (`message_delivery_failed`). A throughput/account rate limit also postpones the business's other queued messages; 131056 (per-recipient) delays only that chat. Not retried: 131047 window closed, 131026 unreachable, 131048/131049/131050/368 policy, 100/131008/131009 bad request, 132000/132001/132012 template. **Delivery guarantee is at-least-once:** a crash between "Meta accepted" and our commit can cause one duplicate send on retry; we chose that over silently losing a customer's reply. The owner can retry a failed message (`POST /messages/{id}/retry`).

**Inbound.** `POST /api/webhooks/whatsapp`: enabled + secret configured -> body <= 1 MB -> signature over the raw bytes (constant time) -> JSON -> parse (bad items skipped). Every message and status claims a row in `webhook_events` (unique `(provider, event_type, external_id)`) so Meta's redeliveries are recognised; messages also have a unique `(provider, provider_message_id)`. The reply is always 200 for an authentic payload; the AI turn and the reply's delivery run after the response. Unknown `phone_number_id` -> acknowledged and ignored. Customer-first conversations create a lead with `source='inbound_message'` and send no opening template. Non-text messages are stored as a placeholder, get one polite "please type" notice per hour, and never reach the model. If the AI is unavailable the message is kept, the event is `failed` and the conversation is flagged. `recover()` (worker, every ~30 s) re-runs turns interrupted by a crash (skipping any already answered) and gives up after 30 minutes.

**Status tracking.** `sent < delivered < read` only moves forward (`played` counts as read); late or repeated statuses change nothing; `failed` applies unless already delivered/read and flags the conversation. A status that beats our own commit of the `wamid` is parked (`webhook_events.status='received'`) and re-applied by `recover()`, dropped after 1 h.

**Privacy.** Logs carry ids, counts and error codes only: never phone numbers, message text, names or tokens (tests scan captured logs). `webhook_events.payload` keeps only ids/types/timestamps. Meta's profile name is not stored. Provider error texts are replaced by our own static descriptions. httpx/httpcore loggers are silenced (they print URLs). Credentials are environment variables only: `messaging_channels.credentials_encrypted` stays unused, the API neither accepts nor returns secrets, and `check:secrets` scans the browser bundle for the three WhatsApp values.

**API.** `GET /integrations/whatsapp` (any member), `PUT|DELETE /integrations/whatsapp/channel` (owner/admin; a `phone_number_id` can belong to one business only), `POST /messages/{id}/retry`. Webhooks: `GET|POST /api/webhooks/whatsapp`.

> **Superseded for production setup by `docs/WHATSAPP_PRODUCTION.md`** (re-audited 2026-09-21). New since this section was written: in production a business's WhatsApp connection is `pending` until the operator approves it (`scripts/whatsapp_channels.py`), so no business can claim another's phone number ID; `render.yaml` no longer switches WhatsApp on by itself.

### Setting up real WhatsApp (India)

_The API details above were verified against Meta's API reference. These dashboard steps (menu names, token lifetimes, number requirements) are general setup guidance that was not re-verified in the docs; Meta changes its dashboard often, so follow Meta's on-screen instructions where they differ._

1. **Meta prerequisites:** a Meta Business account, a Meta app with the WhatsApp product, and a WhatsApp Business Account. For first tests use the free test number in *WhatsApp -> API setup* (it can only message recipient numbers you add there). For production add and verify your own business phone number (a number not already registered on the consumer/Business app) and complete business verification for higher limits.
2. **Credentials** into `apps/api/.env`: `MESSAGING_PROVIDER=whatsapp_cloud`; `WHATSAPP_ACCESS_TOKEN` (System User token, `whatsapp_business_messaging`; the API-setup temporary token expires in about a day); `WHATSAPP_APP_SECRET` (App settings -> Basic); `WHATSAPP_VERIFY_TOKEN` (random string you choose). Keep `WHATSAPP_API_VERSION=v25.0` unless Meta retires it.
3. **Webhook:** it must be a public https URL (`https://<your-api-host>/api/webhooks/whatsapp`; locally use a tunnel such as ngrok or cloudflared). In *WhatsApp -> Configuration* set the callback URL and the same verify token, then subscribe to the **messages** field.
4. **Connect the number:** Settings -> WhatsApp -> paste the *Phone number ID* (numeric, from API setup).
5. **Templates** (Meta -> WhatsApp Manager -> Message templates): create and get approved (a *utility* template for the missed-call greeting; optionally one for re-engagement), then enter the exact name and language code in Settings. Positional variables `{{1}}, {{2}}` are filled in the order you tick. Meta bills template messages per message by category and destination country (India rates apply); free-text replies inside the 24-hour window are not charged.
6. **Prove it:** `python -m scripts.whatsapp_smoke_test --phone-number-id <ID> --to +91... --text "hi"` (free text needs the recipient to have messaged you in the last 24 h) or `--template <name> --language <code>`.


## 19. Phase 8: real telephony (Exotel, India) and the missed-call flow

```
customer calls -> Exotel -> POST /api/webhooks/telephony/exotel?token=...
   -> adapter: authenticate + parse  -> CallEvent (vendor-neutral)
   -> handle_call_event: normalise numbers, find business by the number called, idempotency,
      status handling, missed-call detection
   -> lead + conversation (shared with the simulated webhook: open_lead_for_missed_call)
   -> follow-up gate -> queued WhatsApp opening template (Phase 7) -> AI conversation
```

**Provider abstraction** (`integrations/telephony/base.py`): `TelephonyProvider` (`is_configured`, `authenticate`, `parse`, optional `verify`) returns `CallEvent(provider, event_id, call_id, direction, status, raw_status, caller, called, duration)`. The route (`api/webhooks/telephony.py`, `POST|GET /api/webhooks/telephony/{provider}`) and the business layer (`services/telephony/call_events.py`) never mention a vendor; a `mock` JSON provider (dev/test only, refused in production) proves it in the tests. Adding a vendor = one adapter file + one line in `factory.py`.

**What Exotel documents (verified Sept 2026, developer.exotel.com) and what this adapter relies on**
- *Missed Call webhook:* POST, `application/x-www-form-urlencoded`, `CallSid`, `From`, `To`, `Status=missed-call`, `DateCreated`; a missed call is one "disconnected before being answered" (Exotel auto-hangs-up after 1-2 rings).
- *Passthru applet:* GET or POST with `CallSid`, `CallFrom`, `CallTo`, `Direction` (`incoming`/`outgoing`), `CurrentTime`, `DialWhomNumber`...; Call Details status words: `completed`, `failed`, `busy`, `no-answer`.
- *Retries can duplicate events*; Exotel recommends deduplicating on `CallSid`.
- *No webhook signature exists.* Exotel's guidance: HTTPS, verify source IPs (list from Exotel support, **not published**), never rely on a hard-to-guess URL alone.
- *Call Details API:* `GET https://{subdomain}/v1/Accounts/{sid}/Calls/{CallSid}.json`, HTTP Basic (`api_key:api_token`), body `{"Call": {...}}`; subdomain `api.exotel.com` (Singapore cluster) or `api.in.exotel.com` (Mumbai). Rate limit 200 requests/min.

**Deliberately not assumed (not documented):** the full set of `CallType`/`CallStatus` values (`client-hangup` appears in examples but its meaning is not defined), and the time zone of Exotel timestamps. So: only `missed-call`, `no-answer` and `busy` count as missed; every other word is stored (`calls.raw_status`) as `unknown` and never creates a lead; `missed_call_at` uses our receipt time. **Not verified:** the exact callback fields Exotel sends for a *conditional-forwarding / Connect-applet* flow when the owner's phone rings out (only the Missed Call webhook and Passthru parameter names are documented). If your flow reports something else, the adapter records the call as `unknown` rather than guessing; tell us the field values and extend `STATUS_MAP`.

**Webhook authentication (defence in depth).** (1) a secret in the URL, `?token=`, compared in constant time, with a `..._PREVIOUS` slot for rotation; (2) optional source-IP allowlist (`EXOTEL_ALLOWED_IPS`); `X-Forwarded-For` is trusted only for the number of proxies you declare (`TELEPHONY_TRUSTED_PROXY_HOPS`; the entry that many places from the right); (3) optional `EXOTEL_VERIFY_WITH_API`: each call is confirmed against Exotel's Call Details API and the caller/called numbers must match (unknown call -> 401; Exotel unreachable or our credentials rejected -> 503 so Exotel retries). The token travels in the query string, so use HTTPS and keep proxy logs from recording query strings; the API's own request log records paths only. Unauthenticated requests get one generic 401 and store nothing.

**Idempotency / duplicates.** `webhook_events` (unique provider + event type + `CallSid:status`) drops redeliveries; `calls` (unique provider + `CallSid`) is locked `FOR UPDATE` while an event is applied, so concurrent callbacks for one call are serialised and a call yields at most one lead; a call that already produced a lead never makes another. A failure rolls back the ledger claim, so the provider's retry is processed normally.

**Status handling.** `unknown < ringing < answered < terminal`; a status only moves forward and a terminal status (completed, missed, no_answer, busy, failed) is final, so a late `completed` cannot un-miss a call. Only inbound calls create leads; outbound and unrecognised events are recorded only. Calls to numbers not registered (or registered for another provider) are acknowledged with 200 and ignored: never a reason for the provider to retry forever.

**Phone numbers** (`core/phone.py`, libphonenumber via `phonenumbers`, default region `IN`): `+919876543210`, `919876543210`, `09876543210`, `9876543210`, `0091 98765 43210`, `+91 98765-43210` all become `+919876543210`. Withheld/invalid callers ("anonymous", blank...) are recorded without a lead. Landline/toll-free callers get a lead but no WhatsApp attempt (they cannot have WhatsApp).

**The WhatsApp trigger and its gate.** The opening message is only queued when all hold: the owner has confirmed caller consent (Settings; stored with who/when/how), the assistant is on, the caller's number can have WhatsApp, the customer has not opted out (`STOP` on WhatsApp is now honoured), and they were not messaged in the last 24 h. Every call stores why (`followup_status`), shown in the dashboard. Nothing is sent before the gate passes; leads are created regardless.

**India requirements: what was found, and what it means here (not legal advice - confirm with your counsel).**
- *Meta / WhatsApp Business Messaging Policy:* you "may only contact people on WhatsApp if (a) they have given you their mobile phone number; and (b) you have received opt-in permission from the recipient confirming that they wish to receive subsequent messages"; the opt-in methods Meta lists are SMS, website, by phone via an IVR flow, and in person/on paper; whether a customer calling you counts is **not addressed**; you are "solely responsible" for an opt-in method that complies with applicable law; opt-out requests must be honoured. Hence the default-off consent gate and the STOP handling. A practical route: an Exotel IVR/Gather step ("press 1 for a WhatsApp message from <business>") or a clearly worded notice where the number is published, then confirm it in Settings.
- *TRAI TCCCPR 2018 (as amended, latest found: Second Amendment, 12 Feb 2025):* governs commercial SMS (registered headers, DLT) and promotional voice calls (140-series, NCPR/DND). I found nothing extending DLT to WhatsApp. **This product sends no SMS and places no return calls**; adding either later would bring TCCCPR/DLT/NCPR in scope.
- *DoT/KYC via Exotel:* Exotel requires KYC for Indian users and ties ExoPhones to the KYC region (its docs). Complete it before ordering the number.
- *DPDP Act 2023 / DPDP Rules 2025 (notified 14 Nov 2025, phased over 18 months; most operative duties - notice, consent, security, breach - apply after that period):* callers' numbers are personal data. Not yet enforced in full, but design for it: we store only what the flow needs, log masked numbers, keep no call recordings or Exotel `RecordingUrl`, and store no provider payload beyond ids/status. Retention and erasure tooling belong to Phase 10.

**Data kept:** `calls` (caller/called E.164, status, provider's word, duration, lead, follow-up reason); `webhook_events` payload = call id + status word + direction only (no numbers); logs carry masked numbers (`***3210`) and ids, never the token. Recordings are never fetched or stored.

**API.** `GET /integrations/telephony`; `PUT|DELETE /integrations/telephony/number[/{id}]` (owner/admin; a number can belong to one business only); `PUT|DELETE /integrations/telephony/consent` (owner/admin); `GET /calls?missed_only=`. Webhooks: `GET|POST /api/webhooks/telephony/{provider}`. The older signed `POST /api/webhooks/missed-call` (development) is unchanged and shares the same lead-creation core.

### Production checklist: Exotel

1. **Exotel account + KYC + an ExoPhone** in the region you will use (developer.exotel.com; KYC is mandatory for Indian accounts).
2. **Decide the call flow.** Simplest documented option: enable Exotel's *Missed Call* feature on the ExoPhone (the webhook fires when a caller hangs up unanswered/auto-hung-up) and publish that number as your "give us a missed call" line. For calls to your own mobile, forward unanswered calls (operator call-forwarding) to the ExoPhone and build the flow in Exotel; confirm which callback fields it sends (see "Not verified").
3. **Webhook URL in Exotel:** `https://<your-api-host>/api/webhooks/telephony/exotel?token=<EXOTEL_WEBHOOK_TOKEN>` (HTTPS required; POST recommended).
4. **Server env:** `EXOTEL_WEBHOOK_TOKEN` (>= 24 random chars); recommended `EXOTEL_ALLOWED_IPS` (from Exotel support) and correct `TELEPHONY_TRUSTED_PROXY_HOPS`; optional `EXOTEL_VERIFY_WITH_API=true` with `EXOTEL_API_KEY`, `EXOTEL_API_TOKEN`, `EXOTEL_ACCOUNT_SID`, `EXOTEL_API_SUBDOMAIN`.
5. **Dashboard:** Settings -> Phone & missed calls -> enter the ExoPhone; only after callers are genuinely informed/consenting, confirm consent.
6. **WhatsApp** (Phase 7) configured, with an approved missed-call greeting template.
7. Rotate the token any time: put the new one in `EXOTEL_WEBHOOK_TOKEN`, the old in `EXOTEL_WEBHOOK_TOKEN_PREVIOUS`, update Exotel, then clear the old.


## 20. Phase 9: SaaS billing (Razorpay)

**Provider: Razorpay Subscriptions** - chosen for India: cards (RBI-tokenised), UPI AutoPay and eMandate are supported recurring methods (Razorpay docs).

**Verified against Razorpay's docs (Sept 2026):** `POST /v1/subscriptions` (`plan_id`, `total_count`; a trial is a future `start_at`; `short_url` is the hosted authorisation page); subscription states `created, authenticated, active, pending, halted, cancelled, completed, expired`; ten `subscription.*` webhook events; signature = HMAC-SHA256(webhook secret, raw body) in `X-Razorpay-Signature`; `x-razorpay-event-id` unique per event; events **can arrive out of order**; `PATCH /v1/subscriptions/{id}` (`plan_id`, `schedule_change_at` = `now` | `cycle_end`) works only in `authenticated`/`active` and **not for UPI or eMandate subscriptions**; `POST .../cancel` (`cancel_at_cycle_end`); `POST /v1/plans` (`period`, `interval`, `item.{name, amount in paise, currency}`); payment and invoice entity fields. **Not verified:** the webhook retry policy, proration on an immediate upgrade, the exact timing of the event after a cycle-end cancel, the minimum gap for a future `start_at`, the exact JSON envelope of API errors (handled defensively), whether an invoice entity carries a `subscription_id` (the docs list it as undocumented, so invoices are attached via `subscription_id` when present or via their payment), and RBI per-transaction limits for recurring payments. **Not done:** GST tax invoices: Razorpay's invoice is stored and linked, but issuing a compliant GST invoice (GSTIN, SAC code, place of supply) is yours to configure in Razorpay/your accounting; confirm with your accountant.

**Central config** (`app/billing/plans.py`): plans (name, tier, price in paise, limits, features, the env var holding its Razorpay plan id), `TRIAL_DAYS`, `TRIAL_PLAN` (Pro), grace periods and `SUBSCRIPTION_TOTAL_COUNT`. `GET /billing/plans` serves it; `scripts/sync_razorpay_plans.py` creates the Razorpay plans from it; the fake Razorpay derives its amounts from it; `tests/unit/test_billing_unit.py::test_prices_are_defined_in_exactly_one_place` scans backend and frontend sources.

**Only the verified webhook changes payment status.** `POST /api/webhooks/razorpay`: secret configured -> body <= 1 MB -> signature over the raw bytes (constant time) -> JSON -> `services/billing/webhooks.py`. `subscribe`, `change-plan` and `cancel` only ask Razorpay to act and record the request; the resulting status/plan arrives by webhook. There is no endpoint that accepts a status, plan or "payment succeeded" (tested), and Checkout's browser callback is ignored: the UI just waits and re-reads the server.

**Idempotency & ordering.** `webhook_events` (unique provider + event + `x-razorpay-event-id`; identical bodies without the header are still recognised) makes redeliveries and simultaneous deliveries apply once; payments/invoices upsert on their provider ids. An event older than the newest applied never moves the status (it is still recorded); at the same second a "less severe" state cannot override a more severe one; `authenticated` never moves a subscription backwards; a cancelled/expired subscription cannot be revived; events for a superseded subscription (an abandoned checkout) never change the tenant but their payments are recorded and an error is logged; an `invoice.paid` that arrives before its payment is parked and attached when the payment is recorded.

**Lifecycle.** New business -> local `trialing` (no card). Subscribing during a trial schedules the first charge for the trial's end. `authenticated` (mandate registered) keeps the trial; `activated`/`charged` -> `active`; `pending` -> `past_due` (access continues for `PAST_DUE_GRACE_DAYS`, then locks); `halted` -> `unpaid` (locked); `cancelled` -> access to the period end; `completed`/`expired` -> expired. Effective access is computed at read time (`services/billing/entitlements.py`), so a trial or period that runs out locks without any job. A subscription created but never authorised/paid earns no access and no grace. Cancellation is at cycle end only (no refunds); a trial with no payment behind it can be ended immediately.

**Plan changes.** Upgrade -> `schedule_change_at=now`, downgrade -> `cycle_end`; the entitled plan changes only when the webhook reports the new `plan_id`. For UPI/eMandate subscriptions Razorpay refuses the update: the API answers 409 `plan_change_not_supported` and the UI tells the owner to cancel at period end and subscribe to the new plan.

**Enforcement (protected features and limits).** Calendar booking (Growth+): availability, appointments, calendar connect, and the assistant's booking offers. Custom assistant persona (Pro): settings PATCH and the prompt. Phone numbers per plan: telephony number registration. Monthly usage counters (calendar month, UTC; atomic upserts): `leads` (every new lead) and `ai_replies` (every assistant reply). Over the reply allowance, or when locked, the assistant does not reply and the conversation is flagged for a person (resumes after an upgrade). **A customer is never lost:** a missed call always becomes a lead; over the lead allowance or when locked the automatic WhatsApp follow-up is skipped with a visible reason (`skipped_plan_limit`, `skipped_subscription_inactive`). Gated endpoints answer 402 with `plan_upgrade_required` (feature, required plan) or `subscription_inactive`. Data stays readable when locked.

**Data.** `subscriptions` (one per business), `payments`, `invoices`, `usage_counters`; RLS lets members read their own and grants no browser writes. The webhook ledger stores ids only; card/contact details in Razorpay payloads are never stored. Logs carry ids and event names only.

**API.** `GET /billing/plans|subscription|payments|invoices` (members); `POST /billing/subscribe|change-plan|cancel` (owner/admin). Webhook `POST /api/webhooks/razorpay`.

### Production checklist: Razorpay

1. Razorpay account with KYC and **Subscriptions enabled**; start in **test mode**.
2. Set your real prices in `app/billing/plans.py`, then `python -m scripts.sync_razorpay_plans --create` and put the printed `RAZORPAY_PLAN_ID_*` lines in the environment.
3. `RAZORPAY_KEY_ID` (public), `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET` (a secret you choose in the dashboard; distinct from the key secret).
4. Dashboard -> Webhooks: `https://<api-host>/api/webhooks/razorpay` with the events listed in `.env.example`.
5. Leave `BILLING_ENFORCED=true` (the API refuses to start in production otherwise).
6. Configure GST/invoicing in Razorpay as your accountant advises; test a full subscribe / renew / fail / cancel cycle in test mode before live keys.
