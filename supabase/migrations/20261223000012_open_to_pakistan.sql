-- "Can I be hired from Pakistan?" (owner's decision, 22 Dec 2026).
-- The collector now tags a remote job 'pk_open' when its region takes Pakistan in
-- ("APAC", "UTC+1 to UTC+6") or the post itself opens the role to Pakistan (the AI step's
-- "pakistan" answer). The job feed ranks such a job with the worldwide ones, not with the
-- region-locked ones. Everything else in the view is as migration 5 left it.

create or replace view public.manual_job_feed with (security_invoker = true) as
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
