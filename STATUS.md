# Status

Last updated: 16 Dec 2026.

The owner asked for speed: work on later milestones runs in parallel (sub-agents), while milestone checks and the hard rules still apply.

## Milestones

| # | State |
|---|---|
| M0 Repo and safety rails | Done, committed and pushed. CI green. |
| M1 Database | Live on Supabase (Singapore). Migrations applied, CVs in the private bucket, 228 company boards seeded. `scripts/check_m1.py`: 21 of 21 pass. Waiting for the owner's check. Templates and blocklist are seeded after template approval. |
| M2 Collector, first sources | Ran twice against the live database (LinkedIn and Indeed left out, as they belong to M5): the first run saved 29 jobs, the second added no repeats. Waiting for the owner's check. |
| M3 Rules and AI model | Report of 50 live posts in `private/m3_report.md`. Waiting for the owner's check. |
| M4 Cloud schedule | Running since 14 Dec, 15:20 UTC: 345 cloud runs in about 29 hours (one every 5 minutes), none failed in the last 100 checked. The backup clock works too. Logs show counts only. Waiting for the owner's check. |
| M5 LinkedIn and Indeed | Three-day log running since 14 Dec (`python scripts/source_report.py --days 3 --sources linkedin,indeed`). After about 29 hours: Indeed 58 of 58 runs good, 112 jobs kept; LinkedIn 3 of 344 runs good (the rest 429), 48 jobs kept. The Apify fallback is recommended; waiting for the owner's decision. |
| M6 Dashboard | Login, session, data layer, shell, desktop alerts, Apply by hand, Tracker and Health written and checked with made-up data. Live on Vercel since 16 Dec: sign-in and all five pages load with real data on a phone-size screen, no page errors; signed-out visitors are sent to the login page. Waiting for the owner's check. |
| M8 Drafts | Collector side done and tested: address checks, DNS check, template filling, drafts for saved jobs, for later duplicates with an email and for jobs classified later. Ready to send page done (Send, Edit, Skip, failed-send Retry, counter, mode banner) and checked with made-up data. Drafts appear only after the templates are approved and seeded. |
| M9 Sending | Send code and Send button written (Gmail SMTP through `claim_send`, test mode by default). Playwright check written (`npm run e2e` in `dashboard/`): login and a test-mode send, passing on made-up data; with `E2E_BASE_URL` and `E2E_PASSWORD` it runs against the deployed site. Vercel and the Gmail app password are in place (Gmail accepts the login; no email sent yet) and the check passes against the live site up to the send step, which it skips while there are no drafts. Next: approve the templates, then the real test-mode send. |
| Settings page | Done and checked with made-up data: sending (mode, pause, cap, gap), sender name and signature, templates, blocklist, sources, Apify, alert switches. |
| M7 Company boards | Done in code: clients, "ats" source and a seed list of 228 boards (101 Greenhouse, 22 Lever, 105 Ashby), all checked live. Dry run: 60 boards in 20 s. |
| M11 Trials | Glassdoor built (off by default): live from home, 146 jobs in 24 h with 11 requests. Rozee.pk and Google Jobs blocked (see the problem notes). The week of success rates starts when the owner switches Glassdoor on (`scripts/source_report.py --days 7`). |
| M10 Paid sources | Built: X (`xquik/x-tweet-scraper`), Reddit (`red_crawler/reddit-content-fetcher`, free actor, compute only) and the LinkedIn fallback (`worldunboxer/rapid-linkedin-scraper`). First paid test (14 Dec): Reddit works (4 subreddits, 38 hiring posts of 100, $0.0006 in all); the LinkedIn fallback works (24 jobs, 8 kept, $0.0085 a pass); X refused its input (HTTP 400, nothing charged: `since_time` must be text), fixed against the actor's schema, not yet re-run. Recorded $0.0091, Apify's own figure $0.0097 (the budget uses the higher). X and Reddit start switched off; the fallback runs only while its Settings switch is on. |
| M12 | Not built (only if the owner says yes). |

## Live source check (14 Dec 2026, one run each)

| Source | Jobs | Fresh (48h) | Requests | Note |
|---|---|---|---|---|
| hn | 2 | 2 | 2 | Mid-month: few new posts. |
| remoteok | 100 | 4 | 1 | Feed lags about a day. Most say "US Only". |
| remotive | 12 | 0 | 1 | A cached snapshot of 12 jobs, delayed 24h on purpose. Adds little. |
| wwr | 516 | 54 | 2 | All-jobs feed plus the full-stack feed. |
| workingnomads | 37 | 0 | 1 | Only a small sponsored slice of the board. Adds little. |
| himalayas | 100 | 100 | 5 | About 120 jobs an hour, many non-tech. |
| arbeitnow | 300 | 287 | 1 | Mostly on-site in Germany; the pipeline filters. |
| jobicy | 100 | 86 | 1 | Legacy endpoint still works; a newer one exists. |
| greenhouse / lever / ashby | per board | few | 1 per board | Greenhouse needs 1 more request per new matching job. |

## Choices made

- **Commit guard.** Git hooks in `.githooks/` run `scripts/check_public.py` on every commit, commit message and push. It blocks private paths, email addresses (except example domains), Pakistani phone numbers and every term in the git-ignored `private/forbidden_terms.txt`. CI runs the same check without the private list.
- **Log safety, two layers.** In-process: `collector/log.py` withholds any log line with an at-sign, hides exception messages and quiets HTTP libraries; the run fails if anything was withheld. In CI: collector output is piped through `collector/log_guard.py`, which does the same and fails the step.
- **Extra workflow.** `tests.yml` runs the public-repo check, `pytest` and the database tests on each push to main. Not triggered by pull requests.
- **Workflow input.** `collect.yml` takes a `trigger` input (`manual` or `clock`). The Supabase clock (M4) will send `trigger=clock`.
- **Repo settings.** Workflows from outside contributors' pull requests need approval; the default workflow token is read-only.
- **Action pinning.** Actions are pinned to commit SHAs. Checkout does not keep the token.
- **Python.** Local venv on 3.13; CI uses 3.12.
- **No `.env.example`.** The spec ignores `.env*`; a local `.env` with empty names exists.
- **Supabase client.** The collector uses a thin `httpx` client for the REST and Storage APIs (`collector/db.py`) instead of `supabase-py`: fewer dependencies, full control over what errors can contain. Still HTTPS only, as the spec requires.
- **Schema additions.** `drafts.claimed_at` (so the cap and gap count sends still in flight) and `ats_boards.fail_streak` (to switch off boards that keep failing, e.g. EU-hosted boards that 404). The public API roles have no table or function rights at all.
- **Sending guard details.** `claim_send` serialises claims with a lock. The minimum gap can be raised in Settings but never below 45 seconds. The blocklist is checked again at send time. A test-mode send leaves the draft `ready` (so the real send can happen after go-live) and does not count toward the cap.
- **Database tests.** `supabase/tests` runs the functions on PGlite (Postgres in Node). Migration 3 (pg_cron, storage) needs real Supabase.
- **Template approval gate.** `scripts/seed_private.py` seeds templates, signature and sender name only when `private/templates.yaml` says `approved: true`. The blocklist is seeded either way (the current employer goes on it from day one).
- **Sources.** A source can start switched off (`default_enabled = False` on the class: trials and paid sources); once its row exists, the Settings switch wins, and `--only` still runs it for a test. Remotive and Working Nomads stay on (one request a run). Each source module lists its classes in `SOURCES`; `registry.py` finds them, so adding a source touches no shared file. Board clients do the same with `CLIENT`. Parsers raise on an unexpected payload, so a broken API shows as a failed run, not as zero jobs.
- **Ashby descriptions** are converted only for jobs that pass the title rule (big boards hold 900+ jobs). Lever slugs keep their case (the API is case-sensitive). Arbeitnow's remote flag is trusted only when true.
- **`html_to_text`** keeps a link's target when the link text does not show it (hidden mailto addresses, shortened URLs) and keeps list bullets on the same line as their text.

- **Rules.** Keyword lists in `config/rules.yaml`. Remote with Pakistan named in the place counts as tier 1. Region-limited remote is tier 2 with the region shown. A post the rules cannot read (a malformed link, for example) is dropped with reason `rule_error` instead of failing its source.
- **Model step order.** The rules run per source, then cross-source duplicates are removed, then every survivor of the run goes to the model together (batches of 10). Batching per run, not per source, keeps calls near one per run: per-source batching would pass Gemini's ~500 requests a day.
- **Apify client** (`collector/apify.py`). Runs start, are polled, then read (the sync endpoint gives no cost). Before each run: budget left = monthly cap minus the higher of our recorded spend this month and the account's own usage, minus runs under way; each run is capped with `maxTotalChargeUsd`. The cost read from the run is recorded as `apify:<source>`; if it cannot be read, the run's cap is recorded. At most 4 runs at once.
- **X.** One actor run per pass with both queries (remote; Pakistan and its big cities), `since_time` = the window start, at most 50 tweets, capped at $0.03. Retweets skipped.
- **Reddit.** One actor run per subreddit (forhire, jobbit, remotejs, hiring), in parallel, 25 newest posts each, capped at $0.01 a run. Only posts tagged hiring (title tag or flair) are kept; "For Hire", stickied and removed posts are dropped. The actor has no "newer than" input, so the duplicate check drops repeats. One subreddit failing does not fail the others.
- **LinkedIn fallback.** Same searches as the own LinkedIn client, sent as LinkedIn search URLs (`search_urls`). Two runs a pass (remote-only searches, then the rest) so remote jobs keep their remote flag; at most 12 jobs a run (the actor's minimum per URL is 10). About $0.0085 a pass, about $3 a month at one pass every 2 hours.
- **Budget stop.** When the month's Apify budget is used up, paid sources return nothing and log one line; that is not a failure.
- **Setting gate.** A source can name a boolean setting (`requires_setting`); it runs only while that setting is true. The LinkedIn Apify fallback uses `linkedin_apify_fallback`.
- **Clock token.** For now the Vault secret `github_pat` holds the GitHub CLI's login token (wider rights than needed). The owner will replace it with a fine-grained token (this repo, Actions: read and write).
- **Supabase project.** Created through the Management API with the owner's access token: `job-hunter`, Singapore. The database password was generated locally and is kept only in `.env`. `scripts/seed_boards.py` loads `config/ats_seed.yaml` into `ats_boards` (keeps existing rows).
- **Model providers.** Order and model names in `config/llm.yaml`. Tested live on 14 Dec with a real batch of 10 posts: Gemini 3.5 Flash-Lite (the "latest" alias) often answers 503 "high demand", so a second Gemini model (3.1 Flash-Lite, its own free daily quota) follows it as `gemini_backup`. NVIDIA's model thinks out loud by default (46 s, up to 8k tokens, often cut off empty), so thinking is switched off (10 s). OpenRouter: the free GLM and Gemma models were rate-limited upstream in every test; the request lists fallback models (Gemma 31B, Gemma 26B, then Nemotron) so OpenRouter picks one that answers.
- **Hook check.** The hook may only describe the post. The prompt asks for "I saw ..."; the code drops any hook with first-person words after that opening ("I have experience in ...", "my", "we"), because the backup model wrote claims about the sender. A dropped hook leaves its line out of the email. A daily quota error (or 402) parks a provider until midnight in its own time zone (Pacific for Gemini); a per-minute limit or two failed calls park it for the run. Counts go to `usage` as `llm:<provider>` (requests) and `llm:<provider>:out`. All model calls in one run share a 150-second budget, so the 8-minute job always finishes. Settings `llm_daily_quotas` (e.g. `{"gemini": 450}`) overrides the per-provider daily limit.
- **Model answer checks.** Email must be in the post, also in "[at]"/"(at)"/" at "-with-"dot" forms. First name must appear capitalised in the post outside any address or link. Hook: at most 30 words, no link, no at-sign. A company name from the model is used only when the source gave none and the name is in the post. An answer with an unknown track goes to the next provider.
- **After the model.** Dropped as `not_hiring` (also for suspected scams), `no_track`, `years` (over 3), `unpaid` (unpaid or commission-only). A Hacker News post the model reads as on-site is dropped unless it is in Pakistan. Tier 4 also applies when the model's track is `seo_web`.
- **Contact details** (checked email, first name, hook) stay with the job in memory for now: the drafts step (M8) uses them. `kind` stays `manual` until M8 makes drafts.
- **Unclassified jobs.** When no provider answers, the job is saved with a keyword track (`track_keywords` in `rules.yaml`), tag `unclassified` and `classified_by = 'rules'`. Each later run classifies up to 20 of them; one the model drops is deleted (only while its status is `new`).
- **`tzdata`** is a collector dependency (Windows has no time-zone database).
- **Post time.** A job saved without a post time gets its first-seen time, and a future date is cut to now, so "newest first" sorts correctly in the database.
- **Clock.** The repo name for the clock lives in the `settings` row `github_repo` (set by `scripts/setup_clock.py`), not in the SQL. The cron job sends nothing until both that row and the Vault secret `github_pat` exist. `clock_status()` returns the last cron runs and GitHub's status codes for the Health page.
- **Backup clock.** Runs at minutes 7, 22, 37 and 52. It skips every step while the `SUPABASE_URL` secret is missing, so it does not fail (and email) every 15 minutes before setup. Secrets go only to the collect step.
- **LinkedIn.** Searches use LinkedIn's OR syntax, 4 keyword groups (`config/linkedin.yaml`), 10 jobs per page. A throttled job page (429/999) defers the job to the next run and stops further job-page requests that run; the run log shows a `deferred` count.
- **Indeed.** JobSpy 1.5.0 (about 130 MB with pandas; cached in CI). Searches by title (`title:(a OR "b c" ...)`) in Pakistan and remote on the US and UK sites (`config/indeed.yaml`), one page of up to 100 each. JobSpy hides refusals; the adapter turns an empty answer with an error into a failure. Indeed gives dates only: a post time is no earlier than the start of the window asked for.
- **Drafts.** Role addresses, blocklist, "emailed before" (a sent or sending draft) and a DNS check (DNS over HTTPS, so no new dependency; only the employer's domain is looked up). When the DNS lookup itself fails, the draft is still made. A later duplicate whose post has an email the kept job lacks goes to the model only for that email, and the draft attaches to the kept job. Jobs saved unclassified get their draft when a later run classifies them. A job with a draft has `kind = 'email'`.
- **Sending.** Test mode unless `SEND_MODE` is exactly `live`, so a typo or a missing value cannot send for real. A test email goes to your own address with the real recipient in the subject (`[Test for ...]`), and the draft stays ready. The CV is fetched after `claim_send`, so the attached file is the one the claim saw. A failed send saves a short reason with the SMTP code on the draft (never the server's text); a dropped connection says to check the Sent folder before retrying, because the email may have gone out. A send that never finished stays `sending` (it still counts for the cap and the one-per-address rule) and is shown on Ready to send. The one-per-address override is a second, separate click after the refusal. The From name comes from the `sender_name` setting.
- **Settings limits.** Daily cap 0 to 50, gap 45 to 3600 seconds, source interval 5 to 1440 minutes, Apify cap 0 to 100 dollars. A template must keep `{greeting}`.
- **Ready to send filters.** The spec gives Ready to send the same filters as Apply by hand, whose age filter defaults to 48 hours; a draft goes stale after 48 hours, so that default would hide every stale draft. Ready to send therefore adds an "Any" age choice and uses it by default. Each list page remembers its own filter choice.
- **Tracker.** "Back to new" on a job whose email went out puts it back to `sent`, so the record is kept.
- **Glassdoor.** JobSpy has no Glassdoor site for Pakistan, so the Pakistan search runs on glassdoor.com with the place "Pakistan" (every job came back in Pakistan). Keyword lists are short (15 words for Pakistan, 10 for remote): Glassdoor also matches words in the job text, and long lists flood the page. Job texts are fetched (about 12 requests a run over 3 searches; `fetch_description` in `config/glassdoor.yaml`). Dates are whole days, like Indeed. No employer apply link.
- **Source report.** `scripts/source_report.py --days N [--sources a,b]` prints runs, failures, success rate, jobs and requests per source from the `runs` table (counts and source names only).
- **Playwright check.** Default mode starts its own `next dev` with made-up data and test-only values; real mode refuses to click Send unless the page says test mode, skips the wrong-password test (it would count toward the lockout) and keeps no trace or screenshot.
- **Vercel deploys.** By direct upload (the owner's choice, 16 Dec): the Vercel account is connected to a different GitHub account, so it cannot link this repo. **A push does not deploy.** Only committed files are uploaded. To redeploy, set `VERCEL_TOKEN`, `VERCEL_ORG_ID` and `VERCEL_PROJECT_ID` from `.env` as environment variables, then: `git archive HEAD dashboard | tar -x -C <empty folder>`, and in `<empty folder>/dashboard` run `npx -y vercel@latest deploy --prod --yes`. The server region is set to Singapore, next to the database (`dashboard/vercel.json`).
- **Dashboard.** Next.js 16 with Cache Components on (the new default; the opt-out goes away in the next major version). The login check runs twice: in `src/proxy.ts` and in the data layer before every read or change. The cookie is `v1.<expiry>.<HMAC-SHA256>` with `SESSION_SECRET`; only the canonical encoding is accepted. The browser never talks to Supabase. Headers: no-index, no framing, no referrer (job sites do not see where a click came from). `DASHBOARD_FIXTURES=1` serves made-up data in development only; production builds ignore it. `dashboard/AGENTS.md` is written by `next dev` and is committed so the tree stays clean.

## Differs from the spec (waiting for the owner's answer)

- Supabase is retiring the legacy `service_role` key at the end of 2026: use the new secret key (`sb_secret_...`) under the same env name `SUPABASE_SERVICE_ROLE_KEY`.
- A local-only `SUPABASE_DB_URL` (session pooler) in `.env` to apply migrations.
- The AI model also returns the role title. It is used only for free-text posts (Hacker News), which have none.
- The provider chain has a second Gemini model: Gemini, Gemini backup, OpenRouter, NVIDIA (see Model providers).

## Problem note: Rozee.pk blocks automated requests

- **Spec:** Rozee.pk is a trial source in M11 (60 min, off by default).
- **What happened (14 Dec, 5 requests, 3 s apart):** every path, robots.txt included, answered 403 with a Cloudflare managed challenge (`cf-mitigated: challenge`, a "Just a moment..." page that needs a browser running JavaScript). No official API or feed exists.
- **Tried:** robots.txt, the home page, one search page and one feed path, with curl and with the collector's client. Stopped there, on purpose.
- **Options:**
  1. Drop Rozee and cover Pakistan through Indeed (Pakistan search) and LinkedIn (Pakistan searches). Recommended: it costs nothing.
  2. A paid Apify Rozee scraper under the Apify cap. It gets past the block on Apify's side, which may break Rozee's terms.
  3. Ask Rozee for partner or feed access.

## Problem note: Google Jobs needs a browser

- **Spec:** Google Jobs is a trial source in M11.
- **What happened (14 Dec):** two JobSpy searches (Pakistan, remote) both returned 0 rows with "no job data returned". The raw page (status 200, 95 KB) is Google's JavaScript check (a `<noscript>` refresh to `/httpservice/retry/enablejs`), with no job data. A plain HTTP client cannot pass it.
- **Options:**
  1. Drop Google Jobs. Recommended: a trial that always fails adds nothing.
  2. A paid Apify Google Jobs scraper under the Apify cap (not checked).

## Problem note: LinkedIn job pages may be refused

- **Spec:** LinkedIn's job page is fetched for new jobs that pass the title rule, 0 to 5 per run.
- **What happened (14 Dec, from a home connection):** the search request returned 200 with 10 jobs. The first job-page request, seconds later, returned 429 with a JavaScript challenge page.
- **Tried:** nothing more, on purpose: the rule is to stop on a 429.
- **Effect if GitHub's servers get the same:** LinkedIn jobs are found but never get a description, so they are deferred each run and dropped after 48 hours.
- **Options:**
  1. Wait for the M5 three-day log from GitHub, which shows the real refusal rate. Recommended; no change needed now.
  2. If job pages keep failing, keep LinkedIn jobs without a description: the title, company and place still go to Apply by hand. This loses the years check and the model's details for those jobs.
  3. Switch on the Apify LinkedIn fallback (costs money; the spec already allows it).

## Open questions

- LinkedIn gets 429 on 99% of cloud runs (341 of 344). Switch on the Apify fallback (about $3 a month of the free credit)?
- Drop Rozee.pk and Google Jobs (both blocked by bot checks)?
- M12 (reading the inbox for replies and bounces): build it?
- M9 says "go live at 10 a day", but the default cap is 15.
- Several boards ask for a link back and credit (Remote OK, Remotive, Himalayas, Jobicy, Arbeitnow, WWR). The dashboard is private, but job cards should still show the source name and link to the board's page.
