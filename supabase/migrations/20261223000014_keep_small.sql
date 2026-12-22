-- Keeping the database small (SCOPE.md M20, "database clean-up"; done early because the
-- company boards at scale, M22, save several times more jobs a day).
-- Supabase's free plan allows 500 MB; past it the database turns read-only.
--
-- The nightly clean-up becomes a function, so it can be tested, and gets stricter about
-- jobs the owner never acted on: their text goes after 21 days (was 60) and the row after
-- 45 days. Jobs that were sent, applied to, replied to or skipped are kept.
-- database_mb() lets the collector warn on the phone before the limit is near.

create function public.prune_old_rows() returns jsonb
language plpgsql security definer set search_path = '' as $$
declare
  n_seen int; n_runs int; n_text int; n_jobs int;
begin
  delete from public.seen where first_seen_at < now() - interval '45 days';
  get diagnostics n_seen = row_count;
  delete from public.runs where started_at < now() - interval '30 days';
  get diagnostics n_runs = row_count;
  update public.jobs set description = null
   where first_seen_at < now() - interval '21 days'
     and status in ('new', 'skipped')
     and description is not null;
  get diagnostics n_text = row_count;
  -- Never opened in 45 days: the feed shows the last 48 hours, so nobody will. The seen
  -- table forgets a job after the same 45 days, and an old posting is not fresh again.
  delete from public.jobs
   where first_seen_at < now() - interval '45 days'
     and status = 'new' and kind = 'manual';
  get diagnostics n_jobs = row_count;
  return jsonb_build_object('seen', n_seen, 'runs', n_runs, 'job_texts', n_text, 'jobs', n_jobs);
end $$;

revoke execute on function public.prune_old_rows() from public, anon, authenticated;
grant execute on function public.prune_old_rows() to service_role;

create function public.database_mb() returns int
language sql stable security definer set search_path = '' as $$
  select (pg_catalog.pg_database_size(pg_catalog.current_database()) / 1048576)::int
$$;

revoke execute on function public.database_mb() from public, anon, authenticated;
grant execute on function public.database_mb() to service_role;

-- The nightly job (21:30 UTC, 02:30 in Asia/Karachi) now calls the function. Scheduling
-- under the same name replaces the old job. Skipped where pg_cron is absent (the tests).
do $do$
begin
  if exists (select 1 from pg_catalog.pg_extension where extname = 'pg_cron') then
    perform cron.schedule(
      'nightly-cleanup',
      '30 21 * * *',
      $job$
      select public.prune_old_rows();
      delete from public.login_attempts where at < now() - interval '1 day';
      delete from cron.job_run_details where end_time < now() - interval '3 days';
      $job$
    );
  end if;
end
$do$;
