-- AI Voice Receptionist (Phases B/C): two more CHECK constraints that were scoped to the channels
-- that existed before voice, found the same way as 20260922000018/19 - by running the full suite
-- against a real database for the first time.
--
-- 1. conversations.channel only allowed 'whatsapp'/'sms'; app.services.voice.call_events opens
--    conversations with channel="voice" (Phase C).
-- 2. calls.status was scoped to app.integrations.telephony.base.CallStatus; voice calls use the
--    separate app.integrations.voice.base.VoiceCallStatus enum, which adds 'in_progress' (Phase B)
--    and 'transferred' (Phase G) - values telephony's CallStatus never had a reason to include.

alter table public.conversations
  drop constraint conversations_channel_check;

alter table public.conversations
  add constraint conversations_channel_check
  check (channel in ('whatsapp', 'sms', 'voice'));

alter table public.calls
  drop constraint calls_status_check;

alter table public.calls
  add constraint calls_status_check
  check (status in (
    'ringing', 'answered', 'completed', 'missed', 'no_answer', 'busy', 'failed', 'unknown',
    'in_progress', 'transferred'
  ));
