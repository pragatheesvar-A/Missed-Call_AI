-- Phase 8: real telephony. A call log (one row per provider call), and the owner's confirmation
-- that callers have been told/consented to an automatic WhatsApp follow-up.

-- ------------------------------------------------------------------------------------- calls
create table public.calls (
  id                uuid primary key default gen_random_uuid(),
  business_id       uuid not null references public.businesses (id) on delete cascade,
  provider          text not null check (char_length(provider) between 1 and 50),
  provider_call_id  text not null check (char_length(provider_call_id) between 1 and 128),
  direction         text not null default 'inbound' check (direction in ('inbound', 'outbound', 'unknown')),
  from_phone        public.e164,                    -- the caller; null when withheld/invalid
  to_phone          public.e164,                    -- the business's number that was called
  status            text not null default 'unknown'
                      check (status in ('ringing', 'answered', 'completed', 'missed', 'no_answer', 'busy', 'failed', 'unknown')),
  raw_status        text check (char_length(raw_status) <= 50),   -- the provider's own word, for support
  is_missed         boolean not null default false,
  duration_seconds  integer check (duration_seconds between 0 and 86400),
  lead_id           uuid references public.leads (id) on delete set null,
  -- Why a WhatsApp follow-up was or was not queued for this call (a short code shown to the owner).
  followup_status   text check (char_length(followup_status) <= 40),
  first_event_at    timestamptz not null default now(),
  last_event_at     timestamptz not null default now(),
  created_at        timestamptz not null default now(),
  updated_at        timestamptz not null default now(),
  -- One row per real call, whatever number of callbacks the provider sends for it.
  unique (provider, provider_call_id)
);
create trigger calls_set_updated_at before update on public.calls
  for each row execute function public.set_updated_at();
create index calls_business_created_idx on public.calls (business_id, created_at desc);
create index calls_lead_idx on public.calls (lead_id) where lead_id is not null;

alter table public.calls enable row level security;
revoke insert, update, delete, truncate on public.calls from anon, authenticated;
revoke all on public.calls from anon;
create policy calls_select_member on public.calls
  for select to authenticated using (public.is_business_member(business_id));

-- ------------------------------------------------------------------ follow-up consent gate
-- An automatic WhatsApp message to someone who merely called is only sent after an owner/admin
-- confirms how callers were informed and agreed (Meta requires opt-in before a business messages
-- someone; a call by itself is not one of the opt-in methods Meta lists). Default: not confirmed.
alter table public.business_settings
  add column followup_consent_confirmed_at timestamptz,
  add column followup_consent_confirmed_by uuid references auth.users (id) on delete set null,
  add column followup_consent_basis        text check (char_length(followup_consent_basis) between 10 and 500),
  add check ((followup_consent_confirmed_at is null) = (followup_consent_basis is null));

-- A business's number is looked up by the number the provider reports as "called".
create index business_phone_numbers_lookup_idx
  on public.business_phone_numbers (phone, provider) where status = 'active';
