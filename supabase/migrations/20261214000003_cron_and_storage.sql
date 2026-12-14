-- Scheduled housekeeping and the private CV bucket.

create extension if not exists pg_cron with schema pg_catalog;
create extension if not exists pg_net with schema extensions;  -- used by the clock (M4)

-- Every minute: a draft stuck in 'sending' for 5 minutes becomes 'failed'.
select cron.schedule(
  'release-stuck-sends',
  '* * * * *',
  $$
  update public.drafts
     set state = 'failed',
         error = 'Stuck while sending. Check your Sent folder before retrying.'
   where state = 'sending' and claimed_at < now() - interval '5 minutes'
  $$
);

-- Nightly at 21:30 UTC (02:30 in Asia/Karachi): keep the database under 500 MB.
select cron.schedule(
  'nightly-cleanup',
  '30 21 * * *',
  $$
  delete from public.seen where first_seen_at < now() - interval '45 days';
  delete from public.runs where started_at < now() - interval '30 days';
  update public.jobs set description = null
   where first_seen_at < now() - interval '60 days'
     and status in ('new', 'skipped')
     and description is not null;
  delete from public.login_attempts where at < now() - interval '1 day';
  delete from cron.job_run_details where end_time < now() - interval '3 days';
  $$
);

-- One private bucket for the CV PDFs. No storage policies: only the service role can read it.
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('cvs', 'cvs', false, 5242880, array['application/pdf'])
on conflict (id) do update
  set public = false,
      file_size_limit = excluded.file_size_limit,
      allowed_mime_types = excluded.allowed_mime_types;
