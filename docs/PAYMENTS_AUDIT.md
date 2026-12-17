# Payment integration audit and production checklist

Audited 2026-09-21 by reading the code (`apps/api/app/api/webhooks/razorpay.py`,
`app/services/billing/*`, `app/integrations/billing/razorpay.py`, `app/billing/plans.py`,
`app/core/config.py`, `app/core/prodcheck.py`, migration `…012_billing.sql`) and by checking Razorpay's own
documentation for every event name and header named here. **No payment was made and no Razorpay account,
key or credential was used.** Everything below marked *tested* is covered by automated tests that run
against a fake Razorpay; nothing has run against the real one.

Legend: **Documented** = confirmed on razorpay.com/docs during this audit. **Not verified** = the code does
not depend on it being true, or it is listed in the checklist for you to confirm in Razorpay test mode.

---

## The ten questions

### 1. Which payment provider is implemented?
**Razorpay Subscriptions** only (`app/integrations/billing/razorpay.py`). There is no other provider. Customers
authorise a recurring mandate on Razorpay Checkout (or Razorpay's hosted page as a fallback) and Razorpay
charges monthly. Card, UPI AutoPay and eMandate are Razorpay's methods, not ours.

### 2. Which environment variables are required?
API (Render). Nothing payment-related is needed in the web app: the public key id reaches the browser through
the API's `/billing/subscribe` answer.

| Variable | Needed | Notes |
|---|---|---|
| `RAZORPAY_KEY_ID` | yes | Public identifier (`rzp_test_…` / `rzp_live_…`). |
| `RAZORPAY_KEY_SECRET` | yes | Secret. Server only. Never in source, the web app or logs. |
| `RAZORPAY_WEBHOOK_SECRET` | yes | **A different secret** you choose when creating the webhook in the dashboard. The API refuses to start in production with keys but no webhook secret, and the receiver answers 503 without it. |
| `RAZORPAY_PLAN_ID_STARTER` / `_GROWTH` / `_PRO` | yes | Created once by `python -m scripts.sync_razorpay_plans --create`. A plan without an id cannot be bought (UI shows it disabled). |
| `RAZORPAY_API_BASE` | no | Default `https://api.razorpay.com`. Must be `https://` in production. Only tests/the local fake change it. |
| `RAZORPAY_TIMEOUT_SECONDS` | no | Default 15. |
| `BILLING_ENFORCED` | must be `true` | `false` makes every account a free Pro (development only); production start-up refuses it and `check_production_config` fails. |
| `TRUSTED_PROXY_HOPS=1` | yes on Render | Otherwise rate limits and IP checks see the proxy, not the caller. |

`python -m scripts.check_production_config` checks the first six and the two flags above.

### 3. Which webhook URLs are required?
Exactly one: **`POST https://<your-api-domain>/api/webhooks/razorpay`**. Register it in the Razorpay dashboard
(test mode and live mode are separate and each needs its own URL entry and its own secret). It is
unauthenticated by design: authenticity is the signature (question 6). It is rate-limited to 600 requests a
minute per address and bodies over 1 MB are refused.

### 4. Which events are handled?
Subscribe the webhook to these events only (all **documented** by Razorpay):

| Event | Handled as |
|---|---|
| `subscription.authenticated` `.activated` `.charged` `.pending` `.halted` `.cancelled` `.completed` `.paused` | The tenant status is set from the **subscription entity's `status`**, not from the event name (table in question 6). `.charged` and any event carrying a payment also record the payment. |
| `subscription.updated` `.resumed` | Same rule: applied when the entity carries a status we map (an update that confirms a plan change moves the plan; after a resume Razorpay is expected to report `active`, which you should confirm in test mode). |
| `invoice.paid` | Stored in billing history (number, amount, tax, link). If it arrives before the subscription/payment it belongs to, it is parked and attached when that arrives. |
| `payment.failed` | A failed attempt is recorded in the payment history with Razorpay's reason. It **never** changes the status by itself. |

Everything else (for example `payment.captured`, `order.paid`) is verified, stored in the ledger as
`ignored / unhandled_event` and answered 200, so Razorpay does not retry it. An authentic body that is not
shaped like an event is also answered 200 `ignored`.

### 5. How are duplicate payment webhooks handled?
Four layers (*tested*: `test_billing_webhooks.py`, `test_billing_unit.py`):
1. **Ledger claim.** `x-razorpay-event-id` (**documented** as unique per event) is inserted into `webhook_events`
   under a unique index on (provider, event type, id). A second delivery finds the row, changes nothing and
   answers 200 `duplicate`. If the header is missing, a hash of the body is used instead.
2. **Same transaction.** The claim, the status change, the payment and the invoice are one transaction. If
   anything fails the claim is rolled back and the error is a 5xx, so Razorpay's retry is processed normally
   (Razorpay's retry policy itself is **not verified**).
3. **Idempotent money records.** Payments are upserted on (provider, payment id) and invoices on (provider,
   invoice id): a replay can never create a second charge in the history.
4. **Row lock.** The subscription row is locked (`FOR UPDATE`) while an event applies, so two events for the
   same customer arriving at once are applied one after the other.

Out-of-order delivery (Razorpay says the order **may not be followed**) is handled too: an event older than
the newest applied one is recorded but cannot move the status, and a cancelled or expired subscription can
never be brought back to active by a late event.

### 6. How is subscription status updated?
**Only** by a verified webhook (or by the local trial being created/ended, which involves no payment). Nothing
the browser sends, and no API route, can set `active`; the Checkout success callback is ignored on purpose.

Verification (**documented** by Razorpay): `X-Razorpay-Signature` = HMAC-SHA256 of the **raw** body with the
webhook secret, hex. The code compares in constant time, before parsing, and answers 401 for a missing, wrong or
key-secret-signed signature. Tenant subscriptions are also protected in the database: row-level security allows
members to *read* their own rows and revokes insert/update/delete for everyone except the server.

| Razorpay subscription status | Stored status | Effect |
|---|---|---|
| `authenticated` | stays `trialing` (or `incomplete` after the trial) | mandate registered, **nothing paid, no access granted** |
| `active` | `active` | access; plan = the plan id Razorpay reports, not what the browser asked for |
| `pending` | `past_due` | grace period starts (question 7) |
| `halted` | `unpaid` | locked |
| `paused` | `paused` | locked |
| `cancelled` | `cancelled` | paid access runs to the period end (question 8) |
| `completed` / `expired` | `expired` | locked |

Access is then computed **when it is used** from the stored status and the clock (`evaluate()` in
`entitlements.py`), so a lapsed period or trial locks without any scheduled job.

### 7. What happens when payment fails?
1. Razorpay sends `subscription.pending` (and `payment.failed` with the reason). Status → `past_due`,
   `past_due_since` = now, the attempt appears in payment history as **Failed** with the reason.
2. The owner sees a banner on every page and, **new in this audit**, a bell notification "Your last payment
   failed" (once per failure, again after they have read the last one).
3. Access continues for **7 days** (`PAST_DUE_GRACE_DAYS`), then locks with reason `payment_failed`.
4. If Razorpay's retries succeed (`subscription.charged` / active) the status returns to `active`.
5. If retries are exhausted Razorpay sends `subscription.halted` → `unpaid` → locked at once, with a
   notification "Your subscription is on hold".
Razorpay's own retry schedule and how many attempts it makes are **not verified**: confirm in test mode.

### 8. What happens when a customer cancels?
"Cancel" asks Razorpay to cancel **at the end of the cycle** (nothing is refunded, no partial period is
sold) and records the intent; the state changes only when Razorpay's `subscription.cancelled` arrives. Then the
status is `cancelled`, the account shows "Cancelled (paid until …)" and keeps full access until the paid
period ends, after which it locks (reason `cancelled`). The owner gets a notification. Cancelling before any
charge cancels outright; cancelling a trial with no Razorpay subscription just ends the trial. A pending plan
change is cleared when a subscription ends. Cancelling twice is refused.

### 9. What happens when a subscription expires?
- **Trial ends** (14 days, no card): locked with `trial_expired`, computed from the clock. If the customer had
  authorised a mandate (Razorpay reported something) they get 3 extra days for the first charge to land.
- **Paid period ends without a renewal** (no webhook): honoured 3 days (`PERIOD_GRACE_DAYS`) then locked
  `period_ended`. If an `active` record ever has no period end, access is now limited to 31 days from the last
  verified event instead of being unlimited (**fixed in this audit**).
- **`completed`/`expired`** from Razorpay: locked `expired`. Plans ask for 120 monthly cycles, so this is
  effectively 10 years.
Locking never deletes or hides data. Missed calls still create leads.

### 10. Can a customer access paid features without a valid subscription?
**No, on every path found.** Enforcement points (all server-side, all re-evaluated on each use):

| Paid thing | Where it is enforced |
|---|---|
| AI replies (and owner "suggest a reply") | `check_quota(AI_REPLIES)` in the conversation engine and in the draft service: no subscription or no allowance left → no model call, the customer is handed to a person |
| Automatic WhatsApp follow-up after a missed call | `lead_followup_allowed` (subscription and monthly leads allowance) |
| Calendar booking (Growth and up) | `require_feature` on the booking endpoints and in the conversation booking flow |
| Custom assistant persona (Pro) | `require_feature` when saving it, and ignored by the engine on other plans |
| Phone numbers per plan | limit checked when connecting a number |
| Monthly leads / replies | counted per UTC month; over the limit → withheld, never silently billed |

What a locked account **can** still do, by design ("never lose a customer"): sign in, read its data, see the
billing page, receive missed-call leads, and **write its own replies from the app** (no platform cost).
Tests: `test_billing_enforcement.py`, `test_billing_unit.py`, `test_billing_contract.py`. The only bypass is
`BILLING_ENFORCED=false`, which production refuses to start with. Owner-typed replies are therefore not a paid
feature; if you want them to be, that is a one-line gate.

---

## Findings from this audit

| # | Severity | Finding | Status |
|---|---|---|---|
| A1 | Medium | An `active` subscription with no recorded period end was allowed **forever**. Cannot happen with a normal Razorpay event, but nothing stopped a period-less record. | **Fixed**: limited to 31 days from the last verified change (+ grace); test added. |
| A2 | Medium | A failed payment or a hold was only visible as a banner; an owner who does not open the app would not know for 7 days. | **Fixed**: bell notifications for payment failed / on hold / cancelled, deduplicated; test added. |
| A3 | Low | Invoice links and the hosted-checkout redirect used whatever URL Razorpay's data contained. | **Fixed**: only `https:` URLs (no credentials) are linked or followed; tests added. |
| A4 | Info | `payment.captured` is not handled. Not needed: `subscription.charged` carries the payment. | No change. |
| A5 | **High (business)** | **Trials were unlimited-cost.** Every sign-up got 14 days of the *Pro* limits (15,000 assistant replies) with no card. | **Fixed in the app**: a trial keeps every Pro feature but has its own allowances (`TRIAL_LIMITS` in `plans.py`: 30 leads, 200 assistant replies, 1 phone number a month), shown on the pricing page and enforced by the same quota code; tests added. **Still yours**: turn on e-mail confirmation and CAPTCHA in hosted Supabase (checklist step 18). |
| A6 | Medium | Razorpay's retry schedule, webhook retry policy, proration on an immediate upgrade, the minimum gap for a future `start_at` and the UPI AutoPay maximum against ₹9,999 are not confirmed against a live account. | **Open**: covered by the test-mode rehearsal below. |
| A7 | Medium | Plan changes are impossible on UPI/eMandate subscriptions (Razorpay documents this). The UI says so and offers cancel-and-resubscribe. | Known limitation. |
| A8 | Low | No GST tax-invoice generation; Razorpay's own invoice is what customers get. | Open (accounting decision). |
| A9 | Low | Rate limits are per process; with more than one API instance each keeps its own counters. | Known (see PRODUCTION.md). |

---

## Production payment checklist

Tick in order. Steps 1–7 use **test mode** (`rzp_test_…` keys, no real money). Payment steps are for you to run
when you decide to: none was run by this audit.

**Account**
- [ ] 1. Razorpay account activated (KYC complete) and **Subscriptions enabled** for the account.
- [ ] 2. Decide GST: are ₹2,999 / ₹5,999 / ₹9,999 inclusive or exclusive? (Razorpay charges exactly the catalogue amount.)
- [ ] 3. Confirm the trial allowances (`TRIAL_LIMITS`, currently 30 leads / 200 replies / 1 number) and decide the Growth/Pro reply quotas (`PRODUCTION.md` section 8), **before** creating Razorpay plans: a plan's price is fixed once created.

**Configuration (test mode first)**
- [ ] 4. Generate test API keys. Put `RAZORPAY_KEY_ID` and `RAZORPAY_KEY_SECRET` in Render's environment only.
- [ ] 5. `python -m scripts.sync_razorpay_plans --create` (from `apps/api`, with the test keys in the environment). Copy the three ids into `RAZORPAY_PLAN_ID_STARTER/GROWTH/PRO`.
- [ ] 6. In the dashboard create a webhook: URL `https://<api>/api/webhooks/razorpay`, a long random secret (this becomes `RAZORPAY_WEBHOOK_SECRET`), and the events: `subscription.authenticated, .activated, .charged, .pending, .halted, .cancelled, .completed, .updated, .paused, .resumed`, `invoice.paid`, `payment.failed`.
- [ ] 7. `BILLING_ENFORCED=true`, `TRUSTED_PROXY_HOPS=1`, `RATE_LIMIT_ENABLED=true`. Run `python -m scripts.check_production_config` (must report no errors) and `python -m scripts.smoke_test https://<api>`.

**Rehearsal in test mode (you run these; Razorpay documents test cards/UPI on its test-mode pages)**
- [ ] 8. Subscribe on a new account during its trial: the screen must stay "Free trial" until the webhook arrives; then Active, the correct plan, a payment row and an invoice row.
- [ ] 9. Confirm Razorpay Checkout **opens** with the app's Content-Security-Policy (the `*.razorpay.com` allow-list is from community reports, not Razorpay's docs). Confirm the fallback hosted page works if Checkout is blocked.
- [ ] 10. Replay a delivered webhook from the dashboard: the app must answer 200 `duplicate` and change nothing.
- [ ] 11. Fail a payment (Razorpay's failure test method): status Past due, banner, bell notification; then recover it.
- [ ] 12. Cancel: "Cancelled (paid until …)"; access stays until the period end.
- [ ] 13. Upgrade and downgrade on a **card** subscription; on a UPI/eMandate one confirm the app shows the "cancel and resubscribe" message.
- [ ] 14. Send a request to the webhook URL with a wrong signature: must be 401 and change nothing.
- [ ] 15. Check the logs and Sentry for the events above: they must contain event names and ids only, never card, phone or e-mail data.

**Before live money**
- [ ] 16. Repeat steps 4–7 with **live** keys, live plan ids and a live-mode webhook (own URL entry and own secret). Never reuse test ids.
- [ ] 17. Terms and Privacy pages reviewed by a lawyer; refund/cancellation wording matches what the app does (no refunds; access to period end).
- [ ] 18. Supabase (hosted) Auth settings: email confirmation **on**, minimum password length ≥ 10, CAPTCHA on sign-up, leaked-password protection if available on your plan.
- [ ] 19. One low-value real subscription by you, then cancel it and check the cancellation and the invoice end to end.
- [ ] 20. Monitoring: alert on API 5xx from `/api/webhooks/razorpay` and on `billing_webhook_superseded_subscription` / `billing_unknown_provider_plan` log lines (both mean a customer needs a human to look).

Not covered here and still yours: Razorpay's pricing/fees, settlement account details, chargeback handling,
refund policy, and any GST filing.
