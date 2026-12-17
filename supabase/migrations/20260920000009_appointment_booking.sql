-- Phase 5: appointment booking + Google Calendar.

create extension if not exists btree_gist;

-- ---------------------------------------------------------------- appointments
-- Status lifecycle:
--   requested  customer chose a time; waiting for the owner to approve (auto-confirm off). Holds the slot.
--   pending    row created, calendar event being created. Holds the slot. Never shown to customers as booked.
--   confirmed  the calendar confirmed the event. The ONLY status a customer is told is "booked".
--   failed     calendar creation failed; slot released.
--   cancelled / completed / no_show   as before.
alter table public.appointments drop constraint appointments_status_check;
alter table public.appointments add constraint appointments_status_check
  check (status in ('requested', 'pending', 'confirmed', 'failed', 'cancelled', 'completed', 'no_show'));
alter table public.appointments alter column status set default 'pending';

alter table public.appointments
  add column timezone           text not null default 'UTC',   -- business time zone when booked (IANA)
  add column confirmed_at       timestamptz,
  add column cancelled_at       timestamptz,
  add column calendar_error     text check (char_length(calendar_error) <= 200),
  add column rescheduled_count  integer not null default 0 check (rescheduled_count >= 0);

-- Conflict prevention: one calendar per business, so no two ACTIVE appointments may overlap.
-- Enforced by the database, so two simultaneous bookings can never both succeed.
alter table public.appointments add constraint appointments_no_overlap
  exclude using gist (
    business_id with =,
    tstzrange(starts_at, ends_at) with &&
  ) where (status in ('requested', 'pending', 'confirmed'));

-- A lead has at most one active appointment.
create unique index appointments_one_active_per_lead
  on public.appointments (lead_id)
  where status in ('requested', 'pending', 'confirmed');

create index appointments_active_idx
  on public.appointments (business_id, starts_at)
  where status in ('requested', 'pending', 'confirmed');

-- ---------------------------------------------------------------- calendar_connections
-- 'mock' is a development-only in-memory calendar (never selectable in production).
alter table public.calendar_connections drop constraint calendar_connections_provider_check;
alter table public.calendar_connections add constraint calendar_connections_provider_check
  check (provider in ('google', 'mock'));
alter table public.calendar_connections alter column refresh_token_encrypted drop not null;
