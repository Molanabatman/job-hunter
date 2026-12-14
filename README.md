# Job Hunter

A personal job-hunting system. A Python collector on GitHub Actions finds new tech job posts, filters them and drafts application emails. A small Next.js dashboard on Vercel lists them, and sends an email only when its owner clicks Send.

- `SPEC.md`: the design.
- `STATUS.md`: build progress.
- `collector/`: the collector. `dashboard/`: the dashboard. `supabase/migrations/`: the database.

Personal data (CVs, templates, contact details) is not in this repo. It lives in a private database and a git-ignored folder.
