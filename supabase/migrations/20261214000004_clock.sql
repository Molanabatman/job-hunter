-- The clock (SPEC.md section 3, "How the clock works"): every 5 minutes, ask
-- GitHub to start the collector workflow.
--
-- Two things are needed, and until both exist the job sends nothing:
--   * the Vault secret 'github_pat': a fine-grained GitHub token for this repo only,
--     with "Actions: read and write". The owner adds it in the Supabase dashboard
--     (Project Settings -> Vault). It never appears in SQL or in the repo.
--   * the settings row 'github_repo' ("owner/name"), set by scripts/setup_clock.py.

select cron.schedule('collector-clock', '*/5 * * * *', $$
  select net.http_post(
    url := 'https://api.github.com/repos/'
           || (select value #>> '{}' from public.settings where key = 'github_repo')
           || '/actions/workflows/collect.yml/dispatches',
    headers := jsonb_build_object(
      'Authorization', 'Bearer ' || s.decrypted_secret,
      'Accept', 'application/vnd.github+json',
      'X-GitHub-Api-Version', '2022-11-28',
      'User-Agent', 'job-hunter-clock',
      'Content-Type', 'application/json'),
    body := '{"ref":"main","inputs":{"trigger":"clock"}}'::jsonb,
    timeout_milliseconds := 10000)
  from vault.decrypted_secrets s
  where s.name = 'github_pat'
    and exists (select 1 from public.settings where key = 'github_repo');
$$);

-- What the clock did lately, for the Health page and the M4 check: the last
-- runs of the cron job and the last answers from GitHub (204 = started).
-- Status codes and times only; never headers or bodies.
create or replace function clock_status()
returns jsonb
language sql
security definer
set search_path = public, pg_temp
as $$
  select jsonb_build_object(
    'has_token', exists (select 1 from vault.decrypted_secrets where name = 'github_pat'),
    'has_repo', exists (select 1 from public.settings where key = 'github_repo'),
    'cron_runs', coalesce((
      select jsonb_agg(jsonb_build_object('at', d.start_time, 'status', d.status) order by d.start_time desc)
      from (
        select start_time, status from cron.job_run_details
        where jobid = (select jobid from cron.job where jobname = 'collector-clock')
        order by start_time desc limit 6
      ) d), '[]'::jsonb),
    'github_answers', coalesce((
      select jsonb_agg(jsonb_build_object('at', r.created, 'status', r.status_code,
                                          'failed', r.error_msg is not null) order by r.created desc)
      from (select created, status_code, error_msg from net._http_response order by created desc limit 6) r
    ), '[]'::jsonb)
  )
$$;

revoke execute on function clock_status() from public, anon, authenticated;
grant execute on function clock_status() to service_role;
