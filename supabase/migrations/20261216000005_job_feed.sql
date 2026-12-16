-- The old Apify adapter inferred remote work from the search URL. The provider
-- ignored that filter, so older remote labels from this source need review.
update public.jobs
set is_remote = false,
    remote_scope = null,
    region_note = null,
    tier = 3,
    tags = array_remove(array_remove(tags, 'remote'), 'region') || array['work_arrangement_unclear']
where source = 'linkedin_apify'
  and is_remote
  and not ('remote_evidence' = any(tags));

-- An invoker-security view keeps the jobs table's access rules. A job can
-- appear in either geography view and is returned once in the combined view.
create view public.manual_job_feed with (security_invoker = true) as
select
  jobs.*,
  coalesce(country = 'PK', false) or 'pakistan' = any(tags) as feed_pakistan,
  is_remote or 'work_arrangement_unclear' = any(tags) as feed_remote,
  coalesce(posted_at, first_seen_at) as feed_posted_at,
  case
    when is_remote and remote_scope = 'region'
      and not (coalesce(country = 'PK', false) or 'pakistan' = any(tags)) then 2
    when 'citizenship' = any(tags) then 1
    when coalesce(country = 'PK', false) or 'pakistan' = any(tags) then 0
    when is_remote and remote_scope = 'worldwide' then 0
    else 1
  end as feed_priority
from public.jobs
where status = 'new' and kind = 'manual'
  and (is_remote or coalesce(country = 'PK', false)
    or tags && array['pakistan', 'work_arrangement_unclear']);

revoke all on public.manual_job_feed from public, anon, authenticated;
grant select on public.manual_job_feed to service_role;
