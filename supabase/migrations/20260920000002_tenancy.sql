-- Tenancy: profiles, businesses, memberships, per-business settings.

-- ---------------------------------------------------------------- profiles
create table public.profiles (
  id          uuid primary key references auth.users (id) on delete cascade,
  full_name   text check (char_length(full_name) <= 200),
  phone       public.e164,
  created_at  timestamptz not null default now(),
  updated_at  timestamptz not null default now()
);
create trigger profiles_set_updated_at before update on public.profiles
  for each row execute function public.set_updated_at();

-- Every new auth user gets a profile row.
create or replace function public.handle_new_user()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
begin
  insert into public.profiles (id, full_name)
  values (new.id, nullif(new.raw_user_meta_data ->> 'full_name', ''))
  on conflict (id) do nothing;
  return new;
end;
$$;

create trigger on_auth_user_created
  after insert on auth.users
  for each row execute function public.handle_new_user();

-- -------------------------------------------------------------- businesses
create table public.businesses (
  id           uuid primary key default gen_random_uuid(),
  name         text not null check (char_length(name) between 1 and 200),
  industry     text not null check (industry in
                 ('ac_service', 'plumbing', 'electrical', 'appliance_repair', 'other')),
  owner_phone  public.e164,                                  -- where owner alerts go
  owner_email  text check (char_length(owner_email) <= 320),
  country      text check (country ~ '^[A-Z]{2}$'),          -- ISO 3166-1 alpha-2
  status       text not null default 'active'
                 check (status in ('active', 'suspended', 'deleted')),
  created_at   timestamptz not null default now(),
  updated_at   timestamptz not null default now()
);
create trigger businesses_set_updated_at before update on public.businesses
  for each row execute function public.set_updated_at();

-- ---------------------------------------------------------- business_members
create table public.business_members (
  business_id  uuid not null references public.businesses (id) on delete cascade,
  user_id      uuid not null references auth.users (id) on delete cascade,
  role         text not null check (role in ('owner', 'admin', 'agent')),
  created_at   timestamptz not null default now(),
  primary key (business_id, user_id)
);
create index business_members_user_idx on public.business_members (user_id);

-- ---------------------------------------------------------- business_settings
create table public.business_settings (
  business_id                  uuid primary key references public.businesses (id) on delete cascade,
  timezone                     text not null default 'UTC',   -- IANA name, validated in the API
  language                     text not null default 'en',
  -- {"mon":[{"start":"09:00","end":"18:00"}], "tue":[...], ...}; missing/empty day = closed
  working_hours                jsonb not null default '{}'::jsonb
                                 check (jsonb_typeof(working_hours) = 'object'),
  -- [{"name":"AC repair","description":"..."}, ...] what the AI may offer
  services                     jsonb not null default '[]'::jsonb
                                 check (jsonb_typeof(services) = 'array'),
  service_area                 text check (char_length(service_area) <= 1000),
  ai_enabled                   boolean not null default true,
  ai_persona                   text check (char_length(ai_persona) <= 2000),
  appointment_duration_minutes integer not null default 60
                                 check (appointment_duration_minutes between 15 and 480),
  auto_confirm_appointments    boolean not null default false,
  created_at                   timestamptz not null default now(),
  updated_at                   timestamptz not null default now()
);
create trigger business_settings_set_updated_at before update on public.business_settings
  for each row execute function public.set_updated_at();

-- ------------------------------------------------------- RLS helper functions
-- security definer so the lookup itself is not subject to business_members RLS
-- (which would recurse). Returns false for anonymous callers (auth.uid() is null).
create or replace function public.is_business_member(_business_id uuid)
returns boolean
language sql
stable
security definer
set search_path = public
as $$
  select exists (
    select 1 from public.business_members m
    where m.business_id = _business_id
      and m.user_id = auth.uid()
  );
$$;

create or replace function public.has_business_role(_business_id uuid, _roles text[])
returns boolean
language sql
stable
security definer
set search_path = public
as $$
  select exists (
    select 1 from public.business_members m
    where m.business_id = _business_id
      and m.user_id = auth.uid()
      and m.role = any (_roles)
  );
$$;

revoke execute on function public.is_business_member(uuid) from public, anon;
revoke execute on function public.has_business_role(uuid, text[]) from public, anon;
grant execute on function public.is_business_member(uuid) to authenticated;
grant execute on function public.has_business_role(uuid, text[]) to authenticated;
