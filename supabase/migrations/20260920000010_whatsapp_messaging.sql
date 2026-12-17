-- Phase 6/7: outbound delivery queue + WhatsApp Cloud API channel state.
-- Outbound messages are rows in `messages` with status 'queued'; a dispatcher claims them with
-- FOR UPDATE SKIP LOCKED, so no separate queue table is needed and a message can never be sent by
-- two workers at once.

alter table public.messages
  add column attempts        integer not null default 0 check (attempts >= 0),
  add column next_attempt_at timestamptz,          -- when a queued message is next due
  add column delivered_at    timestamptz,
  add column read_at         timestamptz,
  add column failed_at       timestamptz;

create index messages_dispatch_due_idx
  on public.messages (next_attempt_at, created_at)
  where direction = 'outbound' and status = 'queued';

-- A channel whose credentials were rejected is 'error' until a send succeeds again.
alter table public.messaging_channels drop constraint messaging_channels_status_check;
alter table public.messaging_channels
  add constraint messaging_channels_status_check
    check (status in ('pending', 'active', 'disabled', 'error')),
  add column last_error    text check (char_length(last_error) <= 500),
  add column last_error_at timestamptz;

-- The sweeper looks for inbound webhook events that were recorded but not yet processed.
create index webhook_events_unprocessed_idx
  on public.webhook_events (received_at)
  where status = 'received' and provider = 'whatsapp';
