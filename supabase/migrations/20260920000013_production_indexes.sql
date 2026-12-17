-- Phase 10: indexes for foreign keys that had none (found by the schema audit test).
-- Without them, deleting a parent row (a customer, a subscription, a user) scans the child table, and
-- the joins the app runs on these columns cannot use an index. Partial (`where ... is not null`) for
-- nullable columns so the index only holds rows that reference something.

create index if not exists appointments_customer_idx
  on public.appointments (customer_id);
create index if not exists appointments_calendar_connection_idx
  on public.appointments (calendar_connection_id) where calendar_connection_id is not null;
create index if not exists conversations_messaging_channel_idx
  on public.conversations (messaging_channel_id) where messaging_channel_id is not null;
create index if not exists payments_subscription_idx
  on public.payments (subscription_id) where subscription_id is not null;
create index if not exists invoices_subscription_idx
  on public.invoices (subscription_id) where subscription_id is not null;
create index if not exists webhook_events_business_idx
  on public.webhook_events (business_id, received_at desc) where business_id is not null;
create index if not exists webhook_events_lead_idx
  on public.webhook_events (lead_id) where lead_id is not null;
create index if not exists outbox_events_business_idx
  on public.outbox_events (business_id) where business_id is not null;
create index if not exists notifications_user_idx
  on public.notifications (user_id) where user_id is not null;
create index if not exists leads_assigned_to_idx
  on public.leads (assigned_to) where assigned_to is not null;
create index if not exists appointments_created_by_idx
  on public.appointments (created_by) where created_by is not null;
create index if not exists business_settings_consent_by_idx
  on public.business_settings (followup_consent_confirmed_by) where followup_consent_confirmed_by is not null;

-- Retention purges (scripts/purge_old_data.py) delete by age.
create index if not exists webhook_events_received_at_idx
  on public.webhook_events (received_at);
create index if not exists calls_created_at_idx
  on public.calls (created_at);
