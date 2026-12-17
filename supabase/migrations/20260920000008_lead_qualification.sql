-- Phase 4: deterministic lead qualification.
-- leads.qualification_score / qualification_status already exist; they are now maintained by the
-- backend rules engine (services/qualification.py), never by the AI.

alter table public.leads
  add column customer_intent text
    check (customer_intent in ('book_visit', 'ask_price', 'ask_info', 'complaint',
                               'not_interested', 'other', 'unclear')),
  add column qualification_state text not null default 'NEW'
    check (qualification_state in ('NEW', 'CONTACTED', 'QUALIFIED', 'UNQUALIFIED', 'URGENT',
                                   'NEEDS_HUMAN', 'BOOKING_REQUESTED', 'BOOKED', 'CLOSED')),
  -- [{"code","kind","text","points","max"}, ...] explaining the state and every score factor
  add column qualification_reasons jsonb not null default '[]'::jsonb
    check (jsonb_typeof(qualification_reasons) = 'array'),
  add column qualification_rules_version text check (char_length(qualification_rules_version) <= 32),
  add column qualification_evaluated_at timestamptz;

create index leads_business_state_idx
  on public.leads (business_id, qualification_state, created_at desc);
