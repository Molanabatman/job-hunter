-- First-message drafts, business briefs and the owner's projects (SCOPE.md section 5, M15).
-- Released with M13 to M17.
--
-- owner_projects holds the owner's real projects, loaded from the private projects file by
-- scripts/load_projects.py. Every claim a draft makes about the owner comes from here.
-- business_briefs holds what a business's own public pages say, read once per site.
-- Nothing here is about a person, and nothing here is written to the run logs.

create table public.owner_projects (
  id text primary key check (id ~ '^[a-z0-9][a-z0-9_-]{0,39}$'),
  title text not null,
  link text not null check (link ~ '^https?://'),
  kinds text[] not null default '{}',     -- work kinds, as the AI lead check names them
  stack text[] not null default '{}',
  built text not null,                    -- what was built, in the owner's words
  price_min_usd int check (price_min_usd >= 0),
  price_max_usd int check (price_max_usd >= price_min_usd),
  delivery_min_days int check (delivery_min_days > 0),
  delivery_max_days int check (delivery_max_days >= delivery_min_days),
  updated_at timestamptz not null default now()
);

-- One brief per business site (its host name), read once: lines with the page each came from.
create table public.business_briefs (
  host text primary key,
  brief jsonb not null,
  read_at timestamptz not null default now()
);

alter table public.leads add column business_name text;        -- the business the post names
alter table public.leads add column business_url text;         -- its own site, when the post gives it
alter table public.leads add column reply_instruction text;    -- what the post asks replies to include
alter table public.leads add column quote_expected boolean not null default false;  -- the place expects price and time
alter table public.leads add column brief jsonb;
alter table public.leads add column brief_at timestamptz;
alter table public.leads add column draft jsonb;               -- two first lines and tagged parts
alter table public.leads add column draft_at timestamptz;
alter table public.leads add column draft_tries int not null default 0;
create index leads_needs_draft_idx on public.leads (first_seen_at desc) where draft_at is null and status = 'new';

alter table public.owner_projects enable row level security;
alter table public.business_briefs enable row level security;
revoke all on public.owner_projects, public.business_briefs from public, anon, authenticated;
grant select, insert, update, delete on public.owner_projects, public.business_briefs to service_role;

-- create_leads now also saves the business the post names, the reply instruction and
-- whether the place expects a price. Same behaviour otherwise (migration 7).
create or replace function public.create_leads(p_rows jsonb)
returns table (id uuid, source text, source_id text) language sql security invoker set search_path = '' as $$
  with input as (
    select * from jsonb_to_recordset(p_rows) as r(
      source text, source_id text, fingerprint text, url text, place text, title text, body text,
      posted_at timestamptz, replies int, work_kind text, summary text, budget_text text,
      budget_usd numeric, budget_type text, deadline_text text, location_limit text, flags text[],
      route text, route_detail text, score int, classified_by text,
      business_name text, business_url text, reply_instruction text, quote_expected boolean
    )
  ), inserted as (
    insert into public.leads as l
      (source, source_id, fingerprint, url, place, title, body, posted_at, replies, work_kind,
       summary, budget_text, budget_usd, budget_type, deadline_text, location_limit, flags,
       route, route_detail, score, classified_by,
       business_name, business_url, reply_instruction, quote_expected)
    select r.source, r.source_id, r.fingerprint, r.url, r.place, r.title, r.body, r.posted_at,
           r.replies, r.work_kind, r.summary, r.budget_text, r.budget_usd, r.budget_type,
           r.deadline_text, r.location_limit, coalesce(r.flags, '{}'), r.route, r.route_detail,
           coalesce(r.score, 0), r.classified_by,
           r.business_name, r.business_url, r.reply_instruction, coalesce(r.quote_expected, false)
      from input r
    on conflict on constraint leads_source_source_id_key do nothing
    returning l.id, l.source, l.source_id, l.score, l.route
  ), logged as (
    insert into public.lead_events (lead_id, source, event, score, route)
    select i.id, i.source, 'found', i.score, i.route from inserted i
  )
  select i.id, i.source, i.source_id from inserted i;
$$;
revoke all on function public.create_leads(jsonb) from public, anon, authenticated;
grant execute on function public.create_leads(jsonb) to service_role;

-- Replace the owner's projects with the file's list in one step (scripts/load_projects.py).
-- p_rows: [{"id", "title", "link", "kinds", "stack", "built", "price_min_usd", ...}].
-- Returns the number of projects now stored.
create function public.replace_owner_projects(p_rows jsonb)
returns int language plpgsql security invoker set search_path = '' as $$
declare
  v_count int;
begin
  delete from public.owner_projects
   where id not in (select r.id from jsonb_to_recordset(p_rows) as r(id text));
  insert into public.owner_projects as o
    (id, title, link, kinds, stack, built, price_min_usd, price_max_usd,
     delivery_min_days, delivery_max_days, updated_at)
  select r.id, r.title, r.link, coalesce(r.kinds, '{}'), coalesce(r.stack, '{}'), r.built,
         r.price_min_usd, r.price_max_usd, r.delivery_min_days, r.delivery_max_days, now()
    from jsonb_to_recordset(p_rows) as r(
      id text, title text, link text, kinds text[], stack text[], built text,
      price_min_usd int, price_max_usd int, delivery_min_days int, delivery_max_days int)
  on conflict (id) do update set
    title = excluded.title, link = excluded.link, kinds = excluded.kinds, stack = excluded.stack,
    built = excluded.built, price_min_usd = excluded.price_min_usd, price_max_usd = excluded.price_max_usd,
    delivery_min_days = excluded.delivery_min_days, delivery_max_days = excluded.delivery_max_days,
    updated_at = now();
  select count(*) into v_count from public.owner_projects;
  return v_count;
end;
$$;
revoke all on function public.replace_owner_projects(jsonb) from public, anon, authenticated;
grant execute on function public.replace_owner_projects(jsonb) to service_role;

-- Drafts go to new leads at or above this score (Settings page).
insert into public.settings (key, value) values ('lead_draft_min_score', '60')
on conflict (key) do nothing;
