# Status: the handover

Last updated 27 Dec 2026. Keep this file short and current. History and full detail live in `docs/build-log.md`.

## 1. Start here

**What this is.** A personal system that finds remote jobs the owner can be hired for from Pakistan, and project leads second. A Python collector runs on GitHub Actions every 5 minutes and on the owner's laptop (LinkedIn only); jobs go to a Supabase database; the owner reads and applies from a Next.js dashboard on Vercel. Budget: $0 a month.

**Read in this order:** `CLAUDE.md` (the rules), this file, then only what the task needs: `SCOPE.md` (phase 2 plan; wins over `SPEC.md`), `SPEC.md` (the design), `README.md` (commands), the private `CONTEXT.md` (the owner's details, the dashboard address). `docs/build-log.md` is history.

**The first job of the next session.** The owner has been using the live app since 23 Dec and has feedback. Ask for it, discuss it, agree what to change, and only then build. Before that talk, look at section 4 so you know what is already known to be weak.

**The owner.** Busy with interviews. Wants very short answers in plain words, working software over reports, and one message with all asks at the end. Direction (22 Dec): remote jobs first; project leads and gigs later.

## 2. What is live

Everything through M18 and M22 to M25 went live on 23 Dec 2026 with the owner's yes. `main` is what runs.

| Part | State on 27 Dec |
|---|---|
| Collector | GitHub Actions, started by a Supabase clock every 5 minutes (`collect.yml`; `backup-clock.yml` behind it). Every run since the release was green. |
| Database | Supabase, Singapore. Migrations 1 to 14 applied. 42 MB of 500. A nightly clean-up keeps it small. |
| Dashboard | Vercel, deployed by hand (README, "Deploy the dashboard"). Address in `CONTEXT.md`. Last deploy: 23 Dec. |
| Home LinkedIn worker | Windows Task Scheduler task "JobHunter home worker" on the owner's laptop, live, a round every 20 minutes. |
| Email | `SEND_MODE=test`: nothing goes to an employer. Daily cap 50, gap 58 seconds. |
| Phone alerts | ntfy. **Off in the cloud** until the owner adds the GitHub secret `NTFY_TOPIC` (section 5). |
| Fit score | The owner's skills profile (56 skills) is loaded. |

**Sources.** On: company boards (`ats`: 8 systems, 43,124 boards, 141 switched off as gone), `linkedin_home`, Arbeitnow, Himalayas, HN, Indeed, Jobicy, WWR, Glassdoor (failing, section 4); leads: Freelancer.com, PeoplePerHour, WordPress jobs. Off: Remotive, Working Nomads, Remote OK, X, Reddit, the cloud `linkedin` source, the LinkedIn Apify fallback, and every paid lead source (Reddit leads, Facebook groups, LinkedIn posts, Upwork).

**The first 3.5 days (23 Dec 07:10 to 26 Dec 20:48 UTC, Christmas week).** 300 jobs saved: 115 from the boards, 60 from LinkedIn (28 of them from the search card). 96 are tier 1 (remote and possibly open to Pakistan); 21 jobs carry `pk_open`. No job is waiting unclassified. 87 project leads saved, none acted on. The owner acted on 83 jobs.

## 3. Running on the owner's laptop

- **The home worker.** `scripts/home_worker.py status` shows the task; `python -m collector.home --report --hours 24` shows what it did; `scripts/home_worker.py remove` stops it. Its files are in `private/home_worker/` (`state.json` is the backlog, `rounds.jsonl` the log). It needs the laptop on and the owner logged in.
- Nothing else. The two-day Upwork read ended (section 7).

## 4. Known weak spots (look here before the feedback talk)

1. **LinkedIn refuses about a fifth of the worker's requests.** Last 24 hours: 39 rounds ran, 32 were skipped while cooling down, 17 of 80 requests refused (21%; the target is under 20%), 16 of them at the search. After a refusal the next good round came 160 minutes later (median). Jobs in Pakistan are saved from the card anyway, so few are lost, but they come late. To try: 1 job page a round (`max_details_per_round` in `config/linkedin_home.yaml`), a round every 30 minutes, or a lower top cooldown (`max_cooldown_minutes` in `linkedin_home.py`, now 180).
2. **The trial search "names Pakistan"** (`worldwide_names_pakistan`) gives about 2 cards a time, so LinkedIn does apply the keyword. Whether it has saved a job is not checked yet: look for LinkedIn jobs located outside Pakistan. Take it out if it gives nothing.
3. **Glassdoor is blocked from GitHub** (HTTP 403). One good run on 23 Dec, 70 failures in a row since. Switch it off on 30 Dec unless it recovers, and say so here.
4. **Recruitee answered "too many requests" once** from GitHub's servers. If the `ats` log line shows `throttled` often, give Recruitee its own limit as Workable has (`max_per_run` on the board client).
5. **Most saved jobs are still region-locked** (tier 2, hidden by default in the dashboard). About a third of new jobs are tier 1.
6. **Cards saved from LinkedIn's search card have no post text** ("No post text" on the card): no stack, no fit score, no years.
7. **One company can post the same role in many countries** (seen: 37 cards from one board). They are not merged.
8. **Staffing-firm boards** are not filtered. Only Jobgether is dropped (`company_drop` in `config/rules.yaml`).
9. **Nothing checks the daily volume.** A source that quietly finds less is only caught when it finds nothing for a day (M25).

## 5. Waiting for the owner

**Quick, and worth doing first**

- **Phone alerts (5 minutes).** Install the ntfy app, subscribe to the topic in `.env` (`NTFY_TOPIC`), run `.venv/Scripts/python scripts/ntfy_test.py`. Then add two GitHub secrets (repo page, Settings, "Secrets and variables", Actions): `NTFY_TOPIC` (same value) and `DASHBOARD_URL` (the dashboard's address). Until then the cloud sends no job, lead or health alert.
- **Laptop check.** One restart and one sleep and wake: the home worker must carry on by itself.

**Checks of what is live**

- 20 jobs marked "Open to Pakistan": is the mark right? (M23)
- 10 job cards: do the stack, the pay and the fit score match the post? (M24)

**Project leads (parked by the owner on 22 Dec; nothing here blocks jobs)**

- Fill `private/projects.yaml` (28 TODOs: links, prices, delivery days), set `approved: true`, then `scripts/load_projects.py --check` and `scripts/load_projects.py`. Without it no lead gets a draft.
- Approve or refuse each paid source's monthly cost (all inside free credit): Reddit leads about $2.60, Facebook groups $3, LinkedIn posts about $3, Upwork about $1.24. Each has its own switch on the Health page.
- The n8n and Make forums: choose how to read them (recommended: the forums' own emails). Problem note in the build log.
- Free keys, optional: `PAGESPEED_API_KEY` (speed scores in briefs), `TAVILY_API_KEY` (web search for the Upwork lane; read the problem note on its use policy first).
- Fiverr seller account and gigs from `scripts/gig_kit.py`; Freelancer.com and PeoplePerHour accounts to bid by hand.

**Decisions**

- M12 (reading the inbox for replies and bounces): build it or not?
- When to "go live" with real email. Before that: correct the six CVs listed in `CONTEXT.md` section 6 and run `scripts/upload_cvs.py`.
- Upwork drafts open with "I saw your post about ..." and do not name Upwork: confirm or change.

**Security and housekeeping**

- Reset the live Apify account's proxy password (it showed once in a local tool output on 20 Dec; it is in no file, log or commit).
- The Vault secret `github_pat` holds the old GitHub CLI login token. Replace it with a fine-grained token for this repo (Actions read and write); check the clock works before revoking the old one.
- Revoke the Supabase access token once no agent needs it; rotate the other keys as planned.
- Copy the changed private files to the private repo `job-hunter-private` and push it: `.env`, `CONTEXT.md`, `private/projects.yaml`, `private/profile.yaml`, `private/forbidden_terms.txt`, `private/phase2_history_before_clean.bundle`.

## 6. Next work, in order

1. **The owner's feedback** from using the app (section 1).
2. **The weak spots** in section 4 that the owner cares about.
3. **M19 to M21** (`SCOPE.md` section 6): M19 the Gmail alert reader (Rozee.pk, Wellfound and other boards through their own email alerts; needs the owner's Gmail label and filters); M20 fixes for HN and WWR, Remote Rocketship, Google Jobs through free API tiers, TheirStack (needs free keys); M21 optional extras.
4. **Ideas, none approved:** the post's text on the job card; an alert when a source's daily volume drops; the home worker watching the cloud collector; merging one role posted in many countries; Lever's EU boards; board clients for Workday, BambooHR, Personio and Rippling.
5. **Last:** real email ("go live"), only on the owner's word.

| Milestone | State |
|---|---|
| M0 to M11 | Live. Email in test mode. |
| M12 Inbox reader | Not built; the owner has not decided. |
| M13 to M17 Job fixes, project hunting, drafts and gig kit, more lead sources, the Upwork lane | Live since 23 Dec. Paid sources off. The owner's checks are pending. |
| M18 Home LinkedIn worker | Live since 23 Dec. |
| M19 to M21 | Not started. |
| M22 Company boards at scale, M23 Open to Pakistan, M24 Fit score, M25 Health alerts | Live since 23 Dec. M25 is silent until `NTFY_TOPIC` is a GitHub secret. |

## 7. What was measured (do not measure it again)

- **LinkedIn from a home connection:** about 27 requests answered in the first hour after a long rest, then about 10 an hour. From GitHub's servers: refused nine times in ten. Hence the worker's plan: every 20 minutes, 2 searches, at most 2 job pages, 12 to 20 seconds between requests, stop at the first refusal.
- **LinkedIn "Worldwide, remote" searches** find far more than the job pages allow, and their cards are filed under one other country. They were removed. Remote jobs abroad come from the company boards.
- **Company boards:** 600 boards a run fit in about 35 to 50 seconds. A full pass of the list gave about 100 to 130 saved jobs a day, about a tenth of them possibly open to Pakistan before the AI step. Workable limits by count (about 40 answers, refilled about 8 a minute): 30 boards a run, one at a time. One Recruitee board listed 3,000 places on every job and froze the run: answers are capped at 40 MB, places at 12, and a stuck board or source is given up without holding the run.
- **The eight free job boards** (22 Dec, 48 hours): about 720 fresh posts, 28 passed the rules, 19 passed the AI step, 3 were open to Pakistan.
- **The Upwork read** (20 to 23 Dec, 98 passes): 45 posts, 41 leads, $0.10; about $1.24 a month, inside the $2 cap. All 41 ended "bid only": with no search key, no named business could be looked up. The M17 check (20 named businesses) needs a longer read with a key. Files: `private/upwork_read/`.
- **Apify:** three accounts with $5 of free credit a month each; only the free credit is ever used.

## 8. Where things are in the code

| What | Where |
|---|---|
| Cloud entry point; laptop entry point | `collector/main.py`; `collector/home.py` |
| One run: fetch, rules, AI step, save | `collector/pipeline/run.py` |
| Database access (and the local file store used by `--pilot`) | `collector/pipeline/store.py`, `local_store.py` |
| Rules: title, seniority, place, language, blocklist | `collector/pipeline/rules.py`, `config/rules.yaml` |
| Regions, time zones, "open to Pakistan" | `collector/geo.py`, `rules.py`, `classify.py` |
| The AI step and the model chain | `collector/pipeline/classify.py`, `llm.py`, `config/llm.yaml` |
| Fit score | `collector/pipeline/fit.py`, `scripts/load_profile.py`, `private/profile.yaml` |
| A source: the interface, and how sources are found | `collector/sources/base.py`, `registry.py` |
| Company boards: poll plan; one client per board system | `collector/sources/ats.py`; `collector/sources/boards/` |
| LinkedIn at home | `collector/sources/linkedin_home.py`, `config/linkedin_home.yaml`, `scripts/home_worker.py` |
| Health alerts | `collector/watch.py`, `collector/alerts.py` |
| Project leads, briefs, lead drafts, the Upwork lane | `collector/pipeline/leads.py`, `brief.py`, `lead_drafts.py`, `upwork_lane.py` |
| Email drafts and sending | `collector/pipeline/drafts.py`; `dashboard/src/lib/send.ts` |
| Dashboard pages | `dashboard/src/app/(app)/`: `page.tsx` (jobs), `ready`, `tracker`, `projects`, `health`, `settings` |
| Dashboard data and filters | `dashboard/src/lib/data.ts`, `job-feed.ts`, `filter-state.ts` |
| Migrations and database tests | `supabase/migrations/`, `supabase/tests/` |
| The privacy check on every commit and push | `scripts/check_public.py`, `.githooks/` |

**Checks to run before a push:** `.venv/Scripts/python -m pytest -p no:cacheprovider -q` (2,868 tests), `cd supabase/tests && npm test` (38), and in `dashboard/`: `npx tsc --noEmit -p .`, `npm run lint`, `npm run e2e` (6), `npm run build`.

## 9. Differs from the spec

These choices explain how the current code differs from the original spec. The owner approved direct Vercel uploads and the feed changes below.

- **Vercel is not linked to the repo.** The Vercel account is connected to a different GitHub account, so deploys are by direct upload (agreed 16 Dec).
- **Jobs feed (agreed 16 Dec).** Apply by hand defaults to Remote, with 24/48-hour windows, Remote + Pakistan for the combined list, and Pakistan only for the last 48 hours. Jobs likely open to a Pakistan applicant come first, followed by unclear eligibility and region-restricted remote jobs, newest first within each group. Page links preserve filters and use the last job as the boundary. Filters include every employment type by default, and the common stored spellings share a filter. Migration 5 is applied.
- **Blocked companies are dropped earlier (23 Dec).** The spec checks the blocklist last (rule 7). A blocked company name is now checked right after the title, before the job's detail page is read; blocked links and addresses are still checked last. The built-in `company_drop` list in `config/rules.yaml` adds to the owner's blocklist. The same jobs are dropped; only the order and the count of requests change.
- The collector uses its own small `httpx` client for Supabase's HTTPS APIs, not `supabase-py`.
- Supabase is retiring the legacy `service_role` key at the end of 2026: the new secret key (`sb_secret_...`) is used under the same env name, `SUPABASE_SERVICE_ROLE_KEY`.
- A local-only `SUPABASE_DB_URL` (session pooler) in `.env` applies migrations.
- The provider chain has a second Gemini model: Gemini, Gemini backup, OpenRouter, NVIDIA.
- The AI model also returns the role title. It is used only for free-text posts, which have none.
- Small schema additions: `drafts.claimed_at`, `ats_boards.fail_streak`.

## 10. Open problem notes (full text in `docs/build-log.md`, "Problem notes")

- **The n8n and Make forums forbid automated reading.** Their readers were not built. Waiting for the owner's choice.
- **The free web search's use policy** (Tavily) and the Upwork lane. Waiting for the owner's choice.
- **The M17 check needs more than a two-day read.** See section 7.
- **Rozee.pk blocks automated requests; Google Jobs needs a browser.** Planned answers: email alerts (M19) and free API tiers (M20).
- Closed: "LinkedIn refuses GitHub's servers" (answered by M18); "The live Apify account has $5 of free credit, not $10" (the plan fits $5).

## 11. Standing notes

- **Approvals do not carry over.** Each paid run needs the owner's yes to its cost first. New template wording, a new source and "go live" each need the owner's own words. X has never completed a run and is capped at $0.03 a run.
- **Not tested yet:** a real email to an employer; X after its fix; the dashboard on a real phone; a Chrome notification for a real job; Tavily (no key).
- **Credit to the boards.** Remote OK, Remotive, Himalayas, Jobicy, Arbeitnow and WWR ask for a link back. Job cards show the source's name and link to its page: keep it that way.
- **Private files** (never committed; the list is in `CLAUDE.md`): `.env`, `CONTEXT.md`, `cvs/`, `private/`. The research reports behind `SCOPE.md` are outside the repo, in the folders `reports` and `research_notes` next to it.
- **Repo clean-up, 27 Dec.** The old `STATUS.md` became `docs/build-log.md`. Removed because their work is done: `scripts/boards_pilot.py`, `scripts/check_m1.py`, the pilots' local files, the M3 report and the two old prompt files (copies of those are in the private repo).
