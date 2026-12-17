-- Audit trail of security- and money-relevant actions taken inside a business (who changed the plan, erased a
-- customer, connected a number, changed settings...). Written by the server only, in the same request as the
-- action; readable by owners and admins of that business only; rows cannot be edited (a trigger refuses any
-- UPDATE). It holds ids and short words, never secrets, passwords, codes, tokens or message text.
-- Sign-in events (login, OTP, password reset) live in the auth service's own audit log.

create table public.audit_events (
  id             uuid primary key default gen_random_uuid(),
  business_id    uuid not null references public.businesses (id) on delete cascade,
  actor_user_id  uuid references auth.users (id) on delete set null,
  actor_role     text check (char_length(actor_role) <= 20),
  action         text not null check (char_length(action) between 3 and 80),
  target_type    text check (char_length(target_type) <= 40),
  target_id      text check (char_length(target_id) <= 100),
  metadata       jsonb not null default '{}'::jsonb,
  request_id     text check (char_length(request_id) <= 64),
  created_at     timestamptz not null default now()
);
create index audit_events_business_created_idx on public.audit_events (business_id, created_at desc);
create index audit_events_actor_idx on public.audit_events (actor_user_id) where actor_user_id is not null;

create or replace function public.audit_events_no_update()
returns trigger language plpgsql as $$
begin
  raise exception 'audit_events rows cannot be changed';
end;
$$;
create trigger audit_events_immutable before update on public.audit_events
  for each row execute function public.audit_events_no_update();

alter table public.audit_events enable row level security;
revoke insert, update, delete, truncate on public.audit_events from anon, authenticated;
revoke all on public.audit_events from anon;
create policy audit_events_select_admin on public.audit_events
  for select to authenticated
  using (public.has_business_role(business_id, array['owner', 'admin']));
