# Real missed-call integration: audit, setup and test procedure

Audited 2026-09-21 by reading the code and by checking Exotel's current developer documentation
(developer.exotel.com) for every provider-specific fact used. **No production credential was used or connected, and
no request was sent to Exotel.** The provider in production is **Exotel** (India); the code is written so another
provider is one adapter.

Legend: **Verified** = confirmed in Exotel's docs during this audit. **Not stated** = the docs do not say; the code does
not depend on it, or it is switched off until you have checked it on a test call.

The workflow you asked for, and where each step lives:

```
customer calls -> business number -> not answered -> Exotel reports it -> POST /api/webhooks/telephony/exotel
  -> verify (URL token, optional IP allow-list, optional Exotel API check)         integrations/telephony/exotel.py
  -> idempotency (CallSid + status)                                                 services/telephony/call_events.py
  -> which business? (the number that was dialled, approved numbers only)           call_events.py
  -> missed-call detection -> customer + lead (+ one open lead per customer)        call_events.py, missed_calls.py
  -> WhatsApp follow-up gate (consent, opt-out, 24 h, capable number) -> queued     call_events.py, messaging/dispatcher.py
  -> dispatcher sends the approved template -> customer replies -> AI conversation  messaging/whatsapp_inbound.py
```

## 1. What Exotel documents (verified)

| Fact | Source page |
|---|---|
| **Missed Call** feature: a customer calls an ExoPhone and the call is disconnected before it is answered (Exotel's example describes an auto-hangup after 1-2 rings). Configure it under **ExoPhones → your ExoPhone → Missed Call Settings → Webhook URL**. | Missed Call Solution |
| Its webhook is an HTTP **POST**, `application/x-www-form-urlencoded`, with `CallSid`, `From` (caller), `To` (your ExoPhone), `Status` (always `missed-call`) and `DateCreated`. The docs' example answers HTTP 200 (a required response is not spelled out). Exotel's guidance, as summarised from its docs, is to acknowledge promptly and dedupe on `CallSid`; whether and when it retries is **not stated**. | Missed Call Solution, API FAQs |
| **Signing / authentication of the webhook: not stated.** Retry schedule: **not stated.** | Missed Call Solution |
| A **Passthru applet** in an incoming call flow sends `CallSid`, `CallFrom`, `CallTo` (the ExoPhone), `Direction` (incoming/outgoing), `CurrentTime`, `DialWhomNumber`; GET or POST is configurable; your server must answer HTTP 200. It says nothing about reporting **whether the business answered**, and recommends verifying that requests come from Exotel's IP ranges. | Passthru Applet Guide |
| **Call Details API**: `GET https://<key>:<token>@<subdomain>/v1/Accounts/<sid>/Calls/<CallSid>` (subdomain `api.exotel.com` Singapore or `api.in.exotel.com` Mumbai); fields `Sid`, `Status` (queued, ringing, in-progress, completed, failed, busy, no-answer), `Direction` (inbound, outbound-dial, outbound-api), `From`, `To`, `Duration`, `DateCreated`. | Call Details |
| A separate "call notification" callback exists for Exotel's contact-centre / IP-PSTN product (fields such as `FromNumber`, `ToNumber`, `VirtualNumber`, `CallStatus`, types `popup`, `incomingcallhungup`, `missedcall`). Its status values are not enumerated and it belongs to a different product. | Call Notifications |

**What this means for your workflow.** "A customer calls and nobody picks up" reaches us in two documented ways:

* **Setup A: Missed Call feature (fully supported).** The number you publish is an ExoPhone with Missed Call Settings; a caller who rings and hangs up (or is auto-disconnected) produces the `missed-call` webhook. This is what the code was built and tested against.
* **Setup B: an ExoPhone call flow that rings the owner** (for example a Connect applet, reached because the customer dialled the ExoPhone or your carrier forwards unanswered calls to it) followed by a Passthru applet. Exotel documents that the Passthru tells us **who called**, not **the outcome**. So the call is recorded with an unknown status and, with the new `EXOTEL_RECONCILE_CALLS` setting (off by default), looked up in the **Call Details API** about a minute later; `no-answer` and `busy` make it a missed call, `completed`/`failed` do not. **How Exotel labels a call the owner did not answer on such a flow is not stated in its docs**, so you must confirm it on a test call (test 8) before relying on Setup B. Carrier call forwarding itself is your carrier's feature and was not verified here.

## 2. Verification of the ten points

| Point | How it works | Result |
|---|---|---|
| **Phone-number normalisation** | `normalize_phone()` (Google libphonenumber data) turns `+919876543210`, `09876543210`, `919876543210`, `0091 98765 43210`, `(080) 4123-4567` into E.164; withheld/`anonymous`/garbage becomes "no caller id"; default region `IN` (`TELEPHONY_DEFAULT_REGION`). Landlines, toll-free and premium numbers are recorded but flagged "cannot receive WhatsApp". Both the caller and the dialled number are normalised. | Sound. Unit and integration tests for every format. |
| **Missed-call detection** | Only `missed-call`, `no-answer` and `busy` on an **inbound** call count. `completed`, `failed` and any word we do not know never do. Status only moves forward and a finished call is final, so a late "completed" cannot un-miss a call and a late "ringing" cannot resurrect one. A call from the business's own number is ignored. | Sound. |
| **Webhook verification** | Exotel signs nothing (**verified: not stated**), so three layers: a secret URL token (compared in constant time; rotatable with `EXOTEL_WEBHOOK_TOKEN_PREVIOUS`); an optional IP allow-list (`EXOTEL_ALLOWED_IPS`, resolved through your trusted proxies only); an optional check of each call against Exotel's Call Details API (`EXOTEL_VERIFY_WITH_API`). Failure is a generic 401 that reveals nothing; the receiver answers 503 when not configured. The token is accepted only in the URL query. | Sound. See finding T3 and T7. |
| **Duplicate-event protection** | The event id is `CallSid:status`; it is claimed in `webhook_events` (unique provider + type + id) so a redelivery does nothing; the call row (`calls`, unique provider + call id) is locked while an event applies, so concurrent callbacks for one call queue up; a call that already produced a lead never produces another; a repeat caller reuses their open lead and gets no second greeting. | Sound. |
| **Tenant / business identification** | By the **number that was dialled**, matched to an **active** `business_phone_numbers` row for that provider. Unknown or disabled numbers are acknowledged and ignored; a call id already owned by another business is never applied. **Gap found: see T1.** | Fixed. |
| **Lead creation** | Customer upsert (business + phone), open lead reused else created (`source=missed_call`), conversation created, usage and "new missed call" notification recorded, lead qualification run. The plan's monthly lead allowance never stops a lead being recorded. | Sound. |
| **WhatsApp trigger** | The opening is a template (the only thing WhatsApp allows to a customer who has not written first) queued only if: the owner confirmed caller consent, the assistant is on, the number can receive WhatsApp, the customer has not opted out, nobody messaged them in the last 24 h, and the plan allows it. The reason for every outcome is stored on the call and shown to the owner. The response to Exotel is sent first; the message is dispatched right after and by the worker. | Sound. |
| **Logging** | Ids, statuses and masked numbers (last four digits) only; never the full number, the token or message text; the webhook ledger stores ids and words only; request logs record the path, never the query string (where the token is). | Sound. Tests scan captured logs. |
| **Retry handling** | Inbound: an authentic callback always gets 200 (unusable calls are recorded and ignored) except when Exotel's API cannot confirm it (503, so Exotel can retry) or the database fails (5xx, nothing stored, so a retry is processed normally). Whether and when Exotel retries is **not stated** in its docs. Outbound WhatsApp: see `WHATSAPP_PRODUCTION.md` (backoff 30 s to 2 h, 5 attempts). **New:** calls with an unknown outcome are re-checked with Exotel about every minute for 30 minutes. | Sound. |
| **Failure handling** | A WhatsApp outage, an unconfigured template or an AI failure never stops the call being recorded or the lead being created; the conversation is flagged for a person. A database failure rolls the event back completely. | Sound. |

## 3. Findings

| # | Severity | Finding | Status |
|---|---|---|---|
| T1 | **High** | **Any business could register any ExoPhone.** A business's ExoPhone is public (it is on its marketing). Whoever registered it first received that number's missed callers (their phone numbers and, through the follow-up, their WhatsApp conversations). | **Fixed.** In production a new number is `pending` (calls to it are ignored, exactly like an unknown number) until the operator approves it: `python -m scripts.telephony_numbers approve <id>`. Changing the number sends it back to `pending`; renaming its label does not. Migration `…000015` allows the `pending` status; `TELEPHONY_NUMBER_APPROVAL` overrides the default (required in production, off in development); the production config check refuses `false`. Settings shows "Waiting for approval". |
| T2 | Medium | **Setup B had no way to learn the outcome** of a call (Exotel's Passthru does not document one). | **Added, off by default:** `EXOTEL_RECONCILE_CALLS` looks unknown calls up in the Call Details API. Fail-safe by design (only documented final statuses count; a From/To reading we misunderstood ends as "unknown number", never a wrong lead; an outbound reading is never a missed call). **Unconfirmed until test 8.** |
| T3 | Low | The secret token travels in the URL query. Exotel offers no signature, so this is the best available, but Render's or Exotel's own logs may record the full URL. | Mitigate: HTTPS only, rotate the token now and then (`EXOTEL_WEBHOOK_TOKEN_PREVIOUS` allows a zero-downtime swap), use the IP allow-list once you have Exotel's IPs. Our application logs never contain the query. |
| T4 | Low | `DateCreated` and other Exotel timestamps are not used (their time zone is not documented); the call time is the time we received it. A delayed retry can therefore be timestamped late. | Known. |
| T5 | Low | Exotel's retry behaviour is not documented. A 503 (only when the optional API check cannot answer) relies on Exotel retrying. If it does not, that one call is lost. | Keep `EXOTEL_VERIFY_WITH_API` off unless you need it; with it off there is no 503 path apart from a database failure. |
| T6 | Info | Webhooks are limited to 600 a minute per source address. | Raise `RATE_LIMIT_WEBHOOK_PER_MINUTE` for a very busy account. |
| T7 | Info | Exotel publishes no source IP list in its docs (its guide says to verify the ranges and to ask support). The allow-list is empty until you set it. | Ask Exotel support; set `EXOTEL_ALLOWED_IPS` and `TELEPHONY_TRUSTED_PROXY_HOPS=1` together. |

## 4. Required credentials

| Credential | Needed for | Where it comes from |
|---|---|---|
| **Webhook token**, 24+ random characters | Always. Goes into the URL you give Exotel. | You invent it. |
| **Exotel API key, API token, account SID** | Only for `EXOTEL_VERIFY_WITH_API` or `EXOTEL_RECONCILE_CALLS` (both off by default). | Exotel dashboard (API settings) |
| **Exotel source IP addresses** | Optional but recommended. | Exotel support |
| **An ExoPhone** (Exotel virtual number) per business | The number that receives the calls. | Exotel (rental and KYC are Exotel's process) |

## 5. Required environment variables (API / Render)

| Variable | Value |
|---|---|
| `EXOTEL_WEBHOOK_TOKEN` | the token (24+ characters; production refuses shorter) |
| `EXOTEL_WEBHOOK_TOKEN_PREVIOUS` | only during a rotation |
| `EXOTEL_ALLOWED_IPS` | Exotel's IPs/CIDRs, comma-separated, once known |
| `TELEPHONY_TRUSTED_PROXY_HOPS` and `TRUSTED_PROXY_HOPS` | `1` on Render (already in `render.yaml`) |
| `TELEPHONY_DEFAULT_REGION` | `IN` (default) |
| `EXOTEL_VERIFY_WITH_API` | `false` (default). `true` to confirm every callback with Exotel |
| `EXOTEL_RECONCILE_CALLS` | `false` (default). `true` for Setup B after test 8 |
| `EXOTEL_API_KEY`, `EXOTEL_API_TOKEN`, `EXOTEL_ACCOUNT_SID`, `EXOTEL_API_SUBDOMAIN` | only with either flag above. Subdomain `api.exotel.com` (Singapore) or `api.in.exotel.com` (Mumbai); production requires an `exotel.com` host |
| `EXOTEL_RECONCILE_MIN_AGE_SECONDS`, `EXOTEL_RECONCILE_MAX_AGE_SECONDS` | optional (60 and 1800) |
| `TELEPHONY_NUMBER_APPROVAL` | leave **unset** in production (= approval required) |
| `TELEPHONY_MOCK_SECRET`, `WEBHOOK_SIGNING_SECRET` | must be **unset** in production |

The WhatsApp variables and steps are in `WHATSAPP_PRODUCTION.md`; the follow-up needs both.

## 6. Required webhook URL

Give Exotel exactly one URL (HTTPS, valid certificate):

**`https://<your-api-domain>/api/webhooks/telephony/exotel?token=<EXOTEL_WEBHOOK_TOKEN>`**

* Setup A: paste it as the **Webhook URL** in the ExoPhone's **Missed Call Settings** (Exotel POSTs to it).
* Setup B: use it as the **Passthru applet** URL (GET or POST both work).

## 7. Manual configuration checklist

Nothing below has been done for you. Menu names are Exotel's and may change; follow Exotel's screen where it differs.

**Before anything**
- [ ] 1. Exotel account with KYC complete and an **ExoPhone** for the business (Exotel's process).
- [ ] 2. The WhatsApp setup in `WHATSAPP_PRODUCTION.md` (at least to the test-number stage). Keep `MESSAGING_PROVIDER=simulated` until it is done: missed calls then still create leads.
- [ ] 3. Decide with each business how callers learn about the WhatsApp follow-up (a line in the call flow or on the published number). The owner must record it in Settings; it is what allows the automatic WhatsApp message, and it is your legal position, not a formality (not legal advice).

**Server**
- [ ] 4. Generate the webhook token (`python -c "import secrets; print(secrets.token_urlsafe(32))"`), store it in Render as `EXOTEL_WEBHOOK_TOKEN`. Keep `EXOTEL_VERIFY_WITH_API=false` and `EXOTEL_RECONCILE_CALLS=false` for now.
- [ ] 5. Ask Exotel support for the IP ranges its callbacks come from; set `EXOTEL_ALLOWED_IPS`. Until then rely on the token and HTTPS.
- [ ] 6. `python -m scripts.check_production_config` reports no errors.
- [ ] 7. Apply migration `20260921000015_phone_number_approval.sql` (`npx supabase db push`).

**Exotel dashboard (Setup A, the supported path)**
- [ ] 8. ExoPhones → your ExoPhone → **Missed Call Settings** → Webhook URL = the URL in section 6. Save.
- [ ] 9. Publish that ExoPhone as the number customers give a missed call to (the flow Exotel documents). For Setup B follow Exotel's App Bazaar guide to build the flow (Connect applet to the owner's phone, then a Passthru applet with the URL in section 6), and do test 8.

**In the app and by the operator**
- [ ] 10. Owner: Settings → Phone & missed calls → enter the ExoPhone → *Connect number*. It shows **Waiting for approval**.
- [ ] 11. Operator: in Exotel confirm the ExoPhone belongs to that business's account; then `python -m scripts.telephony_numbers list` and `python -m scripts.telephony_numbers approve <id>`.
- [ ] 12. Owner confirms caller consent (Settings) and the WhatsApp number is connected and approved (`WHATSAPP_PRODUCTION.md`, steps 9 and 10).

**Go live**
- [ ] 13. Run the test procedure below with the test number and your own phone.
- [ ] 14. When WhatsApp is live (`MESSAGING_PROVIDER=whatsapp_cloud`), the follow-up starts on the next missed call. **Rollback:** `python -m scripts.telephony_numbers disable <id>` stops a business's calls being used; removing the Missed Call webhook URL in Exotel stops everything; nothing is deleted.

## 8. Test procedure

**A. Local, no Exotel account (automated).** `python -m pytest apps/api/tests/integration/test_telephony_*.py apps/api/tests/unit/test_exotel_adapter.py apps/api/tests/unit/test_phone.py`. A real-HTTP run of API + simulated Exotel callbacks + fake WhatsApp passes: wrong token 401; call to a `pending` number ignored; operator approval; missed call recorded with no message while consent is off; consent confirmed, then a call queues the template, it is sent and its status ticks arrive; the same callback replayed adds nothing. By hand: `python -m scripts.simulate_exotel_webhook --to <number> --caller <number>` (`--style passthru --status no-answer`, `--wrong-token`, send the same `--call-sid` twice).

**B. With your Exotel account and your own phones** (use a test ExoPhone and your own numbers; do not use a customer's).
1. **Token.** Call the URL with a wrong token (`curl -i -X POST ".../exotel?token=wrong"`): **401**, and nothing appears in the app.
2. **Pending.** Connect the ExoPhone in Settings: it must show *Waiting for approval*. From your phone give it a missed call: nothing appears (check the `call_event_ignored ... unknown_number` log line).
3. **Approve**, then repeat the missed call: a call row (Missed Calls page) and a lead appear within seconds; the caller number is stored in E.164.
4. **Formats.** Call from a number saved with and without the country code: the same customer, never two.
5. **Duplicates.** Re-send the same callback (Exotel's dashboard replay, or `curl` with the same `CallSid`): one call, one lead; the second is logged `call_event_duplicate`.
6. **Follow-up gate.** With consent not confirmed the call shows "skipped: consent not confirmed" and nothing is sent. Confirm consent: the next new caller gets the template (WhatsApp live) and, when they reply, the assistant answers.
7. **Answered call.** Call the ExoPhone and let it be answered (Setup B): no lead.
8. **Setup B outcome (finding T2).** Call your flow from your own phone and do **not** answer. Read what Exotel says: `curl -u <KEY>:<TOKEN> "https://<subdomain>/v1/Accounts/<SID>/Calls/<CallSid>.json"` and note `Status`, `Direction`, `From`, `To`. Only if an unanswered call reports `no-answer` or `busy`, `Direction` `inbound`, `From` = the caller and `To` = the ExoPhone, set `EXOTEL_RECONCILE_CALLS=true` and repeat: a lead should appear about a minute after the call. If Exotel reports anything else for an unanswered call, leave the flag off and use Setup A.
9. **Failure.** Stop WhatsApp (wrong token) and make a missed call: the lead is still created and the message fails visibly, never silently.
10. **Logs.** Search the logs for the full phone number and the token: neither may appear.
11. **Two businesses.** Connect a second business with the same ExoPhone: refused ("already connected"); with a different one, calls route by the number dialled.

**Go / no-go.** Go when tests 1 to 6 and 9 to 11 pass, the IP allow-list is set (or you accept T3/T7), consent is recorded, and WhatsApp's own go/no-go is met. Setup B additionally needs test 8.

Alert on these log lines: `telephony_auth_rejected` (spike = wrong token, attacker, or Exotel changed IPs), `telephony_verification_failed`, `call_event_ignored` with `unknown_number` (calls to a number nobody has connected or approved), `call_reconcile_lookup_failed`, `telephony_dispatch_kick_failed`.
