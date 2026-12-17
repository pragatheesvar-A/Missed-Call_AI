-- Corrective migration: migration 20260926000022 accidentally dropped the CRM
-- `customers` table and replaced it with a public customer-profile table of the
-- same name. This migration restores the correct state:
--   public.customers       → CRM contacts (business_id + phone), used by leads/conversations
--   public.customer_profiles → public service-discovery profiles (user_id + location)

set search_path = public, auth;

-- ── Step 1: rescue the public profile table if it is still named "customers" ──
-- We detect the broken state by checking for the presence of "user_id" on
-- the customers table (the CRM table never has user_id).
do $$
begin
  if exists (
    select 1 from information_schema.columns
    where table_schema = 'public'
      and table_name   = 'customers'
      and column_name  = 'user_id'
  ) then
    -- customers is the public-profile table — rename it
    alter table public.customers rename to customer_profiles;
  end if;
end $$;

-- ── Step 2: create the CRM customers table if it is missing ──────────────────
create table if not exists public.customers (
  id            uuid primary key default gen_random_uuid(),
  business_id   uuid not null references public.businesses (id) on delete cascade,
  phone         public.e164 not null,
  name          text check (char_length(name) <= 200),
  opted_out_at  timestamptz,
  created_at    timestamptz not null default now(),
  updated_at    timestamptz not null default now(),
  unique (business_id, phone)
);

drop trigger if exists customers_set_updated_at on public.customers;
create trigger customers_set_updated_at before update on public.customers
  for each row execute function public.set_updated_at();

-- ── Step 3: ensure customer_profiles exists (idempotent) ─────────────────────
create table if not exists public.customer_profiles (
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

-- ── Step 4: indexes ───────────────────────────────────────────────────────────
create index if not exists idx_customers_business_id
  on public.customers (business_id);

create index if not exists idx_customer_profiles_user_id
  on public.customer_profiles (user_id);

-- ── Step 5: RLS ───────────────────────────────────────────────────────────────
alter table public.customers         enable row level security;
alter table public.customer_profiles enable row level security;

-- CRM customers: business members can read; backend (service_role) can write.
do $$ begin
  if not exists (
    select 1 from pg_policies
    where schemaname = 'public' and tablename = 'customers'
      and policyname = 'customers_select_member'
  ) then
    execute $p$
      create policy customers_select_member on public.customers
        for select to authenticated
        using (public.is_business_member(business_id))
    $p$;
  end if;
end $$;

-- Public customer profiles: each user sees only their own row.
do $$ begin
  if not exists (
    select 1 from pg_policies
    where schemaname = 'public' and tablename = 'customer_profiles'
      and policyname = 'customer_profiles_own'
  ) then
    execute $p$
      create policy customer_profiles_own on public.customer_profiles
        for all to authenticated
        using  (auth.uid() = user_id)
        with check (auth.uid() = user_id)
    $p$;
  end if;
end $$;

do $$ begin
  if not exists (
    select 1 from pg_policies
    where schemaname = 'public' and tablename = 'customer_profiles'
      and policyname = 'customer_profiles_service'
  ) then
    execute $p$
      create policy customer_profiles_service on public.customer_profiles
        for all to service_role
        using (true)
    $p$;
  end if;
end $$;
