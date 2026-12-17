-- Performance indexes for the most common dashboard and list queries.
-- leads.business_id + created_at: dashboard summary, recent leads list
-- leads.status + qualification_state: leads list filtering
-- conversations.business_id + created_at: conversations list sorted by recency
-- messages.conversation_id + created_at: transcript / unread count queries
-- calls.business_id + first_event_at: voice dashboard list

create index if not exists leads_business_created_idx
  on public.leads (business_id, created_at desc);

create index if not exists leads_status_idx
  on public.leads (business_id, status, qualification_state);

create index if not exists conversations_business_created_idx
  on public.conversations (business_id, created_at desc);

create index if not exists conversations_status_idx
  on public.conversations (business_id, status);

create index if not exists messages_conversation_created_idx
  on public.messages (conversation_id, created_at);

create index if not exists calls_business_event_idx
  on public.calls (business_id, first_event_at desc);
