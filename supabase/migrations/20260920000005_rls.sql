-- Row Level Security.
--
-- Model: the FastAPI backend connects with a role that bypasses RLS and performs all
-- writes after its own authorization checks. RLS exists as defence in depth for
-- anything that talks to the database with a user's JWT (Supabase client, Realtime):
--   * browsers may only READ rows of businesses they are a member of;
--   * browsers can never write;
--   * tables holding secrets or raw webhooks are unreachable from the browser.

-- ------------------------------------------------- enable RLS on every table
alter table public.profiles                enable row level security;
alter table public.businesses              enable row level security;
alter table public.business_members        enable row level security;
alter table public.business_settings       enable row level security;
alter table public.customers               enable row level security;
alter table public.leads                   enable row level security;
alter table public.conversations           enable row level security;
alter table public.messages                enable row level security;
alter table public.business_phone_numbers  enable row level security;
alter table public.messaging_channels      enable row level security;
alter table public.calendar_connections    enable row level security;
alter table public.appointments            enable row level security;
alter table public.webhook_events          enable row level security;
alter table public.outbox_events           enable row level security;
alter table public.notifications           enable row level security;

-- ------------------------------------------------- browser: no direct writes
revoke insert, update, delete, truncate on
  public.profiles, public.businesses, public.business_members, public.business_settings,
  public.customers, public.leads, public.conversations, public.messages,
  public.business_phone_numbers, public.appointments, public.notifications
from anon, authenticated;

-- Secret / internal tables: no access at all from browser roles.
revoke all on
  public.messaging_channels, public.calendar_connections,
  public.webhook_events, public.outbox_events
from anon, authenticated;

-- anon gets nothing on tenant data either.
revoke all on
  public.profiles, public.businesses, public.business_members, public.business_settings,
  public.customers, public.leads, public.conversations, public.messages,
  public.business_phone_numbers, public.appointments, public.notifications
from anon;

-- ------------------------------------------------- read policies (members only)
create policy profiles_select_self on public.profiles
  for select to authenticated using (id = auth.uid());

create policy businesses_select_member on public.businesses
  for select to authenticated using (public.is_business_member(id));

create policy business_members_select_member on public.business_members
  for select to authenticated using (public.is_business_member(business_id));

create policy business_settings_select_member on public.business_settings
  for select to authenticated using (public.is_business_member(business_id));

create policy customers_select_member on public.customers
  for select to authenticated using (public.is_business_member(business_id));

create policy leads_select_member on public.leads
  for select to authenticated using (public.is_business_member(business_id));

create policy conversations_select_member on public.conversations
  for select to authenticated using (public.is_business_member(business_id));

create policy messages_select_member on public.messages
  for select to authenticated using (public.is_business_member(business_id));

create policy business_phone_numbers_select_member on public.business_phone_numbers
  for select to authenticated using (public.is_business_member(business_id));

create policy appointments_select_member on public.appointments
  for select to authenticated using (public.is_business_member(business_id));

create policy notifications_select_member on public.notifications
  for select to authenticated
  using (public.is_business_member(business_id) and (user_id is null or user_id = auth.uid()));

-- messaging_channels, calendar_connections, webhook_events, outbox_events:
-- RLS enabled with intentionally NO policies => deny for every non-bypass role.
