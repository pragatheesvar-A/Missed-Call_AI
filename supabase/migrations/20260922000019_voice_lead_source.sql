-- AI Voice Receptionist (Phase C): app.services.voice.call_events opens a Lead with
-- source="voice_call", the same shape as the existing "missed_call"/"inbound_message"/"manual"
-- sources - but leads.source's own CHECK constraint never learned the new value, so every voice
-- call that opens a lead fails closed with a 500 against a real database. Found by the first real
-- end-to-end run of the full suite this session (see 20260922000018 for the same class of gap on
-- usage_counters.metric).

alter table public.leads
  drop constraint leads_source_check;

alter table public.leads
  add constraint leads_source_check
  check (source in ('missed_call', 'inbound_message', 'manual', 'voice_call'));
