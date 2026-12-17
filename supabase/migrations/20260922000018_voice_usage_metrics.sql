-- AI Voice Receptionist (Phase H): app.billing.plans.Metric gained VOICE_CALLS and VOICE_MINUTES,
-- tracked through the existing usage_counters table (app.services.billing.usage.record/used) - no
-- new table. That table's own metric column has a CHECK constraint naming every allowed value, so
-- it must be extended here or every voice usage.record() call fails closed with a 500 the moment it
-- runs against a real database (found by the first real end-to-end test run of this session, not by
-- inspection - see docs/PRODUCTION.md's own note that this project had not run against Docker for
-- most of AI Voice's development).

alter table public.usage_counters
  drop constraint usage_counters_metric_check;

alter table public.usage_counters
  add constraint usage_counters_metric_check
  check (metric in ('leads', 'ai_replies', 'voice_calls', 'voice_minutes'));
