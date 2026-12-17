-- CRM core: customers, leads, conversations, messages.
-- Tables that reference messaging_channels are created in the next migration;
-- conversations.messaging_channel_id gets its FK there.

-- ---------------------------------------------------------------- customers
create table public.customers (
  id            uuid primary key default gen_random_uuid(),
  business_id   uuid not null references public.businesses (id) on delete cascade,
  phone         public.e164 not null,
  name          text check (char_length(name) <= 200),
  opted_out_at  timestamptz,                    -- set on STOP; sending must check this
  created_at    timestamptz not null default now(),
  updated_at    timestamptz not null default now(),
  unique (business_id, phone)
);
create trigger customers_set_updated_at before update on public.customers
  for each row execute function public.set_updated_at();

-- -------------------------------------------------------------------- leads
create table public.leads (
  id                   uuid primary key default gen_random_uuid(),
  business_id          uuid not null references public.businesses (id) on delete cascade,
  customer_id          uuid not null references public.customers (id) on delete cascade,
  source               text not null default 'missed_call'
                         check (source in ('missed_call', 'inbound_message', 'manual')),
  status               text not null default 'new'
                         check (status in ('new', 'contacted', 'engaged', 'qualified',
                                           'booked', 'completed', 'lost', 'unresponsive', 'spam')),

  -- Fields collected by the AI. All nullable: they fill in over the conversation.
  customer_name        text check (char_length(customer_name) <= 200),
  service_type         text check (char_length(service_type) <= 200),
  location             text check (char_length(location) <= 500),
  preferred_date       date,
  preferred_time       text check (char_length(preferred_time) <= 100),  -- "afternoon", "14:30", ...

  -- Qualification is separate from status: a lead can be engaged but not yet qualified.
  qualification_status text not null default 'pending'
                         check (qualification_status in ('pending', 'qualified', 'disqualified')),
  qualification_score  smallint check (qualification_score between 0 and 100),
  urgency              text check (urgency in ('low', 'normal', 'high', 'emergency')),
  ai_summary           text check (char_length(ai_summary) <= 4000),

  assigned_to          uuid references auth.users (id) on delete set null,
  missed_call_at       timestamptz,
  first_response_at    timestamptz,
  qualified_at         timestamptz,
  closed_at            timestamptz,
  created_at           timestamptz not null default now(),
  updated_at           timestamptz not null default now()
);
create trigger leads_set_updated_at before update on public.leads
  for each row execute function public.set_updated_at();

-- At most one OPEN lead per customer: repeated missed calls / webhook retries
-- reuse it instead of creating duplicates (race-safe, enforced by the DB).
create unique index leads_one_open_per_customer
  on public.leads (customer_id)
  where status in ('new', 'contacted', 'engaged', 'qualified', 'booked');

create index leads_business_status_created_idx
  on public.leads (business_id, status, created_at desc);
create index leads_business_created_idx
  on public.leads (business_id, created_at desc);
create index leads_customer_idx on public.leads (customer_id);

-- ------------------------------------------------------------ conversations
-- One conversation per lead (unique lead_id). A returning customer after the lead
-- is closed starts a new lead + conversation.
create table public.conversations (
  id                   uuid primary key default gen_random_uuid(),
  business_id          uuid not null references public.businesses (id) on delete cascade,
  lead_id              uuid not null unique references public.leads (id) on delete cascade,
  customer_id          uuid not null references public.customers (id) on delete cascade,
  channel              text not null default 'whatsapp' check (channel in ('whatsapp', 'sms')),
  messaging_channel_id uuid,                          -- FK added in the integrations migration
  status               text not null default 'open' check (status in ('open', 'closed')),
  ai_enabled           boolean not null default true, -- false = owner took over
  handoff_reason       text check (char_length(handoff_reason) <= 1000),
  last_inbound_at      timestamptz,                   -- WhatsApp 24h free-form window starts here
  last_outbound_at     timestamptz,
  last_message_at      timestamptz,
  last_message_preview text check (char_length(last_message_preview) <= 200),
  unread_count         integer not null default 0 check (unread_count >= 0),
  created_at           timestamptz not null default now(),
  updated_at           timestamptz not null default now()
);
create trigger conversations_set_updated_at before update on public.conversations
  for each row execute function public.set_updated_at();

create index conversations_business_last_message_idx
  on public.conversations (business_id, last_message_at desc nulls last);
create index conversations_customer_idx on public.conversations (customer_id);

-- ----------------------------------------------------------------- messages
create table public.messages (
  id                  uuid primary key default gen_random_uuid(),
  business_id         uuid not null references public.businesses (id) on delete cascade,
  conversation_id     uuid not null references public.conversations (id) on delete cascade,
  direction           text not null check (direction in ('inbound', 'outbound')),
  sender_type         text not null check (sender_type in ('customer', 'ai', 'owner', 'system')),
  message_type        text not null default 'text' check (message_type in ('text', 'template', 'media', 'system')),
  body                text not null check (char_length(body) between 1 and 4096),  -- WhatsApp text limit
  template_name       text check (char_length(template_name) <= 200),
  provider            text check (char_length(provider) <= 50),
  provider_message_id text check (char_length(provider_message_id) <= 255),
  status              text not null default 'queued'
                        check (status in ('queued', 'sent', 'delivered', 'read', 'failed', 'received')),
  error_code          text check (char_length(error_code) <= 100),
  error_message       text check (char_length(error_message) <= 2000),
  ai_metadata         jsonb,                          -- model, token counts, latency, tool calls
  sent_at             timestamptz,
  created_at          timestamptz not null default now(),
  check ((direction = 'inbound') = (sender_type = 'customer')),   -- inbound <=> from the customer
  check (message_type <> 'template' or template_name is not null)
);

-- Idempotency for provider retries / duplicate deliveries.
create unique index messages_provider_message_uidx
  on public.messages (provider, provider_message_id)
  where provider_message_id is not null;

create index messages_conversation_created_idx
  on public.messages (conversation_id, created_at);
create index messages_business_created_idx
  on public.messages (business_id, created_at desc);
