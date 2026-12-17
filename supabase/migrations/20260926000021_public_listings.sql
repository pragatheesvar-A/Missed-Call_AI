-- Public listings: the customer-facing service directory.
--
-- Separates public-facing data from internal business_settings so that
-- a business owner controls what is visible to the public without touching
-- their AI/billing configuration.
--
-- listing_status lifecycle:
--   pending   → approved by admin → visible to public
--   approved  → suspended by admin → hidden
--   approved  → rejected  (terminal, must re-apply)
--   pending   → rejected  (terminal)
--   pending   → approved by business (auto-approved in dev; admin gate in production)
--
-- Only listing_status = 'approved' AND listing_enabled = true rows are shown publicly.

create table public.public_listings (
  id               uuid primary key default gen_random_uuid(),
  business_id      uuid not null references public.businesses (id) on delete cascade,
  listing_status   text not null default 'pending'
                     check (listing_status in ('pending', 'approved', 'suspended', 'rejected')),
  listing_enabled  boolean not null default false,

  -- Public-facing display (may differ from internal business name)
  display_name     text check (char_length(display_name) <= 200),
  description      text check (char_length(description) <= 2000),

  -- Location
  address          text check (char_length(address) <= 500),
  area             text check (char_length(area) <= 200),
  city             text check (char_length(city) <= 100),
  pincode          text check (char_length(pincode) <= 20),
  latitude         double precision,
  longitude        double precision,

  -- Public contact (separate from internal owner_phone)
  public_phone     text check (char_length(public_phone) <= 30),
  public_whatsapp  text check (char_length(public_whatsapp) <= 30),

  -- URL-safe slug for /business/[slug]
  slug             text unique check (char_length(slug) between 2 and 100
                     and slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$'),

  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now(),

  unique (business_id)  -- one listing per business
);

create trigger public_listings_set_updated_at before update on public.public_listings
  for each row execute function public.set_updated_at();

-- Geospatial index so distance queries are fast.
create index public_listings_location_idx
  on public.public_listings (latitude, longitude)
  where listing_status = 'approved' and listing_enabled = true;

-- Fast lookup by city + industry (join to businesses.industry).
create index public_listings_city_idx
  on public.public_listings (lower(city))
  where listing_status = 'approved' and listing_enabled = true;

create index public_listings_slug_idx on public.public_listings (slug);

-- RLS: the FastAPI backend uses the service role (bypasses RLS).
-- The browser role must not directly read private listing fields (phone numbers).
-- For the public directory, reads go through the FastAPI /api/public/* endpoints only.
alter table public.public_listings enable row level security;

-- Authenticated members of the business can see their own listing (for the settings UI).
create policy public_listings_select_member on public.public_listings
  for select to authenticated using (public.is_business_member(business_id));

-- Nobody may write directly from the browser.
revoke insert, update, delete on public.public_listings from anon, authenticated;
revoke all on public.public_listings from anon;
