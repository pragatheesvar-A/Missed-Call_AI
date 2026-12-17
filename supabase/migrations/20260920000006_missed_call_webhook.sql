-- Phase 2: simulated missed-call webhook.
--   * leads.source_call_id     - the provider call that created the lead
--   * webhook_events.lead_id   - the lead a processed webhook resulted in, so a duplicate
--                                delivery can return the original outcome

alter table public.leads
  add column source_call_id text check (char_length(source_call_id) <= 128);

create index leads_source_call_idx
  on public.leads (business_id, source_call_id)
  where source_call_id is not null;

alter table public.webhook_events
  add column lead_id uuid references public.leads (id) on delete set null;
