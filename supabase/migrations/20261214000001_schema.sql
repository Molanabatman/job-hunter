-- Job Hunter schema (SPEC.md section 5).
-- Every table has row-level security on and no policies: only the service role
-- (the secret key, used by the collector and the dashboard's server code) can
-- read or write. All times are UTC.

create table sources (
  id text primary key,                -- 'linkedin', 'indeed', 'hn', ...
  enabled boolean not null default true,
  interval_minutes int not null check (interval_minutes > 0),
  last_run_at timestamptz,
  last_ok_at timestamptz,
  last_count int,                     -- jobs fetched on the last good run
  fail_streak int not null default 0,
  last_error text                     -- error type and status only, never post data
);

create table runs (
  id bigint generated always as identity primary key,
  started_at timestamptz not null default now(),
  finished_at timestamptz,
  trigger text check (trigger in ('clock', 'backup', 'manual')),
  stats jsonb                         -- per source: fetched, new, matched, drafted, errors
);
create index runs_started_at_idx on runs (started_at desc);

create table seen (                   -- everything ever fetched, matched or not
  key text primary key,               -- '<source>:<source_id>' or 'fp:<fingerprint>'
  first_seen_at timestamptz not null default now()
);
create index seen_first_seen_at_idx on seen (first_seen_at);

create table jobs (                   -- only jobs that passed the filters
  id uuid primary key default gen_random_uuid(),
  source text not null references sources(id),
  source_id text not null,
  fingerprint text not null,          -- hash of company + title + place
  url text not null,
  apply_url text,                     -- the company's own link when known
  title text not null,
  company text,
  location text,
  country text,
  is_remote boolean not null default false,
  remote_scope text check (remote_scope in ('worldwide', 'region', 'unclear')),
  region_note text,
  employment_type text,
  min_years int,
  track text,
  tier int not null check (tier between 1 and 4),
  tags text[] not null default '{}',
  description text,
  posted_at timestamptz,
  first_seen_at timestamptz not null default now(),
  kind text not null check (kind in ('email', 'manual')),
  status text not null default 'new'
    check (status in ('new', 'sent', 'applied', 'skipped', 'replied')),
  status_at timestamptz,
  classified_by text,                 -- model name, or 'rules'
  unique (source, source_id)
);
create index jobs_status_tier_posted_idx on jobs (status, tier, posted_at desc);
create index jobs_fingerprint_idx on jobs (fingerprint);
create index jobs_first_seen_at_idx on jobs (first_seen_at desc);

create table drafts (
  id uuid primary key default gen_random_uuid(),
  job_id uuid not null unique references jobs(id) on delete cascade,
  to_email text not null,
  to_name text,
  subject text not null,
  body text not null,
  hook text,
  cv_file text not null,
  state text not null default 'ready'
    check (state in ('ready', 'sending', 'sent', 'failed', 'skipped')),
  edited boolean not null default false,
  error text,
  message_id text,
  claimed_at timestamptz,             -- when claim_send moved it to 'sending' (cap and gap)
  sent_at timestamptz,
  bounced_at timestamptz,
  created_at timestamptz not null default now()
);
create index drafts_state_created_idx on drafts (state, created_at desc);
create index drafts_sent_email_idx on drafts (lower(to_email)) where state in ('sending', 'sent');
create index drafts_claimed_at_idx on drafts (claimed_at desc) where state in ('sending', 'sent');

create table templates (
  track text primary key,
  label text not null,
  subject text not null,
  body text not null,
  cv_file text not null
);

create table blocklist (
  kind text not null check (kind in ('company', 'domain', 'email')),
  value text not null,
  primary key (kind, value)
);

create table ats_boards (
  ats text not null check (ats in ('greenhouse', 'lever', 'ashby')),
  slug text not null,
  company text,
  enabled boolean not null default true,
  last_polled_at timestamptz,
  fail_streak int not null default 0, -- a board that keeps failing (e.g. 404) gets disabled
  added_by text check (added_by in ('seed', 'auto')),
  primary key (ats, slug)
);
create index ats_boards_due_idx on ats_boards (last_polled_at asc nulls first) where enabled;

create table settings (key text primary key, value jsonb not null);

create table usage (                  -- AI requests per provider, Apify dollars
  day date not null,
  key text not null,
  amount numeric not null default 0,
  primary key (day, key)
);

create table login_attempts (ip text not null, at timestamptz not null default now());
create index login_attempts_ip_at_idx on login_attempts (ip, at desc);

-- Row-level security on, no policies.
alter table sources enable row level security;
alter table runs enable row level security;
alter table seen enable row level security;
alter table jobs enable row level security;
alter table drafts enable row level security;
alter table templates enable row level security;
alter table blocklist enable row level security;
alter table ats_boards enable row level security;
alter table settings enable row level security;
alter table usage enable row level security;
alter table login_attempts enable row level security;

-- Defence in depth: the public API roles get no table rights at all, now or later.
revoke all on all tables in schema public from anon, authenticated;
revoke all on all sequences in schema public from anon, authenticated;
alter default privileges for role postgres in schema public revoke all on tables from anon, authenticated;
alter default privileges for role postgres in schema public revoke all on sequences from anon, authenticated;
alter default privileges for role postgres in schema public revoke all on functions from anon, authenticated, public;
grant select, insert, update, delete on all tables in schema public to service_role;
grant usage, select on all sequences in schema public to service_role;

-- Default settings that hold nothing personal. Signature and sender name are
-- seeded from the private folder by scripts/seed_private.py.
insert into settings (key, value) values
  ('daily_cap', '15'),
  ('min_gap_seconds', '45'),
  ('sending_paused', 'false'),
  ('apify_monthly_cap_usd', '5'),
  ('llm_daily_quotas', '{}'),
  ('linkedin_apify_fallback', 'false')
on conflict (key) do nothing;
