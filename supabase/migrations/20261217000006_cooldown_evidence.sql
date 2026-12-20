alter table public.sources add column cooldown_until timestamptz;
alter table public.drafts add column application_evidence text;

update public.sources set interval_minutes = 60 where id = 'himalayas' and interval_minutes = 30;

-- An apply/skip or a retry can race draft creation. Lock the job, check its
-- current state, and move it to the email queue in the same transaction.
create function public.create_review_drafts(p_rows jsonb)
returns table (id uuid, job_id uuid) language sql security invoker set search_path = '' as $$
  with input as (
    select * from jsonb_to_recordset(p_rows) as r(
      job_id uuid, to_email text, to_name text, subject text, body text,
      hook text, cv_file text, application_evidence text
    )
  ), available as (
    select j.id from public.jobs j
     where j.id in (select r.job_id from input r) and j.kind = 'manual' and j.status = 'new'
     order by j.id for update
  ), inserted as (
    insert into public.drafts as d
      (job_id, to_email, to_name, subject, body, hook, cv_file, application_evidence)
    select r.job_id, r.to_email, r.to_name, r.subject, r.body, r.hook, r.cv_file, r.application_evidence
      from input r join available a on a.id = r.job_id
    on conflict (job_id) do nothing
    returning d.id, d.job_id
  )
  update public.jobs j set kind = 'email'
    from inserted d where j.id = d.job_id
  returning d.id, d.job_id;
$$;
revoke all on function public.create_review_drafts(jsonb) from public, anon, authenticated;
grant execute on function public.create_review_drafts(jsonb) to service_role;
