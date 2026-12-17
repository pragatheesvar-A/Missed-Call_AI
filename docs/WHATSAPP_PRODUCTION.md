# WhatsApp production readiness

Audited 2026-09-21 by reading the code and by checking Meta's current WhatsApp Business Platform documentation
(developers.facebook.com/documentation/business-messaging/whatsapp) for every provider-specific fact used. **No
message was sent to Meta and no Meta account or credential was used.** Messaging stays in `simulated` mode
until you switch it on by hand (section 6, step 12). The mock/simulated provider is unchanged and remains the
development default.

Legend: **Verified** = confirmed in Meta's docs during this audit. **Unverified** = not confirmed (the page could not
be fetched, or does not say); it is listed in the test procedure so you confirm it on Meta's own test number.

---

## 1. What was inspected, and the result

| Area | How it works | Result |
|---|---|---|
| **Provider abstraction** | `MessagingProvider` protocol (`send_text`, `send_template`) with one error vocabulary (`MessagingError.kind`). Implementations: `simulated` (default, nothing leaves the app), a scripted `mock` for tests, `whatsapp_cloud`. `MESSAGING_PROVIDER` picks one; a fake Graph API (`scripts/fake_graph_api.py`) lets the real provider run with no Meta account. | Sound. Mock kept. |
| **Outbound messages** | Every outbound message is a `messages` row, `queued`, sent by a dispatcher that claims rows with `FOR UPDATE SKIP LOCKED` and marks `sent` only after Meta accepts and returns an id. `POST {base}/{version}/{phone_number_id}/messages`, Bearer token, body `messaging_product, recipient_type, to, type, text.{preview_url, body}` (**verified**). The `to` number is sent in E.164 **with the `+`**, which Meta recommends (**verified**: without it Meta prepends the business's own country code). Free text only inside the 24-hour window (**verified**); outside it a configured template, else the message fails as `window_closed` without calling Meta. | Sound. |
| **Inbound messages** | `entry[].changes[].value` with `field: "messages"`, `metadata.phone_number_id`, `messages[].{from,id,timestamp,type,text.body}` (**verified**). Text is stored; media and other types get a stored placeholder and one polite "please type" reply per hour; reactions/system are ignored. `STOP`/`START` style opt-out is honoured. | Sound. |
| **Webhook verification** | `GET`: `hub.mode=subscribe` + `hub.verify_token` (constant-time compare) → echoes `hub.challenge` with 200 (**verified**). `POST`: `X-Hub-Signature-256: sha256=<HMAC-SHA256(App Secret, raw body)>` (**verified**), checked in constant time **before** parsing; 401 on any failure; 1 MB body cap; the receiver answers 503 unless WhatsApp is switched on and its secret is set. | Sound. |
| **Message status** | `statuses[]` with `id, status, timestamp, recipient_id, errors[]` (**verified**). Order is only ever forward (`sent < delivered < read`, `played` = read); late/duplicate statuses change nothing; `failed` applies unless already delivered/read and flags the conversation for a person. A status that arrives before we stored Meta's message id is parked and re-applied by the worker. | Sound. |
| **Retries** | Outbound: retryable = rate limits (4, 80007, 130429, 131056, HTTP 429), provider trouble (1, 2, 5xx, network) and rejected credentials (190/401); backoff 30 s, 2 min, 10 min, 30 min, 2 h (doubled for rate limits, `Retry-After` honoured), 5 attempts, then `failed` with a plain reason and the chat flagged. Not retried: 131047 window closed, 131026 unreachable, 131048/131049/131050/368 policy, 100/131008/131009 bad request, 132000/132001/132012 template. The codes and Meta's advice for them were re-checked (**verified**, except 131050, see below). Inbound: Meta retries a non-200 "immediately, then a few more times with decreasing frequency over the next 7 days" (**verified**); we answer 200 for anything authentic. | Sound. |
| **Idempotency** | Inbound: every message and status claims a row in `webhook_events` (unique provider + type + external id) and messages have a unique `(provider, provider_message_id)`; Meta says retries can produce duplicates (**verified**). Outbound: Meta documents no idempotency key (**verified: not stated**), so delivery is **at-least-once**: a crash between "Meta accepted" and our commit can send one message twice on retry. Chosen on purpose over losing a customer's reply. | Sound; the duplicate risk is inherent. |
| **Error handling** | Provider errors become our own static descriptions (Meta's free text, which can echo request data, is never stored). A bug in one message is contained and retried. Logs hold ids and codes only, never numbers, text or tokens. | Sound. |
| **Conversation mapping** | `phone_number_id` → the business's channel → customer (unique per business + phone) → the customer's open lead, else a new lead (`source=inbound_message`) → their conversation; the conversation remembers its channel. | Sound. |
| **Lead mapping** | A missed call creates the lead first (`source=missed_call`); a customer-first message creates one. The lead becomes `contacted` only when a message really went out; quotas and notifications apply as for any lead. | Sound. |
| **Business / tenant mapping** | One `phone_number_id` can belong to one business only (unique index, conflict error). Unknown or non-active numbers are acknowledged and ignored. **Gap found, now fixed: see finding W1.** | Fixed. |

## 2. Findings

| # | Severity | Finding | Status |
|---|---|---|---|
| W1 | **High** | **Any business could claim any phone number ID.** A phone number ID is not a secret, and one platform token can reach every number it was given. A business that typed another business's ID first would receive that number's customers and could send as that number. | **Fixed.** In production a connection is created as `pending` and carries no traffic (nothing received, nothing sent, the dispatcher also refuses it) until the operator approves it: `python -m scripts.whatsapp_channels approve <id>`. Changing the number on an approved connection sends it back to `pending`; editing only its templates does not. `WHATSAPP_CHANNEL_APPROVAL` overrides the default (required in production, off in development); the production config check refuses `false`. Tests and a real-HTTP run added. |
| W2 | Medium | **The Render blueprint set `MESSAGING_PROVIDER=whatsapp_cloud`**, so a deploy with credentials would have switched real messaging on by itself. | **Fixed.** `render.yaml` now says `simulated`. You change it by hand at step 12. |
| W3 | Medium | In production with `simulated`, messages are shown as "sent" but nothing reaches a customer. That is safe but silent. | **Fixed.** The production config check now warns loudly. |
| W4 | Medium | **Template send payload is not confirmed against Meta's docs.** The reference pages fetched confirm `type: "template"` and that `template` has `name`, `language.code` and `components` with typed parameters, and that parameters are positional unless a template is created with named ones, but no page shows a full send example (some returned HTTP 500). Our body is `template.name`, `template.language.code`, `components: [{"type": "body", "parameters": [{"type": "text", "text": …}]}]`. | **Open: confirm on Meta's test number** (section 7, test 3). Isolated in `template_payload()`. Templates must use positional `{{1}}, {{2}}` variables, not named ones. |
| W5 | Low | Error **131050** is mapped as "recipient opted out" and never retried. It is not listed on Meta's error-code page fetched. Never retrying is the safe direction; only the wording is unconfirmed. | Open (wording). |
| W6 | Low | `WHATSAPP_API_VERSION` defaults to `v25.0`; Meta's changelog page could not be fetched to confirm it is current. | **Check the version your Meta app dashboard shows** and set the variable to it. |
| W7 | Low | Delivery is at-least-once (see idempotency). | Known, documented. |
| W8 | Low | Webhooks are rate-limited to 600 a minute per source address. Enough for launch; a large account behind few Meta addresses could hit it, and Meta would retry. | Watch `rate_limited` logs; raise `RATE_LIMIT_WEBHOOK_PER_MINUTE` if needed. |
| W9 | Info | **Not built:** Embedded Signup (Meta's flow for letting each customer connect their own number), media download, template-status and quality webhooks (`message_template_status_update`, `phone_number_quality_update`), read receipts / typing indicators, messaging-limit tracking. | Out of scope for launch; see the tenancy note below. |

**Tenancy model you are launching with.** One system-user token (an environment variable) sends for every
business, so each business's WhatsApp number must live in a WhatsApp Business Account that token can access:
yours, or one the customer has shared with your Meta Business. You onboard each business by adding its number
in Meta, then the owner pastes the *Phone number ID* in Settings, then you approve it. Self-service onboarding
would need Embedded Signup (documented by Meta, not implemented here).

## 3. Required credentials

All three are **secrets on the API server only**. They are never sent to the browser, never stored in the database
and never returned by any endpoint (the screen shows only "configured / not configured").

| Credential | What it is | Where it comes from |
|---|---|---|
| **Access token** | A system-user token. Meta's Get Started guide names the permissions `business_management`, `whatsapp_business_messaging`, `whatsapp_business_management`; use a permanent system-user token, not the temporary one. | Meta Business Settings → System users → Generate token |
| **App Secret** | Signs every webhook POST (`X-Hub-Signature-256`). | Your Meta app's settings (Basic) |
| **Verify token** | A random string **you invent** (32+ characters); Meta echoes it in the GET handshake. Different from the App Secret. | You |
| **Phone number ID** (per business, not a secret) | Meta's numeric ID of the sending number (not the phone number itself). Pasted by the owner in Settings. | Meta: WhatsApp → API setup |
| **WhatsApp Business Account ID** (only for step 8) | Needed to subscribe the app to the account's webhooks. | Meta: WhatsApp → API setup |

## 4. Required environment variables (API / Render)

| Variable | Value |
|---|---|
| `MESSAGING_PROVIDER` | `simulated` until launch, then `whatsapp_cloud` (**by hand**) |
| `WHATSAPP_ACCESS_TOKEN` | the system-user token |
| `WHATSAPP_APP_SECRET` | the App Secret |
| `WHATSAPP_VERIFY_TOKEN` | the string you invented |
| `WHATSAPP_API_VERSION` | the Graph API version your Meta app uses (default `v25.0`, see W6) |
| `WHATSAPP_CHANNEL_APPROVAL` | leave **unset** in production (= approval required) |
| `WHATSAPP_API_BASE` | leave unset (`https://graph.facebook.com`; must be `https://` in production) |
| `WHATSAPP_REQUEST_TIMEOUT_SECONDS`, `MESSAGING_MAX_ATTEMPTS`, `MESSAGING_DISPATCHER_ENABLED`, `MESSAGING_DISPATCH_INTERVAL_SECONDS` | optional tuning (defaults 15 s, 5, true, 2 s) |
| `TRUSTED_PROXY_HOPS` | `1` on Render |

With `whatsapp_cloud` selected the API refuses to start in production unless the token, secret and verify token are all set.
The web app needs **no** WhatsApp variable.

## 5. Required webhook URL

Exactly one, for both the handshake and the events:

**`https://<your-api-domain>/api/webhooks/whatsapp`** (`GET` for verification, `POST` for messages and statuses)

Meta requires a valid TLS certificate; self-signed certificates are not supported (**verified**). Render's
certificates qualify. In Meta subscribe to the **`messages`** webhook field: it carries both inbound messages and the status of
messages you sent (**verified**). No other field is used.

## 6. Exact manual setup steps

Meta's menus change; where they differ from this list, follow Meta's own on-screen guide. The API facts above are
verified; the dashboard navigation is general guidance.

1. **Meta Business** portfolio for your company; complete Meta's business verification (needed for higher sending limits).
2. **Create a Meta app** with the **WhatsApp** product (Meta's *Get Started* guide). Note the **App Secret**.
3. **WhatsApp Business Account + business phone number.** Add and verify the number you will send from (a number not already used on a personal WhatsApp account). Note the **Phone number ID** and the **WABA ID**. For your first tests use the test number Meta provides, which can only message recipients you add.
4. **System user + token.** Business Settings → System users → create one, give it the WhatsApp account as an asset, **Generate token** with the three permissions in section 3. Store it in a password manager.
5. **Message templates** (WhatsApp Manager → Message templates): create and get approved (a) a greeting for the missed-call opening and (b) optionally a re-engagement template. Use **positional** variables `{{1}}`, `{{2}}`, choose the category Meta requires for the content, and note the exact **name** and **language code**. A business-initiated message must be a template (**verified**).
6. **Set the variables** in Render: `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_APP_SECRET`, `WHATSAPP_VERIFY_TOKEN`, `WHATSAPP_API_VERSION`. Leave `MESSAGING_PROVIDER=simulated` for now.
7. **Run the pre-flight**: `python -m scripts.check_production_config` (no errors; the simulated-messaging warning is expected until step 12).
8. **Register the webhook** in the Meta app: WhatsApp → Configuration → Webhook: callback URL from section 5 and your verify token, **Verify and save**, then subscribe the **messages** field. (Meta also documents subscribing the app to a WABA with `POST /<WABA_ID>/subscribed_apps` and a Bearer token; do this if the dashboard does not.) Verification only needs the verify token, so it succeeds even while messaging is still `simulated`; message delivery to us starts working at step 12.
9. **Connect the number in the app** (owner): Settings → WhatsApp → paste the Phone number ID, the display number, and the two template names and language codes → *Connect number*. It shows **Waiting for approval**.
10. **Approve it (operator).** In Meta's WhatsApp Manager check the ID belongs to that customer's WABA. Then, with production `DATABASE_URL` in your environment: `python -m scripts.whatsapp_channels list`, then `python -m scripts.whatsapp_channels approve <channel-id>`.
11. **Prove sending and receiving on the test number first** (section 7, tests 1 to 6), before any real customer.
12. **Go live, by hand:** set `MESSAGING_PROVIDER=whatsapp_cloud` in Render and redeploy. Nothing before this point can send to a customer.
13. **Missed-call follow-up consent.** The automatic WhatsApp message after a missed call stays off until the owner confirms the callers' consent in Settings (Phase 8). Do not skip this: it is your legal position, not a formality (not legal advice).
14. **Rollback at any time:** set `MESSAGING_PROVIDER=simulated`, or `python -m scripts.whatsapp_channels disable <channel-id>` for one business. Queued messages then wait or fail visibly; nothing is deleted.

## 7. Test procedure

**A. Locally, no Meta account (already automated).** `python -m pytest apps/api/tests/integration/test_whatsapp_*.py apps/api/tests/unit/test_whatsapp_cloud.py`; or by hand with `scripts/fake_graph_api.py` and `scripts/simulate_whatsapp_webhook.py` (README, "WhatsApp (Phase 7)"). A real-HTTP run of API + fake Graph API passes: handshake, pending channel receives nothing, operator approval, template sent, statuses queued → sent → delivered → read, signed inbound stored once and a replay ignored, bad signature 401.

**B. On Meta's test number** (steps below need your credentials; run them yourself).

1. **Credentials and free text.** With the token in your environment: `python -m scripts.whatsapp_smoke_test --phone-number-id <ID> --to +91XXXXXXXXXX --text "hi"`. It only succeeds if that phone messaged the number in the last 24 hours; otherwise Meta answers 131047, which is correct behaviour.
2. **Handshake.** Meta's "Verify and save" succeeds. A wrong verify token must fail (403 in our logs: `whatsapp_verify_rejected`).
3. **Template payload (finding W4).** `python -m scripts.whatsapp_smoke_test --phone-number-id <ID> --to +91… --template <approved_name> --language <code> --param "x"`. **Accepted** means the payload shape is confirmed. If Meta answers 132000/132001/132012 the shape or your template is wrong: fix `template_payload()` before going further.
4. **Inbound.** From the recipient phone send "My AC is not cooling" to the number. Expect: a lead and a conversation in the app; the message shown once; the assistant replies (needs the Anthropic key) or the chat is flagged "needs a person" if it is unset.
5. **Statuses.** The reply's ticks move Sending → Sent → Delivered → Read in the conversation.
6. **Window.** Wait more than 24 hours without the customer writing, then send from the app: the re-engagement template is used, or the message fails visibly if none is configured.
7. **Opt-out.** Reply `STOP` from the phone: no assistant reply; nothing further is sent; a later message flags the chat for a person.
8. **Failure handling.** Temporarily put a wrong token in Render: the next send retries with backoff, the WhatsApp card shows a credentials error, and after you fix the token the queued messages go out.
9. **Tenant safety.** Connect the same Phone number ID from a second test business: it must be refused ("already connected"). A connection that has not been approved must not send or receive.
10. **Idempotency.** In Meta's dashboard or with the simulator, deliver the same inbound message id twice: one message in the app.
11. **Logs.** Search your logs for a test phone number and message text: there must be none.

**Go / no-go.** Go only when tests 1 to 9 pass on the test number, W4 is confirmed, the token/secret/verify token are set, the missed-call consent is confirmed by the owner, and you have a person watching the "needs a person" list on day one.

Monitoring lines to alert on: `whatsapp_signature_rejected` (a spike means a wrong secret or an attacker), `message_failed`, `message_retry_scheduled` with `kind=auth`, `whatsapp_message_ignored` with `unknown_channel` (a number receiving traffic that no business has connected or approved), `messaging_worker_tick_failed`.
