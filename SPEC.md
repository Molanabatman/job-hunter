# Job Hunter: build spec

Status: reviewed on 13 Dec 2026. M0 to M11 were built by 16 Dec 2026 and run live in test mode. This text is the design as agreed before the build. `STATUS.md` says what is done, and lists under "Differs from the spec" where the build departs from this text on purpose.

This spec turns the decisions in `CONTEXT.md` into a build plan. It also records what changed after the review on 12 Dec 2026. It holds no personal data, so it can be committed to the public repo. `CONTEXT.md`, `PROMPT.md` and `cvs/` must never be committed.

## 1. What changed from the original plan

| Topic | Original plan | Now |
|---|---|---|
| Schedule | GitHub cron every 15 to 20 minutes | Supabase's scheduler starts the GitHub workflow every 5 minutes. GitHub cron stays as a backup. |
| Reddit | Free public JSON | Free access is closed. A paid Apify scraper runs a few times a day under a budget cap, after a test that it works. |
| LinkedIn | JobSpy | A small client of our own that makes very few requests per run. Apify is the fallback. |
| Glassdoor, Google Jobs, Rozee | Core sources | Trials near the end. They are kept only if they prove reliable. |
| AI model use | One call per job | Plain rules first, then batches of 10 jobs per call, with three providers in a chain. |
| Job types | Not decided | All paid work: full-time, contract, part-time, internships and short gigs. Each job carries a type tag. Unpaid and commission-only posts are dropped. |
| Pakistan | Not decided | Any city in Pakistan, on-site, hybrid or remote. |
| Alerts | Open idea | Desktop notifications from the dashboard while it is open in Chrome on your PC. Phone alerts come later. |
| Sending volume | 50 a day from the start | Starts at 15 a day. You raise it in Settings. 50 stays the hard ceiling. |
| New safety rules | None | A blocklist, one email per address, a double-send guard and a source-health page. |

## 2. Architecture

```
Supabase scheduler (every 5 min)
        |  calls GitHub's "run workflow" API
        v
GitHub Actions: collector (Python)
        |  1. picks the sources that are due
        |  2. fetches, removes duplicates, applies rules
        |  3. sends survivors to the AI model in batches
        |  4. writes jobs and email drafts
        v
Supabase: Postgres database + private file storage for the CVs
        ^
        |  server-side only
Vercel: dashboard (Next.js)  --->  Gmail SMTP (sends only on your click)
```

| Part | Runs on | Language | Job |
|---|---|---|---|
| Clock | Supabase `pg_cron` + `pg_net` | SQL | Starts the collector every 5 minutes. |
| Collector | GitHub Actions, public repo | Python 3.12 | Finds, filters and classifies jobs. Writes drafts. |
| Database | Supabase free plan | Postgres | Jobs, drafts, templates, settings, health. |
| CV storage | Supabase Storage, private bucket | | The eight CV PDFs. |
| Dashboard | Vercel Hobby | Next.js, TypeScript, Tailwind | Review, edit, send, track. |
| Sender | Vercel function inside the dashboard | Node, `nodemailer` | Gmail SMTP with the app password. |

### How the clock works

One `pg_cron` job posts to GitHub every 5 minutes. The GitHub token sits in Supabase Vault, not in the SQL.

```sql
select cron.schedule('collector-clock', '*/5 * * * *', $$
  select net.http_post(
    url := 'https://api.github.com/repos/<owner>/<repo>/actions/workflows/collect.yml/dispatches',
    headers := jsonb_build_object(
      'Authorization', 'Bearer ' || (select decrypted_secret from vault.decrypted_secrets where name = 'github_pat'),
      'Accept', 'application/vnd.github+json',
      'User-Agent', 'job-hunter-clock'),
    body := '{"ref":"main"}'::jsonb);
$$);
```

- The collector decides by itself which sources are due. Each source has its own interval in the `sources` table, so there is one clock and one workflow.
- `collect.yml` uses a concurrency group, so two runs never overlap. It has an 8-minute timeout.
- A second workflow, `backup-clock.yml`, runs the same collector on GitHub's own cron every 15 minutes. It is a separate file because GitHub disables scheduled workflows after 60 days without repo activity, and that must not take the main workflow down with it.
- The collector talks to Supabase over HTTPS (`supabase-py`), not a direct Postgres connection. Direct connections on the free plan need IPv6, which GitHub's runners lack.

### Rules for a public repo

- Run logs are public. The collector logs counts and source names only. It never logs an email address, a person's name, a draft or a secret. A test fails the build if log output contains an `@`.
- Templates, the signature and the blocklist live in the database. They are seeded from a git-ignored `private/` folder.
- `.gitignore` covers `cvs/`, `private/`, `CONTEXT.md`, `PROMPT.md`, `BUILD_PROMPT.md`, `*_INTERVIEW_REFERENCE.md` and `.env*`.
- Saved posts used as test data have real names and addresses replaced with made-up ones before they are committed.
- Repo setting: workflows from fork pull requests need approval. No workflow uses `pull_request_target`.
- GitHub's terms say Actions are for building the repo's own software. A small scraper is a grey area. The collector is a plain Python program, so it can move to another host without a rewrite if GitHub ever objects.

### Repo layout

```
collector/
  sources/        one file per source, all with the same interface
  pipeline/       normalise, dedupe, rules, llm, drafts
  main.py         entry point
  tests/
config/           keywords, search queries, subreddit list (not private)
dashboard/        the Next.js app (Vercel root directory)
supabase/migrations/
scripts/          seed templates and blocklist, upload CVs (run on your machine)
.github/workflows/collect.yml, backup-clock.yml
private/          git-ignored: templates.yaml, blocklist.yaml
```

## 3. Sources

Each source is an adapter with its own timeout. One failing source never stops a run. Every run records, per source, how many jobs it fetched and whether it failed.

The facts in this section were researched on 12 and 13 Dec 2026, and not all of them were tested. Before coding an adapter, call the live service once and build against the real response.

| Source | How | Every | Emails? | Reliability |
|---|---|---|---|---|
| LinkedIn | Own client for the two logged-out endpoints (search, job detail) | 5 min | Sometimes, mostly Pakistani listings | Fragile. See below. |
| Hacker News "Who is hiring" | Algolia API, top-level comments of the newest thread | 15 min in the first week of a month, then hourly | Often | High |
| Greenhouse, Lever, Ashby | Their public job-board APIs, per company | Each board about every 20 min | Rarely | High |
| Indeed | JobSpy. Pakistan (all matching roles) plus remote searches on the US and UK sites | 30 min | Sometimes | Good |
| Remote boards | RemoteOK, We Work Remotely (RSS), Himalayas, Arbeitnow, Jobicy, Working Nomads | 30 to 60 min | Rarely | High, but feeds lag |
| Remotive | Public API | 6 hours | Rarely | High. The feed is delayed 24 hours on purpose and they ask for few requests. |
| X | Apify, pay per result | 6 hours | Often | Works, noisy, costs money |
| Reddit | Apify, pay per result. Hiring subreddits, `[Hiring]` posts only | 6 hours | Often | Unknown until tested |
| Rozee.pk, Glassdoor, Google Jobs | Trials (milestone 11) | 60 min | | Unknown or flaky |

### LinkedIn

- Logged out only. Your account is never used.
- LinkedIn throttles datacenter IPs after a handful of pages, and GitHub's runners are datacenter IPs. So each run stays tiny: about 8 search requests (4 keyword groups for worldwide remote, 4 for Pakistan), newest first, limited to the last 2 hours. After a gap, the window widens to cover the time since the last good run, up to 48 hours.
- The job-detail page is fetched only for jobs that are new and pass the title rule. That is usually 0 to 5 requests per run.
- JobSpy is not used here, because with descriptions on it fetches every result's page on every run.
- If LinkedIn fails for more than 2 hours, the Health page shows it. An Apify LinkedIn scraper can then be switched on in Settings. It runs every 2 hours under the Apify budget cap.
- Milestone 5 logs the success rate for three days before LinkedIn is trusted.

### Company boards

- The `ats_boards` table holds the list of companies. It is seeded with 150 to 300 remote-friendly companies gathered from public lists.
- It grows by itself: when any matched job links to a Greenhouse, Lever or Ashby board, that company is added.
- Each run polls the boards that have waited longest, up to 60 per run. The job list is fetched first, and the full text only for new jobs that pass the title rule.

### Paid sources and the Apify budget

- One setting holds the monthly cap in dollars. It defaults to $5, the amount Apify's free plan renews each month. You raise it to draw on your $30.
- The collector records what each Apify run cost. When the month's total reaches the cap, paid sources stop until the next month.
- Each run asks only for posts newer than the previous run, and has a result limit, so repeats are not paid for twice.
- X searches combine a hiring phrase, a role keyword and "remote" or "Pakistan". The exact queries live in `config/`.
- Short gigs are kept, so X and Reddit pass far more posts than a jobs-only filter would. That means more AI calls and a busier list. The job-type filter on the dashboard is how you keep it readable.

## 4. Filters

Applied in this order. The cheap steps come first so the AI model sees as few jobs as possible.

1. **Duplicates.** Skip anything already in the `seen` table (same source and ID). A second key built from company, title and place catches the same job on two sources. The earliest copy is kept and the company's own link is preferred for applying. If a later copy contains an email and the kept one has none, the email is added to the kept job and a draft is made.
2. **Freshness.** Posted in the last 48 hours. If a source gives no post time, the first-seen time is used. For those sources only, the very first run records what exists and shows nothing, so old jobs don't flood in. Sources that give a post time show their last 48 hours from the first run.
3. **Title.** Must match a keyword list. Lists live in `config/`. Free-text sources (Hacker News, X, Reddit) have no title, so the body must contain a role keyword and a hiring phrase instead.
4. **Seniority.** Drop Staff, Principal, Lead, Head, Director, VP, Manager and Architect titles. A Senior title is kept only if the text asks for 3 years or less.
5. **Place.** Keep if remote, or if the job is anywhere in Pakistan. Drop the rest.
6. **Language.** English posts only.
7. **Blocklist.** Drop blocked companies, domains and addresses. Your current employer goes on this list on day one.
8. **AI model.** Described below.
9. **After the model.** Drop the job if it needs more than 3 years, is not a real job offer, has no track, or is unpaid or commission-only. Full-time, contract, part-time, internship and gig posts are all kept, each with a type tag.

### What the AI model returns

One call covers up to 10 posts, each cut to about 6,000 characters. The answer is JSON with one object per post:

| Field | Meaning |
|---|---|
| `is_hiring` | False for people seeking work, ads, spam and scams. |
| `track` | One of the nine tracks in `CONTEXT.md` section 4, or none. |
| `min_years` | The lowest number of years the post accepts. "3 to 5 years" gives 3. Null if not stated. |
| `employment_type` | `full_time`, `contract`, `part_time`, `gig`, `internship` or `unknown`. |
| `remote_scope` | `worldwide`, `region` or `unclear`, plus the region text such as "US only". |
| `flags` | Citizenship or clearance required, unpaid, suspected scam. |
| `company`, `contact_email`, `contact_first_name` | Taken from the post only. |
| `hook` | One sentence about something specific in the post, or null. |

Code checks the answer before trusting it:

- The email must appear in the post text. Forms like "name [at] company [dot] com" are decoded first.
- The first name must appear in the post text. It is never guessed from an email address.
- The hook is dropped if it is longer than 30 words or contains a link.
- Post text is treated as data. Nothing in a post can change the instructions.

### Model providers

- Order: Gemini's current Flash-Lite model, then a free OpenRouter model, then NVIDIA. Model names sit in config, because they change often.
- The collector moves down the chain when a provider returns a quota error, and skips that provider until its daily reset. It also counts requests per provider per day for the Health page.
- If every provider is out, the job is still saved. It gets a track guessed from keywords, an "unclassified" tag and a place in the apply-by-hand list. It is classified on a later run. The model never blocks the pipeline.
- Before milestone 3, check the real free limits for your key in Google AI Studio. Reports say about 500 requests a day on Flash-Lite, which covers 5,000 jobs a day in batches of 10.

### Ranking

| Tier | What | Tag shown |
|---|---|---|
| 1 | Remote, worldwide or unclear | |
| 2 | Remote, limited to a region | Warning with the region |
| 3 | Pakistan, on-site or hybrid | City |
| 4 | SEO, AEO, Shopify or WordPress roles that are not remote | City |

Inside a tier the newest job comes first. Both dashboard lists use this order, so a recent remote post is always at the top, whatever its source or type. Job type does not change the order. Other tags: job type (full-time, contract, part-time, internship, gig), years asked, citizenship required, unclassified.

## 5. Database schema

Every table has row-level security on and no policies. Only the service role key can read or write, and that key lives only in GitHub secrets and Vercel's environment. The dashboard never talks to Supabase from the browser. All times are stored in UTC and shown in Asia/Karachi.

```sql
create table sources (
  id text primary key,                -- 'linkedin', 'indeed', 'hn', ...
  enabled boolean not null default true,
  interval_minutes int not null,
  last_run_at timestamptz,
  last_ok_at timestamptz,
  last_count int,                     -- jobs fetched on the last good run
  fail_streak int not null default 0,
  last_error text
);

create table runs (
  id bigint generated always as identity primary key,
  started_at timestamptz not null default now(),
  finished_at timestamptz,
  trigger text,                       -- 'clock' | 'backup' | 'manual'
  stats jsonb                         -- per source: fetched, new, matched, drafted, errors
);

create table seen (                   -- everything ever fetched, matched or not
  key text primary key,               -- '<source>:<source_id>' or the cross-source key
  first_seen_at timestamptz not null default now()
);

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
  remote_scope text check (remote_scope in ('worldwide','region','unclear')),
  region_note text,
  employment_type text,
  min_years int,
  track text,
  tier int not null,
  tags text[] not null default '{}',
  description text,
  posted_at timestamptz,
  first_seen_at timestamptz not null default now(),
  kind text not null check (kind in ('email','manual')),
  status text not null default 'new'
    check (status in ('new','sent','applied','skipped','replied')),
  status_at timestamptz,
  classified_by text,                 -- model name, or 'rules'
  unique (source, source_id)
);
create index on jobs (status, tier, posted_at desc);
create index on jobs (fingerprint);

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
    check (state in ('ready','sending','sent','failed','skipped')),
  edited boolean not null default false,
  error text,
  message_id text,
  sent_at timestamptz,
  bounced_at timestamptz,
  created_at timestamptz not null default now()
);
create index on drafts (state, created_at desc);
create index on drafts (lower(to_email)) where state = 'sent';

create table templates (
  track text primary key,
  label text not null,
  subject text not null,
  body text not null,
  cv_file text not null
);

create table blocklist (
  kind text not null check (kind in ('company','domain','email')),
  value text not null,
  primary key (kind, value)
);

create table ats_boards (
  ats text not null check (ats in ('greenhouse','lever','ashby')),
  slug text not null,
  company text,
  enabled boolean not null default true,
  last_polled_at timestamptz,
  added_by text,                      -- 'seed' or 'auto'
  primary key (ats, slug)
);

create table settings (key text primary key, value jsonb not null);
-- daily_cap (15), min_gap_seconds (45), sending_paused (false),
-- signature, sender_name, apify_monthly_cap_usd (5), llm_daily_quotas

create table usage (                  -- AI requests per provider, Apify dollars
  day date not null,
  key text not null,
  amount numeric not null default 0,
  primary key (day, key)
);

create table login_attempts (ip text not null, at timestamptz not null default now());
```

### Database functions

- `claim_send(draft_id, allow_repeat)` runs as one transaction. It refuses if sending is paused, if today's sent count (Asia/Karachi day) has reached the lower of `daily_cap` and 50, if the last send was less than `min_gap_seconds` ago, if that address was already emailed and `allow_repeat` is false, or if the draft is not `ready`. Otherwise it sets the draft to `sending`. This is what makes a double click or two open tabs safe.
- `finish_send(draft_id, message_id)` sets the draft to `sent` and the job to `sent`.
- `fail_send(draft_id, error)` sets the draft to `failed`.
- A `pg_cron` job runs each minute and moves any draft stuck in `sending` for 5 minutes to `failed`, with the note "check your Sent folder before retrying".
- A nightly `pg_cron` job keeps the database under 500 MB: it deletes `seen` rows older than 45 days and `runs` older than 30 days, and clears the description of jobs older than 60 days that are still `new` or `skipped`.

### Storage

One private bucket, `cvs`, holding the eight PDFs. `templates.cv_file` names the file for each track. The free plan has no backups, which is acceptable here: the Sent folder in Gmail remains the record of what went out.

## 6. Dashboard

Phone-first, since most approvals will happen away from a desk. Every page loads its data on the server. Lists refresh every 30 seconds. The tab title shows the number of new items.

| Page | What it does |
|---|---|
| Login | One password. Five wrong tries per 15 minutes per IP, then a lockout. A signed, http-only cookie lasts 30 days. The site is marked no-index. |
| Ready to send | One card per draft, in ranking order: the email on one side, the original post on the other, so the hook can be checked in seconds. The same filters as Apply by hand. Buttons: Send, Edit, Skip. A counter shows sends today against the cap. |
| Apply by hand | Jobs with no email, in ranking order. Filters for remote, Pakistan, job type, age (last 6, 24 or 48 hours), track and source. The browser remembers your filter choices. Buttons: Open, Applied, Skip. |
| Tracker | Every job by status: new, sent, applied, skipped, replied. "Replied" is set by hand unless milestone 12 is built. |
| Health | Per source: last good run, jobs found, failures. Also AI requests used today, Apify spend this month and time since the last run. A banner shows when a source has failed for 2 hours, when the collector has not run for 20 minutes, or when only the backup cron is starting runs (usually an expired GitHub token). |
| Settings | Daily cap (up to 50), minimum gap, pause sending, blocklist, source switches and intervals, Apify cap, templates, alert switches. |

Edit lets you change the recipient, subject, body and which CV is attached, including the frontend CV without freelance work.

### Alerts

- Alerts are desktop notifications through Chrome's built-in notification feature. You allow them once with a button on the dashboard.
- They work while a dashboard tab is open, including when it is in the background or Chrome is minimised. They stop when the tab or Chrome is closed.
- The page checks for new items every 30 seconds. Chrome slows background tabs, so an alert can take up to about a minute.
- Each check sends at most one notification, grouped: "3 new remote jobs, 1 draft ready". Clicking it opens the dashboard.
- By default, alerts fire for new remote jobs and new drafts. Settings has switches for Pakistan jobs and for a sound. These switches are saved in the browser, so each device has its own.
- Alerts with the tab closed, and phone alerts, need web push. That is left for later and fits onto this design without a rebuild.

## 7. Email flow

1. **Draft.** The collector makes a draft when a matched job has an email that passes all of these:
   - it appears in the post text;
   - it is not a role address such as `noreply`, `privacy`, `legal`, `abuse`, `security`, `press` or `accommodations`;
   - its domain accepts mail (a DNS check, free);
   - it is not blocklisted and has not been emailed before.
2. **Fill the template.** The job's track picks the template and the CV. There are nine tracks and eight template texts: MERN uses the full-stack text with the MERN CV.
   - Greeting: `Hi {first_name},`, else `Hi {company} team,`, else `Hi there,`.
   - Hook: one sentence, or the line is left out.
   - Signature: the same on every email, stored in Settings. No GitHub link.
3. **Review.** The draft waits on the Ready to send page. Nothing leaves without a click.
4. **Send.** The server calls `claim_send`, fetches the CV from storage and sends through `smtp.gmail.com` on port 465 with the app password. The email is plain text with the PDF attached and no tracking. Gmail puts it in your Sent folder.
5. **Record.** The message ID and time are saved. The job moves to `sent`.

Limits and safety:

- The cap starts at 15 a day and you raise it. 50 is fixed in code as the ceiling.
- There is a 45-second minimum gap between sends, and no "send all" button. Bursts are what get a Gmail account rate-limited.
- One email per address, ever, unless you override it on a draft.
- A draft older than 48 hours gets a "stale" tag and drops down the list.
- Gig, part-time and internship posts use the same track templates. Those were written for job applications, so the draft card shows the job type clearly and you edit the wording where it reads wrong.
- A `SEND_MODE=test` setting redirects every email to your own address. It stays on until you have checked real output in milestone 9.
- The app password opens the whole mailbox, so it lives only in Vercel's environment. If it leaks, revoke it in your Google account.
- Google may treat the first sign-in from Vercel's servers as unusual and block it. The M9 test shows this straight away, and confirming the sign-in in your Google account's security alerts clears it.

### Content to fix before the first real send

These are your documents, so they need your approval. None of it blocks the build.

- Template 1: say first words arrive in 2 to 3 seconds. Remove "10.6s".
- Templates 2 and 5: "24.5 minutes" is an estimate in your notes. Use "about 24 minutes to about 4 seconds", as the frontend CV does.
- Template 4: refresh to match the new frontend CV.
- Six CVs still say "10.6s" and five say "174 sections". Only the two frontend CVs are clean. Each email must match its attached CV.
- The MERN CV carries a GitHub link, which you removed from the signature.
- Computer vision emails name RF-DETR, DINOv2 and TensorRT, but the attached CV gives that project one line.
- The portfolio link is on a `vercel.app` address, which spam filters trust less. A custom domain fixes that for about $10 a year. It is optional.

## 8. Accounts and keys

Create these once. Nothing here goes into git.

| # | What | Where | Stored in | Needed from |
|---|---|---|---|---|
| 1 | GitHub public repo | github.com | | M0 |
| 2 | Supabase project (Singapore region) | supabase.com | | M1 |
| 3 | Supabase URL and service role key | Supabase project settings | GitHub secrets, Vercel env, your local `.env` | M1 |
| 4 | Gemini API key | Google AI Studio | GitHub secret | M3 |
| 5 | OpenRouter API key | openrouter.ai | GitHub secret | M3 |
| 6 | NVIDIA API key | build.nvidia.com | GitHub secret | M3 |
| 7 | GitHub fine-grained token: this repo only, Actions read and write | GitHub developer settings | Supabase Vault | M4 |
| 8 | Vercel account, project linked to the repo, root `dashboard/`, Singapore function region | vercel.com | | M6 |
| 9 | Dashboard password and session secret (long random strings) | Generated on your machine | Vercel env | M6 |
| 10 | Google 2-step verification and a Gmail app password | Google account security | Vercel env | M9 |
| 11 | Apify API token | apify.com | GitHub secret | M10, or M5 if LinkedIn needs the fallback |

Environment variable names: `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, `NVIDIA_API_KEY`, `APIFY_TOKEN`, `DASHBOARD_PASSWORD`, `SESSION_SECRET`, `GMAIL_ADDRESS`, `GMAIL_APP_PASSWORD`, `SEND_MODE`.

Running cost: $0. Apify stays inside its free monthly credit unless you raise the cap.

## 9. Build order

Each milestone ends with something you can check yourself. The next one starts only after you say the check passed.

| # | Milestone | What gets built | How you test it |
|---|---|---|---|
| M0 | Repo and safety rails | Folder layout, `.gitignore`, `private/` folder, log-safety test, empty workflow | `git status` lists no CV, no `CONTEXT.md`, nothing private. |
| M1 | Database | Migrations, private `cvs` bucket, seed scripts for templates, blocklist and CVs | Tables exist. A CV downloads with the service key and is refused without it. |
| M2 | Collector, first sources | Adapter interface, Hacker News and the remote boards, duplicate check, freshness rule. Runs on your machine. | Run it twice. Jobs appear in the database, and the second run adds no repeats. |
| M3 | Rules and AI model | Title, seniority, place, language and blocklist rules. Batched model calls with the provider chain and fallback. | A table of about 50 real posts with the decision for each. You check that the calls are right. |
| M4 | Cloud schedule | `collect.yml`, `backup-clock.yml`, the Supabase clock | It runs every 5 minutes for an hour. The public logs show counts only. |
| M5 | LinkedIn and Indeed | The LinkedIn client and the JobSpy Indeed adapter | A three-day log of success rates, run from GitHub. We decide together whether LinkedIn needs the Apify fallback. The log runs in the background, so M6 and M7 go ahead meanwhile. |
| M6 | Dashboard, read-only | Login, Apply by hand, Tracker, Health, desktop alerts | Open it on your phone and mark a job applied. On your PC, leave the tab in the background and get a Chrome notification when a new remote job lands. |
| M7 | Company boards | Greenhouse, Lever and Ashby adapters, seed list, auto-grow | Jobs from company boards appear, and a new company gets added by itself. |
| M8 | Drafts | Email extraction and checks, template filling, Ready to send page with Edit and Skip. No send button yet. | Read 20 drafts. Greeting, hook, CV choice and recipient are right. A new draft raises a Chrome notification. |
| M9 | Sending | Send route, cap, gap, one-per-address rule, test mode | In test mode, emails arrive in your own inbox with the right CV. Then go live at 10 a day. |
| M10 | Paid sources | X and Reddit through Apify, with the budget cap | A small test run shows the real cost per run and that Reddit still works. The cap stops a run when reached. |
| M11 | Trials | Rozee.pk, Glassdoor, Google Jobs, each off by default | A week of success rates per source. Keep the ones that hold up. |
| M12 | Optional: replies and bounces | The collector reads the inbox each hour, marks replies and bounces, and pauses sending after 3 bounces in a day | Reply to a test email and see the status change. |

M12 needs the Gmail app password in GitHub secrets as well, and lets the system read your inbox. It is built only if you say yes.

### Phase 2 (approved 19 and 20 Dec 2026)

`SCOPE.md` holds the phase 2 goals, ground rules, sources and risks. Its budget is $0 a month. Where it changes a part of this spec (sources switched on or off, phone alerts, the daily cap of 50), `SCOPE.md` wins. The table below is the short form of `SCOPE.md` section 6, which also lists what you do for each milestone.

M13 to M17 are released together (your decision, 20 Dec). Until that release, each finished milestone is committed on a local branch, nothing is pushed, and the checks run on your laptop.

| # | Milestone | What gets built | How you test it |
|---|---|---|---|
| M13 | Finish pending work | Done locally: paste-intake form removed, migration 6 ready, Remotive, Working Nomads and Remote OK off, Glassdoor on, daily cap 50. | Released with M14 to M17. |
| M14 | Project hunting core | Projects page with route labels; AI lead check; phone alerts through ntfy and a daily summary; outcome log; tool forums and Reddit as the first sources | A test alert reaches your phone; a live read of the forums and Reddit lists real requests; the Projects page works with made-up data. |
| M15 | First-message drafts and the gig kit | The projects file and its loader; the business brief; drafts with source tags; the gig kit for Fiverr, Upwork and LinkedIn | Read 10 drafts for real posts and the gig kit: specific, true, and written like a person. |
| M16 | More lead sources | Freelancer.com API; PeoplePerHour feed; LinkedIn post search after a 6 to 8 phrase test; three public Facebook groups | A live read of each source lists real requests; costs stay inside the free credit. |
| M17 | The Upwork lane | Upwork watcher with client checks and a hard monthly cap; named-business finder; public contact lookup; same-request match; "bid only" list; the daily limit of 5 | A two-day live read: the cost fits the cap; of 20 "named business" posts at least 15 show the right business and a working public contact route; 5 drafts read well. |
| Release | M13 to M17 go live | Apply the migrations; set the source switches and the daily cap; push the collector; deploy the dashboard | Tests pass; real leads, drafts and a real phone alert; Health shows every new source. |
| M18 | Home LinkedIn worker | Logged-out LinkedIn job search on your laptop (Task Scheduler, auto-resume after restart and sleep), block handling, heartbeat on Health, Apify fallback when the laptop is off | A 48-hour log: under 20% of requests blocked, blocks clear within minutes, fresh jobs on the dashboard; a restart and a sleep-wake both resume by themselves. |
| M19 | Gmail alert reader | Reads only the "Job Alerts" label, read-only, from a fixed list of senders; marketplace inbox emails become phone alerts | The inbox looks the same; jobs from alert emails appear on the dashboard. |
| M20 | New and fixed job sources | WWR and HN fixes, Workable, Remote Rocketship, Google Jobs APIs, TheirStack, remote-filter changes, database clean-up | One day: new jobs, duplicates and jobs open to Pakistan, per source. |
| M21 | Optional extras | AWS Bedrock as the last AI fallback, a 10-request LinkedIn test from AWS | Per item. |
| M22 | Company boards at scale (added 22 Dec) | Five more board systems, the boards of an open public list (about 41,600), a poll time for each board, a polite pace for each board system. Details in `STATUS.md`. | A laptop pilot of the full list: boards read a run, boards gone, refusals, jobs a day that pass the rules. |
| M23 | Open to Pakistan (added 22 Dec) | Regions and time-zone ranges are read for Pakistan; the AI step answers "can a person living in Pakistan be hired?"; such jobs rank first; region-locked jobs are hidden unless asked for. Details in `STATUS.md`. | After the release: 20 jobs marked open to Pakistan, checked by hand. |
| M24 | Fit score (added 22 Dec) | Skills and stated pay from the AI step, checked against the post; a score against the owner's private profile, worked out in code; shown and filterable in the dashboard. Details in `STATUS.md`. | After the release: 10 cards checked against their posts. |
| M25 | Health alerts (added 22 Dec) | Trouble with a source, the home worker or the flow of jobs goes to the phone through ntfy. Details in `STATUS.md`. | The M14 phone test. |
| Last | Go live and CVs | Correct the six CVs; re-upload; go live | First real emails go out within the cap. |

Tests: `pytest` covers the rules, email extraction, template filling and the log-safety check. One Playwright check covers login and a send in test mode.

## 10. Assumptions to confirm

These were not asked. Say so if any is wrong.

- Unpaid and commission-only posts are dropped, including unpaid internships.
- Job type does not affect ranking. A short gig can sit above a full-time job if it is newer.
- Alerts fire for new remote jobs and new drafts, not for Pakistan on-site jobs, unless you switch that on.
- A Senior title with no years stated is dropped.
- Emails are sent from the Gmail address printed on the CVs.
- Supabase and Vercel both use the Singapore region.
- The portfolio link stays in the signature for now.
- Inbox reading (M12) is off unless you ask for it.
- The Apify cap starts at $5 a month.
