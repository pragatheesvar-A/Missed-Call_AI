-- Minimum architecture for genuine customer reviews on public business profiles.
-- No fake data is seeded here; the table starts empty.

set search_path = public;

drop table if exists public.business_reviews cascade;

create table public.business_reviews (
  id            uuid primary key default gen_random_uuid(),
  listing_id    uuid not null references public.public_listings(id) on delete cascade,
  reviewer_name text check (char_length(reviewer_name) <= 120),
  rating        smallint not null check (rating between 1 and 5),
  review_text   text check (char_length(review_text) <= 2000),
  is_verified   boolean not null default false,
  created_at    timestamptz not null default now()
);

create index idx_reviews_listing_id on public.business_reviews (listing_id);

alter table public.business_reviews enable row level security;

-- Anyone can read reviews (public).
create policy "reviews_public_read" on public.business_reviews
  for select
  using (true);

-- Only service role can insert/update/delete (reviews managed by admin/backend only).
create policy "reviews_service_write" on public.business_reviews
  for all
  to service_role
  using (true);
