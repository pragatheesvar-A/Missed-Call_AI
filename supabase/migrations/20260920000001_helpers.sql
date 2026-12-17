-- Shared helpers used by every later migration.

-- E.164 phone number: "+" followed by 7-15 digits, first digit non-zero.
create domain public.e164 as text
  check (value ~ '^\+[1-9][0-9]{6,14}$');

create or replace function public.set_updated_at()
returns trigger
language plpgsql
as $$
begin
  new.updated_at = now();
  return new;
end;
$$;
