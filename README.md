# Job Hunter

A personal job-hunting system. A Python collector on GitHub Actions finds new tech job posts, filters them and drafts application emails. A small Next.js dashboard on Vercel lists them, and sends an email only when its owner clicks Send.

Personal data (CVs, templates, contact details) is not in this repo. It lives in a private database and a git-ignored folder.

## Where to look

| File | What it holds |
|---|---|
| `CLAUDE.md` | Standing rules for anyone, human or AI agent, who works on this repo. Read it first. |
| `STATUS.md` | What is built, what is live, what comes next, choices made and known problems. |
| `SPEC.md` | The design. |
| `CONTEXT.md` | The owner's requirements and private details. Git-ignored, so only on the owner's machine. |

| Folder | What it holds |
|---|---|
| `collector/` | The collector: `sources/` (one file per source), `pipeline/` (duplicates, rules, AI model, drafts), `tests/`. |
| `config/` | Keywords, search queries, the AI model chain and the company board list. |
| `dashboard/` | The Next.js app. Read `dashboard/AGENTS.md` before changing it. |
| `supabase/` | `migrations/` and the database function tests. |
| `scripts/` | Checks, seeding and reports, run by hand. |
| `.github/workflows/` | `collect.yml` (the collector), `backup-clock.yml` (its backup), `tests.yml` (CI). |

## Set up a clone

```bash
git config core.hooksPath .githooks          # the check that keeps private data out
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements-dev.txt
cd dashboard && npm ci && cd ..
cd supabase/tests && npm ci && cd ../..
```

Keys go into a git-ignored `.env` in the repo root. The names are in `SPEC.md` section 8 and `CLAUDE.md`.

## Commands

Run these from the repo root, unless a line says otherwise.

| Goal | Command |
|---|---|
| Collector tests | `.venv/Scripts/python -m pytest` |
| Database tests | `npm test` in `supabase/tests/` |
| Dashboard checks | `npm run lint`, `npx next typegen && npx tsc --noEmit` and `npm run build` in `dashboard/` |
| Dashboard with made-up data | `DASHBOARD_FIXTURES=1 npm run dev` in `dashboard/` |
| Try one source live, saving nothing | `.venv/Scripts/python -m collector.try_source hn` |
| Try lead sources live with the AI lead check, saving nothing (prints leads in your terminal only) | `.venv/Scripts/python scripts/try_leads.py wordpress_jobs` |
| Send one test phone alert (ntfy) | `.venv/Scripts/python scripts/ntfy_test.py` |
| Check your projects file (`private/projects.yaml`, format in `config/projects.example.yaml`) | `.venv/Scripts/python scripts/load_projects.py --check` |
| Load your projects file into the database (only once it says `approved: true`) | `.venv/Scripts/python scripts/load_projects.py` |
| Write the gig kit (Fiverr gigs, Upwork profile, LinkedIn Service Page) into `private/gig_kit.md` | `.venv/Scripts/python scripts/gig_kit.py` |
| The LinkedIn phrase test: show the plan and cost (add `--go` to run it, about $0.19 on the third Apify account) | `.venv/Scripts/python scripts/linkedin_phrases.py` |
| Measure the Upwork search: show the plan and cost (add `--go` to run it, about $0.0013) | `.venv/Scripts/python scripts/upwork_estimate.py` |
| The two-day Upwork read, saving only to `private/upwork_read/` (add `--go --hours 48` to run it, about $0.13; `--report` shows what it found) | `.venv/Scripts/python scripts/upwork_read.py` |
| One round of the home LinkedIn worker, saving nothing to the database | `.venv/Scripts/python -m collector.home --pilot` (`--report` shows what the rounds found) |
| Put the home worker in Windows Task Scheduler (pilot mode; leave `--pilot` out after the release) | `.venv/Scripts/python scripts/home_worker.py install --pilot` (`status` shows it, `remove` stops it) |
| Count the boards in the open board list, adding nothing | `.venv/Scripts/python scripts/import_boards.py --dry-run` |
| Try the company boards at full size on this PC, saving nothing to the database | `.venv/Scripts/python scripts/import_boards.py --local private/boards_pilot/store.json`, then `.venv/Scripts/python scripts/boards_pilot.py --rounds 12` and `--report` |
| Add the open board list to the database (needs migration 11) | `.venv/Scripts/python scripts/import_boards.py` |
| Check your skills profile for the fit score, writing nothing | `.venv/Scripts/python scripts/load_profile.py --check` |
| Load the skills profile and score the saved jobs again (needs migration 13) | `.venv/Scripts/python scripts/load_profile.py` |
| Full run, saving nothing | `.venv/Scripts/python -m collector.main --dry-run` |
| Success rate per source | `.venv/Scripts/python scripts/source_report.py --days 3` |
| Preview draft recovery for jobs from the last 48 hours | `.venv/Scripts/python scripts/backfill_drafts.py --dry-run` |
| Is the clock running? | `.venv/Scripts/python scripts/setup_clock.py --status` |
| Database check | `.venv/Scripts/python scripts/check_m1.py` |
| Apply new migrations | `.venv/Scripts/python scripts/db_push.py --dry-run`, then without `--dry-run` |
| Load templates and blocklist | `.venv/Scripts/python scripts/seed_private.py` (templates only once approved) |
| Upload the CVs | `.venv/Scripts/python scripts/upload_cvs.py` |

`try_source`, `try_leads` and `--only` also run the paid sources (`x`, `reddit`, `linkedin_apify`, `reddit_hiring`, `reddit_hiring_slow`, `reddit_phrases`, `facebook_groups`, `linkedin_posts`, `upwork`), which costs money. Ask the owner first. `try_leads --apify-account 3` puts a test on the third Apify account.

Once draft recovery is released, `backfill_drafts.py --apply` queues the eligible drafts for review.

### Browser check

`npm run e2e` in `dashboard/` signs in and sends in test mode, on made-up data. To run it against the live site, set `E2E_BASE_URL` and `E2E_PASSWORD` first. It refuses to click Send unless the site says it is in test mode.

### Deploy the dashboard

A push to `main` updates the collector, because GitHub runs it from the repo. It does **not** update the dashboard, which is uploaded by hand. In Git Bash, from the repo root, with everything committed:

```bash
out=$(mktemp -d)
git archive HEAD dashboard | tar -x -C "$out"     # committed files only
for k in VERCEL_TOKEN VERCEL_ORG_ID VERCEL_PROJECT_ID; do
  export "$k=$(sed -n "s/^$k=//p" .env | tr -d '\r" ')"
done
(cd "$out/dashboard" && npx -y vercel@latest deploy --prod --yes)
```

Environment variables live in the Vercel project settings. A change there takes effect only after a new deploy.
