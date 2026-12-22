import type { HomeWorker, RunRow, SourceRow, UsageRow } from "@/lib/data";

// Pure helpers for the Health page: they turn the rows from health() into what
// the page shows. No data access here, so nothing in this file needs a login.

export type Tone = "good" | "warn" | "bad" | "muted";

const MINUTE = 60_000;
const HOUR = 3600_000;

/** The current time. Call it only after `await connection()`, so it is a request-time value (Cache Components). */
export function requestTime(): Date {
  return new Date();
}

// ---- sources ----

/** off: switched off. bad: failing for 2 hours or more. warn: failing, but recently good. idle: never run. */
export type SourceState = "ok" | "warn" | "bad" | "off" | "idle";

export function sourceState(s: SourceRow, now: number): SourceState {
  if (!s.enabled) return "off";
  if (s.fail_streak > 0) {
    const sinceOk = s.last_ok_at ? now - new Date(s.last_ok_at).getTime() : Infinity;
    return sinceOk >= 2 * HOUR ? "bad" : "warn";
  }
  return s.last_run_at || s.last_ok_at ? "ok" : "idle";
}

const STATE_ORDER: Record<SourceState, number> = { bad: 0, warn: 1, idle: 2, ok: 3, off: 4 };

/** Problems first, then by name. */
export function sortSources(sources: SourceRow[], now: number, name: (id: string) => string): SourceRow[] {
  return [...sources].sort(
    (a, b) =>
      STATE_ORDER[sourceState(a, now)] - STATE_ORDER[sourceState(b, now)] ||
      name(a.id).localeCompare(name(b.id)),
  );
}

/** "5 min", "1 h", "6 h". */
export function intervalLabel(minutes: number): string {
  if (minutes >= 60 && minutes % 60 === 0) return `${minutes / 60} h`;
  return `${minutes} min`;
}

// ---- runs ----

export function triggerLabel(trigger: RunRow["trigger"]): string {
  if (trigger === "clock") return "Clock";
  if (trigger === "backup") return "Backup cron";
  if (trigger === "manual") return "Manual";
  if (trigger === "home") return "Home worker";
  return "Unknown";
}

export type RunSummary = {
  last: RunRow | null;
  minutesSinceLast: number | null;
  lastTone: Tone;
  hour: { total: number; clock: number; backup: number; manual: number };
  hourTone: Tone;
};

export function summariseRuns(runs: RunRow[], now: number): RunSummary {
  const sorted = [...runs].sort((a, b) => b.started_at.localeCompare(a.started_at));
  const last = sorted[0] ?? null;
  const minutesSinceLast = last ? Math.floor((now - new Date(last.started_at).getTime()) / MINUTE) : null;

  const inHour = sorted.filter((r) => now - new Date(r.started_at).getTime() <= HOUR);
  const count = (t: RunRow["trigger"]) => inHour.filter((r) => r.trigger === t).length;
  const hour = { total: inHour.length, clock: count("clock"), backup: count("backup"), manual: count("manual") };

  // The banner fires at 20 minutes; amber a little before that.
  const lastTone: Tone =
    minutesSinceLast === null || minutesSinceLast > 20 ? "bad" : minutesSinceLast > 12 ? "warn" : "good";
  const hourTone: Tone = hour.total === 0 ? "bad" : hour.clock === 0 && hour.backup > 0 ? "warn" : "good";
  return { last, minutesSinceLast, lastTone, hour, hourTone };
}

// ---- home worker ----

export type HomeWorkerView = { tone: Tone; state: string; refusedShare: number | null };

/** What the heartbeat means: seen lately or not, and how many of the last day's rounds LinkedIn refused. */
export function homeWorkerView(w: HomeWorker, now: number): HomeWorkerView {
  const since = (iso: string | null) => (iso ? now - new Date(iso).getTime() : Infinity);
  const refusedShare = w.rounds_24h > 0 ? w.refused_24h / w.rounds_24h : null;
  if (since(w.seen_at) > HOUR) return { tone: "bad", state: "Not running", refusedShare };
  if (since(w.ok_at) > 2 * HOUR) return { tone: "bad", state: "Refused by LinkedIn", refusedShare };
  if (w.last === "refused" || w.last === "cooldown") return { tone: "warn", state: "Waiting after a refusal", refusedShare };
  return { tone: "good", state: "Running", refusedShare };
}

// ---- usage ----

export type ProviderUsage = {
  name: string;
  label: string;
  count: number;
  /** The day of the count, set only when it is older than the newest AI usage day (so "today" would be wrong). */
  staleDay: string | null;
  /** The provider's daily quota ran out (on the same day as the count). */
  out: boolean;
};

// The chain order from config/llm.yaml (SPEC.md section 4). Any other provider found in usage is listed after these.
const CHAIN = ["gemini", "gemini_backup", "openrouter", "nvidia"];
const PROVIDER_LABELS: Record<string, string> = {
  gemini: "Gemini",
  gemini_backup: "Gemini (backup model)",
  openrouter: "OpenRouter",
  nvidia: "NVIDIA",
};

const day = (value: string) => String(value).slice(0, 10);

/** `llm:<provider>` is the request count, `llm:<provider>:out` is 1 once the daily quota ran out. Newest day per key. */
export function providerUsage(usage: UsageRow[]): ProviderUsage[] {
  const counts = new Map<string, { day: string; count: number }>();
  const outs = new Map<string, string>();
  let newest = "";
  for (const u of usage) {
    const m = /^llm:([a-z0-9_-]+)(:out)?$/i.exec(u.key);
    if (!m) continue;
    const name = m[1].toLowerCase();
    const d = day(u.day);
    const amount = Number(u.amount) || 0;
    if (d > newest) newest = d;
    if (m[2]) {
      if (amount > 0 && (outs.get(name) ?? "") < d) outs.set(name, d);
    } else {
      const cur = counts.get(name);
      if (!cur || cur.day < d) counts.set(name, { day: d, count: amount });
    }
  }
  const names = [...CHAIN, ...[...new Set([...counts.keys(), ...outs.keys()])].filter((n) => !CHAIN.includes(n)).sort()];
  return names.map((name) => {
    const c = counts.get(name);
    const outDay = outs.get(name);
    return {
      name,
      label: PROVIDER_LABELS[name] ?? name,
      count: c?.count ?? 0,
      staleDay: c && c.day < newest ? c.day : null,
      out: outDay !== undefined && outDay >= (c?.day ?? ""),
    };
  });
}

/** Dollars spent through one Apify account this month (UTC month, as health() reads it): the sum of
 * every key with that account's prefix (`apify:`, `apify2:` or `apify3:`, collector/apify.py). */
export function apifySpend(usage: UsageRow[], now: number, prefix = "apify:"): number {
  const d = new Date(now);
  const monthStart = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), 1)).toISOString().slice(0, 10);
  let total = 0;
  for (const u of usage) {
    if (u.key.startsWith(prefix) && day(u.day) >= monthStart) total += Number(u.amount) || 0;
  }
  return total;
}

export type ApifyAccount = { label: string; spent: number; cap: number };

/** Runs saved in the window and the project leads they found. */
export function leadsFound(runs: RunRow[]): number {
  return runs.reduce((sum, r) => sum + (Number(r.stats?.totals?.leads) || 0), 0);
}

export function dollars(value: number): string {
  return `$${value.toFixed(2)}`;
}

/** "12 Dec" from "2026-12-12". */
export function shortDay(isoDay: string): string {
  const d = new Date(`${isoDay}T12:00:00Z`);
  return Number.isNaN(d.getTime())
    ? isoDay
    : d.toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
}

// ---- clock ----

/** A short hint for the usual ways GitHub's workflow-dispatch call fails. */
export function githubHint(status: number | null): string | null {
  switch (status) {
    case 401:
      return "GitHub does not accept the token. It may have expired.";
    case 403:
      return "The token is not allowed to do this, or GitHub is limiting it.";
    case 404:
      return "GitHub cannot find the repo or the workflow, or the token cannot see them.";
    case 422:
      return "GitHub rejected the request (workflow file or branch problem).";
    default:
      return null;
  }
}
