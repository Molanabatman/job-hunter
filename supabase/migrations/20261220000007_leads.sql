-- Project leads (SCOPE.md section 5): the Projects page, the outcome log and
-- the health of lead sources. Released with M13 to M17.
-- Leads hold the post as published. No poster's name or other personal detail is
-- stored apart from that, and nothing here is ever written to the run logs.

-- Which pipeline a source feeds, and its last run that fetched anything (the
-- Health page warns when a lead source finds nothing for a day).
alter table public.sources add column kind text not null default 'jobs'
  check (kind in ('jobs', 'leads'));
alter table public.sources add column last_nonempty_at timestamptz;

create table public.leads (
  id uuid primary key default gen_random_uuid(),
  source text not null references public.sources(id),
  source_id text not null,
  fingerprint text not null,            -- hash of the cleaned title and the start of the text: merges cross-posts
  url text not null,                    -- the post
  place text,                           -- where it was posted, e.g. 'r/developers_hire'
  title text not null,
  body text,                            -- the post text, capped
  posted_at timestamptz not null,
  first_seen_at timestamptz not null default now(),
  replies int,                          -- public replies when it was read
  other_urls text[] not null default '{}',  -- the same request posted elsewhere
  work_kind text,                       -- website, frontend, ... (the AI lead check)
  summary text,                         -- one line for the Projects page
  budget_text text,                     -- the budget as the post states it
  budget_usd numeric,                   -- the top of that budget in US dollars, when it can be read
  budget_type text check (budget_type in ('fixed', 'hourly', 'monthly')),
  deadline_text text,
  location_limit text,                  -- e.g. 'India only'
  flags text[] not null default '{}',   -- e.g. 'vague', 'copy_paste', 'scam_signs', 'not_open_to_pakistan'
  route text not null check (route in
    ('reply_on_post', 'direct_message', 'email_or_form', 'free_bid', 'outside_contact', 'bid_only')),
  route_detail text,                    -- the address or form link the poster gave, when any
  score int not null default 0 check (score between 0 and 100),
  classified_by text,                   -- model name, or 'rules'
  alerted_at timestamptz,
  status text not null default 'new' check (status in ('new', 'replied', 'skipped', 'won', 'lost')),
  status_at timestamptz,
  answered_at timestamptz,              -- the poster answered the owner's message
  unique (source, source_id)
);
create index leads_status_score_idx on public.leads (status, score desc, posted_at desc);
create index leads_fingerprint_idx on public.leads (fingerprint, first_seen_at);
create index leads_first_seen_idx on public.leads (first_seen_at desc);

-- The outcome log: every lead found, every alert, reply and result (SCOPE.md
-- section 5). Kept when a lead is pruned, so a month of it can rank the sources.
create table public.lead_events (
  id bigint generated always as identity primary key,
  at timestamptz not null default now(),
  lead_id uuid references public.leads(id) on delete set null,
  source text not null,
  event text not null check (event in
    ('found', 'alerted', 'replied', 'answered', 'skipped', 'won', 'lost', 'reopened')),
  score int,
  route text
);
create index lead_events_at_idx on public.lead_events (at desc);
create index lead_events_event_at_idx on public.lead_events (event, at desc);
create index lead_events_lead_idx on public.lead_events (lead_id);

alter table public.leads enable row level security;
alter table public.lead_events enable row level security;
revoke all on public.leads, public.lead_events from public, anon, authenticated;
grant select, insert, update, delete on public.leads, public.lead_events to service_role;
grant usage, select on sequence public.lead_events_id_seq to service_role;

-- Save new leads and log each as found, in one transaction. A lead already
-- saved (same source and id) is left alone. Returns the rows actually saved.
create function public.create_leads(p_rows jsonb)
returns table (id uuid, source text, source_id text) language sql security invoker set search_path = '' as $$
  with input as (
    select * from jsonb_to_recordset(p_rows) as r(
      source text, source_id text, fingerprint text, url text, place text, title text, body text,
      posted_at timestamptz, replies int, work_kind text, summary text, budget_text text,
      budget_usd numeric, budget_type text, deadline_text text, location_limit text, flags text[],
      route text, route_detail text, score int, classified_by text
    )
  ), inserted as (
    insert into public.leads as l
      (source, source_id, fingerprint, url, place, title, body, posted_at, replies, work_kind,
       summary, budget_text, budget_usd, budget_type, deadline_text, location_limit, flags,
       route, route_detail, score, classified_by)
    select r.source, r.source_id, r.fingerprint, r.url, r.place, r.title, r.body, r.posted_at,
           r.replies, r.work_kind, r.summary, r.budget_text, r.budget_usd, r.budget_type,
           r.deadline_text, r.location_limit, coalesce(r.flags, '{}'), r.route, r.route_detail,
           coalesce(r.score, 0), r.classified_by
      from input r
    on conflict on constraint leads_source_source_id_key do nothing
    returning l.id, l.source, l.source_id, l.score, l.route
  ), logged as (
    insert into public.lead_events (lead_id, source, event, score, route)
    select i.id, i.source, 'found', i.score, i.route from inserted i
  )
  select i.id, i.source, i.source_id from inserted i;
$$;

-- The same request seen again elsewhere: add its link to the earliest lead with
-- that fingerprint (once). Rows: [{"fingerprint": ..., "url": ...}]. Returns the
-- number of leads changed.
create function public.add_lead_copies(p_rows jsonb)
returns int language sql security invoker set search_path = '' as $$
  with input as (
    select distinct r.fingerprint, r.url from jsonb_to_recordset(p_rows) as r(fingerprint text, url text)
     where r.url is not null and r.fingerprint is not null
  ), kept as (
    select distinct on (l.fingerprint) l.id, l.fingerprint
      from public.leads l
     where l.fingerprint in (select fingerprint from input)
     order by l.fingerprint, l.first_seen_at, l.id
  ), additions as (
    select k.id, array_agg(distinct i.url) as urls
      from kept k join input i on i.fingerprint = k.fingerprint
     group by k.id
  ), changed as (
    update public.leads l
       set other_urls = l.other_urls || array(
             select u from unnest(a.urls) u where u <> l.url and not (u = any(l.other_urls)) order by u)
      from additions a
     where l.id = a.id
       and exists (select 1 from unnest(a.urls) u where u <> l.url and not (u = any(l.other_urls)))
    returning l.id
  )
  select count(*)::int from changed;
$$;

-- Record a phone alert for a lead, once. True when this call recorded it.
create function public.mark_lead_alerted(p_lead_id uuid)
returns boolean language sql security invoker set search_path = '' as $$
  with marked as (
    update public.leads set alerted_at = now()
     where id = p_lead_id and alerted_at is null
    returning id, source, score, route
  ), logged as (
    insert into public.lead_events (lead_id, source, event, score, route)
    select m.id, m.source, 'alerted', m.score, m.route from marked m
  )
  select exists (select 1 from marked);
$$;

-- The owner's buttons on the Projects page. Each one changes the lead and adds
-- one line to the outcome log in the same transaction.
--   replied, skipped, won, lost: set that status
--   answered: the poster wrote back (a lead still new becomes replied)
--   reopen:   back to new
create function public.lead_action(p_lead_id uuid, p_action text)
returns jsonb language plpgsql security invoker set search_path = '' as $$
declare
  v_lead public.leads%rowtype;
  v_status text;
  v_event text;
begin
  if p_action not in ('replied', 'skipped', 'won', 'lost', 'answered', 'reopen') then
    return jsonb_build_object('ok', false, 'reason', 'unknown_action');
  end if;
  select * into v_lead from public.leads where id = p_lead_id for update;
  if not found then
    return jsonb_build_object('ok', false, 'reason', 'not_found');
  end if;
  if p_action = 'answered' then
    v_status := case when v_lead.status = 'new' then 'replied' else v_lead.status end;
    v_event := 'answered';
    update public.leads
       set answered_at = coalesce(answered_at, now()),
           status = v_status,
           status_at = case when v_status <> v_lead.status then now() else status_at end
     where id = p_lead_id;
  elsif p_action = 'reopen' then
    v_status := 'new';
    v_event := 'reopened';
    update public.leads set status = 'new', status_at = now() where id = p_lead_id;
  else
    v_status := p_action;
    v_event := p_action;
    if v_lead.status = p_action then
      return jsonb_build_object('ok', true, 'status', v_status, 'changed', false);
    end if;
    update public.leads set status = p_action, status_at = now() where id = p_lead_id;
  end if;
  insert into public.lead_events (lead_id, source, event, score, route)
  values (p_lead_id, v_lead.source, v_event, v_lead.score, v_lead.route);
  return jsonb_build_object('ok', true, 'status', v_status, 'changed', true);
end;
$$;

revoke all on function public.create_leads(jsonb) from public, anon, authenticated;
revoke all on function public.add_lead_copies(jsonb) from public, anon, authenticated;
revoke all on function public.mark_lead_alerted(uuid) from public, anon, authenticated;
revoke all on function public.lead_action(uuid, text) from public, anon, authenticated;
grant execute on function public.create_leads(jsonb) to service_role;
grant execute on function public.add_lead_copies(jsonb) to service_role;
grant execute on function public.mark_lead_alerted(uuid) to service_role;
grant execute on function public.lead_action(uuid, text) to service_role;

-- Lead alert settings (Settings page). Phone alerts go only to leads at or above
-- the score, at most this many a day (Asia/Karachi day), plus one summary a day
-- at the given hour in Asia/Karachi.
insert into public.settings (key, value) values
  ('lead_alert_min_score', '70'),
  ('lead_alerts_daily_max', '5'),
  ('lead_summary_hour', '21')
on conflict (key) do nothing;
