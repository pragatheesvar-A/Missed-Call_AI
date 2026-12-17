-- Phase 9: SaaS billing. Tenant-level subscription, payment and invoice history, monthly usage.
-- Prices, limits and features are NOT stored here: they live in one place in application code
-- (app/billing/plans.py). This schema only records which plan a business is on and what happened.
--
-- Only the verified payment-provider webhook writes subscription status. The browser has no write
-- access to any of these tables (see the grants at the bottom).

create table public.subscriptions (
  id                        uuid primary key default gen_random_uuid(),
  business_id               uuid not null unique references public.businesses (id) on delete cascade,
  plan_code                 text not null check (plan_code in ('starter', 'growth', 'pro')),  -- the plan they are entitled to
  status                    text not null default 'trialing'
                              check (status in ('trialing', 'incomplete', 'active', 'past_due', 'unpaid',
                                                'paused', 'cancelled', 'expired')),
  provider                  text not null default 'razorpay' check (char_length(provider) <= 50),
  provider_subscription_id  text unique check (char_length(provider_subscription_id) <= 100),
  requested_plan_code       text check (requested_plan_code in ('starter', 'growth', 'pro')),  -- what checkout was opened for
  pending_plan_code         text check (pending_plan_code in ('starter', 'growth', 'pro')),    -- a change asked for, not yet confirmed
  trial_ends_at             timestamptz,
  current_period_start      timestamptz,
  current_period_end        timestamptz,
  cancel_at_period_end      boolean not null default false,   -- the owner asked to cancel; paid access runs to period end
  cancelled_at              timestamptz,
  past_due_since            timestamptz,
  last_event_at             timestamptz,                       -- provider time of the newest event applied (ordering guard)
  created_at                timestamptz not null default now(),
  updated_at                timestamptz not null default now()
);
create trigger subscriptions_set_updated_at before update on public.subscriptions
  for each row execute function public.set_updated_at();

create table public.payments (
  id                    uuid primary key default gen_random_uuid(),
  business_id           uuid not null references public.businesses (id) on delete cascade,
  subscription_id       uuid references public.subscriptions (id) on delete set null,
  provider              text not null check (char_length(provider) <= 50),
  provider_payment_id   text not null check (char_length(provider_payment_id) <= 100),
  provider_invoice_id   text check (char_length(provider_invoice_id) <= 100),
  amount                integer not null check (amount >= 0),      -- paise
  currency              text not null default 'INR' check (char_length(currency) = 3),
  status                text not null check (status in ('captured', 'failed', 'refunded', 'pending')),
  method                text check (char_length(method) <= 30),
  failure_code          text check (char_length(failure_code) <= 100),
  failure_reason        text check (char_length(failure_reason) <= 300),
  occurred_at           timestamptz not null default now(),        -- the provider's timestamp
  created_at            timestamptz not null default now(),
  unique (provider, provider_payment_id)
);
create index payments_business_idx on public.payments (business_id, occurred_at desc);
create index payments_invoice_idx on public.payments (provider, provider_invoice_id) where provider_invoice_id is not null;

create table public.invoices (
  id                    uuid primary key default gen_random_uuid(),
  business_id           uuid not null references public.businesses (id) on delete cascade,
  subscription_id       uuid references public.subscriptions (id) on delete set null,
  provider              text not null check (char_length(provider) <= 50),
  provider_invoice_id   text not null check (char_length(provider_invoice_id) <= 100),
  provider_payment_id   text check (char_length(provider_payment_id) <= 100),
  invoice_number        text check (char_length(invoice_number) <= 100),
  status                text not null check (char_length(status) <= 30),
  amount                integer not null check (amount >= 0),      -- paise, as issued
  tax_amount            integer check (tax_amount >= 0),
  currency              text not null default 'INR' check (char_length(currency) = 3),
  billing_start         timestamptz,
  billing_end           timestamptz,
  hosted_url            text check (char_length(hosted_url) <= 500),  -- the provider's page for this invoice
  issued_at             timestamptz,
  created_at            timestamptz not null default now(),
  unique (provider, provider_invoice_id)
);
create index invoices_business_idx on public.invoices (business_id, created_at desc);

-- Counts per business, metric and calendar month (UTC). One row per month; increments are atomic upserts.
create table public.usage_counters (
  business_id   uuid not null references public.businesses (id) on delete cascade,
  metric        text not null check (metric in ('leads', 'ai_replies')),
  period_start  date not null,
  count         integer not null default 0 check (count >= 0),
  updated_at    timestamptz not null default now(),
  primary key (business_id, metric, period_start)
);

-- ---------------------------------------------------------------------------- access control
alter table public.subscriptions  enable row level security;
alter table public.payments       enable row level security;
alter table public.invoices       enable row level security;
alter table public.usage_counters enable row level security;

revoke insert, update, delete, truncate on
  public.subscriptions, public.payments, public.invoices, public.usage_counters
from anon, authenticated;
revoke all on public.subscriptions, public.payments, public.invoices, public.usage_counters from anon;

create policy subscriptions_select_member on public.subscriptions
  for select to authenticated using (public.is_business_member(business_id));
create policy payments_select_member on public.payments
  for select to authenticated using (public.is_business_member(business_id));
create policy invoices_select_member on public.invoices
  for select to authenticated using (public.is_business_member(business_id));
create policy usage_select_member on public.usage_counters
  for select to authenticated using (public.is_business_member(business_id));

-- No backfill on purpose: the trial length and plan come from app/billing/plans.py, so a business
-- without a row gets its trial created by the application on first use (never a lock-out).
