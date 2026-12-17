-- Realtime: the tables whose changes the dashboard shows live. Supabase Realtime ("postgres_changes") runs each
-- change through the row-level-security policies of every subscriber before delivering it, so a member of
-- business A can only ever receive rows of business A: the same is_business_member() policies that protect a
-- normal SELECT (migration 005) protect the live stream. Nothing is broadcast on a shared channel.
--
-- Guarded, because the publication exists on a Supabase database but not on a bare Postgres (tests build a
-- fresh database), and because ALTER PUBLICATION ... ADD TABLE fails for a table that is already a member.

do $$
declare
  t text;
begin
  if not exists (select 1 from pg_publication where pubname = 'supabase_realtime') then
    create publication supabase_realtime;
  end if;
  foreach t in array array['leads', 'conversations', 'messages', 'appointments', 'notifications',
                           'calls', 'subscriptions', 'usage_counters']
  loop
    if not exists (
      select 1 from pg_publication_tables
      where pubname = 'supabase_realtime' and schemaname = 'public' and tablename = t
    ) then
      execute format('alter publication supabase_realtime add table public.%I', t);
    end if;
  end loop;
end $$;
