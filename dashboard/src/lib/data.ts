import "server-only";
import { requireSession } from "./auth";
import { cleanSearch, fitLevel, searchWords } from "./filter-state";
import { allOf, boundaryFilter, searchFilter, type FeedBoundary, type FeedCursor, type FeedJob } from "./job-feed";
import { JOB_TYPES, jobTypeValues, type JobType } from "./job-types";
import { FIXTURES } from "./mode";
import * as db from "./supabase";

// The data access layer: every exported function checks the session first,
// so no page or action can read or change data without a login.
// Ordering everywhere (SPEC.md section 4, Ranking): tier, then newest first.

export const TRACKS = [
  "ai_llm", "backend", "fullstack", "mern", "frontend",
  "automation", "ai_automation", "computer_vision", "seo_web",
] as const;

export const TRACK_LABELS: Record<string, string> = {
  ai_llm: "AI / LLM",
  backend: "Backend",
  fullstack: "Full stack",
  mern: "MERN",
  frontend: "Frontend",
  automation: "Automation",
  ai_automation: "AI automation",
  computer_vision: "Computer vision",
  seo_web: "SEO / Web",
};

export const STATUSES = ["new", "sent", "applied", "skipped", "replied"] as const;
export type JobStatus = (typeof STATUSES)[number];

export const AGES = [6, 24, 48] as const;

export type Job = {
  id: string;
  source: string;
  title: string;
  company: string | null;
  location: string | null;
  country: string | null;
  is_remote: boolean;
  remote_scope: "worldwide" | "region" | "unclear" | null;
  region_note: string | null;
  employment_type: string | null;
  min_years: number | null;
  track: string | null;
  tier: 1 | 2 | 3 | 4;
  tags: string[];
  url: string;
  apply_url: string | null;
  posted_at: string | null;
  first_seen_at: string;
  status: JobStatus;
  status_at: string | null;
  kind: "email" | "manual";
  // Migration 13. All four are null for a job no AI model has read.
  /** The technologies the post asks for. */
  skills: string[] | null;
  /** The pay as the post states it. */
  salary: string | null;
  /** 0 to 100: how well the asked skills match the owner's. */
  fit: number | null;
  /** The asked skills the owner lacks. */
  fit_missing: string[] | null;
};

const JOB_COLUMNS =
  "id,source,title,company,location,country,is_remote,remote_scope,region_note,employment_type," +
  "min_years,track,tier,tags,url,apply_url,posted_at,first_seen_at,status,status_at,kind," +
  "skills,salary,fit,fit_missing";
const RANKING = "tier.asc,posted_at.desc.nullslast,first_seen_at.desc";

export type JobFilters = {
  remote?: boolean;
  pakistan?: boolean;
  type?: JobType;
  age?: number;
  track?: string;
  source?: string;
  /** Apply by hand: also list remote jobs locked to a region (feed priority 2). Off by default. */
  locked?: boolean;
  /** Only jobs with at least this fit score (40, 60 or 80); jobs without a score are left out. */
  fit?: number;
  /** Search: the title or the company holds these words (cleanSearch, searchWords). */
  q?: string;
};

/** Read filters from a page's searchParams, ignoring anything unexpected. */
export function parseFilters(params: Record<string, string | string[] | undefined>): JobFilters {
  const one = (key: string) => {
    const v = params[key];
    return typeof v === "string" ? v : undefined;
  };
  const age = Number(one("age"));
  const type = one("type");
  const track = one("track");
  const source = one("source");
  return {
    remote: one("remote") === "1" || undefined,
    pakistan: one("pakistan") === "1" || undefined,
    type: JOB_TYPES.find((t) => t === type),
    age: (AGES as readonly number[]).includes(age) ? age : undefined,
    track: track && (TRACKS as readonly string[]).includes(track) ? track : undefined,
    source: source && /^[a-z0-9_-]{1,32}$/.test(source) ? source : undefined,
    locked: one("locked") === "1" || undefined,
    fit: fitLevel(one("fit")) || undefined,
    q: cleanSearch(one("q")) || undefined,
  };
}

function manualFeedParams(f: JobFilters): Record<string, string> {
  const p: Record<string, string> = {};
  if (f.remote && !f.pakistan) p.feed_remote = "eq.true";
  if (f.pakistan && !f.remote) p.feed_pakistan = "eq.true";
  if (f.type) p.employment_type = `in.(${jobTypeValues(f.type).map((value) => `"${value}"`).join(",")})`;
  if (f.track) p.track = `eq.${f.track}`;
  if (f.source) p.source = `eq.${f.source}`;
  if (f.age) p.feed_posted_at = `gte.${new Date(Date.now() - f.age * 3600_000).toISOString()}`;
  if (f.fit) p.fit = `gte.${f.fit}`;   // a null fit fails the test, so unscored jobs drop out
  // Region-locked jobs (priority 2) stay hidden unless asked for.
  if (!f.locked) p.feed_priority = "lt.2";
  return p;
}

// ---- dev fixtures: the same filters and order, in memory ----

async function fixtures() {
  return import("./fixtures");
}

function rank(a: Job, b: Job): number {
  if (a.tier !== b.tier) return a.tier - b.tier;
  return (b.posted_at ?? b.first_seen_at).localeCompare(a.posted_at ?? a.first_seen_at);
}

/** The words appear in the text in this order, any case (searchFilter's ilike pattern, in memory). */
function holdsWords(text: string | null, words: string[]): boolean {
  if (!text) return false;
  const lower = text.toLowerCase();
  let at = 0;
  for (const word of words) {
    const w = word.toLowerCase();
    const found = lower.indexOf(w, at);
    if (found < 0) return false;
    at = found + w.length;
  }
  return true;
}

function matches(job: Job, f: JobFilters): boolean {
  if (f.remote && !job.is_remote) return false;
  if (f.pakistan && !job.tags.includes("pakistan")) return false;
  if (f.type && !jobTypeValues(f.type).includes(job.employment_type ?? "")) return false;
  if (f.track && job.track !== f.track) return false;
  if (f.source && job.source !== f.source) return false;
  if (f.age && new Date(job.posted_at ?? job.first_seen_at).getTime() < Date.now() - f.age * 3600_000) return false;
  if (f.fit && !(typeof job.fit === "number" && job.fit >= f.fit)) return false;
  if (f.q) {
    const words = searchWords(f.q);
    if (words.length > 0 && !holdsWords(job.title, words) && !holdsWords(job.company, words)) return false;
  }
  return true;
}

/** feed_priority as the manual_job_feed view works it out (migration 12): 0 = likely open
 * to a Pakistan applicant, 1 = unclear, 2 = remote but locked to a region. */
function asFeedJob(job: Job): FeedJob {
  const pakistan = job.country === "PK" || job.tags.includes("pakistan");
  const pkOpen = job.tags.includes("pk_open");   // the job's region or post takes Pakistan in
  const restricted = job.is_remote && job.remote_scope === "region" && !pakistan && !pkOpen;
  const eligible = (pakistan || (job.is_remote && (job.remote_scope === "worldwide" || pkOpen)))
    && !job.tags.includes("citizenship");
  return {
    ...job,
    feed_priority: restricted ? 2 : eligible ? 0 : 1,
    feed_posted_at: job.posted_at ?? job.first_seen_at,
  };
}

function compareFeed(a: FeedCursor, b: FeedCursor): number {
  return a.feed_priority - b.feed_priority || Date.parse(b.feed_posted_at) - Date.parse(a.feed_posted_at) || b.id.localeCompare(a.id);
}

/** Use the last visible row as the next boundary so new jobs or status changes don't shift later pages. */
export async function listManualJobs(filters: JobFilters, boundary?: FeedBoundary, limit = 20) {
  await requireSession();
  const backwards = boundary?.direction === "before";
  let rows: FeedJob[];
  if (FIXTURES) {
    const { FIXTURE_JOBS } = await fixtures();
    const otherFilters = { ...filters, remote: false, pakistan: false };
    rows = FIXTURE_JOBS.filter((job) => {
      const remote = job.is_remote || job.tags.includes("work_arrangement_unclear");
      const pakistan = job.country === "PK" || job.tags.includes("pakistan");
      const inView = filters.remote && filters.pakistan ? remote || pakistan : filters.pakistan ? pakistan : remote;
      return inView && job.status === "new" && job.kind === "manual" && matches(job, otherFilters);
    }).map(asFeedJob)
      .filter((job) => filters.locked || job.feed_priority < 2)
      .filter((job) => !boundary || compareFeed(job, boundary.cursor) * (backwards ? -1 : 1) > 0)
      .sort((a, b) => compareFeed(a, b) * (backwards ? -1 : 1))
      .slice(0, limit + 1);
  } else {
    rows = await db.select<FeedJob>("manual_job_feed", {
      select: `${JOB_COLUMNS},feed_priority,feed_posted_at`,
      ...manualFeedParams(filters),
      // The search and the page boundary are both OR groups; allOf sends them as one key.
      ...allOf(filters.q ? searchFilter(filters.q) : undefined, boundary ? boundaryFilter(boundary) : undefined),
      order: backwards ? "feed_priority.desc,feed_posted_at.asc,id.asc" : "feed_priority.asc,feed_posted_at.desc,id.desc",
      limit: String(limit + 1),
    });
  }
  const jobs = rows.slice(0, limit);
  if (backwards) jobs.reverse();
  return {
    jobs,
    hasPrevious: backwards ? rows.length > limit : !!boundary,
    hasNext: backwards || rows.length > limit,
  };
}

/** Tracker: one status at a time, most recently changed first. */
export async function listJobsByStatus(status: JobStatus, limit = 200): Promise<Job[]> {
  await requireSession();
  if (!STATUSES.includes(status)) throw new Error("unknown status");
  if (FIXTURES) {
    const { FIXTURE_JOBS } = await fixtures();
    const rows = FIXTURE_JOBS.filter((j) => j.status === status);
    return (status === "new" ? rows.sort(rank) : rows.sort((a, b) => (b.status_at ?? "").localeCompare(a.status_at ?? ""))).slice(0, limit);
  }
  return db.select<Job>("jobs", {
    select: JOB_COLUMNS,
    status: `eq.${status}`,
    order: status === "new" ? RANKING : "status_at.desc.nullslast,first_seen_at.desc",
    limit: String(limit),
  });
}

export async function statusCounts(): Promise<Record<JobStatus, number>> {
  await requireSession();
  if (FIXTURES) {
    const { FIXTURE_JOBS } = await fixtures();
    return Object.fromEntries(STATUSES.map((s) => [s, FIXTURE_JOBS.filter((j) => j.status === s).length])) as Record<JobStatus, number>;
  }
  const counts = await Promise.all(STATUSES.map((s) => db.count("jobs", { status: `eq.${s}` })));
  return Object.fromEntries(STATUSES.map((s, i) => [s, counts[i]])) as Record<JobStatus, number>;
}

/** Applied, Skipped, Replied or back to New. "sent" is set only by the send route (M9):
 * a job whose email went out goes back to "sent", never to "new", so the record stays. */
export async function setJobStatus(id: string, status: JobStatus): Promise<void> {
  await requireSession();
  if (!/^[0-9a-f-]{36}$/i.test(id)) throw new Error("bad job id");
  if (!["new", "applied", "skipped", "replied"].includes(status)) throw new Error("status not allowed here");
  if (status === "new" && !FIXTURES) {
    const sent = await db.count("drafts", { job_id: `eq.${id}`, state: "in.(sending,sent)" });
    if (sent > 0) status = "sent";
  }
  if (FIXTURES) {
    const { FIXTURE_JOBS } = await fixtures();
    const job = FIXTURE_JOBS.find((j) => j.id === id);
    if (job) Object.assign(job, { status, status_at: new Date().toISOString() });
    return;
  }
  await db.update("jobs", { id: `eq.${id}` }, { status, status_at: new Date().toISOString() });
}

export async function sourceIds(): Promise<string[]> {
  await requireSession();
  if (FIXTURES) return (await fixtures()).FIXTURE_SOURCES.map((s) => s.id);
  const rows = await db.select<{ id: string }>("sources", { select: "id", order: "id.asc" });
  return rows.map((r) => r.id);
}

// ---- Health ----

export type SourceRow = {
  cooldown_until?: string | null;
  id: string;
  kind?: "jobs" | "leads";              // migration 7; missing before it is applied
  last_nonempty_at?: string | null;     // last run that read at least one post
  enabled: boolean;
  interval_minutes: number;
  last_run_at: string | null;
  last_ok_at: string | null;
  last_count: number | null;
  fail_streak: number;
  last_error: string | null;
};

export type RunRow = {
  id: number;
  started_at: string;
  finished_at: string | null;
  trigger: "clock" | "backup" | "manual" | "home" | null;
  stats: { totals?: { sources?: number; failed?: number; written?: number; unclassified?: number; leads?: number; alerted?: number } } | null;
};

export type UsageRow = { day: string; key: string; amount: number };

export type ClockStatus = {
  has_token: boolean;
  has_repo: boolean;
  cron_runs: { at: string; status: string }[];
  github_answers: { at: string; status: number | null; failed: boolean }[];
} | null;

/** The home worker's heartbeat: the settings row "home_worker", written by collector/home.py after each round. */
export type HomeWorker = {
  seen_at: string;           // the last round that started, whatever its result
  ok_at: string | null;      // the last round LinkedIn answered in full, within a day
  last: string;              // "ok", "refused", "cooldown", "not_due", "off"
  rounds_24h: number;
  requests_24h: number;
  refused_24h: number;
  written_24h: number;
};

/** A heartbeat row as stored, or null when it is missing or not in the expected shape. */
export function readHomeWorker(value: unknown): HomeWorker | null {
  if (typeof value !== "object" || value === null) return null;
  const v = value as Record<string, unknown>;
  if (typeof v.seen_at !== "string" || Number.isNaN(new Date(v.seen_at).getTime())) return null;
  const count = (x: unknown) => (typeof x === "number" && Number.isFinite(x) && x >= 0 ? x : 0);
  return {
    seen_at: v.seen_at,
    ok_at: typeof v.ok_at === "string" && !Number.isNaN(new Date(v.ok_at).getTime()) ? v.ok_at : null,
    last: typeof v.last === "string" ? v.last.slice(0, 20) : "unknown",
    rounds_24h: count(v.rounds_24h),
    requests_24h: count(v.requests_24h),
    refused_24h: count(v.refused_24h),
    written_24h: count(v.written_24h),
  };
}

export type Health = {
  sources: SourceRow[];
  runs: RunRow[];            // the cloud collector's runs of the last 3 hours, newest first (home rounds left out)
  homeWorker: HomeWorker | null;   // null until the home worker has reported once
  usage: UsageRow[];         // the last 2 days (AI requests per provider) and this month (Apify)
  clock: ClockStatus;
  banners: string[];
  leadAlertsToday: number | null;   // phone alerts sent since midnight in Karachi; null before migration 7
};

export async function health(at?: Date): Promise<Health> {
  await requireSession();
  const now = at ?? new Date();   // read the clock only after the session check (request time)
  if (FIXTURES) {
    const f = await fixtures();
    const clock: ClockStatus = { has_token: true, has_repo: true, cron_runs: [], github_answers: [] };
    return {
      sources: f.FIXTURE_SOURCES, runs: f.FIXTURE_RUNS, usage: f.FIXTURE_USAGE, clock,
      homeWorker: f.FIXTURE_HOME_WORKER,
      banners: healthBanners(f.FIXTURE_SOURCES, f.FIXTURE_RUNS, now, f.FIXTURE_HOME_WORKER), leadAlertsToday: 2,
    };
  }
  const since3h = new Date(now.getTime() - 3 * 3600_000).toISOString();
  const monthStart = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), 1)).toISOString().slice(0, 10);
  const twoDaysAgo = new Date(now.getTime() - 2 * 86400_000).toISOString().slice(0, 10);
  const [sources, allRuns, usage, clock, leadAlertsToday, beat] = await Promise.all([
    db.select<SourceRow>("sources", { select: "*", order: "id.asc" }),
    db.select<RunRow>("runs", { select: "id,started_at,finished_at,trigger,stats", started_at: `gte.${since3h}`, order: "started_at.desc", limit: "100" }),
    db.select<UsageRow>("usage", { select: "day,key,amount", day: `gte.${monthStart < twoDaysAgo ? monthStart : twoDaysAgo}`, order: "day.desc,key.asc" }),
    db.rpc<ClockStatus>("clock_status").catch(() => null),   // missing until migration 4 is applied
    db.count("lead_events", { event: "eq.alerted", at: `gte.${karachiDayStart(now).toISOString()}` }).catch(() => null),
    db.select<{ value: unknown }>("settings", { select: "value", key: "eq.home_worker" }).catch(() => []),
  ]);
  // Home rounds are logged in the same table. They must not hide a cloud collector that has stopped.
  const runs = allRuns.filter((r) => r.trigger !== "home");
  const homeWorker = readHomeWorker(beat[0]?.value);
  return { sources, runs, usage, clock, homeWorker, banners: healthBanners(sources, runs, now, homeWorker), leadAlertsToday };
}

/** The Health banners (SPEC.md section 6). */
export function healthBanners(sources: SourceRow[], runs: RunRow[], now: Date, homeWorker: HomeWorker | null = null): string[] {
  const banners: string[] = [];
  const ago = (iso: string | null) => (iso ? now.getTime() - new Date(iso).getTime() : Infinity);
  for (const s of sources) {
    if (s.enabled && s.fail_streak > 0 && ago(s.last_ok_at) > 2 * 3600_000) {
      banners.push(`${s.id} has been failing for more than 2 hours.`);
    } else if (s.enabled && s.kind === "leads" && ago(s.last_ok_at) <= 2 * 3600_000 && ago(s.last_nonempty_at ?? null) > 24 * 3600_000) {
      // runs without error but reads no posts at all: the feed or reader may have changed
      banners.push(`${s.id} has found nothing for a day.`);
    }
  }
  const last = runs[0];
  if (!last || ago(last.started_at) > 20 * 60_000) {
    banners.push("The collector has not run for 20 minutes.");
  }
  const recent = runs.filter((r) => ago(r.started_at) <= 60 * 60_000);
  if (recent.length > 0 && !recent.some((r) => r.trigger === "clock") && recent.some((r) => r.trigger === "backup")) {
    banners.push("Only the backup cron is starting runs. The GitHub token in Supabase Vault may have expired.");
  }
  if (homeWorker) {
    if (ago(homeWorker.seen_at) > 60 * 60_000) {
      banners.push("The home LinkedIn worker has not run for an hour. The laptop may be off or asleep.");
    } else if (ago(homeWorker.ok_at) > 2 * 3600_000) {
      banners.push("LinkedIn has refused the home worker for more than 2 hours.");
    }
  }
  return banners;
}

// ---- Alerts ----

export type PollCounts = { remote: number; pakistan: number; drafts: number; leads: number; now: string };

/** New items since a time: what the alert poller shows (SPEC.md section 6, Alerts). */
export async function pollCounts(since: Date): Promise<PollCounts> {
  await requireSession();
  if (FIXTURES) return { remote: 0, pakistan: 0, drafts: 0, leads: 0, now: new Date().toISOString() };
  const iso = since.toISOString();
  const [remote, pakistan, drafts, leads] = await Promise.all([
    db.count("jobs", { first_seen_at: `gt.${iso}`, status: "eq.new", is_remote: "eq.true" }),
    db.count("jobs", { first_seen_at: `gt.${iso}`, status: "eq.new", is_remote: "eq.false", tags: "cs.{pakistan}" }),
    db.count("drafts", { created_at: `gt.${iso}`, state: "eq.ready" }),
    db.count("leads", { first_seen_at: `gt.${iso}`, status: "eq.new" }).catch(() => 0),   // 0 before migration 7
  ]);
  return { remote, pakistan, drafts, leads, now: new Date().toISOString() };
}

// ---- Drafts (Ready to send, M8) ----

export async function hasEmailTemplates(): Promise<boolean> {
  await requireSession();
  return FIXTURES || (await db.count("templates")) > 0;
}

export type Draft = {
  id: string;
  job_id: string;
  to_email: string;
  to_name: string | null;
  subject: string;
  body: string;
  hook: string | null;
  cv_file: string;
  state: "ready" | "sending" | "sent" | "failed" | "skipped";
  edited: boolean;
  error: string | null;
  created_at: string;
  application_evidence?: string | null;
};

export type DraftWithJob = Draft & { job: Job & { description: string | null }; stale: boolean };

const STALE_MS = 48 * 3600_000;

/** Ready drafts in ranking order (the job's tier, then newest); drafts older than
 * 48 hours get the "stale" flag and drop below the fresh ones (SPEC.md section 7). */
export async function listReadyDrafts(filters: JobFilters, limit = 100): Promise<DraftWithJob[]> {
  await requireSession();
  let rows: (Draft & { job: Job & { description: string | null } })[];
  if (FIXTURES) {
    const { FIXTURE_DRAFTS, FIXTURE_JOBS } = await fixtures();
    rows = FIXTURE_DRAFTS.filter((d) => d.state === "ready").map((d) => ({
      ...d,
      job: { ...(FIXTURE_JOBS.find((j) => j.id === d.job_id) as Job), description: "Made-up post text for development." },
    }));
  } else {
    rows = await db.select("drafts", {
      select: `id,job_id,to_email,to_name,subject,body,hook,cv_file,state,edited,error,created_at,application_evidence,job:jobs(${JOB_COLUMNS},description)`,
      state: "eq.ready",
      order: "created_at.desc",
      limit: String(limit * 3),
    });
  }
  const now = Date.now();
  return rows
    .filter((d) => d.job?.status === "new" && matches(d.job, filters))
    .map((d) => ({ ...d, stale: now - new Date(d.created_at).getTime() > STALE_MS }))
    .sort((a, b) => Number(a.stale) - Number(b.stale) || rank(a.job, b.job))
    .slice(0, limit);
}

export type ProblemDraft = Draft & { job: { title: string; company: string | null } | null; claimed_at: string | null };

/** Drafts that need a look: failed sends (Retry or Skip) and sends that never
 * finished (still 'sending' after 5 minutes: check the Gmail Sent folder). */
export async function listProblemDrafts(): Promise<ProblemDraft[]> {
  await requireSession();
  if (FIXTURES) return [];
  const rows = await db.select<ProblemDraft>("drafts", {
    select: "id,job_id,to_email,to_name,subject,body,hook,cv_file,state,edited,error,created_at,claimed_at,job:jobs(title,company)",
    state: "in.(failed,sending)",
    order: "claimed_at.desc.nullslast",
    limit: "50",
  });
  const cutoff = Date.now() - 5 * 60_000;
  return rows.filter((d) => d.state === "failed" || (d.claimed_at !== null && new Date(d.claimed_at).getTime() < cutoff));
}

const EMAIL = /^[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}$/;

/** Edit a ready draft: recipient, subject, body and the attached CV. */
export async function updateDraft(
  id: string,
  values: { to_email: string; subject: string; body: string; cv_file: string },
): Promise<void> {
  await requireSession();
  if (!/^[0-9a-f-]{36}$/i.test(id)) throw new Error("bad draft id");
  const to = values.to_email.trim().toLowerCase();
  const subject = values.subject.trim();
  const body = values.body.replace(/\r\n/g, "\n").trim();
  if (!EMAIL.test(to)) throw new Error("That is not an email address.");
  if (!subject || subject.length > 200) throw new Error("The subject must be 1 to 200 characters.");
  if (!body || body.length > 10_000) throw new Error("The body must be 1 to 10,000 characters.");
  if (!(await cvFiles()).includes(values.cv_file)) throw new Error("Unknown CV file.");
  if (FIXTURES) {
    const { FIXTURE_DRAFTS } = await fixtures();
    const d = FIXTURE_DRAFTS.find((x) => x.id === id && x.state === "ready");
    if (d) Object.assign(d, { to_email: to, subject, body, cv_file: values.cv_file, edited: true });
    return;
  }
  await db.update("drafts", { id: `eq.${id}`, state: "eq.ready" }, { to_email: to, subject, body, cv_file: values.cv_file, edited: true });
}

/** Skip a draft: it leaves Ready to send and its job is marked skipped. */
export async function skipDraft(id: string): Promise<void> {
  await requireSession();
  if (!/^[0-9a-f-]{36}$/i.test(id)) throw new Error("bad draft id");
  const at = new Date().toISOString();
  if (FIXTURES) {
    const { FIXTURE_DRAFTS, FIXTURE_JOBS } = await fixtures();
    const d = FIXTURE_DRAFTS.find((x) => x.id === id && x.state === "ready");
    if (d) {
      d.state = "skipped";
      const j = FIXTURE_JOBS.find((x) => x.id === d.job_id);
      if (j) Object.assign(j, { status: "skipped", status_at: at });
    }
    return;
  }
  const [draft] = await db.select<{ job_id: string }>("drafts", { select: "job_id", id: `eq.${id}`, state: "eq.ready" });
  if (!draft) return;
  await db.update("drafts", { id: `eq.${id}`, state: "eq.ready" }, { state: "skipped" });
  await db.update("jobs", { id: `eq.${draft.job_id}` }, { status: "skipped", status_at: at });
}

/** The CV files in the private storage bucket (the Edit dialog's choices). */
export async function cvFiles(): Promise<string[]> {
  await requireSession();
  if (FIXTURES) return ["AI_Engineer_CV.pdf", "Backend_CV.pdf", "Frontend_CV.pdf", "Frontend_CV_No_Freelance.pdf"];
  const objects = await db.storageList("cvs");
  return objects.map((o) => o.name).filter((n) => n.toLowerCase().endsWith(".pdf")).sort();
}

/** Sends today (Karachi day) against the daily cap, for the Ready to send counter. */
export async function sendCounter(): Promise<{ sent: number; cap: number }> {
  await requireSession();
  if (FIXTURES) return { sent: 3, cap: 15 };
  const karachiMidnight = karachiDayStart(new Date());
  const [sent, capRows] = await Promise.all([
    db.count("drafts", { state: "in.(sending,sent)", claimed_at: `gte.${karachiMidnight.toISOString()}` }),
    db.select<{ value: unknown }>("settings", { select: "value", key: "eq.daily_cap" }),
  ]);
  const cap = Math.min(50, Number(capRows[0]?.value ?? 15) || 15);
  return { sent, cap };
}

/** Midnight in Asia/Karachi (UTC+5, no daylight saving) as a UTC instant. */
function karachiDayStart(now: Date): Date {
  const k = new Date(now.getTime() + 5 * 3600_000);
  return new Date(Date.UTC(k.getUTCFullYear(), k.getUTCMonth(), k.getUTCDate()) - 5 * 3600_000);
}

// ---- Project leads (M14, SCOPE.md section 5) ----

export const LEAD_STATUSES = ["new", "replied", "won", "lost", "skipped"] as const;
export type LeadStatus = (typeof LEAD_STATUSES)[number];

/** The Projects page's tabs: the statuses, plus "bid_only" (new leads that can only be answered
 * with a paid bid; kept out of New so it holds only leads the owner can answer for free). */
export const LEAD_VIEWS = ["new", "bid_only", "replied", "won", "lost", "skipped"] as const;
export type LeadView = (typeof LEAD_VIEWS)[number];

/** The Upwork lane's limit (SCOPE.md section 4), also enforced by the database. */
export const OUTSIDE_CONTACTS_DAILY = 5;

/** The buttons on a lead card. "answered" marks that the poster wrote back (kept apart
 * from the status); "reopen" puts the lead back to new. */
export const LEAD_ACTIONS = ["replied", "skipped", "won", "lost", "answered", "reopen"] as const;
export type LeadAction = (typeof LEAD_ACTIONS)[number];

export const LEAD_ROUTES = ["reply_on_post", "direct_message", "email_or_form", "free_bid", "outside_contact", "bid_only"] as const;
export type LeadRoute = (typeof LEAD_ROUTES)[number];

/** How the owner can answer (SCOPE.md section 5, route labels). */
export const ROUTE_LABELS: Record<LeadRoute, string> = {
  reply_on_post: "Reply on the post",
  direct_message: "Direct message",
  email_or_form: "Email or form the poster gave",
  free_bid: "Free bid",
  outside_contact: "Outside contact",
  bid_only: "Bid only",
};

export const WORK_KIND_LABELS: Record<string, string> = {
  website: "Website", frontend: "Frontend", backend: "Backend", fullstack: "Full stack",
  mobile_app: "Mobile app", crm_erp: "CRM / ERP", automation: "Automation",
  ai_automation: "AI automation", genai_app: "Generative AI app", ai_video: "AI video",
  seo: "SEO", other: "Other software",
};

/** One line of a business brief (SCOPE.md section 5): every line links the page it came from. */
export type BriefLine = { label: string; text: string; url: string };

/** What the collector read on the business's own site (collector/pipeline/brief.py). */
export type Brief = {
  host: string;
  url: string;
  lines: BriefLine[];
  contact: { kind: "email" | "form" | "page" | "social"; value: string; url: string } | null;
  speed: { performance: number | null; seo: number | null; url: string } | null;
  pages: string[];
  stopped: "robots" | "not_allowed" | "unreadable" | "unreachable" | "other_business" | null;
  read_at: string;
};

/** A first-message draft (collector/pipeline/lead_drafts.py). Each part says where it came from:
 * "post" (the client's own words) or "project:<id>" / "project:<id>:price" (the projects file). */
export type DraftPart = { text: string; source: string };
export type LeadDraft = {
  first_lines: string[];
  first_line_source: string;
  parts: DraftPart[];
  project_id: string | null;
  /** True on marketplaces whose rules ban links before a contract: the draft leaves the project link out. */
  no_link?: boolean;
  /** Outside contacts only (the Upwork lane): the truthful "I saw your post" line, put before
   * the chosen first line, and an email subject. */
  seen_line?: string | null;
  subject?: string | null;
  words: number;
  model: string;
  made_at: string;
};

export type Lead = {
  id: string;
  source: string;
  url: string;
  place: string;
  title: string;
  body: string;
  posted_at: string;
  first_seen_at: string;
  replies: number | null;
  other_urls: string[];
  work_kind: string;
  summary: string | null;
  budget_text: string | null;
  budget_usd: number | null;
  budget_type: "fixed" | "hourly" | "monthly" | null;
  deadline_text: string | null;
  location_limit: string | null;
  flags: string[];
  route: LeadRoute;
  route_detail: string | null;
  score: number;
  alerted_at: string | null;
  status: LeadStatus;
  status_at: string | null;
  answered_at: string | null;
  business_name: string | null;
  business_url: string | null;
  reply_instruction: string | null;
  brief: Brief | null;
  draft: LeadDraft | null;
  /** The Upwork lane's result: where the open route came from, or why there is none. */
  lane_result: "named_business" | "same_request" | "bid_only" | "business_contacted" | null;
};

const LEAD_COLUMNS =
  "id,source,url,place,title,body,posted_at,first_seen_at,replies,other_urls,work_kind,summary," +
  "budget_text,budget_usd,budget_type,deadline_text,location_limit,flags,route,route_detail,score," +
  "alerted_at,status,status_at,answered_at,business_name,business_url,reply_instruction,brief,draft,lane_result";

function compareLeads(view: LeadView) {
  return (a: Lead, b: Lead) =>
    view === "bid_only"
      ? (a.replies ?? 999) - (b.replies ?? 999) || b.score - a.score
      : view === "new"
        ? b.score - a.score || b.posted_at.localeCompare(a.posted_at)
        : (b.status_at ?? "").localeCompare(a.status_at ?? "");
}

/** Which leads a tab shows. */
function inView(lead: Lead, view: LeadView): boolean {
  if (view === "bid_only") return lead.status === "new" && lead.route === "bid_only";
  if (view === "new") return lead.status === "new" && lead.route !== "bid_only";
  return lead.status === view;
}

function viewFilter(view: LeadView): Record<string, string> {
  if (view === "bid_only") return { status: "eq.new", route: "eq.bid_only" };
  if (view === "new") return { status: "eq.new", route: "neq.bid_only" };
  return { status: `eq.${view}` };
}

/** One status at a time. New: best score first, then newest. Others: most recently changed first. */
export async function listLeads(view: LeadView, limit = 100): Promise<Lead[]> {
  await requireSession();
  if (!LEAD_VIEWS.includes(view)) throw new Error("unknown status");
  if (FIXTURES) {
    const { FIXTURE_LEADS } = await fixtures();
    return FIXTURE_LEADS.filter((l) => inView(l, view)).sort(compareLeads(view)).slice(0, limit);
  }
  const order =
    view === "bid_only" ? "replies.asc.nullslast,score.desc"
    : view === "new" ? "score.desc,posted_at.desc"
    : "status_at.desc.nullslast,first_seen_at.desc";
  return db.select<Lead>("leads", { select: LEAD_COLUMNS, ...viewFilter(view), order, limit: String(limit) });
}

export async function leadCounts(): Promise<Record<LeadView, number>> {
  await requireSession();
  if (FIXTURES) {
    const { FIXTURE_LEADS } = await fixtures();
    return Object.fromEntries(LEAD_VIEWS.map((v) => [v, FIXTURE_LEADS.filter((l) => inView(l, v)).length])) as Record<LeadView, number>;
  }
  const counts = await Promise.all(LEAD_VIEWS.map((v) => db.count("leads", viewFilter(v))));
  return Object.fromEntries(LEAD_VIEWS.map((v, i) => [v, counts[i]])) as Record<LeadView, number>;
}

/** Outside contacts marked replied today (Asia/Karachi day): the Upwork lane allows 5. */
export async function outsideContactsToday(): Promise<number> {
  await requireSession();
  if (FIXTURES) {
    const { FIXTURE_LEADS } = await fixtures();
    const since = karachiDayStart(new Date()).toISOString();
    return FIXTURE_LEADS.filter((l) => l.route === "outside_contact" && l.status !== "new" && l.status !== "skipped"
      && (l.status_at ?? "") >= since).length;
  }
  return Number(await db.rpc<number>("outside_contacts_today", {})) || 0;
}

/** Why the database refused a lead button, in plain words. The Projects page shows these by
 * code (?notice=...), so no text from the request reaches the page. */
export const LEAD_NOTICES = {
  outside_contact_daily_limit: `You have marked ${OUTSIDE_CONTACTS_DAILY} outside contacts today, the daily limit. Leave this one for tomorrow.`,
  business_already_contacted: "You already contacted this business once. One message per business: skip this lead.",
} as const;
export type LeadNotice = keyof typeof LEAD_NOTICES;

/** The database refused a lead button for one of the Upwork lane's limits. */
export class LeadRefused extends Error {
  constructor(readonly notice: LeadNotice) {
    super(LEAD_NOTICES[notice]);
  }
}

/** A lead card's button. The database function writes the outcome log in the same step. */
export async function leadAction(id: string, action: LeadAction): Promise<void> {
  await requireSession();
  if (!/^[0-9a-f-]{36}$/i.test(id)) throw new Error("bad lead id");
  if (!LEAD_ACTIONS.includes(action)) throw new Error("unknown action");
  if (FIXTURES) {
    const { FIXTURE_LEADS } = await fixtures();
    const lead = FIXTURE_LEADS.find((l) => l.id === id);
    if (!lead) return;
    const at = new Date().toISOString();
    if (action === "replied" && lead.route === "outside_contact" && !["replied", "won", "lost"].includes(lead.status)) {
      if ((await outsideContactsToday()) >= OUTSIDE_CONTACTS_DAILY) throw new LeadRefused("outside_contact_daily_limit");
      if (lead.business_url && FIXTURE_LEADS.some((l) => l.id !== lead.id && l.business_url === lead.business_url
          && ["replied", "won", "lost"].includes(l.status))) throw new LeadRefused("business_already_contacted");
    }
    if (action === "answered") {
      const status: LeadStatus = lead.status === "new" ? "replied" : lead.status;
      Object.assign(lead, { answered_at: lead.answered_at ?? at, status, status_at: status !== lead.status ? at : lead.status_at });
    }
    else if (action === "reopen") Object.assign(lead, { status: "new", status_at: at });
    else Object.assign(lead, { status: action, status_at: at });
    return;
  }
  const result = await db.rpc<{ ok: boolean; reason?: string }>("lead_action", { p_lead_id: id, p_action: action });
  const reason = result?.reason ?? "";
  if (reason in LEAD_NOTICES) throw new LeadRefused(reason as LeadNotice);
  if (!result?.ok) throw new Error(reason === "not_found" ? "That lead no longer exists." : "Could not change the lead.");
}

// ---- Settings ----

export type Settings = {
  daily_cap: number;
  min_gap_seconds: number;
  sending_paused: boolean;
  apify_monthly_cap_usd: number;
  apify2_monthly_cap_usd: number;
  apify3_monthly_cap_usd: number;
  linkedin_apify_fallback: boolean;
  signature: string;
  sender_name: string;
  lead_alert_min_score: number;
  lead_alerts_daily_max: number;
  lead_summary_hour: number;
  lead_draft_min_score: number;
};

export type BlockKind = "company" | "domain" | "email";
export type BlockRow = { kind: BlockKind; value: string };
export type TemplateRow = { track: string; label: string; subject: string; body: string; cv_file: string };
export type SourceSetting = { id: string; enabled: boolean; interval_minutes: number };

export const HARD_DAILY_CEILING = 50;  // also fixed in claim_send
export const MIN_GAP_FLOOR = 45;       // also fixed in claim_send

const SETTING_DEFAULTS: Settings = {
  daily_cap: 15,
  min_gap_seconds: 45,
  sending_paused: false,
  apify_monthly_cap_usd: 5,
  apify2_monthly_cap_usd: 5,
  apify3_monthly_cap_usd: 5,
  linkedin_apify_fallback: false,
  signature: "",
  sender_name: "",
  lead_alert_min_score: 70,
  lead_alerts_daily_max: 5,
  lead_summary_hour: 21,
  lead_draft_min_score: 60,
};

/** Turn one stored value into its typed form, or throw with a reason the Settings page can show. */
function checkSetting<K extends keyof Settings>(key: K, raw: unknown): Settings[K] {
  const num = (v: unknown) => (typeof v === "number" ? v : typeof v === "string" && v.trim() !== "" ? Number(v) : NaN);
  switch (key) {
    case "daily_cap": {
      const n = num(raw);
      if (!Number.isInteger(n) || n < 0 || n > HARD_DAILY_CEILING) throw new Error(`The daily cap must be a whole number from 0 to ${HARD_DAILY_CEILING}.`);
      return n as Settings[K];
    }
    case "min_gap_seconds": {
      const n = num(raw);
      if (!Number.isInteger(n) || n < MIN_GAP_FLOOR || n > 3600) throw new Error(`The gap must be a whole number of seconds from ${MIN_GAP_FLOOR} to 3600.`);
      return n as Settings[K];
    }
    case "apify_monthly_cap_usd":
    case "apify2_monthly_cap_usd":
    case "apify3_monthly_cap_usd": {
      const n = num(raw);
      if (!Number.isFinite(n) || n < 0 || n > 100) throw new Error("The Apify cap must be from 0 to 100 dollars.");
      return (Math.round(n * 100) / 100) as Settings[K];
    }
    case "lead_alert_min_score": {
      const n = num(raw);
      if (!Number.isInteger(n) || n < 0 || n > 100) throw new Error("The alert score must be a whole number from 0 to 100.");
      return n as Settings[K];
    }
    case "lead_alerts_daily_max": {
      const n = num(raw);
      if (!Number.isInteger(n) || n < 0 || n > 20) throw new Error("Alerts a day must be a whole number from 0 to 20.");
      return n as Settings[K];
    }
    case "lead_draft_min_score": {
      const n = num(raw);
      if (!Number.isInteger(n) || n < 0 || n > 100) throw new Error("The draft score must be a whole number from 0 to 100.");
      return n as Settings[K];
    }
    case "lead_summary_hour": {
      const n = num(raw);
      if (!Number.isInteger(n) || n < 0 || n > 23) throw new Error("The summary hour must be a whole number from 0 to 23.");
      return n as Settings[K];
    }
    case "sending_paused":
    case "linkedin_apify_fallback":
      if (raw === true || raw === "true") return true as Settings[K];
      if (raw === false || raw === "false") return false as Settings[K];
      throw new Error("Expected on or off.");
    case "signature": {
      const s = typeof raw === "string" ? raw.replace(/\r\n/g, "\n").trim() : "";
      if (!s || s.length > 1000) throw new Error("The signature must be 1 to 1,000 characters.");
      return s as Settings[K];
    }
    case "sender_name": {
      const s = typeof raw === "string" ? raw.replace(/[\r\n]+/g, " ").trim() : "";
      if (!s || s.length > 100) throw new Error("The sender name must be 1 to 100 characters.");
      return s as Settings[K];
    }
  }
  throw new Error("Unknown setting.");
}

export async function getSettings(): Promise<Settings> {
  await requireSession();
  if (FIXTURES) return { ...SETTING_DEFAULTS, signature: "Best regards,\nSam Example", sender_name: "Sam Example" };
  const rows = await db.select<{ key: string; value: unknown }>("settings", { select: "key,value" });
  const out = { ...SETTING_DEFAULTS };
  for (const row of rows) {
    if (!(row.key in out)) continue;
    const key = row.key as keyof Settings;
    try {
      (out as Record<string, unknown>)[key] = checkSetting(key, row.value);
    } catch {
      // keep the default for a value that does not pass
    }
  }
  return out;
}

/** Save one setting. Values are checked here; the database enforces the cap and gap again. */
export async function setSetting<K extends keyof Settings>(key: K, raw: unknown): Promise<void> {
  await requireSession();
  if (!(key in SETTING_DEFAULTS)) throw new Error("Unknown setting.");
  const value = checkSetting(key, raw);
  if (FIXTURES) return;
  await db.insert("settings", [{ key, value }], { onConflict: "key", merge: true });
}

export async function listSourceSettings(): Promise<SourceSetting[]> {
  await requireSession();
  if (FIXTURES) return (await fixtures()).FIXTURE_SOURCES.map(({ id, enabled, interval_minutes }) => ({ id, enabled, interval_minutes }));
  return db.select<SourceSetting>("sources", { select: "id,enabled,interval_minutes", order: "id.asc" });
}

/** Switch a source on or off and set how often it runs (5 minutes to 1 day). */
export async function setSource(id: string, enabled: boolean, intervalMinutes: number): Promise<void> {
  await requireSession();
  if (!/^[a-z0-9_]{1,40}$/.test(id)) throw new Error("Bad source id.");
  if (!Number.isInteger(intervalMinutes) || intervalMinutes < 5 || intervalMinutes > 1440) {
    throw new Error("The interval must be a whole number of minutes from 5 to 1440.");
  }
  if (FIXTURES) return;
  await db.update("sources", { id: `eq.${id}` }, { enabled, interval_minutes: intervalMinutes });
}

export async function listBlocklist(): Promise<BlockRow[]> {
  await requireSession();
  if (FIXTURES) return [{ kind: "company", value: "Example Staffing" }, { kind: "domain", value: "spam.example.com" }];
  return db.select<BlockRow>("blocklist", { select: "kind,value", order: "kind.asc,value.asc" });
}

const DOMAIN = /^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,}$/;

function checkBlock(kind: string, raw: string): BlockRow {
  const value = raw.trim();
  if (kind === "company") {
    if (!value || value.length > 200) throw new Error("A company name must be 1 to 200 characters.");
    return { kind, value };
  }
  if (kind === "domain") {
    const v = value.toLowerCase().replace(/^@/, "");
    if (!DOMAIN.test(v)) throw new Error("That is not a domain (e.g. example.com).");
    return { kind, value: v };
  }
  if (kind === "email") {
    const v = value.toLowerCase();
    if (!EMAIL.test(v)) throw new Error("That is not an email address.");
    return { kind, value: v };
  }
  throw new Error("Unknown blocklist kind.");
}

export async function addBlock(kind: string, value: string): Promise<void> {
  await requireSession();
  const row = checkBlock(kind, value);
  if (FIXTURES) return;
  await db.insert("blocklist", [row], { onConflict: "kind,value", merge: true });
}

export async function removeBlock(kind: string, value: string): Promise<void> {
  await requireSession();
  if (!["company", "domain", "email"].includes(kind) || !value) throw new Error("Bad blocklist entry.");
  if (FIXTURES) return;
  await db.remove("blocklist", { kind: `eq.${kind}`, value: `eq.${value}` });
}

export async function listTemplates(): Promise<TemplateRow[]> {
  await requireSession();
  if (FIXTURES) {
    return [{ track: "fullstack", label: "Full-stack", subject: "Application: {role}", body: "{greeting}\n\n{hook}\n\nMade-up template text.", cv_file: "Backend_CV.pdf" }];
  }
  return db.select<TemplateRow>("templates", { select: "track,label,subject,body,cv_file", order: "track.asc" });
}

/** Edit one track's template. The placeholders the collector fills must stay in. */
export async function updateTemplate(track: string, values: { subject: string; body: string; cv_file: string }): Promise<void> {
  await requireSession();
  if (!(TRACKS as readonly string[]).includes(track)) throw new Error("Unknown track.");
  const subject = values.subject.replace(/[\r\n]+/g, " ").trim();
  const body = values.body.replace(/\r\n/g, "\n").trim();
  if (!subject || subject.length > 200) throw new Error("The subject must be 1 to 200 characters.");
  if (!body || body.length > 10_000) throw new Error("The body must be 1 to 10,000 characters.");
  if (!body.includes("{greeting}")) throw new Error("The body must keep the {greeting} placeholder.");
  if (!(await cvFiles()).includes(values.cv_file)) throw new Error("Unknown CV file.");
  if (FIXTURES) return;
  await db.update("templates", { track: `eq.${track}` }, { subject, body, cv_file: values.cv_file });
}
