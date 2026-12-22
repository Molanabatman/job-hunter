-- Company boards at scale (owner's decision, 22 Dec 2026): from a few hundred hand-picked
-- boards to every board in the open lists, across eight board systems. Polling all of them
-- every few minutes is neither possible nor polite, so each board gets its own next poll
-- time, set by what it has shown so far (collector/sources/ats.py, "next_poll_minutes"):
-- a board that gave a saved job is read often, a board with no fitting titles once a day.

alter table public.ats_boards drop constraint ats_boards_ats_check;
alter table public.ats_boards add constraint ats_boards_ats_check check (ats in (
  'greenhouse', 'lever', 'ashby',
  'workable', 'smartrecruiters', 'recruitee', 'breezy', 'teamtailor'
));

-- 'list': imported from an open list of boards (scripts/import_boards.py).
alter table public.ats_boards drop constraint ats_boards_added_by_check;
alter table public.ats_boards add constraint ats_boards_added_by_check
  check (added_by in ('seed', 'auto', 'list'));

alter table public.ats_boards
  add column next_poll_at timestamptz not null default now(),  -- due when this has passed
  add column jobs_open int,            -- postings on the board at the last good poll
  add column relevant_open int,        -- of those, postings whose title passes the title rule
  add column last_fresh_at timestamptz, -- last poll that saw a fitting posting under 48 hours old
  add column last_match_at timestamptz, -- last time a job from this board was saved
  add column last_error text;          -- error class and status of the last failed poll; never post text

-- Boards already in the table are due at once, oldest poll first, as before.
update public.ats_boards set next_poll_at = coalesce(last_polled_at, now() - interval '1 day');

drop index if exists public.ats_boards_due_idx;
create index ats_boards_next_idx on public.ats_boards (next_poll_at) where enabled;
