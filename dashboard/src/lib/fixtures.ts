import "server-only";
import type { Draft, Job, RunRow, SourceRow, UsageRow } from "./data";

// Made-up data for building pages without the database: `DASHBOARD_FIXTURES=1 npm run dev`.
// Never used in production builds (see FIXTURES in data.ts). All names and
// links are invented; addresses use example.com.

const now = Date.now();
const ago = (minutes: number) => new Date(now - minutes * 60_000).toISOString();

function job(n: number, j: Partial<Job>): Job {
  return {
    id: `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`,
    source: "wwr",
    title: "Backend Engineer",
    company: "Acme Analytics",
    location: "Remote",
    country: null,
    is_remote: true,
    remote_scope: "worldwide",
    region_note: null,
    employment_type: "full_time",
    min_years: 2,
    track: "backend",
    tier: 1,
    tags: ["remote"],
    url: `https://jobs.example.com/${n}`,
    apply_url: null,
    posted_at: ago(n * 37),
    first_seen_at: ago(n * 30),
    status: "new",
    status_at: null,
    kind: "manual",
    ...j,
  };
}

export const FIXTURE_JOBS: Job[] = [
  job(1, { title: "AI Engineer (LLM apps)", company: "Quillfeather Labs", track: "ai_llm", source: "hn", min_years: 1 }),
  job(2, { title: "Full Stack Developer", company: "Brightpath Health", track: "fullstack", source: "linkedin", employment_type: "contract" }),
  job(3, { title: "React Developer", company: "Northwind Studio", track: "frontend", source: "remoteok", remote_scope: "unclear" }),
  job(4, {
    title: "Python Automation Developer", company: "Tallgrass Logistics", track: "automation", source: "himalayas",
    tier: 2, remote_scope: "region", region_note: "EU time zones", tags: ["remote", "region"], location: "Remote, Europe",
  }),
  job(5, {
    title: "Backend Engineer, Payments", company: "Ledgerline", track: "backend", source: "ats", tier: 2,
    remote_scope: "region", region_note: "US only", tags: ["remote", "region", "citizenship"], location: "Remote - US",
    apply_url: "https://careers.example.com/ledgerline/5",
  }),
  job(6, {
    title: "MERN Stack Developer", company: "Indus Byte", track: "mern", source: "indeed", tier: 3, is_remote: false,
    remote_scope: null, location: "Lahore, Pakistan", country: "PK", tags: ["pakistan"],
  }),
  job(7, {
    title: "Shopify Developer", company: "Saffron Commerce", track: "seo_web", source: "linkedin", tier: 4, is_remote: false,
    remote_scope: null, location: "Karachi, Pakistan", country: "PK", tags: ["pakistan"], employment_type: "part_time",
  }),
  job(8, { title: "Junior Software Engineer", company: "Orbit Forms", track: "fullstack", source: "jobicy", min_years: null, employment_type: "internship" }),
  job(9, {
    title: "n8n Automation Specialist", company: null, track: "ai_automation", source: "wwr", employment_type: "gig",
    tags: ["remote", "unclassified"],
  }),
  job(10, { title: "Computer Vision Engineer", company: "Lumen Robotics", track: "computer_vision", source: "ats", status: "applied", status_at: ago(90) }),
  job(11, { title: "Frontend Engineer", company: "Pinecrest Apps", track: "frontend", status: "skipped", status_at: ago(300) }),
  job(12, { title: "Backend Developer", company: "Harbor Data", track: "backend", status: "sent", status_at: ago(1440), kind: "email" }),
  job(13, { title: "AI Automation Engineer", company: "Kestrel Ops", track: "ai_automation", status: "replied", status_at: ago(2880), kind: "email" }),
  job(17, {
    title: "Engineering role with unconfirmed eligibility", source: "linkedin_apify", location: "Paris, France",
    is_remote: false, remote_scope: null, tags: ["work_arrangement_unclear"], tier: 3,
  }),
  ...Array.from({ length: 23 }, (_, index) => job(100 + index, {
    title: `Remote Developer ${index + 1}`,
    employment_type: "full-time",
    posted_at: ago(100 + index * 16),
    first_seen_at: ago(100 + index * 16),
  })),
];

export const FIXTURE_SOURCES: SourceRow[] = [
  { id: "arbeitnow", enabled: true, interval_minutes: 60, last_run_at: ago(12), last_ok_at: ago(12), last_count: 300, fail_streak: 0, last_error: null },
  { id: "ats", enabled: true, interval_minutes: 5, last_run_at: ago(2), last_ok_at: ago(2), last_count: 412, fail_streak: 0, last_error: null },
  { id: "hn", enabled: true, interval_minutes: 60, last_run_at: ago(40), last_ok_at: ago(40), last_count: 2, fail_streak: 0, last_error: null },
  { id: "indeed", enabled: true, interval_minutes: 30, last_run_at: ago(7), last_ok_at: ago(7), last_count: 88, fail_streak: 0, last_error: null },
  { id: "linkedin", enabled: true, interval_minutes: 5, last_run_at: ago(2), last_ok_at: ago(185), last_count: 31, fail_streak: 37, last_error: "HTTPStatusError (HTTP 429)" },
  { id: "remotive", enabled: false, interval_minutes: 360, last_run_at: ago(900), last_ok_at: ago(900), last_count: 12, fail_streak: 0, last_error: null },
  { id: "wwr", enabled: true, interval_minutes: 30, last_run_at: ago(20), last_ok_at: ago(20), last_count: 516, fail_streak: 0, last_error: null },
];

export const FIXTURE_RUNS: RunRow[] = Array.from({ length: 30 }, (_, i) => ({
  id: 1000 - i,
  started_at: ago(2 + i * 5),
  finished_at: ago(1 + i * 5),
  trigger: i % 3 === 2 ? "backup" : "clock",
  stats: { totals: { sources: 3 + (i % 4), failed: i % 7 === 0 ? 1 : 0, written: i % 5, unclassified: 0 } },
}));

const today = new Date().toISOString().slice(0, 10);
export const FIXTURE_USAGE: UsageRow[] = [
  { day: today, key: "llm:gemini", amount: 143 },
  { day: today, key: "llm:openrouter", amount: 4 },
  { day: today, key: "apify:usd", amount: 1.25 },
];

export const FIXTURE_DRAFTS: Draft[] = [14, 15, 16].map((n, i) => ({
  id: `11111111-0000-4000-8000-${String(n).padStart(12, "0")}`,
  job_id: `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`,
  to_email: ["jobs@acme.example.com", "dana@brightpath.example.com", "hiring@ledgerline.example.com"][i],
  to_name: [null, "Dana", null][i],
  subject: ["Backend Engineer: backend engineer", "AI Engineer: AI engineer", "React Developer: React developer"][i],
  body: [
    "Hi Acme team,\n\nI saw you are moving billing to event queues.\n\nMade-up body text.\n\nSam Example",
    "Hi Dana,\n\nMade-up body text without a hook.\n\nSam Example",
    "Hi there,\n\nI saw your checkout is moving to Next.js.\n\nMade-up body text.\n\nSam Example",
  ][i],
  hook: ["I saw you are moving billing to event queues.", null, "I saw your checkout is moving to Next.js."][i],
  cv_file: ["Backend_CV.pdf", "AI_Engineer_CV.pdf", "Frontend_CV.pdf"][i],
  state: "ready",
  edited: false,
  error: null,
  created_at: ago([20, 90, 3000][i]),
}));

FIXTURE_JOBS.push(
  job(14, { title: "Backend Engineer", company: "Acme Analytics", kind: "email", source: "hn" }),
  job(15, { title: "AI Engineer", company: "Brightpath Health", track: "ai_llm", kind: "email", tier: 2,
    remote_scope: "region", region_note: "EU time zones", tags: ["remote", "region"] }),
  job(16, { title: "React Developer", company: "Ledgerline", track: "frontend", kind: "email", posted_at: ago(3000) }),
);
