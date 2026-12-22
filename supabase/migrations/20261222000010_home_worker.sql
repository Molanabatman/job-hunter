-- The home worker (SCOPE.md section 3, M18): LinkedIn's public job search read from the
-- owner's own laptop. Its rounds are recorded in the runs table with their own trigger.
-- Its heartbeat is the settings row 'home_worker', written by the worker with the secret key;
-- the row needs no schema change.

alter table public.runs drop constraint runs_trigger_check;
alter table public.runs add constraint runs_trigger_check
  check (trigger in ('clock', 'backup', 'manual', 'home'));
