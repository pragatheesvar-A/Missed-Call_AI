# Customer-facing security audit

Audited 2026-09-21. "Customers" means both the businesses that subscribe and the people who message those
businesses. This is a code and configuration review plus automated checks run on a development machine. It
is **not** a penetration test and nothing was deployed. Nothing here is legal advice.

## What was checked, and the result

| Area | How it was checked | Result |
|---|---|---|
| Known vulnerable dependencies | `pip-audit` on `apps/api/requirements.txt`; `npm audit --omit=dev` on the web app | **None found** in either |
| Secrets in the browser bundle or source | `npm run check:secrets` (scans the build output and source for the five secret values in use) | **Clean** |
| Authentication on every API route | Test enumerates every `/api/v1` route and calls it without a token; also forged, expired, wrong-audience and `alg=none` tokens | All refused with 401 (new routes are picked up automatically) |
| Tenant isolation (one business reading or changing another's data) | Integration tests for leads, conversations, appointments, notifications, billing, privacy erasure and, new, the insights, reply and draft endpoints; database row-level security on tenant tables | Cross-tenant requests get 404, never data. Billing tables are read-only for members at the database level |
| Roles | Subscribe / change plan / cancel / settings / erasure need owner or admin; everyone else 403 | Enforced and tested |
| Payment status cannot be forged | Signed-webhook-only status changes; wrong, missing and key-secret-signed signatures; tampered bodies | Refused, nothing changes (details in `PAYMENTS_AUDIT.md`) |
| Transport and browser hardening | `curl -I` against the running API and web app | See below |
| Abuse and cost control | Rate-limit tests; body-size limit; AI quotas | Sensitive writes limited per client; **new**: replying and asking for an AI draft are now limited too |
| Injection | SQL metacharacters stored as data; stored markup returned as inert JSON; React escapes output; AI draft/replies pass link, price, booking-claim and credential guardrails; customer text is treated as data in the prompt | No issue found |
| Error and log hygiene | Unexpected errors return a generic body; validation errors do not echo secrets; billing ledger and notifications hold ids and event names only; Sentry pipeline test shows no phone numbers or e-mails | No issue found |
| Provider links | Links from the payment provider were followed/rendered as given | **Fixed**: only `https:` URLs without credentials are linked or followed |

Headers seen on the running services (development server): API sends `X-Content-Type-Options: nosniff`,
`X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Permissions-Policy`, `Cross-Origin-Opener-Policy`,
no framework banner and, in production, no `/docs`. The web app sends a per-request **nonce-based
Content-Security-Policy** (no `unsafe-inline` for scripts; `unsafe-eval` only in development), `X-Frame-Options:
DENY`, `Strict-Transport-Security`, `Referrer-Policy` and `Permissions-Policy`.

## Fixed during this audit

1. **Reply and AI-draft endpoints were not rate-limited.** An AI draft spends money and a reply messages a
   customer, so a stolen or scripted session could have done either in bulk. Both now share the "sensitive"
   limit (20 writes a minute per client). Test added.
2. **Provider-supplied links** are validated as `https:` before use (`apps/web/src/lib/safe-url.ts`).
3. **An active subscription with no recorded period end** could stay paid forever; now bounded (see the payment audit).
4. **Owners were not told** when a payment failed or a subscription was put on hold or cancelled; they now get a
   bell notification (ids and plain wording only, no contact data).
5. **Trials had Pro's allowances** (up to 15,000 AI replies with no card). They now have their own small ones, so throw-away sign-ups can no longer run up a large AI bill.
6. Accessibility defects on the conversation screen (unreadable status text, a skipped heading level, a scroll
   area a keyboard could not reach), found while testing the new reply box. Not a security issue, but it affected
   who could use the screen safely.

## Open findings (need a decision or a setting; ordered by risk)

| # | Risk | Finding | What to do |
|---|---|---|---|
| S1 | **High** | **Free-trial abuse.** Sign-ups need no card. The local auth config has e-mail confirmation off, a 6-character minimum password and no CAPTCHA, so scripted sign-ups could message real people. | **Cost half fixed**: a trial now has small allowances (30 leads, 200 assistant replies, 1 number a month) instead of Pro's. **Still to do, in hosted Supabase**: require e-mail confirmation, minimum password ≥ 10, CAPTCHA on sign-up, leaked-password protection if your plan has it. |
| S2 | Medium | **No multi-factor sign-in.** Supabase supports TOTP; the app neither offers nor requires it, so an owner account (which can cancel billing, erase customers and message customers) is protected by a password alone. | Enable MFA in Supabase and add an enrol/verify screen; at least require it for owners. |
| S3 | Medium | **No audit trail of administrative actions** (who changed a plan, erased a customer, connected a number, changed settings). Logs exist but are not a queryable, tamper-resistant history. | Add an append-only `audit_events` table written by those endpoints. |
| S4 | Medium | The API connects to the database as a highly privileged role (known from Phase 10). A SQL-injection or code bug would have more reach than necessary. | Create a least-privilege role and use it in `DATABASE_URL`. |
| S5 | Medium | The rate limiter is per process (in memory). With more than one API instance a client gets N times the limit; the delivery worker also assumes one instance. | Keep one instance for launch, or add a shared limiter (Redis / edge WAF). |
| S6 | Medium | **No penetration test and no CI run on GitHub.** Everything above is reviewed by the people who wrote it. | Commission an independent test before large volumes of real customer data. |
| S7 | Low | **Data access requests**: a business can erase a customer but there is no export of a customer's data. Under India's DPDP Act a person may ask what you hold. | Add an export endpoint or handle by hand with a documented process. |
| S8 | Low | The Content-Security-Policy allows `*.razorpay.com` (from community reports, not Razorpay's docs) and `style-src-attr 'unsafe-inline'`. | Narrow the Razorpay hosts after a test-mode checkout shows which are used. |
| S9 | Low | Any signed-in member (including the lowest "agent" role) can send owner replies and request AI drafts. This is intended, but it means an agent's stolen session can message that business's customers. | Keep the rate limit; consider limiting replies for agents to conversations assigned to them. |
| S10 | Info | Webhook sources: WhatsApp is verified by app-secret HMAC and Razorpay by HMAC; Exotel documents no signature, so it relies on a secret URL token plus an optional IP allow-list. Razorpay's and Exotel's source IPs are **not** allow-listed because they were not verified. | Ask Exotel for its IPs and set `EXOTEL_ALLOWED_IPS`. |

## Before you take real customers, minimum

Do S1 (the Supabase sign-up settings), S2 for owners if you can, S4, get the Terms/Privacy pages
reviewed, run the payment checklist in `PAYMENTS_AUDIT.md`, and set `TRUSTED_PROXY_HOPS=1` behind Render.
