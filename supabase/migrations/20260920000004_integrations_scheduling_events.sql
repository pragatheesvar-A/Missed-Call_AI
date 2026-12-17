-- Integrations (telephony, messaging, calendar), appointments, and event plumbing
-- (webhook idempotency, outbox, notifications).

-- ------------------------------------------------------ business_phone_numbers
-- The number that fires the missed-call webhook (forwarding target or provider-fronted
-- number). The webhook's "called number" is looked up here to find the tenant.
create table public.business_phone_numbers (
  id            uuid primary key default gen_random_uuid(),
  business_id   uuid not null references public.businesses (id) on delete cascade,
  phone         public.e164 not null unique,
  label         text check (char_length(label) <= 100),
  provider      text not null check (char_length(provider) between 1 and 50),  -- 'simulated', 'twilio', ...
  provider_ref  text check (char_length(provider_ref) <= 255),                 -- provider's number id
  is_primary    boolean not null default false,
  status        text not null default 'active' check (status in ('active', 'disabled')),
  created_at    timestamptz not null default now(),
  updated_at    timestamptz not null default now()
);
create trigger business_phone_numbers_set_updated_at before update on public.business_phone_numbers
  for each row execute function public.set_updated_at();
create index business_phone_numbers_business_idx on public.business_phone_numbers (business_id);
create unique index business_phone_numbers_one_primary
  on public.business_phone_numbers (business_id) where is_primary;

-- ------------------------------------------------------- messaging_channels
-- A tenant's WhatsApp (or SMS) sender. Provider name is validated in application
-- code against registered adapters, so new providers need no migration.
create table public.messaging_channels (
  id                     uuid primary key default gen_random_uuid(),
  business_id            uuid not null references public.businesses (id) on delete cascade,
  channel                text not null default 'whatsapp' check (channel in ('whatsapp', 'sms')),
  provider               text not null check (char_length(provider) between 1 and 50),
  sender_id              text not null check (char_length(sender_id) <= 255),  -- e.g. Meta phone_number_id
  display_phone          public.e164,
  credentials_encrypted  text,                       -- app-side encrypted JSON blob; never returned by the API
  -- {"missed_call_greeting": {"name": "missed_call_v1", "language": "en"}, ...}
  templates              jsonb not null default '{}'::jsonb check (jsonb_typeof(templates) = 'object'),
  status                 text not null default 'pending' check (status in ('pending', 'active', 'disabled')),
  created_at             timestamptz not null default now(),
  updated_at             timestamptz not null default now(),
  unique (provider, sender_id)
);
create trigger messaging_channels_set_updated_at before update on public.messaging_channels
  for each row execute function public.set_updated_at();
create index messaging_channels_business_idx on public.messaging_channels (business_id);

alter table public.conversations
  add constraint conversations_messaging_channel_fk
  foreign key (messaging_channel_id) references public.messaging_channels (id) on delete set null;

-- ------------------------------------------------------ calendar_connections
create table public.calendar_connections (
  id                       uuid primary key default gen_random_uuid(),
  business_id              uuid not null unique references public.businesses (id) on delete cascade,  -- one per business for now
  provider                 text not null default 'google' check (provider in ('google')),
  account_email            text check (char_length(account_email) <= 320),
  calendar_id              text not null default 'primary',
  refresh_token_encrypted  text not null,            -- app-side encrypted; never returned by the API
  scopes                   text[] not null default '{}',
  status                   text not null default 'active' check (status in ('active', 'revoked', 'error')),
  last_error               text check (char_length(last_error) <= 2000),
  created_at               timestamptz not null default now(),
  updated_at               timestamptz not null default now()
);
create trigger calendar_connections_set_updated_at before update on public.calendar_connections
  for each row execute function public.set_updated_at();

-- -------------------------------------------------------------- appointments
create table public.appointments (
  id                      uuid primary key default gen_random_uuid(),
  business_id             uuid not null references public.businesses (id) on delete cascade,
  lead_id                 uuid not null references public.leads (id) on delete cascade,
  customer_id             uuid not null references public.customers (id) on delete cascade,
  service_type            text check (char_length(service_type) <= 200),
  address                 text check (char_length(address) <= 500),
  starts_at               timestamptz not null,
  ends_at                 timestamptz not null,
  status                  text not null default 'requested'
                            check (status in ('requested', 'confirmed', 'cancelled', 'completed', 'no_show')),
  source                  text not null default 'ai' check (source in ('ai', 'owner')),
  notes                   text check (char_length(notes) <= 2000),
  cancelled_reason        text check (char_length(cancelled_reason) <= 1000),
  calendar_connection_id  uuid references public.calendar_connections (id) on delete set null,
  google_event_id         text check (char_length(google_event_id) <= 255),
  created_by              uuid references auth.users (id) on delete set null,   -- null when created by the AI
  created_at              timestamptz not null default now(),
  updated_at              timestamptz not null default now(),
  check (ends_at > starts_at)
);
create trigger appointments_set_updated_at before update on public.appointments
  for each row execute function public.set_updated_at();
create index appointments_business_starts_idx on public.appointments (business_id, starts_at);
create index appointments_lead_idx on public.appointments (lead_id);

-- ------------------------------------------------------------ webhook_events
-- Raw inbound webhooks: audit trail + idempotency. PII lives in payload; retention
-- is handled in Phase 10.
create table public.webhook_events (
  id                uuid primary key default gen_random_uuid(),
  provider          text not null check (char_length(provider) <= 50),
  event_type        text not null check (char_length(event_type) <= 100),
  external_id       text check (char_length(external_id) <= 255),   -- provider's event/call/message id
  business_id       uuid references public.businesses (id) on delete set null,
  payload           jsonb not null,
  signature_valid   boolean not null,
  status            text not null default 'received'
                      check (status in ('received', 'processed', 'failed', 'ignored')),
  error             text check (char_length(error) <= 2000),
  received_at       timestamptz not null default now(),
  processed_at      timestamptz
);
create unique index webhook_events_provider_external_uidx
  on public.webhook_events (provider, event_type, external_id)
  where external_id is not null;
create index webhook_events_received_idx on public.webhook_events (received_at desc);

-- ------------------------------------------------------------- outbox_events
-- Durable async work. The worker claims rows with FOR UPDATE SKIP LOCKED.
-- Produced in the same transaction as the state change that caused them.
create table public.outbox_events (
  id               bigint generated always as identity primary key,
  business_id      uuid references public.businesses (id) on delete cascade,
  event_type       text not null check (char_length(event_type) <= 100),  -- 'lead.created', 'appointment.requested', ...
  target           text not null default 'internal' check (target in ('internal', 'n8n')),
  payload          jsonb not null default '{}'::jsonb,
  status           text not null default 'pending' check (status in ('pending', 'processing', 'done', 'failed')),
  attempts         integer not null default 0 check (attempts >= 0),
  next_attempt_at  timestamptz not null default now(),
  last_error       text check (char_length(last_error) <= 2000),
  created_at       timestamptz not null default now(),
  processed_at     timestamptz
);
create index outbox_events_due_idx
  on public.outbox_events (next_attempt_at)
  where status = 'pending';

-- ------------------------------------------------------------- notifications
-- In-app notifications shown in the dashboard. External delivery (WhatsApp/email
-- to the owner) is triggered through outbox_events -> n8n.
create table public.notifications (
  id           uuid primary key default gen_random_uuid(),
  business_id  uuid not null references public.businesses (id) on delete cascade,
  user_id      uuid references auth.users (id) on delete cascade,    -- null = visible to all members
  type         text not null check (char_length(type) <= 100),        -- 'lead.new', 'appointment.requested', ...
  title        text not null check (char_length(title) <= 200),
  body         text check (char_length(body) <= 1000),
  data         jsonb not null default '{}'::jsonb,
  read_at      timestamptz,
  created_at   timestamptz not null default now()
);
create index notifications_business_created_idx
  on public.notifications (business_id, created_at desc);
