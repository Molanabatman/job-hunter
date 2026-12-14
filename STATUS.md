# Status

Last updated: 13 Dec 2026.

## Milestones

| # | State |
|---|---|
| M0 Repo and safety rails | Built and tested. Waiting for the user's check. Not committed yet. |
| M1 to M12 | Not started. |

## Choices made

- **M0 commit guard.** Git hooks in `.githooks/` run `scripts/check_public.py` on every commit, commit message and push. It blocks private paths, email addresses (except example domains), Pakistani phone numbers and every term in the git-ignored `private/forbidden_terms.txt`. CI runs the same check without the private list.
- **M0 log safety, two layers.** In-process: `collector/log.py` withholds any log line with an at-sign, hides exception messages in tracebacks and quiets HTTP libraries; the run fails if anything was withheld. In CI: all collector output is piped through `collector/log_guard.py`, which withholds such lines and fails the step.
- **M0 extra workflow.** `tests.yml` runs the public-repo check and `pytest` on each push to main. It is not triggered by pull requests. The spec lists only `collect.yml` and `backup-clock.yml`; this one makes "a test fails the build" real.
- **M0 workflow input.** `collect.yml` takes a `trigger` input (`manual` or `clock`) so runs can be told apart on the Health page. The Supabase clock (M4) will send `trigger=clock` in its request body.
- **M0 action pinning.** Actions are pinned to commit SHAs (checkout v7.0.1, setup-python v7.1.0). Checkout does not keep the token.
- **M0 Python.** Local venv on Python 3.13 (3.12 is not installed); CI uses 3.12 as the spec says.
- **M0 line endings.** `.gitattributes` stores text files with LF.
- **M0 no `.env.example`.** The spec ignores `.env*`, so there is no committed example. A local `.env` with empty names exists.
- **M0 extra ignores.** `*.pdf`, `*.log`, `.claude/settings.local.json` and build folders, on top of the spec's list.

## Differs from the spec (waiting for the user's answer)

- Supabase is retiring the legacy `service_role` key at the end of 2026. Plan: use the new secret key (`sb_secret_...`) under the same env name `SUPABASE_SERVICE_ROLE_KEY`.
- A local-only `SUPABASE_DB_URL` (session pooler) is added to `.env` to apply migrations from this machine.
- Proposed: the AI model also returns the role title, for free-text posts that have none.

## Open questions

- Role title for Hacker News, X and Reddit posts (see above).
- M9 says "go live at 10 a day", but the default cap is 15.
- Git identity for public commits, and the repo owner and name.
