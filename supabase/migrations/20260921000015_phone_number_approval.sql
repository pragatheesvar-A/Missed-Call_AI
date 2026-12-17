-- A business's telephony number ("the number the provider reports calls on") is looked up by the number
-- that was dialled, and that number is public (it is on the business's marketing). Anyone who registers a
-- number first would receive its missed callers' numbers. In production a new number is therefore created
-- 'pending' and only becomes 'active' when the operator has checked, in the provider's dashboard, that it
-- belongs to that business (python -m scripts.telephony_numbers approve <id>). Calls to a pending number
-- are ignored, exactly like calls to an unknown number.

alter table public.business_phone_numbers
  drop constraint if exists business_phone_numbers_status_check;
alter table public.business_phone_numbers
  add constraint business_phone_numbers_status_check
  check (status in ('pending', 'active', 'disabled'));
