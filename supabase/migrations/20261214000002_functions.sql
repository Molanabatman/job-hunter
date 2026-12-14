-- Sending guards and collector helpers (SPEC.md section 5, "Database functions").
-- Only the service role may call these.

create or replace function _setting_int(p_key text, p_default int)
returns int
language sql
stable
set search_path = public, pg_temp
as $$
  select coalesce((select (value #>> '{}')::int from settings where key = p_key), p_default)
$$;

-- claim_send: the one gate every send passes through. It runs as one
-- transaction, under a lock, so a double click or two open tabs cannot both
-- pass the checks. On success the draft moves to 'sending'.
create or replace function claim_send(p_draft_id uuid, p_allow_repeat boolean default false)
returns jsonb
language plpgsql
set search_path = public, pg_temp
as $$
declare
  hard_ceiling constant int := 50;      -- fixed in code: never more than 50 sends a day
  gap_floor constant int := 45;         -- the gap can be raised in Settings, never lowered below this
  d drafts%rowtype;
  v_paused boolean;
  v_cap int;
  v_gap int;
  v_day_start timestamptz;
  v_sent_today int;
  v_last timestamptz;
  v_domain text;
begin
  perform pg_advisory_xact_lock(hashtext('job-hunter:claim_send'));

  select * into d from drafts where id = p_draft_id for update;
  if not found then
    return jsonb_build_object('ok', false, 'reason', 'not_found');
  end if;
  if d.state <> 'ready' then
    return jsonb_build_object('ok', false, 'reason', 'not_ready', 'state', d.state);
  end if;

  select coalesce((select (value #>> '{}')::boolean from settings where key = 'sending_paused'), false)
    into v_paused;
  if v_paused then
    return jsonb_build_object('ok', false, 'reason', 'paused');
  end if;

  -- Daily cap: the lower of the setting and 50, counted per Asia/Karachi day.
  v_cap := least(hard_ceiling, greatest(0, _setting_int('daily_cap', 15)));
  v_day_start := date_trunc('day', now() at time zone 'Asia/Karachi') at time zone 'Asia/Karachi';
  select count(*) into v_sent_today
    from drafts where state in ('sending', 'sent') and claimed_at >= v_day_start;
  if v_sent_today >= v_cap then
    return jsonb_build_object('ok', false, 'reason', 'daily_cap', 'cap', v_cap, 'sent_today', v_sent_today);
  end if;

  -- Minimum gap since the last send (including one still in flight).
  v_gap := greatest(gap_floor, _setting_int('min_gap_seconds', gap_floor));
  select max(claimed_at) into v_last from drafts where state in ('sending', 'sent');
  if v_last is not null and now() - v_last < make_interval(secs => v_gap) then
    return jsonb_build_object('ok', false, 'reason', 'min_gap',
      'wait_seconds', ceil(v_gap - extract(epoch from now() - v_last))::int);
  end if;

  -- One email per address, ever, unless overridden on this draft.
  if not p_allow_repeat and exists (
    select 1 from drafts
     where lower(to_email) = lower(d.to_email) and state in ('sending', 'sent') and id <> d.id
  ) then
    return jsonb_build_object('ok', false, 'reason', 'already_emailed');
  end if;

  -- The blocklist may have grown since the draft was made.
  v_domain := lower(split_part(d.to_email, '@', 2));
  if exists (
    select 1 from blocklist b
     where (b.kind = 'email' and lower(b.value) = lower(d.to_email))
        or (b.kind = 'domain' and (v_domain = lower(b.value) or v_domain like '%.' || lower(b.value)))
  ) or exists (
    select 1 from jobs j join blocklist b on b.kind = 'company' and lower(b.value) = lower(j.company)
     where j.id = d.job_id
  ) then
    return jsonb_build_object('ok', false, 'reason', 'blocked');
  end if;

  update drafts set state = 'sending', claimed_at = now(), error = null where id = d.id;
  return jsonb_build_object(
    'ok', true,
    'to_email', d.to_email, 'to_name', d.to_name,
    'subject', d.subject, 'body', d.body, 'cv_file', d.cv_file,
    'sent_today', v_sent_today + 1, 'cap', v_cap
  );
end;
$$;

-- finish_send: the email went out. In test mode (sent to the owner's own
-- address) the draft goes back to 'ready', so the real send can happen later.
create or replace function finish_send(p_draft_id uuid, p_message_id text, p_test boolean default false)
returns jsonb
language plpgsql
set search_path = public, pg_temp
as $$
declare
  d drafts%rowtype;
begin
  select * into d from drafts where id = p_draft_id for update;
  if not found then
    return jsonb_build_object('ok', false, 'reason', 'not_found');
  end if;
  if d.state <> 'sending' then
    return jsonb_build_object('ok', false, 'reason', 'not_sending', 'state', d.state);
  end if;
  if p_test then
    update drafts set state = 'ready', claimed_at = null where id = d.id;
  else
    update drafts set state = 'sent', message_id = p_message_id, sent_at = now(), error = null where id = d.id;
    update jobs set status = 'sent', status_at = now() where id = d.job_id;
  end if;
  return jsonb_build_object('ok', true);
end;
$$;

-- fail_send: the SMTP send failed.
create or replace function fail_send(p_draft_id uuid, p_error text)
returns jsonb
language plpgsql
set search_path = public, pg_temp
as $$
begin
  update drafts set state = 'failed', error = left(coalesce(p_error, 'unknown error'), 500)
   where id = p_draft_id and state = 'sending';
  if not found then
    return jsonb_build_object('ok', false, 'reason', 'not_sending');
  end if;
  return jsonb_build_object('ok', true);
end;
$$;

-- retry_draft: put a failed draft back in the queue (the dashboard's Retry button).
create or replace function retry_draft(p_draft_id uuid)
returns jsonb
language plpgsql
set search_path = public, pg_temp
as $$
begin
  update drafts set state = 'ready', claimed_at = null where id = p_draft_id and state = 'failed';
  if not found then
    return jsonb_build_object('ok', false, 'reason', 'not_failed');
  end if;
  return jsonb_build_object('ok', true);
end;
$$;

-- Collector helpers. Keys travel in the request body, so long lists are fine.
create or replace function filter_unseen(p_keys text[])
returns setof text
language sql
stable
set search_path = public, pg_temp
as $$
  select distinct k from unnest(p_keys) as k
   where not exists (select 1 from seen s where s.key = k)
$$;

create or replace function mark_seen(p_keys text[])
returns void
language sql
set search_path = public, pg_temp
as $$
  insert into seen (key) select distinct k from unnest(p_keys) as k
  on conflict (key) do nothing
$$;

create or replace function add_usage(p_day date, p_key text, p_amount numeric)
returns numeric
language sql
set search_path = public, pg_temp
as $$
  insert into usage (day, key, amount) values (p_day, p_key, p_amount)
  on conflict (day, key) do update set amount = usage.amount + excluded.amount
  returning amount
$$;

revoke execute on function _setting_int(text, int) from public, anon, authenticated;
revoke execute on function claim_send(uuid, boolean) from public, anon, authenticated;
revoke execute on function finish_send(uuid, text, boolean) from public, anon, authenticated;
revoke execute on function fail_send(uuid, text) from public, anon, authenticated;
revoke execute on function retry_draft(uuid) from public, anon, authenticated;
revoke execute on function filter_unseen(text[]) from public, anon, authenticated;
revoke execute on function mark_seen(text[]) from public, anon, authenticated;
revoke execute on function add_usage(date, text, numeric) from public, anon, authenticated;
grant execute on function _setting_int(text, int) to service_role;
grant execute on function claim_send(uuid, boolean) to service_role;
grant execute on function finish_send(uuid, text, boolean) to service_role;
grant execute on function fail_send(uuid, text) to service_role;
grant execute on function retry_draft(uuid) to service_role;
grant execute on function filter_unseen(text[]) to service_role;
grant execute on function mark_seen(text[]) to service_role;
grant execute on function add_usage(date, text, numeric) to service_role;
