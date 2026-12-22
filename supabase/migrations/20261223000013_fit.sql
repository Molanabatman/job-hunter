-- Fit score (owner's decision, 22 Dec 2026).
-- The AI step now lists the skills a post asks for and copies the pay it states. The
-- collector compares the skills with the owner's profile (the settings row 'profile',
-- loaded by scripts/load_profile.py) and stores a score from 0 to 100 and the asked skills
-- the profile lacks. All four columns are empty for a job no model has read.
--
-- The columns may be null: the collector inserts rows in bulk, and a row without the key
-- (a job saved by the rules alone) must not fail.

alter table public.jobs
  add column skills text[],
  add column salary text,
  add column fit int check (fit between 0 and 100),
  add column fit_missing text[];

-- The job feed lists jobs.*, and a view keeps the column list it was made with:
-- it is made again so the new columns are in it. The rest is as migration 12 left it.
drop view public.manual_job_feed;

create view public.manual_job_feed with (security_invoker = true) as
select
  jobs.*,
  coalesce(country = 'PK', false) or 'pakistan' = any(tags) as feed_pakistan,
  is_remote or 'work_arrangement_unclear' = any(tags) as feed_remote,
  coalesce(posted_at, first_seen_at) as feed_posted_at,
  case
    when is_remote and remote_scope = 'region'
      and not (coalesce(country = 'PK', false) or tags && array['pakistan', 'pk_open']) then 2
    when 'citizenship' = any(tags) then 1
    when coalesce(country = 'PK', false) or 'pakistan' = any(tags) then 0
    when is_remote and (remote_scope = 'worldwide' or 'pk_open' = any(tags)) then 0
    else 1
  end as feed_priority
from public.jobs
where status = 'new' and kind = 'manual'
  and (is_remote or coalesce(country = 'PK', false)
    or tags && array['pakistan', 'work_arrangement_unclear']);

revoke all on public.manual_job_feed from public, anon, authenticated;
grant select on public.manual_job_feed to service_role;
