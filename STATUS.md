# Status

Last updated: 16 Dec 2026. The source counts below are from the original 07:41 UTC snapshot.

## Start here (handover)

M0 to M11 are built and the system is live in test mode. No email has ever been sent by it, not even a test. The owner asked for speed, so later milestones were built before earlier checks were confirmed: **no milestone check has been confirmed by the owner yet.** What is left is mostly the owner's decisions, then the M9 send test.

| Part | State now |
|---|---|
| Clock | Supabase starts `collect.yml` every 5 minutes. The last 99 runs listed all succeeded. `backup-clock.yml` works too. |
| Database | Supabase, Singapore. Migrations 1 to 5 applied. The owner approved the wording and all **9 templates** are loaded. There were 0 drafts immediately after seeding. |
| Dashboard | Live on Vercel (Hobby plan, Singapore). The URL is in the private `CONTEXT.md`. Dashboard releases use the direct upload in README, "Deploy the dashboard". |
| Email | `SEND_MODE=test`. Gmail accepted the app password from the owner's PC; not yet tried from Vercel's servers. |
| Off for now | X, Reddit, Glassdoor (source switches) and the LinkedIn Apify fallback (Settings switch). |
| Live settings | Daily cap 40, gap 58 seconds, Apify cap $5. The cap and gap were changed on the Settings page (the defaults are 15 and 45). Leave them alone. |

### Next steps, in order

1. **M8 check.** The owner reads 20 drafts as they arrive. Only newly processed jobs generate drafts. Hacker News, X and Reddit often hold application emails, and X and Reddit are off.
2. **Owner: fix six CVs before go-live.** All but the two frontend CVs still say "10.6s", five say "174 sections" and five say "24.5 minutes" (checked in the PDFs on 16 Dec). The corrected templates say otherwise, and each email must match its CV (SPEC section 7). Then run `scripts/upload_cvs.py`.
3. **M9 check.** Send a test-mode email from the live site (README, "Browser check"). It must arrive in the owner's own inbox with the right CV.
4. **Go live**, only when the owner says "go live". Set `SEND_MODE` to `live` in Vercel and deploy again.
5. **M5 decision.** The three-day log completes on 17 Dec, about 15:20 UTC.

### Decisions waiting for the owner

- **LinkedIn fallback:** the owner chose a two-hour interval. The corrected one-pass retest billed $0.00625 for 24 jobs, or a projected $2.25 per 30 days at that sample rate. Two results passed the local screen as Pakistan matches. The recurring switch is off.
- **Rozee.pk and Google Jobs:** drop both? Each blocks automated requests (problem notes below). Recommended.
- **M12** (reading the inbox for replies and bounces): build it or not?
- **Daily cap at go-live:** it is set to 40. The spec starts at 15 and M9 says 10, because bursts can get a Gmail account limited.
- **X, Reddit and Glassdoor:** when to switch each on.
- The list under "Differs from the spec".

### Security follow-ups for the owner

- The Vault secret `github_pat` holds the GitHub CLI's login token, which can do far more than needed. Replace it with a fine-grained token (this repo, Actions: read and write).
- Revoke the Supabase access token once no agent needs it, and rotate the other keys as planned.

### Approvals do not carry over

- The approved 16 Dec LinkedIn cost check and corrected retest each covered one pass and both have been used. Review the expected cost before any further paid test. X has never completed a run and is capped at $0.03 a run.
- New template wording, new sources and "go live" all need the owner's own words.

### Not tested yet

- A real email send, from Vercel or anywhere else.
- X after its fix (`since_time` is now sent as text, matching the scraper's schema).
- The dashboard on a real phone, and a Chrome notification for a real job. Both were checked in an automated browser or with made-up data only.

## Milestones

| # | Built | Owner's check |
|---|---|---|
| M0 Repo and safety rails | Yes. CI green. | Waiting |
| M1 Database | Yes. `scripts/check_m1.py`: 21 of 21. Templates wait for approval. | Waiting |
| M2 First sources | Yes. The second live run added no repeats. | Waiting |
| M3 Rules and AI model | Yes. Report of 50 real posts in `private/m3_report.md`. | Waiting |
| M4 Cloud schedule | Yes, running since 14 Dec, 15:20 UTC. | Waiting |
| M5 LinkedIn and Indeed | Yes. Three-day log running. | Decision after 17 Dec |
| M6 Dashboard | Yes, live with real data. | Waiting |
| M7 Company boards | Yes. 228 seeded boards (101 Greenhouse, 22 Lever, 105 Ashby), 7 added by itself. | Waiting |
| M8 Drafts | Yes, tested. Nine approved templates loaded. | Waiting for drafts |
| M9 Sending | Yes. The fixture browser check passes. | Waiting for a live test-mode draft |
| M10 Paid sources | Yes. First paid test on 14 Dec: Reddit works ($0.0006 a pass, 38 hiring posts, none kept), the LinkedIn fallback works ($0.0085 a pass, 24 jobs, 8 kept), X was refused (HTTP 400, nothing charged) and then fixed. | Waiting |
| M11 Trials | Glassdoor built, off. Rozee.pk and Google Jobs blocked. The week of success rates starts when Glassdoor is switched on. | Waiting |
| M12 Replies and bounces | No. Only if the owner says yes. | |

## Sources, 14 to 16 Dec

From `python scripts/source_report.py --days 3` (about 40 hours of cloud runs). "Saved" is jobs written to the database.

| Source | Good runs | Saved | Note |
|---|---|---|---|
| indeed | 81 of 81 | 162 | The best source so far. |
| linkedin | 11 of 484 | 56 | All or nothing: a refused run (429) gets nothing. 0 of 92 runs worked on 16 Dec. |
| himalayas | 83 of 83 | 44 | Busy feed, many non-tech jobs. |
| jobicy | 43 of 43 | 27 | Legacy endpoint still works; a newer one exists. |
| ats | 486 of 486 | 14 | Greenhouse needs 1 more request per new matching job. |
| wwr | 83 of 83 | 12 | All-jobs feed plus the full-stack feed. |
| arbeitnow | 43 of 43 | 5 | Mostly on-site in Germany. |
| hn | 43 of 43 | 3 | Mid-month; busiest in the first week of a month. |
| workingnomads | 43 of 43 | 1 | Only a small sponsored slice of the board. |
| remoteok | 83 of 83 | 0 | Feed lags about a day; most posts say "US Only". |
| remotive | 8 of 8 | 0 | 12 jobs, delayed 24 hours on purpose. |
| linkedin_apify | 1 of 1 | 8 | The paid test. |
| reddit | 1 of 1 | 0 | The paid test. |
| x | 0 of 1 | 0 | The paid test, before the fix. |

## Differs from the spec

Each of these is deliberate. Do not "correct" the code back to the spec. The owner has agreed to the first; the rest wait for an answer.

- **Vercel is not linked to the repo.** The Vercel account is connected to a different GitHub account, so deploys are by direct upload (agreed 16 Dec).
- **Jobs feed (agreed 16 Dec).** Apply by hand defaults to Remote, with 24/48-hour windows, Remote + Pakistan for the combined list, and Pakistan only for the last 48 hours. Jobs likely open to a Pakistan applicant come first, followed by unclear eligibility and region-restricted remote jobs, newest first within each group. Page links preserve filters and use the last job as the boundary. Filters include every employment type by default, and the common stored spellings share a filter. Migration 5 is applied.
- The collector uses its own small `httpx` client for Supabase's HTTPS APIs, not `supabase-py`.
- Supabase is retiring the legacy `service_role` key at the end of 2026: the new secret key (`sb_secret_...`) is used under the same env name, `SUPABASE_SERVICE_ROLE_KEY`.
- A local-only `SUPABASE_DB_URL` (session pooler) in `.env` applies migrations.
- The provider chain has a second Gemini model: Gemini, Gemini backup, OpenRouter, NVIDIA.
- The AI model also returns the role title. It is used only for free-text posts, which have none.
- Small schema additions: `drafts.claimed_at`, `ats_boards.fail_streak`.

## Problem notes

### Rozee.pk blocks automated requests

- **Spec:** Rozee.pk is a trial source in M11 (60 min, off by default).
- **What happened (14 Dec, 5 requests, 3 s apart):** every path, robots.txt included, answered 403 with a Cloudflare managed challenge (`cf-mitigated: challenge`, a "Just a moment..." page that needs a browser running JavaScript). No official API or feed exists.
- **Tried:** robots.txt, the home page, one search page and one feed path, with curl and with the collector's client. Stopped there, on purpose.
- **Options:**
  1. Drop Rozee and cover Pakistan through Indeed and LinkedIn. Recommended: it costs nothing.
  2. A paid Apify Rozee scraper under the Apify cap. It gets past the block on Apify's side, which may break Rozee's terms.
  3. Ask Rozee for partner or feed access.

### Google Jobs needs a browser

- **Spec:** Google Jobs is a trial source in M11.
- **What happened (14 Dec):** two JobSpy searches (Pakistan, remote) both returned 0 rows with "no job data returned". The raw page (status 200, 95 KB) is Google's JavaScript check (a `<noscript>` refresh to `/httpservice/retry/enablejs`), with no job data.
- **Tried:** the two searches and a look at the raw page. A plain HTTP client cannot pass it.
- **Options:**
  1. Drop Google Jobs. Recommended: a trial that always fails adds nothing.
  2. A paid Apify Google Jobs scraper under the Apify cap (not checked).

### LinkedIn refuses GitHub's servers

- **Spec:** our own logged-out client runs every 5 minutes. M5 logs three days before LinkedIn is trusted, with Apify as the fallback.
- **What happened (14 to 16 Dec):** 473 of 484 runs were refused with 429 and got nothing. The 11 good runs fetched 539 jobs and saved 56, all with a description.
- **Paid fallback check (16 Dec):** Apify ignored the remote and newest-first parameters on all four remote search URLs. The old adapter treated every result in that batch as remote. The fix uses remote-related search terms for discovery, verifies the work arrangement from each listing, and marks earlier inferred labels as unclear in migration 5. Previously saved Apify IDs are excluded from paid requests. The corrected live retest returned 24 results, with one carrying explicit remote-work evidence.
- **Tried:** nothing to get around it, on purpose: the rule is to stop on a 429.
- **Options:**
  1. Switch on the Apify fallback in Settings: every 2 hours, about $3 a month. Recommended.
  2. Keep only the free client, and accept a good run a few times a day at best.

## Choices made

### Repo and CI

- **Commit guard.** Git hooks in `.githooks/` run `scripts/check_public.py` on every commit, commit message and push. It blocks private paths, email addresses (except example domains), Pakistani phone numbers and every term in the git-ignored `private/forbidden_terms.txt`. CI runs the same check without the private list.
- **Log safety, two layers.** In-process: `collector/log.py` withholds any log line with an at-sign, hides exception messages and quiets HTTP libraries; the run fails if anything was withheld. In CI: collector output is piped through `collector/log_guard.py`, which does the same and fails the step.
- **Extra workflow.** `tests.yml` runs the public-repo check, `pytest`, the database tests and the dashboard's lint, type check and build on each push to main. Not triggered by pull requests.
- **Workflow input.** `collect.yml` takes a `trigger` input (`manual` or `clock`). The Supabase clock sends `trigger=clock`.
- **Repo settings.** Workflows from outside contributors' pull requests need approval; the default workflow token is read-only.
- **Action pinning.** Actions are pinned to commit SHAs. Checkout does not keep the token.
- **Python.** Local venv on 3.13; CI uses 3.12.
- **No `.env.example`.** The spec ignores `.env*`; a local `.env` with empty names exists.

### Database and clock

- **Supabase project.** Created through the Management API with the owner's access token: `job-hunter`, Singapore. The database password was generated locally and is kept only in `.env`. `scripts/seed_boards.py` loads `config/ats_seed.yaml` into `ats_boards` (keeps existing rows).
- **Supabase client.** The collector uses a thin `httpx` client for the REST and Storage APIs (`collector/db.py`) instead of `supabase-py`: fewer dependencies, full control over what errors can contain. Still HTTPS only, as the spec requires.
- **Schema additions.** `drafts.claimed_at` (so the cap and gap count sends still in flight) and `ats_boards.fail_streak` (to switch off boards that keep failing, e.g. EU-hosted boards that 404). The public API roles have no table or function rights at all.
- **Database tests.** `supabase/tests` runs the functions on PGlite (Postgres in Node). Migration 3 (pg_cron, storage) needs real Supabase.
- **Clock.** The repo name for the clock lives in the `settings` row `github_repo` (set by `scripts/setup_clock.py`), not in the SQL. The cron job sends nothing until both that row and the Vault secret `github_pat` exist. `clock_status()` returns the last cron runs and GitHub's status codes for the Health page.
- **Backup clock.** Runs at minutes 7, 22, 37 and 52. It skips every step while the `SUPABASE_URL` secret is missing, so it does not fail (and email) every 15 minutes before setup. Secrets go only to the collect step.
- **Post time.** A job saved without a post time gets its first-seen time, and a future date is cut to now, so "newest first" sorts correctly in the database.
- **`tzdata`** is a collector dependency (Windows has no time-zone database).

### Sources

- **Sources.** A source can start switched off (`default_enabled = False` on the class: trials and paid sources); once its row exists, the Settings switch wins, and `--only` still runs it for a test. Remotive and Working Nomads stay on (one request a run). Each source module lists its classes in `SOURCES`; `registry.py` finds them, so adding a source touches no shared file. Board clients do the same with `CLIENT`. Parsers raise on an unexpected payload, so a broken API shows as a failed run, not as zero jobs.
- **Setting gate.** A source can name a boolean setting (`requires_setting`); it runs only while that setting is true. The LinkedIn Apify fallback uses `linkedin_apify_fallback`.
- **LinkedIn.** Searches use LinkedIn's OR syntax, 4 keyword groups (`config/linkedin.yaml`), 10 jobs per page. A throttled job page (429/999) defers the job to the next run and stops further job-page requests that run; the run log shows a `deferred` count.
- **Indeed.** JobSpy 1.5.0 (about 130 MB with pandas; cached in CI). Searches by title (`title:(a OR "b c" ...)`) in Pakistan and remote on the US and UK sites (`config/indeed.yaml`), one page of up to 100 each. JobSpy hides refusals; the adapter turns an empty answer with an error into a failure. Indeed gives dates only: a post time is no earlier than the start of the window asked for.
- **Glassdoor.** JobSpy has no Glassdoor site for Pakistan, so the Pakistan search runs on glassdoor.com with the place "Pakistan" (every job came back in Pakistan). Keyword lists are short (15 words for Pakistan, 10 for remote): Glassdoor also matches words in the job text, and long lists flood the page. Job texts are fetched (about 12 requests a run over 3 searches; `fetch_description` in `config/glassdoor.yaml`). Dates are whole days, like Indeed. No employer apply link.
- **Ashby descriptions** are converted only for jobs that pass the title rule (big boards hold 900+ jobs). Lever slugs keep their case (the API is case-sensitive). Arbeitnow's remote flag is trusted only when true.
- **`html_to_text`** keeps a link's target when the link text does not show it (hidden mailto addresses, shortened URLs) and keeps list bullets on the same line as their text.
- **Source report.** `scripts/source_report.py --days N [--sources a,b]` prints runs, failures, success rate, jobs and requests per source from the `runs` table (counts and source names only).

### Paid sources

- **Apify client** (`collector/apify.py`). Runs start, are polled, then read (the sync endpoint gives no cost). Before each run: budget left = monthly cap minus the higher of our recorded spend this month and the account's own usage, minus runs under way; each run is capped with `maxTotalChargeUsd`. The cost read from the run is recorded as `apify:<source>`; if it cannot be read, the run's cap is recorded. At most 4 runs at once.
- **Budget stop.** When the month's Apify budget is used up, paid sources return nothing and log one line; that is not a failure.
- **X.** One actor run per pass with both queries (remote; Pakistan and its big cities), `since_time` = the window start, at most 50 tweets, capped at $0.03. Retweets skipped.
- **Reddit.** One actor run per subreddit (forhire, jobbit, remotejs, hiring), in parallel, 25 newest posts each, capped at $0.01 a run. Only posts tagged hiring (title tag or flair) are kept; "For Hire", stickied and removed posts are dropped. The actor has no "newer than" input, so the duplicate check drops repeats. One subreddit failing does not fail the others.
- **LinkedIn fallback.** Same searches as the own LinkedIn client, sent as LinkedIn search URLs (`search_urls`). Two runs a pass (remote-only searches, then the rest) so remote jobs keep their remote flag; at most 12 jobs a run (the actor's minimum per URL is 10). About $0.0085 a pass, about $3 a month at one pass every 2 hours.

### Rules and AI model

- **Rules.** Keyword lists in `config/rules.yaml`. Remote with Pakistan named in the place counts as tier 1. Region-limited remote is tier 2 with the region shown. A post the rules cannot read (a malformed link, for example) is dropped with reason `rule_error` instead of failing its source.
- **Model step order.** The rules run per source, then cross-source duplicates are removed, then every survivor of the run goes to the model together (batches of 10). Batching per run, not per source, keeps calls near one per run: per-source batching would pass Gemini's ~500 requests a day.
- **Model providers.** Order and model names in `config/llm.yaml`. Tested live on 14 Dec with a real batch of 10 posts: Gemini 3.5 Flash-Lite (the "latest" alias) often answers 503 "high demand", so a second Gemini model (3.1 Flash-Lite, its own free daily quota) follows it as `gemini_backup`. NVIDIA's model thinks out loud by default (46 s, up to 8k tokens, often cut off empty), so thinking is switched off (10 s). OpenRouter: the free GLM and Gemma models were rate-limited upstream in every test; the request lists fallback models (Gemma 31B, Gemma 26B, then Nemotron) so OpenRouter picks one that answers.
- **Hook check.** The hook may only describe the post. The prompt asks for "I saw ..."; the code drops any hook with first-person words after that opening ("I have experience in ...", "my", "we"), because the backup model wrote claims about the sender. A dropped hook leaves its line out of the email. A daily quota error (or 402) parks a provider until midnight in its own time zone (Pacific for Gemini); a per-minute limit or two failed calls park it for the run. Counts go to `usage` as `llm:<provider>` (requests) and `llm:<provider>:out`. All model calls in one run share a 150-second budget, so the 8-minute job always finishes. Settings `llm_daily_quotas` (e.g. `{"gemini": 450}`) overrides the per-provider daily limit.
- **Model answer checks.** Email must be in the post, also in "[at]"/"(at)"/" at "-with-"dot" forms. First name must appear capitalised in the post outside any address or link. Hook: at most 30 words, no link, no at-sign. A company name from the model is used only when the source gave none and the name is in the post. An answer with an unknown track goes to the next provider.
- **After the model.** Dropped as `not_hiring` (also for suspected scams), `no_track`, `years` (over 3), `unpaid` (unpaid or commission-only). A Hacker News post the model reads as on-site is dropped unless it is in Pakistan. Tier 4 also applies when the model's track is `seo_web`.
- **Unclassified jobs.** When no provider answers, the job is saved with a keyword track (`track_keywords` in `rules.yaml`), tag `unclassified` and `classified_by = 'rules'`. Each later run classifies up to 20 of them; one the model drops is deleted (only while its status is `new`).

### Drafts and sending

- **Template approval gate.** `scripts/seed_private.py` seeds templates, signature and sender name only when `private/templates.yaml` says `approved: true`. The blocklist is seeded either way (the current employer goes on it from day one).
- **Contact details** (checked email, first name, hook) are never stored on the job. They stay in memory and go straight to the drafts step, so a job saved while there are no templates cannot get a draft later. A job's `kind` is `manual` until it has a draft.
- **Drafts.** Role addresses, blocklist, "emailed before" (a sent or sending draft) and a DNS check (DNS over HTTPS, so no new dependency; only the employer's domain is looked up). When the DNS lookup itself fails, the draft is still made. A later duplicate whose post has an email the kept job lacks goes to the model only for that email, and the draft attaches to the kept job. Jobs saved unclassified get their draft when a later run classifies them. A job with a draft has `kind = 'email'`.
- **Sending guard details.** `claim_send` serialises claims with a lock. The minimum gap can be raised in Settings but never below 45 seconds. The blocklist is checked again at send time. A test-mode send leaves the draft `ready` (so the real send can happen after go-live) and does not count toward the cap.
- **Sending.** Test mode unless `SEND_MODE` is exactly `live`, so a typo or a missing value cannot send for real. A test email goes to your own address with the real recipient in the subject (`[Test for ...]`), and the draft stays ready. The CV is fetched after `claim_send`, so the attached file is the one the claim saw. A failed send saves a short reason with the SMTP code on the draft (never the server's text); a dropped connection says to check the Sent folder before retrying, because the email may have gone out. A send that never finished stays `sending` (it still counts for the cap and the one-per-address rule) and is shown on Ready to send. The one-per-address override is a second, separate click after the refusal. The From name comes from the `sender_name` setting.
- **Settings limits.** Daily cap 0 to 50, gap 45 to 3600 seconds, source interval 5 to 1440 minutes, Apify cap 0 to 100 dollars. A template must keep `{greeting}`.

### Dashboard

- **Dashboard.** Next.js 16 with Cache Components on (the new default; the opt-out goes away in the next major version). The login check runs twice: in `src/proxy.ts` and in the data layer before every read or change. The cookie is `v1.<expiry>.<HMAC-SHA256>` with `SESSION_SECRET`; only the canonical encoding is accepted. The browser never talks to Supabase. Headers: no-index, no framing, no referrer (job sites do not see where a click came from). `DASHBOARD_FIXTURES=1` serves made-up data in development only; production builds ignore it. `dashboard/AGENTS.md` is written by `next dev` and is committed so the tree stays clean.
- **Vercel deploys.** By direct upload of committed files only; the steps are in the README. The server region is Singapore, next to the database (`dashboard/vercel.json`).
- **Ready to send filters.** The spec gives Ready to send the same filters as Apply by hand, whose age filter defaults to 48 hours; a draft goes stale after 48 hours, so that default would hide every stale draft. Ready to send therefore adds an "Any" age choice and uses it by default. Each list page remembers its own filter choice.
- **Tracker.** "Back to new" on a job whose email went out puts it back to `sent`, so the record is kept.
- **Playwright check.** Default mode starts its own `next dev` with made-up data and test-only values; real mode refuses to click Send unless the page says test mode, skips the wrong-password test (it would count toward the lockout) and keeps no trace or screenshot.

## Note for later

Several boards ask for a link back and credit (Remote OK, Remotive, Himalayas, Jobicy, Arbeitnow, WWR). Job cards show the source name and link to the board's page; keep it that way.
