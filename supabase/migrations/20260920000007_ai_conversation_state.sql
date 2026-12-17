-- Phase 3: AI conversation engine state.
--   needs_human  - the assistant escalated; a person should follow up
--   handoff_at   - when it escalated (handoff_reason already exists from the initial schema)
--   state        - small engine bookkeeping (turn counter etc.); never message content

alter table public.conversations
  add column needs_human boolean not null default false,
  add column handoff_at  timestamptz,
  add column state       jsonb not null default '{}'::jsonb
                           check (jsonb_typeof(state) = 'object');

-- "Needs attention" inbox query.
create index conversations_needs_human_idx
  on public.conversations (business_id, last_message_at desc)
  where needs_human;
