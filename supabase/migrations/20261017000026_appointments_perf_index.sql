-- Performance index for the appointments list query.
-- appointments(business_id, starts_at desc): the default sort used by list_appointments.

create index if not exists appointments_business_starts_idx
  on public.appointments (business_id, starts_at desc);
