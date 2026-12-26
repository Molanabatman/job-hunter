# Build log, 14 to 23 Dec 2026 (history)

**This file is history, not instructions.** It is the old `STATUS.md`: how each milestone was built, what the pilots measured, every choice and every problem note in full. The current state is in `STATUS.md`. Read a section here only when `STATUS.md` points to it or you need the detail behind a choice. Its "Start here", "Next steps" and "Waiting for the owner" sections are out of date. When a finished piece of work has detail worth keeping, add a dated section at the end of this file and keep `STATUS.md` short.

Last updated 23 Dec 2026.

## Start here (handover)

**A new session reads, in this order:** this section; "Waiting for the owner" below; `CLAUDE.md` (the rules); `SCOPE.md` (phase 2; it wins over `SPEC.md`). Private details are in `CONTEXT.md`, section "Handover, 22 Dec 2026". Do not plan or build M13 to M17 again: they are done.

**Where things stand (23 Dec 2026):**

- **Owner's direction, 22 Dec:** remote jobs first, project leads later. Build order agreed the same day: the home LinkedIn worker (M18), then company boards at scale (M22), then the "can I be hired from Pakistan?" judgment (M23). After those: a fit score against the CV and a faster apply page, then health alerts. The work may stay local until more is done.
- **Released on 23 Dec 2026, with the owner's yes the same day: M13 to M18 and M22 to M25 are live.** What was done, in order: migrations 6 to 14 applied (the row counts of jobs, drafts and seen jobs were the same before and after); Remotive, Working Nomads and Remote OK off, Glassdoor on, daily cap 50; the owner's skills profile loaded; `main` pushed; the dashboard deployed; 42,866 company boards imported (43,114 in all); the home LinkedIn worker switched from pilot to live; the cloud `linkedin` source switched off. Details under "The release of 23 Dec".
- **Still off after the release:** every paid source (Reddit, Facebook groups, LinkedIn posts, Upwork: each needs the owner's yes to its cost), the LinkedIn Apify fallback, X, and real email (`SEND_MODE=test`). **Phone alerts from the cloud collector are off** until the owner adds the GitHub secret `NTFY_TOPIC` ("Waiting for the owner").

- M0 to M11 were built and live in test mode before phase 2. The public `main`, the live collector and the dashboard deploy are now at the release (23 Dec).
- Phase 2 (`SCOPE.md`, approved 19 and 20 Dec): remote jobs open to Pakistan first, freelance project leads of every development kind second, a $0 monthly budget. Milestones M13 to M21 are in `SCOPE.md` section 6.
- **The release hold is over.** `phase2` and `main` are the same commit. New work is committed and pushed as `CLAUDE.md` says ("Commits and pushes"); a database change or a dashboard deploy still needs the owner's yes.
- **How the owner wants to work (20 Dec):** keep building without stopping at each milestone's check; collect every check, approval and decision into one short message at the end. The owner is busy with job interviews: short, plain words.
- **Paid tests:** the owner approved the four planned paid tests on 20 Dec and they ran the same day (about $0.11 of free credit; results under "Tests run on 20 Dec"). The monthly costs of the paid sources are **not** approved yet: ask at the release.
- **Running now (1):** the home LinkedIn worker, **live**: Task Scheduler task "JobHunter home worker", a round about every 20 minutes while the owner is logged on. It writes to the database. Check it with `scripts/home_worker.py status` and `python -m collector.home --report`; stop it with `scripts/home_worker.py remove`. Its local files are in `private/home_worker/`.
- **The boards pilot ended** on 23 Dec 01:05 UTC, and one more hour after the tuning (12 rounds, 23 Dec 01:21 to 02:16 UTC) confirmed it: numbers under M22. Read them with `scripts/boards_pilot.py --report`. Files in `private/boards_pilot/`.
- **Running now (3):** the two-day Upwork read (`scripts/upwork_read.py --go --hours 48`), a background Python process on the owner's laptop, started 20 Dec 15:20 UTC. The laptop slept for part of the time, so it was at pass 73 of 96 on 22 Dec 15:33 UTC; it ends after pass 96 if the laptop stays awake. Its files are in `private/upwork_read/` (never committed). If it stopped (restart), run the same command again with a smaller `--hours`: the actor keeps the feed position, and the files append.
- **The read so far (22 Dec, 73 passes, $0.07):** 47 posts read, 30 passed the hard filter (dropped: location 9, budget 6, applicants 2), 29 leads, 26 of them at 60 or more. 7 posts named their business, but with no search key none could be looked up; 1 linked its site, and the brief refused to read it ("not_allowed": a redirect to another host, a non-public address or a port; check whether that was right). All 29 ended "bid only". Cost about $1.05 a month at this rate, inside the $2 cap. See the problem note "The M17 check needs more than a two-day read".
- **The owner's answers on 23 Dec:** the skills profile is fine for now; the laptop is on and plugged in; "yes, do all of this" to the release. One more choice the same day: the owner's own notes on the Upwork lane are kept out of the public repo (`CLAUDE.md`, "Project leads").

**What the next session does:**

1. When the read ends: `scripts/upwork_read.py --report`, put the numbers here and tell the owner in a few lines.
2. As the owner's inputs arrive, act on them (list below). Projects file complete: `scripts/load_projects.py --check`, `scripts/gig_kit.py`, `scripts/upwork_read.py --redraft 8`, and `scripts/try_leads.py wordpress_jobs --drafts 10` for the M15 check. Tavily key in `.env`: propose the longer Upwork read in the problem note (needs the owner's yes for its cost).
3. Watch the first days after the release ("The release of 23 Dec", "To watch"). Switch on a paid source only when the owner approves its cost.
4. M18: read the worker's report a day after the release (`python -m collector.home --report --hours 24`) and put the numbers here. If many rounds are refused, go to 1 job page a round (`max_details_per_round`), since jobs in Pakistan are saved from the card anyway. If the "names Pakistan" trial search saves nothing in a few days, take it out.
5. M22: watch the `ats` line in the collector's log for `throttled`, `late` and `stuck`: all three should stay at 0 while the 43,000 boards get their first read (about 6 hours from 07:15 UTC on 23 Dec).
6. M24: the profile is loaded. After a change to `private/profile.yaml`: `scripts/load_profile.py --check`, then `scripts/load_profile.py`.
7. Next builds: M19 to M21 (`SCOPE.md`). Ideas kept for later, none approved: the job post's text on the card; a daily count of jobs per source to alert on a drop in volume; the home worker watching the cloud collector; Lever's EU boards; clients for Workday, BambooHR, Personio and Rippling.

| Part | State now |
|---|---|
| Clock | Supabase starts `collect.yml` every 5 minutes; `backup-clock.yml` is configured. |
| Database | Supabase, Singapore. Migrations 1 to 14 applied (6 to 14 on 23 Dec). 35 MB of 500 used after the board import. |
| Dashboard | Live on Vercel (Hobby plan, Singapore). The URL is in the private `CONTEXT.md`. Releases use the direct upload in README, "Deploy the dashboard". |
| Email | `SEND_MODE=test`. **The M9 check passed on 19 Dec:** a test-mode send from the live dashboard reached the owner's inbox with the CV attached. |
| Off for now | X, Reddit, Remotive, Working Nomads, Remote OK and the cloud `linkedin` source (source switches); the paid lead sources; the LinkedIn Apify fallback (Settings switch). |
| Live settings | Daily cap 50, gap 58 seconds, Apify cap $5. The send pause switch is off. |

### M18: the home LinkedIn worker (built 22 Dec, pilot running)

- **What it is.** `python -m collector.home` runs one round on the owner's laptop: LinkedIn's public job search, logged out, with the project's honest User-Agent, no cookies, 12 to 20 seconds between requests. It stops at the first refusal and waits longer after each one (12 minutes, doubling, up to 3 hours). `scripts/home_worker.py install` puts it in Windows Task Scheduler: a round about every 20 minutes, no admin rights, no stored password, no window, never two rounds at once. It does not wake the laptop; a missed round starts when the laptop is back.
- **What a round reads.** One Pakistan remote search every round and one of two rotating searches (`config/linkedin_home.yaml`: software jobs in Pakistan, and remote jobs anywhere whose post names Pakistan), then up to 2 job pages: 12 requests an hour at most. Job pages of "Senior", "Staff", "Lead" and similar titles are read after all the others. Jobs that passed the title rule but got no page wait in a small backlog (80 at most, 12 hours at most), Pakistan first. Copies of one post in several cities share one page read.
- **First pilot hour (22 Dec 18:53 to 20:08 UTC):** 4 rounds ran and 3 of them were refused, each time once about 12 requests had been made within half an hour; by requests that is 3 of 20 (15%), but by rounds it is too many. The load was cut the same evening to about 25 requests an hour (and again on 23 Dec, below).
- **The first night (22 Dec 18:53 to 23 Dec 02:19 UTC, 7.4 hours):** 19 rounds ran and 19 were skipped while cooling down. 85 requests, 10 refused (12%). After a rest of an hour and a half LinkedIn answered 27 requests in an hour; over the next three hours it answered about 10 an hour and refused the rest. **So a home connection gets about 10 requests an hour.** 38 job pages were read and 17 jobs saved, every one of them in Pakistan (12 of the 17 remote). Each round left 100 to 140 fitting jobs without a page, and the backlog stayed full at 80: 54 of those were remote jobs filed under one other country (Brazil, the USA, India ...) from the four wide "Worldwide" searches, and none of them ever got its page.
- **Changed on 23 Dec because of that.** (1) **A job in Pakistan is never lost for want of a page.** If its page cannot be read within 15 minutes, it is saved from its search card: title, company, place, time and link, tagged `card_only`; the dashboard shows "No post text". A senior title saved this way is dropped, as no years are known. Jobs of other searches are kept only with their page, because the card of a job abroad does not say who may apply. (2) **The four wide "Worldwide" searches are out.** They found far more than the pages allow and gave nothing. In their place one trial search asks for remote jobs anywhere whose post names Pakistan; its pages are read after the Pakistan remote ones. Remote jobs abroad that take Pakistan come from the company boards (M22), which have no such limit. (3) **The load is 12 requests an hour:** a round every 20 minutes, 2 searches and at most 2 job pages. The pilot runs on with this plan from 23 Dec 02:50 UTC (its waiting list was cut to the 26 Pakistan jobs).
- **First rounds on the new plan (23 Dec 04:10 and 04:31 UTC):** both answered in full, 4 requests each, none refused. The first passed 18 waiting jobs on from their cards and saved 9 of them after the rules and the AI step (8 on-site in Pakistan, 1 remote); the others were senior titles or outside the owner's tracks. No job from the "names Pakistan" trial search has been saved yet. The report now also shows how many job cards each search gave (`by_search` in the round log): a trial search that always gives 60 cards is being ignored by LinkedIn.
- **Pilot mode** (`--pilot`, the mode installed now) saves to a local file, never the database. Live mode writes to the database and needs the release (migration 10).
- **Heartbeat.** After each round the worker writes the settings row `home_worker` (last seen, last good round, a day's counts). The Health page shows it and warns when the worker has not run for an hour or has been refused for two hours. The LinkedIn Apify fallback, when its switch is on, now runs only after two hours without a good home round.
- **Live checks, 22 Dec, from the owner's connection.** A probe of 6 requests: all answered. Round 1: 3 searches and 8 job pages, 11 requests, none refused, 6 jobs kept. Rounds 2 and 3, 13 and 26 minutes later: refused (HTTP 429) at the third and at the second request. So LinkedIn limits a home connection too; the pilot measures how much. Each refused round stopped at once and kept what it had found.
- **Still open:** a day of numbers on the new plan (are rounds still refused? how many jobs come from the card, how many from the "names Pakistan" trial search: in the report, saved jobs outside Pakistan are its finds); the restart and sleep-wake checks (the owner's); switching the cloud `linkedin` source off at the release.

### M22: company boards at scale (built 23 Dec, pilot running)

- **Why.** 228 hand-picked boards gave about 4 saved jobs a day. An open public list (github.com/kalil0321/ats-scrapers, data under CC0) names about 41,600 boards on the eight systems below. `scripts/import_boards.py` adds them; the list is downloaded on each run and never copied into this repo.
- **Five new board clients:** Workable, SmartRecruiters, Recruitee, Breezy and Teamtailor, next to Greenhouse, Lever and Ashby. Each was built against the live public API. All eight now give the board's own country and workplace fields where the system has them (Greenhouse has neither).
- **Each board earns its own pace** (`collector/sources/ats.py`): 15 minutes after it gave a saved job, 45 minutes while it posts fitting jobs, 6 hours with fitting titles but nothing new (3 hours until the pilot), a day with no fitting title, two days when empty. SmartRecruiters lists only recent postings, so its boards wait 6 hours at most.
- **Polite and hard to break.** At most 3 requests at once and 4 a second to one board system (Workable: one at a time, 30 boards a run). A system that answers "too many requests" is left alone for the rest of the run. A board is switched off only after three "gone" answers hours apart. When most of one system's boards fail in the same run, no board is blamed.
- **Only fitting, fresh jobs leave the source.** The title rule runs inside the source, and descriptions are converted to text only for jobs that pass it.
- **First live rounds, 22 Dec (laptop, nothing saved to the database):** 1,103 boards answered in three rounds of about 30 seconds each, 25 were gone (2%), none refused. Of 13,604 postings listed, 1,461 had a fitting title, 63 were also under 48 hours old, and 7 passed the place rule.
- **The five-and-a-half-hour pilot (22 Dec 19:30 to 23 Dec 01:05 UTC, laptop, nothing saved to the database):** 64 rounds, about 49 seconds each (64 at most), none out of time, none stuck after the fix. 33,844 board polls answered, 1,169 gone (3%), 28 other errors. 548,818 postings listed, 74,774 with a fitting title, 6,295 also fresh; 873 passed the rules and 209 were saved after removing copies of one job in many cities. Of the 209: 186 are locked to a region, 21 are tier 1 (5 worldwide, 4 in a region that takes Pakistan in, 12 unclear), 2 are on-site in Pakistan. Tier 1 came from Greenhouse (10), Ashby (6), Lever (3), Breezy and Teamtailor (1 each).
- **What that means a day.** Most of the 209 came from each board's first read, which shows two days of postings at once, and four fifths of the boards had been read. So expect roughly 100 to 130 saved jobs a day from the boards, about a tenth of them possibly open to a person in Pakistan, before the AI step judges each one. It was Christmas week, so a normal week may give more.
- **Tuned after the pilot.** (1) The boards asked for about 154,000 polls a day with a fifth of them not yet read: more than the 172,800 a day that 600 boards a run allows. Quiet boards now wait 6 hours and empty SmartRecruiters boards a day (their list covers 48 hours, so nothing is missed): about 120,000 polls a day, near 70% of what fits. (2) Workable answered "too many requests" in 55 of 64 rounds. It limits by count, not speed: about 40 answers, refilled at about 8 a minute. A run now asks at most 30 Workable boards, one at a time, from a queue of their own, so its backlog never takes other systems' places; its busiest boards will be polled about every 45 minutes, not every 15. (3) Each system has its own threads, so a slow one does not hold up the others.
- **The confirming hour (23 Dec 01:21 to 02:16 UTC, 12 rounds).** The first round was still refused by Workable (its allowance was used up by the tests just before). The next 11 rounds had no refusal, no board left waiting, none late and none stuck; a round took 34 to 49 seconds.
- **Reposters are dropped (23 Dec).** In that hour one Lever board, Jobgether, put 92 jobs into a single round. It reposts other employers' jobs under its own name, and `SCOPE.md` already skips it as a source. `config/rules.yaml` now has a built-in list, `company_drop`, that adds to the owner's blocklist. The company name is now checked before a job's detail page is read (it was checked after), so a blocked company costs no LinkedIn request, and a board whose posts are all blocked counts as holding nothing for us and is read once a day. Seen in the same file and left alone: boards of staffing firms, and one company posting the same role in 15 countries (37 cards; nearly all region-locked, so hidden by default).
- **Two title fixes from the same file (23 Dec).** "Fitness Trainer, AI Expert" and "CEO - AI Finance" passed the title rule on the word "AI". `ai expert` is now in `title_drop`, and `ceo`, `coo`, `founder` and `co-founder` are in `seniority_drop` ("Founding Engineer" still passes).
- **Not done:** Lever's EU boards (72 in the list) and boards on a company's own domain are left out. Workday, BambooHR, Personio and Rippling have no client yet.

### M23: "can I be hired from Pakistan?" (built 23 Dec)

- **The problem.** Of 906 remote jobs in the database on 22 Dec, 858 were locked to a region and 29 were worldwide. A job limited to "APAC" or to "UTC+1 to UTC+6" counted as locked, and a post filed under one country but open to all counted as locked too.
- **The rules** (`collector/geo.py`) read the stated region and time-zone range: Asia, South Asia, APAC, a range that includes UTC+5 and the like take Pakistan in; a country or region list without it does not; anything else is left open. A board's own "on-site" or "hybrid" field now beats remote words in the location.
- **The AI step** answers one more question for each post: can a person living in Pakistan, with no other work permit, be hired for this role? "yes" only when the post says so; "no" when the post limits who may apply. A "no" outranks a location that only looked open. A missing answer changes nothing.
- **Result on the job:** the tag `pk_open`, tier 1, and first place in the feed with the worldwide jobs (migration 12). The Apply-by-hand page hides region-locked jobs unless "Show region-locked" is on.
- **Titles that are not software jobs** ("AI trainer", "AI evaluator", tutor, mentor, video editor and the like) are dropped by a new list, `title_drop` in `config/rules.yaml`. Delete a line to let that kind through.
- **Live sample, 22 Dec (the eight free job boards, last 48 hours, nothing saved):** about 720 fresh posts read; 68 passed the title and seniority rules, 28 passed all rules; the AI step kept 19. Of those, 16 are locked to a region (9 to the USA) and 3 are open to a person in Pakistan. The model's answers agree with the location and with the lines of the posts that were looked at (an "Anywhere" job narrowed to EMEA, a post filed under one country opened, an APAC job opened); the posts were not each read in full. So the free boards give 1 or 2 open jobs a day: the volume has to come from the company boards (M22) and LinkedIn (M18).
- **Still to check:** 20 `pk_open` jobs by hand after the release; the sample above is small.

### M24: fit score (built 23 Dec)

- **What it is.** Each job gets a score from 0 to 100: how many of the skills the post asks for the owner has. The card shows the score, the stack, the asked skills the owner lacks, and the pay when the post states it. The list can be narrowed to a minimum fit and searched by title or company.
- **How.** The AI step lists the technologies a post names and copies its pay. Code keeps a skill only when the post really names it, and a pay only when every number of it is in the post. `collector/pipeline/fit.py` then compares the skills with the owner's profile by plain arithmetic: a strong skill counts 1, a good one 0.8, a little-used one 0.5, a missing one 0; each year the post asks beyond the owner's costs 15%, down to 55%.
- **The profile** is the private file `private/profile.yaml` (format: `config/profile.example.yaml`), loaded into the settings row `profile` by `scripts/load_profile.py`, which also scores the saved new jobs again. **The profile is never sent to an AI model**: the model reads the post only. A first draft of the file was written from the CVs on 23 Dec; the owner checks it.
- **Migration 13** adds `skills`, `salary`, `fit` and `fit_missing` to the jobs table and makes the feed view again so it lists them. It must be applied before the new collector runs: the collector writes those columns.
- **Tried on real posts (22 Dec, one free AI call, 8 posts):** skills and pay were copied correctly; scores ran from 0 to 42 for jobs outside the owner's stack. No hallucinated skill passed the check.
- **Without a profile** (or for a post that names no skills) there is no score, and nothing else changes.

### M25: health alerts on the phone (built 23 Dec)

- After each cloud run, `collector/watch.py` looks for: a source failing 3 runs in a row for over 2 hours; a source that runs without error but has found nothing for a day when it used to; the home worker silent or refused for 6 hours; no job saved at all for 12 hours.
- New problems go to the phone in one ntfy message (the same topic as the lead alerts), with a link to the Health page. A problem is reported once, then every 3 days while it lasts; when it goes away it is forgotten. The settings row `health_alerts` keeps the record.
- It needs nothing new: `NTFY_TOPIC` and `DASHBOARD_URL` as for M14. Without them it does nothing.
- The collector cannot report its own death: the Health page banner and the backup cron cover that.
- **The database's size** is watched too (migration 14): at 400 MB of the free plan's 500 MB the phone gets a message. The same migration makes the nightly clean-up stricter, because the company boards save several times more jobs a day: a job never acted on loses its text after 21 days (was 60) and is deleted after 45; jobs sent, applied to, replied to or skipped are kept. This is the clean-up item of M20, done early.

### M13: finish pending work

Done locally on 19 Dec. On 20 Dec the owner put the release on hold: nothing is applied, pushed or deployed until project hunting is built, and then everything is released together. The owner also widened project hunting: every kind of development project; Reddit, forums, Facebook groups, LinkedIn posts, marketplaces and Upwork as sources; Fiverr gigs; a business brief and a personalised first message for each lead. The research round on those points finished on 20 Dec (report kept private on the owner's PC). The owner approved the plan the same day, with two additions: the Upwork lane with outside contact, and the gig kit. `SCOPE.md`, `SPEC.md` section 9 and `CLAUDE.md` are in line with it.

The M13 work is committed on the local branch `phase2` (20 Dec), not pushed.

Ready for that release:

- The paste-intake form and its code are removed (the owner's Chrome extension already covers that workflow). Migration 6 no longer has the intake table or its function, and is renamed `20261217000006_cooldown_evidence.sql`.
- Kept from the 17 Dec work: the LinkedIn cooldown after throttling (30 minutes, doubling to 6 hours, honoring `Retry-After`, shown on Health); full-post email evidence saved on each draft; atomic draft creation (`create_review_drafts`); the Himalayas Pakistan search with a one-hour interval.
- Source defaults in code: Remotive, Working Nomads and Remote OK start off; Glassdoor starts on. The live switches change at release.
- `scripts/db_push.py` now finds `npx` on Windows.
- Checks on 19 Dec: 1,507 Python tests, 21 database tests, 3 browser checks on made-up data, dashboard lint, type check and build all pass. The privacy scan of every changed file is clean. The migration dry run lists only migration 6. The read-only draft preview scanned 218 recent jobs and found none to backfill.

### The release of 23 Dec

The owner said yes on 23 Dec 2026. Before it: 2,871 Python tests, 38 database tests and 6 browser checks passed; dashboard lint, type check and build passed; the privacy scan passed on every commit and on all commit messages; the migration dry run listed exactly migrations 6 to 14.

What was done, in order, and what each check showed:

1. **Migrations 6 to 14** (`scripts/db_push.py`). Before and after: 1,087 jobs, 58 drafts, 20,299 seen jobs, 248 boards. The feed view answers with the new columns.
2. **Live settings:** Remotive, Working Nomads and Remote OK off; Glassdoor on; daily cap 50.
3. **The skills profile** (`scripts/load_profile.py`): 56 skills.
4. **`main` pushed.** The tests workflow passed. The first run on the new code read all 248 boards in 34 seconds and saved 15 project leads from PeoplePerHour; WordPress jobs and Freelancer.com answered.
5. **The dashboard deployed** (direct upload). Its pages answer.
6. **The board list** (`scripts/import_boards.py`): 42,866 boards added, 43,114 in all, first reads spread over 6 hours. The next run read 357 boards in 35 seconds with nothing refused, late or stuck.
7. **The home LinkedIn worker live** (`scripts/home_worker.py install`). Its first live round (07:34 UTC) read 2 searches and 2 job pages, saved a job to the database and wrote its heartbeat. Then the cloud `linkedin` source was switched off.

**The first hour live (07:10 to 08:14 UTC):** 13 collector runs, all good; about 530 boards read a run in about 35 seconds. The home worker ran 3 rounds: the second passed 36 waiting jobs on from their cards and saved 15 of them, although LinkedIn refused its second search; the third ran in full. Saved in that hour: 17 LinkedIn jobs (15 from the card), 5 jobs from the boards, 15 project leads; 8 of the new jobs are tier 1.

**To watch:**

- **Glassdoor answers 403 to GitHub's servers** (every search in its first two runs). It was switched on as `SCOPE.md` says ("measure for a week"). If it has not given one good run by 30 Dec, switch it off and say so here.
- **Recruitee answered "too many requests" to GitHub's servers once** in the first hour (it never did to the laptop). The collector left its boards alone for 30 minutes. If it happens in most runs, give Recruitee a limit of its own, as Workable has.
- **Phone alerts from the cloud are off:** the log says "alerts: off (NTFY_TOPIC is not set)". Health alerts (M25) and lead alerts (M14) start when the owner adds the secret.
- **The AI step's free quotas** with the boards' extra jobs: the `model:` log line should show `unclassified=0`; a growing count means the free models are used up for the day (the jobs are classified on a later run).
- **The database's size** (35 MB of 500): the Health page shows it, and the nightly clean-up keeps it small.
- Missing GitHub secrets switch only their own feature off: `NTFY_TOPIC` and `DASHBOARD_URL` (alerts), `APIFY_TOKEN2` and `APIFY_TOKEN3` (paid lead sources), `PAGESPEED_API_KEY` (speed scores in briefs), `TAVILY_API_KEY` (the Upwork lane's web search).

Not done in the release, on purpose: no paid source was switched on, no real email is sent, and `scripts/load_projects.py` waits for the owner's projects file.

### Next steps, in order

1. ~~Commit the M13 work on the local branch `phase2`.~~ Done 20 Dec. Push nothing (`CLAUDE.md`, "Release hold").
2. ~~Build M14 (project hunting core), M15 (first-message drafts and the gig kit), M16 (more lead sources) and M17 (the Upwork lane).~~ Built 20 Dec; their laptop checks wait for the owner (below).
3. ~~Release M13 to M17 together.~~ Done on 23 Dec, together with M18 and M22 to M25 ("The release of 23 Dec").
4. M18, the home LinkedIn worker, and the remaining milestones as `SCOPE.md` lists them.
5. Last: correct the six CVs listed in private `CONTEXT.md` section 6, run `scripts/upload_cvs.py`, and go live only when the owner says "go live".

Needed from the owner along the way (all free; `SCOPE.md` section 7): the ntfy app and one phone test (M14); accounts on the n8n and Make forums (M14); the projects file and a Fiverr seller account (M15); Freelancer.com and PeoplePerHour accounts (M16); approval of the expected Apify cost before each new scraper's first run.

### Waiting for the owner (asked together at the end)

The owner asked on 20 Dec to keep building and to collect every check, approval and decision for one message at the end. Milestones are committed on `phase2` with their checks pending.

- **Phone alerts (5 minutes, needed for M14 and M25).** (1) Install the ntfy app on the phone and subscribe to the topic that is in `.env` as `NTFY_TOPIC`. (2) Run `.venv/Scripts/python scripts/ntfy_test.py`: a test message must reach the phone. (3) Give the same topic to GitHub so the cloud collector can alert: on the repo's page, Settings, "Secrets and variables", Actions, "New repository secret", name `NTFY_TOPIC`, value: the topic from `.env`. Add `DASHBOARD_URL` the same way (the dashboard's address), so an alert opens the right page.
- **Paid tests, approved by the owner on 20 Dec and run the same day** (third Apify account, about $0.11 in all): see "Tests run on 20 Dec" below. The monthly costs still need approval.
- **M14 forums:** choose an option in the problem note "The n8n and Make forums forbid automated reading" (recommended: the forums' own emails).
- **M14 check:** the test alert on the phone; `scripts/try_leads.py` lists real requests; the Projects page on made-up data.
- **Security:** reset the live Apify account's proxy password (it showed once in a local tool output on 20 Dec; it is in no file, log or commit).
- **M15 projects file:** `private/projects.yaml` is pre-filled from the facts in `CONTEXT.md`. Fill every TODO (links, stacks, price ranges, delivery times; none were guessed), delete anything not to cite, set `approved: true`, then run `scripts/load_projects.py --check` and `scripts/gig_kit.py`.
- **M15 PageSpeed key (free):** Google Cloud console, a project, "APIs & Services", enable "PageSpeed Insights API", "Credentials", "Create credentials", "API key", restrict it to that API. Put it in `.env` as `PAGESPEED_API_KEY`. Without it briefs have no speed scores (Google gives keyless calls no quota).
- **M15 Fiverr:** open a seller account and post up to four gigs from `private/gig_kit.md`, by hand.
- **M15 check:** `scripts/try_leads.py wordpress_jobs --drafts 10` prints 10 drafts for real posts; read them (specific, true, human). Read `private/gig_kit.md`: every claim true.
- **M16 Facebook groups cost:** the reader of three public groups on the third Apify account: about $0.03 a run, 4 runs a day, about $3 a month, hard cap $3 a month. Approve it, then switch the source on (Health). Its first run is the live test.
- **M16 LinkedIn phrases and cost:** six phrases from the test are set in `config/linkedin_posts.yaml` (change them if you like). The watcher runs every 30 minutes on the live account: about $3 a month for about 1 good lead a day, caps $0.15 a day and $4.50 a month. Approve that, then switch it on.
- **M14 Reddit cost:** the three Reddit sources on the second account: about $2.60 a month (each subreddit now has its own run), cap $4. Approve it, then switch them on.
- **M16 accounts (free):** open a Freelancer.com account and a PeoplePerHour account, to bid on the leads by hand. The collector needs neither.
- **M16 check:** `scripts/try_leads.py freelancer,peopleperhour` lists real requests (Freelancer.com keeps only projects under 30 minutes old, so run it twice an hour apart if the first run finds none); the Facebook groups' first run and the LinkedIn phrase test list real requests; costs stay inside the free credit.
- **M17 search key (free):** sign up at tavily.com (free plan: 1,000 searches a month, no card), copy the API key, put it in `.env` as `TAVILY_API_KEY`. Read the problem note "The free web search's use policy" first. Without the key the lane still runs, on the sites and cross-posts the posts themselves give.
- **M17 two-day read:** running on the owner's laptop since 20 Dec 15:20 UTC; slowed by laptop sleep (pass 73 of 96 on 22 Dec). Keep the laptop on and the lid open until it ends. Then `scripts/upwork_read.py --report`. Drafts wait for the projects file: once it is complete, `scripts/upwork_read.py --redraft 8`, then `--report` again.
- **M17 watcher cost:** every 30 minutes on the third account, with the tightened search: about $1 to $1.83 a month (measured about $1.05 in the read), hard cap $2. Approve it, then switch `upwork` on (Health).
- **M18 check:** the worker is live. Once, restart the laptop, and once let it sleep and wake: the worker must carry on by itself (`scripts/home_worker.py status` shows the last run). To run with the lid closed: Control Panel, Power Options, "Choose what closing the lid does", "When I close the lid: Do nothing" for "Plugged in".
- **M24 profile: answered on 23 Dec.** The owner accepted the first draft of `private/profile.yaml` for now. It is loaded at the release. To change it later: edit the file, `scripts/load_profile.py --check`, then `scripts/load_profile.py`.
- **M24 check (after the release):** 10 job cards: the stack and pay match the post, and the fit score looks fair.
- **M25 check:** the M14 phone test (`scripts/ntfy_test.py`): health alerts use the same route. Nothing else to do; the first real fault after the release shows up on the phone.
- **M17 check:** from the read's report: the cost fits the cap; of 20 posts marked "named business", at least 15 show the right business and a working public contact route (open each one); 5 drafts read well. The two-day read cannot reach 20 (problem note "The M17 check needs more than a two-day read").
- **Housekeeping:** copy the changed `.env`, `CONTEXT.md` and the new `private/projects.yaml` to the private repo and push it (it also has one local commit, not pushed). At release: GitHub secrets `APIFY_TOKEN2`, `APIFY_TOKEN3`, `NTFY_TOPIC`, `DASHBOARD_URL`, `PAGESPEED_API_KEY`, `TAVILY_API_KEY`; migrations 6 to 9 and `scripts/load_projects.py`.
- **Apify accounts, 22 Dec:** live account $0.03 used of $5 (cycle to 11 Jan); second $2.77 of $5 (to 13 Jan); third $1.76 of $5 (to 13 Jan). On the third, the read takes a few cents more. Facebook groups ($3) and the Upwork watcher ($2) together need the full $5, so in this first cycle whichever runs out first stops; from 14 Jan both fit. The account's own total is checked before every run, so nothing is billed.

#### Tests run on 20 Dec (owner's approval the same day)

- **Upwork estimate** (about $0.003 for 12 estimates). The first search gave about 198 posts a day ($5.90 a month), too many for the $2 cap. Tried: client spend floors ($1,000: 135 a day; $5,000: 91), a budget floor (drops every hourly job), several subcategories (the actor takes only one), job score 60 (65 a day). Chosen: the actor's job score of 65 or more, about 46 posts a day (23 to 80), about $1.83 a month, fixed and hourly jobs, better clients.
- **Upwork sample** (5 posts, $0.005). The real fields match the code: all 5 parsed and passed the hard filter.
- **LinkedIn phrase test** (about $0.08). 39 posts in a day for 8 phrases, 3 leads, 1 at 60 or more. Three phrases found nothing. A search that finds nothing costs $0.001, so the watcher now runs every 30 minutes, with six phrases in one search.
- **Reddit** (about $0.006). The phrase search: 35 posts, 5 leads. The two subreddit readers failed at first: the reader now refuses the joined "a+b+c" name (HTTP 400, "must match pattern"). With one run per subreddit: 238 posts, 22 leads. Scores were low (best 56): most hiring posts there are small jobs, as the M14 research found.
- **Apify cost readings were too low**, found in these tests: a finished run's cost settles about 2 seconds after it ends, and the client read it at once (a 12-post run was recorded as $0.0001, really $0.024). Fixed in `collector/apify.py`: it waits 3 seconds, reads again, and also counts the run's charged events at their prices (at least one per item returned). The account's own total, checked before every run, kept billing safe throughout.

### Decisions waiting for the owner

- At the release: which paid sources to switch on, and their monthly costs (all free credit): LinkedIn posts about $3, Reddit about $2.60, Facebook groups $3, Upwork about $1 to $1.83.
- LinkedIn post phrases: six from the 20 Dec test are set in `config/linkedin_posts.yaml`; the owner may change them.
- Upwork drafts open with "I saw your post about ..." and do not name Upwork: confirm or change.
- M17: use Tavily for the lane's web search, or run the lane without web search (problem note "The free web search's use policy").
- After a month of the Upwork lane: keep it, change it or switch it off.
- **M12** (reading the inbox for replies and bounces): build it or not?
- When to go live.

Settled on 19 Dec (`SCOPE.md`): daily cap 50; Glassdoor on; Remotive, Working Nomads and Remote OK off; X stays off; Rozee.pk and Wellfound come in through email alerts in M19; Google Jobs data through free API tiers in M20; LinkedIn jobs move to the home worker in M18.

Settled on 20 Dec (`SCOPE.md`): one release after M17; phone alerts through ntfy, because Telegram does not answer from the owner's connection; Reddit and the tool forums become project sources in M14; Freelancer.com, PeoplePerHour, LinkedIn posts and three public Facebook groups in M16; the Upwork lane in M17; Fiverr as a shop window only. The system never works out who a poster is when the post names no business.

### Security follow-ups for the owner

- The Vault secret `github_pat` holds the old GitHub CLI login token. Replace it with a fine-grained token for this repo with Actions read and write. Verify the clock with the replacement before revoking the old token.
- Revoke the Supabase access token once no agent needs it, and rotate the other keys as planned.

### Approvals do not carry over

- Each paid test needs the owner's approval of its expected cost first. X has never completed a run and is capped at $0.03 a run.
- New template wording, new sources and "go live" all need the owner's own words.

### Not tested yet

- A real email send to an employer.
- X after its fix (`since_time` is now sent as text, matching the scraper's schema).
- The dashboard on a real phone, and a Chrome notification for a real job. Both were checked in an automated browser or with made-up data only.
- Tavily: no call made yet (no key). Its request and error codes follow its API reference.

## Milestones

| # | Built | Owner's check |
|---|---|---|
| M0 Repo and safety rails | Yes. CI green. | Waiting |
| M1 Database | Yes. `scripts/check_m1.py` passed 21 of 21 on 17 Dec. | Waiting |
| M2 First sources | Yes. The second live run added no repeats. | Waiting |
| M3 Rules and AI model | Yes. Report of 50 real posts in `private/m3_report.md`. | Waiting |
| M4 Cloud schedule | Yes, running since 14 Dec, 15:20 UTC. | Waiting |
| M5 LinkedIn and Indeed | Yes. Three-day log complete. Direct LinkedIn from GitHub stays unreliable; replaced by M18. | Done |
| M6 Dashboard | Yes, live with real data. | Waiting |
| M7 Company boards | Yes. 228 seeded boards (101 Greenhouse, 22 Lever, 105 Ashby), 7 added by itself. | Waiting |
| M8 Drafts | Yes. Nine approved templates loaded and 23 ready drafts on 18 Dec. | Owner review pending |
| M9 Sending | Yes. | **Passed 19 Dec** (test-mode send with CV reached the owner's inbox) |
| M10 Paid sources | Yes. First paid test on 14 Dec: Reddit works ($0.0006 a pass, 38 hiring posts, none kept), the LinkedIn fallback works ($0.0085 a pass, 24 jobs, 8 kept), X was refused (HTTP 400, nothing charged) and then fixed. | Waiting |
| M11 Trials | Glassdoor built; switched on at the release. Rozee.pk and Google Jobs blocked; replaced by M19 and M20. | Done |
| M12 Replies and bounces | No. Only if the owner says yes. | |
| M13 Finish pending work | Done. Live since 23 Dec. | |
| M14 Project hunting core | Live since 23 Dec, except the forum readers (problem note). The free sources are on; Reddit is off until its cost is approved. | Pending: the phone test; real requests on the Projects page |
| M15 First-message drafts and the gig kit | Live since 23 Dec. Real drafts and the gig kit wait for the owner's projects file. | Pending |
| M16 More lead sources | Live since 23 Dec: Freelancer.com and PeoplePerHour are on (15 leads in the first run). LinkedIn posts and Facebook groups are off until their costs are approved. | Pending |
| M17 The Upwork lane | Code live since 23 Dec, source off until its cost is approved. The two-day read is near its end (results in "Start here"). The search key is still to come. | Pending |
| M18 Home LinkedIn worker | Live since 23 Dec: a round every 20 minutes on the owner's laptop, jobs in Pakistan saved from the card when no page can be had. The cloud `linkedin` source is off. | Pending: a day of live numbers; a restart and a sleep-wake both resume |
| M19 to M21 | Not started. See `SCOPE.md`. Workable (part of M20) is done in M22; the database clean-up (part of M20) is done in M25. | |
| M22 Company boards at scale | Live since 23 Dec: eight board systems, 43,114 boards, a poll time per board. | Pending: `throttled`, `late` and `stuck` stay at 0 over the first day |
| M23 Open to Pakistan | Live since 23 Dec: region and time-zone reading, the AI step's answer, the feed ranking and the "Show region-locked" switch. | Pending: 20 `pk_open` jobs checked by hand |
| M24 Fit score | Live since 23 Dec: skills and pay from the AI step, the score against the private profile (loaded), the card, the fit filter and the search box. | Pending: 10 cards checked by the owner |
| M25 Health alerts | Live since 23 Dec, but silent until the GitHub secret `NTFY_TOPIC` is set. | Pending: the phone test and the secret |

## Live sources, 15 to 18 Dec

From `python scripts/source_report.py --days 3`, run at 15:02 UTC on 18 Dec. "Saved" counts jobs written to the database. The run totals cover the last three days.

| Source | Good runs | Saved | Note |
|---|---|---|---|
| Indeed | 144 of 144 | 202 | Largest source by saved jobs. |
| Himalayas | 144 of 144 | 95 | The Pakistan search change is still local. |
| LinkedIn Jobs | 13 of 859 | 94 | 846 runs hit HTTP 429. |
| Company boards | 859 of 859 | 21 | Greenhouse, Lever and Ashby combined. |
| Arbeitnow | 72 of 72 | 16 | |
| Jobicy | 72 of 72 | 13 | |
| We Work Remotely | 144 of 144 | 2 | |
| Remote OK | 143 of 144 | 2 | One read timeout. |
| Hacker News | 72 of 72 | 1 | |
| Remotive | 12 of 12 | 0 | |
| Working Nomads | 72 of 72 | 0 | |

Glassdoor, Reddit and X are off. The LinkedIn Jobs Apify fallback is also off. Rozee.pk and Google Jobs were blocked in testing. See the milestone table and problem notes for trial results.

## Differs from the spec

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

## Problem notes

### The n8n and Make forums forbid automated reading

- **Scope:** M14 reads the tool forums (n8n Jobs, Make Hire Help, jobs.wordpress.net; Airtable and Bubble optional) through their open feeds (`SCOPE.md` section 4). The risk table adds: read the terms first, and use email alerts where scraping is banned.
- **What we found (20 Dec):** both forums run Discourse with its standard terms: "You may not automate access to the forum, or monitor the forum, such as with a web crawler, browser plug-in or add-on, or other computer program that is not a web browser." Only crawling for a public search engine is allowed. The JSON feeds answer (status 200), but reading them on a schedule is the monitoring the terms forbid. The Bubble forum's terms page points to the main Bubble terms, which need a browser to read. jobs.wordpress.net has an official RSS feed and no such rule; it is built.
- **Tried:** read both forums' terms and robots.txt. Nothing is built for the two forums.
- **At stake:** about 3 hiring posts a week on n8n and 1 on Make (research, Dec 2026).
- **Options:**
  1. The forums' own emails. On each forum the owner sets the job category to "Watching First Post" and email notifications to "always", so each new request is emailed. Until M19 they land in the inbox; M19's Gmail reader (already planned for Rozee.pk and Wellfound alerts) then turns them into leads. Free and within the terms. **Recommended.**
  2. Build the forum part of the Gmail reader now, in M14. Leads reach the Projects page sooner, but Gmail reading moves forward from M19.
  3. The owner accepts the risk and the collector reads the JSON feeds every 30 minutes (about 100 light requests a day, no login). Breaks the terms.
  4. Read them through Apify. Same terms problem, plus cost.

### The live Apify account has $5 of free credit, not $10

- **Scope:** section 3 lists the live collector's account at $10 a month (LinkedIn post watcher about $5, Upwork watcher $3 to $4) and asks for confirmation before the Upwork watcher is built.
- **What we found (20 Dec, account API):** free plan, $5 of monthly usage credit, a $10 usage limit, no payment method; cycle 12 Dec to 11 Jan. Only $5 is free.
- **Plan:** `SCOPE.md` section 3 already covers this: the Upwork watcher runs less often and shares the third account. The code keeps account 1's cap at $5, so nothing is billed. M16 caps: LinkedIn posts $4.50 a month on the live account; Facebook groups $3 on the third account. M17: the Upwork watcher runs every 30 minutes (not 20) on the third account, with a $2 monthly cap. Second and third accounts this cycle (14 Dec to 13 Jan): $2.77 and $1.57 used of $5 each.

### The M17 check needs more than a two-day read

- **Scope:** M17's check (`SCOPE.md` section 6) is "a two-day live read with nothing saved: the cost fits the cap; of 20 posts marked 'named business', at least 15 show the right business and a working public contact route; 5 drafts read well".
- **What happened (20 to 22 Dec):** the search had to be tightened to fit the $2 cap (job score 65 or more). Over about two days it gave 47 posts, 29 leads, and 7 posts that named their business. With no search key yet, the lane could look none of them up (only a site the post links can be used without search); 1 post linked a site, which the brief refused to read. So 0 "named business" routes, and 0 drafts, because the owner's projects file is not complete yet.
- **Tried:** nothing more: the two missing inputs are the owner's (the Tavily key and the projects file).
- **Options:**
  1. Once the Tavily key is in `.env`: a second read of about 6 days, enough for about 20 named businesses at the measured rate (about 3.5 a day), about $0.25 of the third account's credit, then the same check. **Recommended.**
  2. Judge the lane on the named businesses one read gives (about 7 in two days), and keep watching after the release.
  3. Widen the Upwork search to see more posts: more named businesses, but over the $2 cap.

### The free web search's use policy

- **Scope:** the Upwork lane finds a named business's own site and looks for the same request posted openly elsewhere, "with one free web search" (`SCOPE.md` section 4). M17 allows a free search key if the build needs one.
- **What we found (20 Dec):** the model key's Google Search tool is not free here: the free Gemini models answer 429 when the search tool is on (200 without it), and 2.5 Flash-Lite, the one model with free search, answers 404 "no longer available to new users". So the lane needs a search key. Tavily's free plan fits (1,000 searches a month, no card), but its acceptable use policy, section 2, bars using its results to "facilitate unsolicited marketing". The lane's messages answer a post in which the business asked for this work, one message, at most 5 a day, sent by hand; a strict reader could still call a message sent outside Upwork unsolicited.
- **Tried:** the three free Gemini models with the search tool; Tavily's pricing, API reference and policy pages. No Tavily call made.
- **Built:** the lane works with or without the key. Without it, it uses only a site the post links and copies of the request already held; with `TAVILY_API_KEY` set, it also searches (at most 30 a day).
- **Options:**
  1. Use Tavily. More named businesses get a route; the policy point above is the owner's call. **Recommended**, because each message answers the business's own request.
  2. No web search. Fewer routes: about 1 post in 20 links its site, against about 1 in 6 that names its business.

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
- **What happened (15 to 18 Dec):** 846 of 859 runs were refused with HTTP 429. The 13 successful runs saved 94 jobs.
- **Paid fallback check (16 Dec):** Apify ignored the remote and newest-first parameters on all four remote search URLs. The old adapter treated every result in that batch as remote. The fix uses remote-related search terms for discovery, verifies the work arrangement from each listing, and marks earlier inferred labels as unclear in migration 5. Previously saved Apify IDs are excluded from paid requests. The corrected live retest returned 24 results, with one carrying explicit remote-work evidence.
- **Local fix:** the collector records a persistent cooldown for direct LinkedIn requests and honors `Retry-After`. This reduces repeated calls after a refusal.
- **Two decisions remain:** whether to enable the two-hour Jobs fallback and which authorized source, if any, to trial for automatic feed-post discovery.

## Choices made

### Repo and CI

- **Commit guard.** Git hooks in `.githooks/` run `scripts/check_public.py` on every commit, commit message and push. It blocks private paths, email addresses (except example domains), Pakistani phone numbers and every term in the git-ignored `private/forbidden_terms.txt`. CI runs the same check without the private list.
- **Log safety, two layers.** In-process: `collector/log.py` withholds any log line with an at-sign, hides exception messages and quiets HTTP libraries; the run fails if anything was withheld. In CI: collector output is piped through `collector/log_guard.py`, which does the same and fails the step.
- **Extra workflow.** `tests.yml` runs the public-repo check, `pytest`, the database tests and the dashboard's lint, type check and build on each push to main. Not triggered by pull requests.
- **Workflow input.** `collect.yml` takes a `trigger` input (`manual` or `clock`). The Supabase clock sends `trigger=clock`.
- **Repo settings.** Workflows from outside contributors' pull requests need approval; the default workflow token is read-only.
- **Action pinning.** Actions are pinned to commit SHAs. Checkout does not keep the token.
- **Python.** Local venv on 3.13; CI uses 3.12.
- **Local configuration.** `.env*` stays git-ignored. The variable names and setup steps are in `CLAUDE.md` and `SPEC.md`.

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

- **Sources.** A source can start switched off (`default_enabled = False` on the class: trials and paid sources); once its row exists, the Settings switch wins, and `--only` still runs it for a test. Remotive, Working Nomads and Remote OK start off since phase 2 (few saved jobs; `SCOPE.md`). Each source module lists its classes in `SOURCES`; `registry.py` finds them, so adding a source touches no shared file. Board clients do the same with `CLIENT`. Parsers raise on an unexpected payload, so a broken API shows as a failed run, not as zero jobs.
- **Setting gate.** A source can name a boolean setting (`requires_setting`); it runs only while that setting is true. The LinkedIn Apify fallback uses `linkedin_apify_fallback`.
- **LinkedIn.** Searches use LinkedIn's OR syntax, 4 keyword groups (`config/linkedin.yaml`), 10 jobs per page. A throttled job page (429/999) defers the job to the next run and stops further job-page requests that run; the run log shows a `deferred` count.
- **Indeed.** JobSpy 1.5.0 (about 130 MB with pandas; cached in CI). Searches by title (`title:(a OR "b c" ...)`) in Pakistan and remote on the US and UK sites (`config/indeed.yaml`), one page of up to 100 each. JobSpy hides refusals; the adapter turns an empty answer with an error into a failure. Indeed gives dates only: a post time is no earlier than the start of the window asked for.
- **Glassdoor.** JobSpy has no Glassdoor site for Pakistan, so the Pakistan search runs on glassdoor.com with the place "Pakistan" (every job came back in Pakistan). Keyword lists are short (15 words for Pakistan, 10 for remote): Glassdoor also matches words in the job text, and long lists flood the page. Job texts are fetched (about 12 requests a run over 3 searches; `fetch_description` in `config/glassdoor.yaml`). Dates are whole days, like Indeed. No employer apply link.
- **Ashby descriptions** are converted only for jobs that pass the title rule (big boards hold 900+ jobs). Lever slugs keep their case (the API is case-sensitive). Arbeitnow's remote flag is trusted only when true.
- **`html_to_text`** keeps a link's target when the link text does not show it (hidden mailto addresses, shortened URLs) and keeps list bullets on the same line as their text.
- **Source report.** `scripts/source_report.py --days N [--sources a,b]` prints runs, failures, success rate, jobs and requests per source from the `runs` table (counts and source names only).

### Paid sources

- **Apify client** (`collector/apify.py`). Runs start, are polled, then read (the sync endpoint gives no cost). Before each run: budget left = monthly cap minus the higher of our recorded spend this month and the account's own usage, minus runs under way; each run is capped with `maxTotalChargeUsd`. The cost read from the run is recorded as `apify:<source>`; if it cannot be read, the run's cap is recorded. At most 4 runs at once. A run's cost is read 3 seconds after it ends (it settles about 2 seconds late) and is the largest of its usage and its charged events at their prices, at least one primary event per item returned (20 Dec).
- **Budget stop.** When the month's Apify budget is used up, paid sources return nothing and log one line; that is not a failure.
- **X.** One actor run per pass with both queries (remote; Pakistan and its big cities), `since_time` = the window start, at most 50 tweets, capped at $0.03. Retweets skipped.
- **Reddit.** One actor run per subreddit (forhire, jobbit, remotejs, hiring), in parallel, 25 newest posts each, capped at $0.01 a run. Only posts tagged hiring (title tag or flair) are kept; "For Hire", stickied and removed posts are dropped. The actor has no "newer than" input, so the duplicate check drops repeats. One subreddit failing does not fail the others.
- **LinkedIn Jobs fallback.** Uses LinkedIn search URLs and remote-related query terms. The adapter checks each result's work arrangement because the actor ignored the remote filter in testing. The corrected sample cost $0.00625 per pass (about $2.25 per 30 days at one pass every two hours).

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
- **Contact details** (checked email, first name, hook) go straight to the draft step without separate job fields. A job's `kind` is `manual` until it has a draft. The local backfill reads the original job description to recover qualifying saved jobs.
- **Drafts.** Role addresses, blocklist, "emailed before" (a sent or sending draft) and a DNS check (DNS over HTTPS, so no new dependency; only the employer's domain is looked up). When the DNS lookup itself fails, the draft is still made. A later duplicate whose post has an email the kept job lacks goes to the model only for that email, and the draft attaches to the kept job. Jobs saved unclassified get their draft when a later run classifies them. A job with a draft has `kind = 'email'`.
- **Sending guard details.** `claim_send` serialises claims with a lock. The minimum gap can be raised in Settings but never below 45 seconds. The blocklist is checked again at send time. A test-mode send leaves the draft `ready` (so the real send can happen after go-live) and does not count toward the cap.
- **Sending.** Test mode unless `SEND_MODE` is exactly `live`, so a typo or a missing value cannot send for real. A test email goes to your own address with the real recipient in the subject (`[Test for ...]`), and the draft stays ready. The CV is fetched after `claim_send`, so the attached file is the one the claim saw. A failed send saves a short reason with the SMTP code on the draft (never the server's text); a dropped connection says to check the Sent folder before retrying, because the email may have gone out. A send that never finished stays `sending` (it still counts for the cap and the one-per-address rule) and is shown on Ready to send. The one-per-address override is a second, separate click after the refusal. The From name comes from the `sender_name` setting.
- **Settings limits.** Daily cap 0 to 50, gap 45 to 3600 seconds, source interval 5 to 1440 minutes, Apify cap 0 to 100 dollars. A template must keep `{greeting}`.

### Project leads (M14)

- **Leads are separate from jobs.** A source with `kind = "leads"` skips the job rules and job model step; `collector/pipeline/leads.py` screens, checks, scores and saves it. Tables `leads` and `lead_events` (migration 7) keep the leads and the outcome log; the dashboard and the collector reach them through database functions only.
- **AI lead check.** Runs before the job model step (leads go stale within the hour), batches of 10 through the same provider chain. Code checks each answer: a budget whose digits are not in the post is dropped; an email or link must be in the post; summaries hold no address or link. A post with no model answer is neither saved nor marked seen, so the next run tries it again.
- **Dropped after the check:** not a client, staff roles, not software work, scam signs, and posts that require a country or region that excludes Pakistan. A stated limit that still allows Pakistan costs 5 points.
- **Score** (`config/leads.yaml`): work kind, budget in dollars, the route the poster asked for, public replies, age, and flags. Rough currency rates are for the score only.
- **Cross-posts.** The same request in two places has one fingerprint; the later copy's link is added to the first lead, with no second model call.
- **Answered.** "They answered" is kept apart from the status (a lead can be replied and answered), to measure the Upwork lane later.
- **Alerts.** At most `lead_alerts_daily_max` (5) a day, counted per Karachi day; score at least `lead_alert_min_score` (70); posted within 6 hours; never a bid-only lead. Newest first among equal scores. One summary a day at `lead_summary_hour` (21:00 Karachi). Alert text: place, kind, budget, score, a short summary and the reply route; nothing about the owner.
- **Apify accounts.** The client takes an account (1, 2 or 3): its own token, usage keys (`apify:`, `apify2:`, `apify3:`) and cap setting. A watcher (several sources sharing one reader) can carry its own hard monthly cap. Run starts on one account are 1.2 seconds apart.
- **Reddit leads.** Three sources share one watcher on the second account with a $4 cap: the busiest hiring subreddits every 30 minutes, the quieter ones every 3 hours, and Reddit-wide search for six client phrases every 2 hours (`config/reddit_leads.yaml`). Each subreddit has its own run: the reader stopped accepting the joined "a+b+c" name on 20 Dec. They start switched off. The old Reddit jobs source stays as it was (off).
- **jobs.wordpress.net.** Official RSS feed every 30 minutes; each new listing's page is read once for its apply route, job type and budget. A "Full Time" listing is a staff role.
- **Backups for alerts.** The dashboard's Chrome notifications cover new leads too. True web push and a Gmail backup are built only if ntfy fails in use.
- **Not in M14:** pruning old leads (M20); Airtable and Bubble forums (optional, not built).
- **Seen on a real listing:** a post planted a line telling AI tools to change one word in the reply. M15's drafts must ignore instructions inside posts, and show the owner any word a post asks applicants to include.

### Drafts and briefs for leads (M15)

- **The projects file.** `private/projects.yaml` (format: `config/projects.example.yaml`); `scripts/load_projects.py` checks it and, once `approved: true`, mirrors it into `owner_projects` (migration 8) through `replace_owner_projects`. Errors name the project and field, never the private text.
- **New lead fields.** The lead check also returns the business name (kept only if the post contains it), the business's own site (only a link in the post, and never a marketplace, social network, form or file host: `not_business_hosts` in `config/leads.yaml`) and any instruction the post gives repliers (at most 25 words, no addresses). The instruction is shown to the owner on the card and never followed by the draft. Sources set `quote_expected` where a place expects a price in the first message (marketplaces, M16 and M17).
- **When.** After each run's leads are saved and before alerts: up to 4 new leads with score at least `lead_draft_min_score` (60, Settings), found in the last 24 hours, within 100 seconds of the run's model budget. A refused draft is tried in at most 3 runs. With no projects loaded, briefs still run and drafts wait without using up their tries. An alert says "Draft ready" when there is one.
- **The brief** (`collector/pipeline/brief.py`): robots.txt first (missing: allowed; server error or odd answer: nothing read); public addresses only, ports 80 and 443, at most 3 redirects within the same site, 1.5 MB a page, 5 pages (home, then contact, about, services, pricing, products). Tools from signs in the HTML; the model writes what the business sells, to whom and up to two visible problems, each tied to a page the code checks. Contact route: a role address (info@, hello@...) at the site's own domain, else the contact form, the contact page, or a social business page. **An address in a person's name is never kept**: the contact page is given instead. Briefs are saved per site (`business_briefs`) and shared by every lead from it. A site that blocks reading says so on the card.
- **The draft** (`collector/pipeline/lead_drafts.py`): two first lines, one project with its link (added by code, not the model), a plan of 2 or 3 steps or one question, and a price only where the place expects one. Code checks: whole numbers only from the post, brief or project; tools (React, n8n, Shopify...) only where the post, brief or chosen project names them; prices and days inside the project's ranges; no greeting, stock opener ("You need", "I can help"...), claims of years, ratings or guarantees, links or addresses; 35 to 110 words. A refused draft does not park the provider.
- **The gig kit** (`scripts/gig_kit.py`): up to four gigs for the kinds most common in the leads (from the database when it can be read; before the release, the kinds the projects file covers most), each with title, tags, description, three packages inside the projects' ranges and 3 to 5 questions; the Upwork Catalog title; the Upwork profile and LinkedIn Service Page. Same claim checks, plus no links or domains (Fiverr forbids them in gig text). Written only inside `private/`.
- **Dashboard.** The lead card shows the post's reply instruction, the brief (each line links its page) and the draft with a first-line choice, source tags and "Copy message". Settings has the draft score.

### More lead sources (M16)

- **Freelancer.com** (`collector/sources/freelancer.py`, `config/freelancer.yaml`). The official public projects API, no key: one request every 5 minutes for the newest 100 active projects (the API allows 1,000 an hour; 100 projects cover about 3 hours). The hard filter runs before the AI check: open and public, under 30 minutes old, English, software skills (two skills that are not design or marketing, or one where the project lists two at most), a major currency, at least $250 fixed or $20 an hour, at most 20 bids. The API returns no client identity; none is read. Its terms ask that saved data is refreshed or removed within 24 hours and stored encrypted: Supabase encrypts at rest, and pruning old leads comes in M20.
- **PeoplePerHour** (`collector/sources/pph_leads.py`). The public jobs RSS feed (50 newest) every 15 minutes; each new job's page is read once for its budget and proposal count (`robots.txt` allows both).
- **No links on marketplaces.** Freelancer.com's terms and PeoplePerHour's house rules ban links and contact details before a contract, so drafts for their leads leave the project link out (`NO_LINK_SOURCES` in `lead_drafts.py`) and the card says why. Both expect a price in the first message (`quote_expected`), and their route is "Free bid".
- **Facebook groups** (`collector/sources/facebook_groups.py`). Apify reader `monkey.d.scraping/facebook-groups-scraper` on the third account, three public groups, 4 times a day, newest 30 posts per group within a day, only posts it has not returned before. Author names, ids, comments, images and sale listings are never read. $3 a month hard cap. Off until the owner approves the cost.
- **LinkedIn posts** (`collector/sources/linkedin_posts.py`). Apify's `harvestapi/linkedin-post-search` on the live account, logged out. The chosen phrases go into as few searches as LinkedIn allows (6 phrases joined with OR, 500 characters), newest first, posts since the last good run minus 10 minutes (search shows posts late), at most a day back, 10 posts a run. No reactions, comments or profile reads. The lead link is built from the post id (`linkedin.com/feed/update/urn:li:activity:<id>/`), so the poster's profile handle is not kept. Caps: $0.03 a run, $0.15 a day, $4.50 a month; the actor refuses a run cap under $0.01. With no phrases set it does nothing. Every 30 minutes, not 15: a search that finds nothing costs $0.001 (phrase test, 20 Dec). Six phrases from the test are set; seven would need a second search. Off until the owner's approval.
- **The phrase test** (`scripts/linkedin_phrases.py`). Each candidate phrase alone, 12 newest posts of the last day, on the third account, through the AI lead check; prints posts, leads and leads at 60+ per phrase, best first. Without `--go` it only shows the plan and the cost.
- **Dashboard.** Source names for the four new sources on cards and Health.

### The Upwork lane (M17)

- **Watcher** (`collector/sources/upwork.py`, `config/upwork.yaml`). Apify's `hyperbach/upwork-scraper-ai` (its own index of public Upwork posts, no Upwork login) on the third account, every 30 minutes, $0.03 a run, $2 a month. Its new-posts-only feed returns each post once; the collector and the tests use separate feed ids, so a test never moves the live feed. One search: Web, Mobile & Software Dev, payment verified, hired before, the actor's job score 65 or more (to fit the cap; see "Tests run on 20 Dec"), without data entry, assistant, lead generation and cold calling posts. Only the post, budget, skills, applicant count and the client facts printed on the post are asked for; the client's location, city, company size, industry and the actor's "named entities" are never asked for.
- **Hard filter** before the AI check: payment verified, hired before, at least $150 fixed or $15 an hour at the top of the range, open to Pakistan, at most 6 hours old, at most 100 applicants. Every Upwork lead is saved as "bid only" and scored as if an outside contact will be found, so bid-only leads rank among themselves.
- **The lane** (`collector/pipeline/upwork_lane.py`) runs after each save, before drafts and alerts, on up to 5 Upwork leads of the last 12 hours, within 60 seconds:
  - score under 50: bid only, no lookup;
  - named business: a site the post links or, at 60 and over, one search for the business the post names; a site found by search counts only if its home page shows that name, and directories, job sites, social networks and Upwork never count. The route is the public contact route the business brief finds (contact page, form or email on the site). A business already contacted gives "bid only";
  - same request: a copy of the request already held on one of the open places in the config, or, at 60 and over, an exact-phrase search (12 words from the post) on those places, kept only if most of the phrase is in the result's text;
  - otherwise bid only.
  Each result is saved once and logged as a `routed` event; the log carries counts only.
- **Limits in the database** (migration 9): "Replied" on an outside contact is refused after 5 in a Karachi day, and on a second lead of a business already contacted (same site). The card says where the route came from and today's count, and hides "Replied" at the limit.
- **Web search** (`collector/web_search.py`): Tavily's basic search (1 credit), at most 30 a day; stops for the run on a key, plan or rate error; logs status codes only. See the problem note.
- **Outside-contact drafts** add a subject (at most 9 words, never "Re:" or "Fwd:") and an opening line saying the owner saw the post (at most 20 words). The line does not name the site the post was on; the owner can add it. Bid-only drafts leave the project link out, as on other marketplaces.
- **Dashboard.** A "Bid only" tab, fewest applicants first; New no longer lists bid-only leads. Upwork cards say "applicants".
- **Owner's scripts.** `scripts/upwork_estimate.py` (the actor's estimate mode: posts a day and cost, one row) and `scripts/upwork_read.py` (the two-day read; results only in `private/upwork_read/`). `try_leads.py upwork` reads the test feed.

### The home worker (M18)

- The worker's jobs are saved with the source `linkedin`, so the cloud LinkedIn source and the worker share one "seen" list and never show a job twice. The worker's own row in the sources table is `linkedin_home`.
- It uses LinkedIn's public search page, not the guest search API the cloud source used: on 22 Dec the page answered from the owner's connection and gives the same cards. Job pages come from the guest job-page address, because the public job page answered 429 at once.
- A search page with no cards counts as "nothing found" only when it holds LinkedIn's own "no results" block or is blank; any other card-less page is an error, so a changed page layout cannot pass as a quiet hour.
- A redirect to a login or sign-up wall counts as a refusal, like HTTP 429 and 999.
- A round's AI time budget starts at its first AI call, not at the round's start: the paced requests take minutes first. (Found in the first live round, where no job was classified.)
- Rounds are recorded in the runs table with the trigger `home` (migration 10). The Health page leaves them out of its collector counts, so a stopped cloud collector still shows.
- Source classes can now say where they run (`runs_on`), how long their detail reads may take and how their cooldown grows; the cloud collector loads only cloud sources.
- The database test "the daily cap from settings is enforced" fails when run in the first 5 minutes after midnight in Karachi (its "sent 5 minutes ago" rows fall on the day before). Run it again; the code is right.

### Company boards at scale (M22)

- Slugs are cleaned on import: lower case where the system ignores case or uses lower case only; anything that is not a plain slug is left out, so a list entry can never point a request at another host. Ashby names with a space are kept (87 boards).
- New boards get their first poll at a random time in the next hours (6 by default), so an import does not land on the board systems at once.
- A board that gave a saved job is polled again 15 minutes later and stays "hot" for 3 days.
- A failure that is not "gone" never switches a board off: a board system changing its API would otherwise switch off every board on it. Such a board waits 30 minutes, doubling, up to a day.
- SmartRecruiters: the client always asks for the last 48 hours. An unknown company there answers "no jobs", not 404, so wrong slugs are never switched off; they cost one small request every 6 hours.
- `title_decision` in the rules is the one title check, used by the pipeline and inside the boards source.
- The country table moved to `collector/geo.py`; a board's country code is passed to the AI step as "filed under", a hint and not a limit (Lever and Recruitee file region-wide posts under one country).

### Nothing may hold up a run (found in the M22 pilot, 22 Dec)

- **What happened.** The boards pilot stopped after its fourth round: one Recruitee board lists about 3,000 places on each of its 121 offers (a 90 MB answer), and the location code compared every place with all the ones before it. The round never ended. On GitHub the same board would have stopped every run, because a board that did not finish stayed first in line.
- **The slow code is fixed:** only the first 12 places of an offer are read (that board now parses in 2 seconds).
- **A board's answer is limited to 40 MB** after decompression (`ResponseTooLarge`); the body is read in pieces, so it also stops at the source's deadline. Big normal boards (700 to 900 postings) are far below it.
- **A board poll that has not ended 5 seconds after the source's deadline is given up** ("stuck"): its board waits a day, the other boards' results are kept.
- **The same guard for whole sources** (`collector/pipeline/run.py`): a source whose fetch has not ended 15 seconds after its own deadline is recorded as failed (`SourceStuck`) and the run goes on. A source that never got a thread stays due and is not blamed.
- Both use daemon threads, so a thread that is still busy cannot keep the collector from ending. The health watch (M25) reports a source that keeps getting stuck.

### Open to Pakistan (M23)

- `pk_open` is a tag, not a column: no change to the jobs table. The Pakistan view of the feed still means "in Pakistan".
- "EMEA", "MENA", "Southeast Asia", "East Asia" and "Central Asia" do not take Pakistan in; "Asia", "South Asia", "APAC", "AMEA" and "MENAP" do. A single time zone ("EST hours") says nothing either way; a range must include UTC+5.
- The model's "yes" does not count when the post asks for citizenship or a clearance.
- An "Anywhere" location is overruled by the model's "no" only when the model also names the limit.
- Jobs saved before this change keep their old tags; they leave the 48-hour view by themselves.

### Fit score (M24)

- The score is worked out in code, never by a model, so it is the same every time and costs nothing.
- Skill names are compared in one spelling: case, spaces, dashes and a trailing ".js" are ignored, and common other names are folded ("Postgres" and "PostgreSQL", "K8s" and "Kubernetes"). "C", "C++" and "C#" stay apart, and so do "Java" and "JavaScript".
- At most 12 skills are kept per post and at most 8 missing ones are stored.
- The four new columns may be null: a job saved by the rules alone has none of them.
- The score does not change the order of the feed and does not drop any job: it is shown, and the owner can filter by it.
- A pay the model rewrote ("$120k" for "$120,000") is dropped: only a copied figure passes the check.

### Health alerts (M25)

- A source that has never found anything is not called silent; neither is one that is not being run (the paid LinkedIn fallback while the home worker is alive).
- A slow source gets 30 of its own intervals before it counts as silent.
- A home worker silent for more than 3 days counts as switched off on purpose and is not reported.
- An alert ntfy did not accept is not recorded, so the next run tries again.
- Not built: an alert on a drop in volume (it needs a daily count per source, which nothing stores yet).

### The fit score on the dashboard (M24)

- The search box matches the title or the company: the words must appear in that order, any case. Characters with a meaning in a database filter (`, ( ) * " \ : . % _`) are turned into word breaks and never reach the database.
- The search runs half a second after typing stops, or at once on Enter. The fit filter offers 40, 60 and 80; a job without a score is hidden while the filter is on.
- The search and the page position are sent together as one `and=(or(...),or(...))` filter. Checked read-only on the live database on 22 Dec: the query shape is accepted.
- The dashboard now selects the four new columns: it must be deployed after migration 13, or every job list shows "Could not load".

### Dashboard

- **Dashboard.** Next.js 16 with Cache Components on (the new default; the opt-out goes away in the next major version). The login check runs twice: in `src/proxy.ts` and in the data layer before every read or change. The cookie is `v1.<expiry>.<HMAC-SHA256>` with `SESSION_SECRET`; only the canonical encoding is accepted. The browser never talks to Supabase. Headers: no-index, no framing, no referrer (job sites do not see where a click came from). `DASHBOARD_FIXTURES=1` serves made-up data in development only; production builds ignore it. `dashboard/AGENTS.md` is written by `next dev` and is committed so the tree stays clean.
- **Vercel deploys.** By direct upload of committed files only; the steps are in the README. The server region is Singapore, next to the database (`dashboard/vercel.json`).
- **Ready to send filters.** The spec gives Ready to send the same filters as Apply by hand, whose age filter defaults to 48 hours; a draft goes stale after 48 hours, so that default would hide every stale draft. Ready to send therefore adds an "Any" age choice and uses it by default. Each list page remembers its own filter choice.
- **Tracker.** "Back to new" on a job whose email went out puts it back to `sent`, so the record is kept.
- **Playwright check.** Default mode starts its own `next dev` with made-up data and test-only values; real mode refuses to click Send unless the page says test mode, skips the wrong-password test (it would count toward the lockout) and keeps no trace or screenshot.

## Note for later

Several boards ask for a link back and credit (Remote OK, Remotive, Himalayas, Jobicy, Arbeitnow, WWR). Job cards show the source name and link to the board's page; keep it that way.
