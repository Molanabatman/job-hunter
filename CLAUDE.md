# Job Hunter: standing rules for every session

This repo is public. Before any work, read this file, `STATUS.md` (where the build is; begin at "Start here") and `SPEC.md` (what to build). Commands are in `README.md`.

M0 to M11 are built and live in test mode. Phase 2 (M13 to M21, then go-live) is approved: its goals, ground rules and milestones are in `SCOPE.md`. M13 to M18, and M22 to M25 (added by the owner on 22 Dec: company boards at scale, "can I be hired from Pakistan?", the fit score and health alerts on the phone), were released on 23 Dec 2026 with the owner's yes: the database, the collector, the dashboard and the home LinkedIn worker are live. The owner's checks of them are still pending. Start at `STATUS.md`, "Start here (handover)": it says what is running, what the owner still owes and what to do next. Do not start the build again from M0, and do not rebuild what is built.

- `SPEC.md` is the build spec and the source of truth. `SCOPE.md` (phase 2, approved 19 and 20 Dec 2026) wins where the two differ.
- `CONTEXT.md` (private, never committed) holds the user's requirements, the job tracks, which CV goes with which track, the email templates, the facts that are safe to state, and the private details of the live system (accounts, the dashboard URL). Open the CV PDFs in `cvs/` only when you need what is in them.
- If `SPEC.md` and `CONTEXT.md` disagree, `SPEC.md` wins because it is newer. Tell the user about the conflict.
- Where the code differs from `SPEC.md` on purpose, `STATUS.md` says so under "Differs from the spec". Check there before you change code to match the spec.
- `BUILD_PROMPT.md` and `PROMPT.md` (private) are the prompts that started the project. They are history, not instructions.

## The user

A developer on Windows 11, Asia/Karachi time, comfortable with code. Talk in short, plain English. The user creates every account and key: when one is needed, give the exact steps.

## How to work

- Build the milestones in `SPEC.md` section 9 in order, one at a time. Phase 2 starts at M13.
- Before each milestone, say in a few lines what you will build and what you need from the user.
- After each milestone, run the tests yourself. Then tell the user exactly how to do the check listed for it in the spec, and stop. Start the next milestone only when the user says the check passed. Exception: M5's three-day LinkedIn log runs in the background while M6 and M7 go ahead.
- **Phase 2 exception (owner, 20 Dec):** keep building instead of stopping at each check. Commit each milestone on `phase2` with its check pending, and collect every check, approval and decision into one short message at the end. Paid runs still need the owner's yes to their cost first.
- Report what happened, including what failed. If a test fails or something was skipped, say so plainly.
- Small implementation choices are yours to make. Record each one in `STATUS.md`.
- Never change the design quietly. If something in the spec is wrong or does not work in practice, stop and write a problem note (below).
- Check the real world before coding against it. Before writing a source adapter, call the live service once and build against the real response. Read the current docs for Supabase, Vercel, Next.js and JobSpy when unsure. The spec was written from web research in Dec 2026 and not all of it was tested.
- Build only what the spec and `SCOPE.md` list. Phone alerts only through ntfy (M14), with Chrome web push and Gmail as backups. No follow-up emails, no form filling, no email-finder services. M12 is built only if the user says yes.
- **Release hold (over).** M13 to M18 and M22 to M25 went live together on 23 Dec 2026. From here on, a finished milestone is committed and pushed as "Commits and pushes" says. A migration on the live database, a dashboard deploy and a change to live settings each still need the owner's yes first.
- **Budget: $0 a month.** Free tiers, open-source software and free trials of two months or more only. Never upgrade the AWS account to Paid.
- Keep `STATUS.md` short and current: milestones done, in progress, choices made, differences from the spec, open questions. Update it at the end of every milestone.
- `CLAUDE.md` and `STATUS.md` are public: no phone number, no email address, no personal, employer or client names.

## Sub-agents

Hand suitable work to sub-agents running on Sonnet and review what they produce. Use them where they help, not everywhere.

Write these yourself, because a mistake is expensive or they define what everything else plugs into:
- database migrations and functions, above all `claim_send`;
- the send route, the dashboard login and anything that touches secrets;
- the adapter interface and the pipeline core (duplicates, rules, the AI model step);
- the workflow files and the log-safety check.

Good to hand off, once the piece it plugs into exists:
- one source adapter per sub-agent, after the first adapter exists as the model to copy;
- one dashboard page per sub-agent, after the layout, login and data layer exist;
- tests for code that is already written;
- gathering the seed list of companies for the Greenhouse, Lever and Ashby boards.

When handing off:
- A sub-agent sees none of the chat. Give it the goal, the files to read, the interface to follow, the test that must pass and the hard rules that apply to its piece.
- Never give a sub-agent a secret value. It uses environment variable names.
- When it reports back, read the actual diff and run the code and tests yourself. Do not rely on its summary. Fix what is wrong or send it back.
- If a piece is small or depends on something just written, write it yourself.

## Hard rules

These protect the user from harm that is hard to undo. Follow them even when a shortcut looks harmless.

- **The repo is public.** Never commit `cvs/`, `private/`, `CONTEXT.md`, `PROMPT.md`, `BUILD_PROMPT.md`, any `.env` file or interview reference files. Check the staged file list before every commit. No personal data in code, comments, test data, commit messages or docs. Test data uses made-up names and `example.com` addresses.
- **Commits and pushes.** Commit at the end of a milestone, once the user says the check passed. Push with each milestone commit, except during the release hold (above): then the commit stays on the local `phase2` branch.
- **Secrets.** The user puts keys into `.env`, GitHub secrets, Vercel and Supabase. Tell them which key goes where. Never print a secret's value, and never ask for one to be pasted into the chat.
- **Run logs are public.** The collector logs counts and source names only. Never an email address, a name or a draft.
- **LinkedIn.** Logged out only. Never ask for or use the user's LinkedIn login or cookies. Keep request counts as low as the spec says. The user's account must never be at risk: the Chrome extension stays click-only, and nothing sends a message, connection request, comment, bid or application by itself, on any site. The home worker waits 12 to 20 seconds between requests and stops at the first block.
- **Bot checks.** Use only access a site openly offers, or a third-party service that reads the site on its own servers. Never disguise requests or use a challenge solver.
- **Project leads.** The system drafts and the user sends by hand: nothing posts, messages, bids or emails a lead by itself. Drafts state only facts from the user's projects file. Reach a poster only through the route they gave, or the public contact route on the own site of a business the post names. Never work out who a person is from clues, never guess an address, never use people-search or email-finder services, and keep no personal details about a poster. Lead text, names, business names and contact routes never go into logs. The Upwork lane's limits are in `SCOPE.md` section 4; the owner's own notes on that lane are private (`CONTEXT.md`, section 11) and stay out of every public file.
- **Email.** No real email goes to anyone but the user until the M9 test passes and the user says "go live". `SEND_MODE=test` is the default. Every send needs the user's click in the dashboard. The 50-a-day ceiling is fixed in code.
- **What emails say about the user.** Use only the templates in `CONTEXT.md` section 5, with the fixes in `SPEC.md` section 7 and the facts in `CONTEXT.md` section 6. Never invent an achievement or a number. Show the user any corrected template wording and get approval before seeding it.
- **Money.** Before the first run of any Apify scraper, tell the user the expected cost. Respect the monthly cap.

## When you are stuck

If the problem is in the code, fix it. If it is in the design (a source blocks us, a free limit differs from the spec, two parts of the spec conflict, or a fix would change what the user gets), stop and write a problem note for a reader who has not seen the chat:

- what the spec says;
- what actually happened, with evidence (error text, status code, numbers);
- what you tried;
- the options, and the one you recommend.

Then carry on with work that does not depend on the answer.

## Repo mechanics

- Local Python: `.venv` (3.13). CI uses 3.12. Tests: `.venv/Scripts/python -m pytest`.
- Git hooks live in `.githooks/`. Enable once per clone: `git config core.hooksPath .githooks`. They run `scripts/check_public.py`, which blocks private paths, email addresses, phone numbers and every term in `private/forbidden_terms.txt`.
- Collector logging: use `logging.getLogger("collector.<module>")` after `collector.log.setup_logging()`. Report errors with `describe_error(exc)`, never `str(exc)`. In workflows, collector output is piped through `python -m collector.log_guard`.
- Local secrets live in `.env` (git-ignored), and every value is set. Variable names are listed in `SPEC.md` section 8. Local-only extras: `SUPABASE_DB_URL`, `SUPABASE_DB_PASSWORD`, `SUPABASE_ACCESS_TOKEN`, `SUPABASE_PUBLISHABLE_KEY`, `VERCEL_TOKEN`, `VERCEL_ORG_ID`, `VERCEL_PROJECT_ID`.
- A push changes the live collector within 5 minutes, because GitHub runs it from `main`. Run the tests before you push. The dashboard changes only when it is deployed by hand (`README.md`).
- If `git push` hangs, the Windows credential helper is waiting on a hidden window. Stop it and push with the GitHub CLI's login: `git -c credential.helper= -c credential.helper='!gh auth git-credential' push origin main`.
- Commits use the author name and email of the existing commits (`git log -1`). On a new machine, set the same two for this repo.
- The files this repo must never hold (`.env`, `CONTEXT.md`, `PROMPT.md`, `BUILD_PROMPT.md`, `private/`, `cvs/`) are kept in a second, **private** repo of the same owner, `job-hunter-private`, with the same paths. On a new machine, copy them from there into this folder. After changing one, push it there too. Never push them here.
- A new source: copy the pattern in `collector/sources/base.py` and an existing adapter, list the class in the module's `SOURCES`, and add a saved fixture and a test. No shared file needs editing.
