-- Customer profiles for the public service-discovery experience.
-- Stores only non-sensitive location preferences (city/area, not GPS coordinates).
-- NOTE: The CRM `customers` table (business_id + phone) lives in 20260920000003_crm.sql.
--       This table is for end-users who sign up on the public /services portal.

set search_path = public, auth;

drop table if exists public.customer_profiles cascade;

create table public.customer_profiles (
  id            uuid primary key default gen_random_uuid(),
  user_id       uuid not null unique references auth.users (id) on delete cascade,
  display_name  text,
  location_city text,
  location_area text,
  created_at    timestamptz not null default now(),
  updated_at    timestamptz not null default now()
);

drop trigger if exists customer_profiles_set_updated_at on public.customer_profiles;
create trigger customer_profiles_set_updated_at before update on public.customer_profiles
  for each row execute function public.set_updated_at();

create index if not exists idx_customer_profiles_user_id on public.customer_profiles (user_id);

alter table public.customer_profiles enable row level security;

-- Customers can read and write only their own row.
create policy "customer_profiles_own" on public.customer_profiles
  for all
  to authenticated
  using  (auth.uid() = user_id)
  with check (auth.uid() = user_id);

-- Service-role bypasses RLS already; explicit policy for clarity.
create policy "customer_profiles_service" on public.customer_profiles
  for all
  to service_role
  using (true);
