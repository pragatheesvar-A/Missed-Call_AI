-- Insights: the owner's average value of one job, in paise (like billing amounts), so the dashboard can
-- estimate the revenue recovered from missed calls. Null means "not set": the app then shows no rupee
-- figure at all instead of inventing one. Capped at ₹10,00,000 (100_000_000 paise) as a typo guard.

alter table public.business_settings
  add column if not exists average_job_value_paise integer
  check (average_job_value_paise is null or (average_job_value_paise >= 0 and average_job_value_paise <= 100000000));
