import type { ReactNode } from "react";
import type { ClockStatus, HomeWorker, RunRow, SourceRow } from "@/lib/data";
import { ago, karachiTime, sourceLabel } from "@/lib/format";
import {
  dollars,
  githubHint,
  homeWorkerView,
  intervalLabel,
  shortDay,
  sortSources,
  sourceState,
  triggerLabel,
  type ApifyAccount,
  type ProviderUsage,
  type RunSummary,
  type SourceState,
  type Tone,
} from "./summary";

// Presentational pieces of the Health page. All server components: no state, no scripts.
// Colours come from the design tokens in globals.css, so light and dark both work.

const TEXT: Record<Tone, string> = { good: "text-good", warn: "text-warn", bad: "text-bad", muted: "text-muted" };
const PILL: Record<Tone, string> = {
  good: "bg-good-bg text-good",
  warn: "bg-warn-bg text-warn",
  bad: "bg-bad-bg text-bad",
  muted: "bg-line/60 text-muted",
};
const EDGE: Record<Tone, string> = {
  good: "border-l-good",
  warn: "border-l-warn",
  bad: "border-l-bad",
  muted: "border-l-line",
};
const BAR: Record<Tone, string> = { good: "bg-good", warn: "bg-warn", bad: "bg-bad", muted: "bg-muted" };

function Pill({ tone, children }: { tone: Tone; children: ReactNode }) {
  return (
    <span className={`inline-block whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset ring-current/20 ${PILL[tone]}`}>
      {children}
    </span>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="mt-6">
      <h2 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted">{title}</h2>
      {children}
    </section>
  );
}

const CARD = "rounded-lg border border-line bg-card";

// ---- banners ----

export function Banners({ banners }: { banners: string[] }) {
  if (banners.length === 0) return null;
  return (
    <div className="mb-2 space-y-2">
      {banners.map((text) => (
        <div
          key={text}
          role="alert"
          className="flex items-start gap-2 rounded-lg border border-warn/40 bg-warn-bg px-3 py-2.5 text-sm text-warn"
        >
          <span aria-hidden className="mt-px font-bold">
            !
          </span>
          <span>{text}</span>
        </div>
      ))}
    </div>
  );
}

// ---- summary tiles ----

function Tile({ label, className = "", children }: { label: string; className?: string; children: ReactNode }) {
  return (
    <div className={`${CARD} p-3 ${className}`}>
      <h3 className="text-xs font-medium text-muted">{label}</h3>
      {children}
    </div>
  );
}

function ApifyRow({ account }: { account: ApifyAccount }) {
  const { label, spent, cap } = account;
  const pct = cap > 0 ? Math.min(100, Math.round((spent / cap) * 100)) : 100;
  const tone: Tone = spent >= cap ? "bad" : spent >= cap * 0.8 ? "warn" : "good";
  return (
    <li>
      <div className="flex items-baseline justify-between gap-2">
        <span className="truncate">{label}</span>
        <span className={`tabular-nums ${TEXT[tone]}`}>
          <span className="font-semibold">{dollars(spent)}</span> <span className="text-xs text-muted">of {dollars(cap)}</span>
        </span>
      </div>
      <div
        className="mt-1 h-1.5 overflow-hidden rounded-full bg-line"
        role="progressbar"
        aria-label={`Apify spend, ${label}, against its monthly cap`}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={pct}
      >
        <div className={`h-full rounded-full ${BAR[tone]}`} style={{ width: `${pct}%` }} />
      </div>
      {spent >= cap ? <p className="mt-0.5 text-xs text-bad">Cap reached: its paid sources are paused.</p> : null}
    </li>
  );
}

export type LeadTile = { found: number; alertsToday: number | null; minScore: number; dailyMax: number };

export function SummaryTiles({
  runs,
  providers,
  apify,
  leads,
  now,
}: {
  runs: RunSummary;
  providers: ProviderUsage[];
  apify: ApifyAccount[];
  leads: LeadTile;
  now: number;
}) {
  const { last, hour } = runs;

  return (
    <div className="mt-4 grid grid-cols-2 gap-3 lg:grid-cols-5">
      <Tile label="Last run">
        <p className={`mt-1 text-xl font-semibold ${TEXT[runs.lastTone]}`}>
          {last ? ago(last.started_at, now) : "None in 3 h"}
        </p>
        <p className="mt-0.5 text-xs text-muted">
          {last ? `${triggerLabel(last.trigger)} · ${karachiTime(last.started_at)}` : "No run recorded lately"}
        </p>
      </Tile>

      <Tile label="Runs in the last hour">
        <p className={`mt-1 text-xl font-semibold ${TEXT[runs.hourTone]}`}>{hour.total}</p>
        <p className="mt-0.5 text-xs text-muted">
          {hour.clock} clock · {hour.backup} backup{hour.manual > 0 ? ` · ${hour.manual} manual` : ""}
        </p>
      </Tile>

      <Tile label="AI requests today" className="col-span-2 lg:col-span-1">
        <ul className="mt-1.5 space-y-1 text-sm">
          {providers.map((p) => (
            <li key={p.name} className="flex items-baseline justify-between gap-2">
              <span className="truncate">{p.label}</span>
              <span className="flex flex-wrap items-baseline justify-end gap-x-1.5 gap-y-0.5 tabular-nums">
                {p.out ? <Pill tone="bad">quota used up</Pill> : null}
                {p.staleDay ? <span className="text-xs text-muted">on {shortDay(p.staleDay)}</span> : null}
                <span className="font-semibold">{p.count}</span>
              </span>
            </li>
          ))}
        </ul>
      </Tile>

      <Tile label="Apify spend this month" className="col-span-2 lg:col-span-1">
        <ul className="mt-1.5 space-y-2 text-sm">
          {apify.map((a) => (
            <ApifyRow key={a.label} account={a} />
          ))}
        </ul>
      </Tile>

      <Tile label="Project leads" className="col-span-2 lg:col-span-1">
        <p className="mt-1 text-xl font-semibold">
          {leads.found} <span className="text-sm font-normal text-muted">found in 3 h</span>
        </p>
        <p className="mt-0.5 text-xs text-muted">
          {leads.alertsToday === null
            ? "Phone alerts: not set up yet"
            : `${leads.alertsToday} of ${leads.dailyMax} phone alerts today · score ${leads.minScore}+`}
        </p>
      </Tile>
    </div>
  );
}

// ---- sources ----

const STATE_TONE: Record<SourceState, Tone> = { ok: "good", warn: "warn", bad: "bad", off: "muted", idle: "muted" };
const STATE_LABEL: Record<SourceState, string> = {
  ok: "Healthy",
  warn: "Failing",
  bad: "Failing 2 h+",
  off: "Off",
  idle: "Not run yet",
};

function lastGood(s: SourceRow, now: number) {
  return s.last_ok_at ? `${karachiTime(s.last_ok_at)} · ${ago(s.last_ok_at, now)}` : "never";
}

function lastError(s: SourceRow, state: SourceState, now: number) {
  if (!s.last_error) return <span className="text-muted">none</span>;
  // After a recovery the old error stays on the row: show it quietly.
  return (
    <>
      <span className={s.fail_streak > 0 && state !== "off" ? TEXT[STATE_TONE[state]] : "text-muted"}>{s.last_error}</span>
      {s.enabled && s.cooldown_until && Date.parse(s.cooldown_until) > now ? (
        <span className="block text-xs text-muted">Retry after {karachiTime(s.cooldown_until)}</span>
      ) : null}
    </>
  );
}

export function SourcesSection({ sources, now }: { sources: SourceRow[]; now: number }) {
  const rows = sortSources(sources, now, sourceLabel);
  if (rows.length === 0) {
    return (
      <Section title="Sources">
        <p className={`${CARD} p-3 text-sm text-muted`}>No sources in the database yet.</p>
      </Section>
    );
  }
  return (
    <Section title="Sources">
      {/* Phone: one card per source. */}
      <ul className="space-y-2 md:hidden">
        {rows.map((s) => {
          const state = sourceState(s, now);
          const tone = STATE_TONE[state];
          return (
            <li
              key={s.id}
              className={`${CARD} border-l-4 ${EDGE[tone]} p-3 ${state === "off" ? "opacity-60" : ""}`}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="font-medium">
                  {sourceLabel(s.id)}
                  {s.kind === "leads" ? <span className="ml-1.5 text-xs font-normal text-muted">project leads</span> : null}
                </span>
                <Pill tone={tone}>{STATE_LABEL[state]}</Pill>
              </div>
              <dl className="mt-2 grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1 text-sm">
                <dt className="text-muted">Interval</dt>
                <dd>every {intervalLabel(s.interval_minutes)}</dd>
                <dt className="text-muted">Last good run</dt>
                <dd>{lastGood(s, now)}</dd>
                <dt className="text-muted">{s.kind === "leads" ? "Posts read" : "Jobs found"}</dt>
                <dd>{s.last_count ?? "-"}</dd>
                <dt className="text-muted">Failures</dt>
                <dd className={s.fail_streak > 0 ? TEXT[tone] : ""}>
                  {s.fail_streak > 0 ? `${s.fail_streak} in a row` : "0"}
                </dd>
                <dt className="text-muted">Last error</dt>
                <dd className="break-words">{lastError(s, state, now)}</dd>
              </dl>
            </li>
          );
        })}
      </ul>

      {/* Wider screens: a table, with its own scroll if it ever gets too wide. */}
      <div className={`${CARD} hidden overflow-x-auto md:block`}>
        <table className="w-full min-w-[44rem] text-left text-sm">
          <thead className="border-b border-line text-xs text-muted">
            <tr>
              <th className="px-3 py-2 font-medium">Source</th>
              <th className="px-3 py-2 font-medium">Enabled</th>
              <th className="px-3 py-2 font-medium">Interval</th>
              <th className="px-3 py-2 font-medium">Last good run</th>
              <th className="px-3 py-2 text-right font-medium">Found</th>
              <th className="px-3 py-2 text-right font-medium">Failures</th>
              <th className="px-3 py-2 font-medium">Last error</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {rows.map((s) => {
              const state = sourceState(s, now);
              const tone = STATE_TONE[state];
              const tint = state === "bad" ? "bg-bad-bg" : state === "warn" ? "bg-warn-bg" : "";
              return (
                <tr key={s.id} className={`${tint} ${state === "off" ? "opacity-60" : ""}`}>
                  <td className={`border-l-4 ${EDGE[tone]} px-3 py-2`}>
                    <div className="font-medium">{sourceLabel(s.id)}</div>
                    {s.kind === "leads" ? <div className="text-xs text-muted">project leads</div> : null}
                    <div className="mt-0.5">
                      <Pill tone={tone}>{STATE_LABEL[state]}</Pill>
                    </div>
                  </td>
                  <td className="px-3 py-2">{s.enabled ? "On" : "Off"}</td>
                  <td className="whitespace-nowrap px-3 py-2">every {intervalLabel(s.interval_minutes)}</td>
                  <td className="px-3 py-2">
                    <div>{s.last_ok_at ? karachiTime(s.last_ok_at) : "never"}</div>
                    {s.last_ok_at ? <div className="text-xs text-muted">{ago(s.last_ok_at, now)}</div> : null}
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums">{s.last_count ?? "-"}</td>
                  <td className={`px-3 py-2 text-right tabular-nums ${s.fail_streak > 0 ? `font-medium ${TEXT[tone]}` : ""}`}>
                    {s.fail_streak}
                  </td>
                  <td className="max-w-xs break-words px-3 py-2">{lastError(s, state, now)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </Section>
  );
}

// ---- clock ----

function cronTone(status: string): Tone {
  if (status === "succeeded") return "good";
  if (status === "failed") return "bad";
  return "muted";
}

export function ClockSection({ clock, now }: { clock: ClockStatus; now: number }) {
  if (!clock) {
    return (
      <Section title="Clock">
        <p className={`${CARD} p-3 text-sm text-muted`}>Clock status not available yet.</p>
      </Section>
    );
  }
  const answers = clock.github_answers;
  const crons = clock.cron_runs;
  return (
    <Section title="Clock">
      <div className={`${CARD} p-3 text-sm`}>
        <dl className="grid grid-cols-[auto_minmax(0,1fr)] items-baseline gap-x-4 gap-y-2">
          <dt className="text-muted">GitHub token</dt>
          <dd>
            <Pill tone={clock.has_token ? "good" : "bad"}>{clock.has_token ? "Set" : "Missing"}</Pill>
            {clock.has_token ? null : (
              <span className="ml-2 text-muted">Add the github_pat secret in Supabase Vault.</span>
            )}
          </dd>
          <dt className="text-muted">Repo setting</dt>
          <dd>
            <Pill tone={clock.has_repo ? "good" : "bad"}>{clock.has_repo ? "Set" : "Missing"}</Pill>
            {clock.has_repo ? null : <span className="ml-2 text-muted">Run scripts/setup_clock.py.</span>}
          </dd>
        </dl>

        <div className="mt-4 grid gap-4 md:grid-cols-2">
          <div>
            <h3 className="mb-1 text-xs font-medium text-muted">Last answers from GitHub (204 means the run started)</h3>
            {answers.length === 0 ? (
              <p className="text-muted">Nothing yet.</p>
            ) : (
              <ul className="divide-y divide-line">
                {answers.map((a, i) => {
                  const started = a.status === 204 && !a.failed;
                  const hint = started ? null : githubHint(a.status);
                  return (
                    <li key={`${a.at}-${i}`} className="py-1.5">
                      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                        <span className="tabular-nums">{karachiTime(a.at)}</span>
                        <Pill tone={started ? "good" : "bad"}>
                          {started ? "204 started" : a.failed || a.status === null ? "no answer" : `${a.status} problem`}
                        </Pill>
                        <span className="text-xs text-muted">{ago(a.at, now)}</span>
                      </div>
                      {hint ? <p className="mt-0.5 text-xs text-bad">{hint}</p> : null}
                    </li>
                  );
                })}
              </ul>
            )}
          </div>

          <div>
            <h3 className="mb-1 text-xs font-medium text-muted">Last cron runs</h3>
            {crons.length === 0 ? (
              <p className="text-muted">Nothing yet.</p>
            ) : (
              <ul className="divide-y divide-line">
                {crons.map((c, i) => (
                  <li key={`${c.at}-${i}`} className="flex flex-wrap items-center gap-x-2 gap-y-1 py-1.5">
                    <span className="tabular-nums">{karachiTime(c.at)}</span>
                    <Pill tone={cronTone(c.status)}>{c.status}</Pill>
                    <span className="text-xs text-muted">{ago(c.at, now)}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      </div>
    </Section>
  );
}

// ---- home worker ----

/** The laptop worker that reads LinkedIn (SCOPE.md section 3). Shown once it has reported. */
export function HomeWorkerSection({ worker, now }: { worker: HomeWorker | null; now: number }) {
  if (!worker) return null;
  const view = homeWorkerView(worker, now);
  const share = view.refusedShare === null ? "-" : `${Math.round(view.refusedShare * 100)}%`;
  return (
    <Section title="Home worker (LinkedIn, from the laptop)">
      <div className={`${CARD} p-3 text-sm`}>
        <dl className="grid grid-cols-[auto_minmax(0,1fr)] items-baseline gap-x-4 gap-y-2">
          <dt className="text-muted">State</dt>
          <dd>
            <Pill tone={view.tone}>{view.state}</Pill>
          </dd>
          <dt className="text-muted">Last seen</dt>
          <dd>
            <span className="tabular-nums">{karachiTime(worker.seen_at)}</span>
            <span className="ml-2 text-xs text-muted">{ago(worker.seen_at, now)}</span>
          </dd>
          <dt className="text-muted">Last good round</dt>
          <dd>
            <span className="tabular-nums">{worker.ok_at ? karachiTime(worker.ok_at) : "none in the last day"}</span>
            {worker.ok_at ? <span className="ml-2 text-xs text-muted">{ago(worker.ok_at, now)}</span> : null}
          </dd>
          <dt className="text-muted">Last 24 hours</dt>
          <dd className="tabular-nums">
            {worker.rounds_24h} rounds · {worker.requests_24h} requests · {worker.refused_24h} refused ({share} of rounds) · {worker.written_24h} jobs saved
          </dd>
        </dl>
        <p className="mt-2 text-xs text-muted">It pauses while the laptop sleeps and carries on by itself when it wakes.</p>
      </div>
    </Section>
  );
}

// ---- recent runs ----

const RUN_GRID = "grid grid-cols-[minmax(0,1fr)_3.5rem_3.5rem_3.5rem] items-center gap-x-2 sm:grid-cols-[7.5rem_minmax(0,1fr)_4rem_4rem_4rem]";
const VISIBLE_RUNS = 12;

function RunItem({ run, now }: { run: RunRow; now: number }) {
  const totals = run.stats?.totals;
  const unfinished = !run.finished_at;
  const stuck = unfinished && now - new Date(run.started_at).getTime() > 10 * 60_000;
  const num = (v: number | undefined) => (v === undefined ? "-" : v);
  return (
    <li className={`${RUN_GRID} px-3 py-1.5 text-sm`}>
      <div className="min-w-0">
        <span className="whitespace-nowrap tabular-nums">{karachiTime(run.started_at)}</span>
        {unfinished ? (
          <span className="ml-1.5 align-middle">
            <Pill tone={stuck ? "warn" : "muted"}>{stuck ? "no result" : "running"}</Pill>
          </span>
        ) : null}
        <span className="block text-xs text-muted sm:hidden">{triggerLabel(run.trigger)}</span>
      </div>
      <span className="hidden text-muted sm:block">{triggerLabel(run.trigger)}</span>
      <span className="text-right tabular-nums">{num(totals?.sources)}</span>
      <span className={`text-right tabular-nums ${totals?.failed ? "font-medium text-warn" : ""}`}>{num(totals?.failed)}</span>
      <span className="text-right tabular-nums">{num(totals?.written)}</span>
    </li>
  );
}

export function RunsSection({ runs, now }: { runs: RunRow[]; now: number }) {
  const sorted = [...runs].sort((a, b) => b.started_at.localeCompare(a.started_at));
  const first = sorted.slice(0, VISIBLE_RUNS);
  const rest = sorted.slice(VISIBLE_RUNS);
  return (
    <Section title="Recent runs (last 3 hours)">
      {sorted.length === 0 ? (
        <p className={`${CARD} p-3 text-sm text-muted`}>No runs in the last 3 hours.</p>
      ) : (
        <div className={`${CARD} overflow-hidden`}>
          <div className={`${RUN_GRID} border-b border-line px-3 py-2 text-xs font-medium text-muted`}>
            <span>Started</span>
            <span className="hidden sm:block">Trigger</span>
            <span className="text-right">Sources</span>
            <span className="text-right">Failed</span>
            <span className="text-right">Written</span>
          </div>
          <ul className="divide-y divide-line">
            {first.map((r) => (
              <RunItem key={r.id} run={r} now={now} />
            ))}
          </ul>
          {rest.length > 0 ? (
            <details className="border-t border-line">
              <summary className="cursor-pointer px-3 py-2 text-sm text-muted hover:text-ink">
                Show {rest.length} older {rest.length === 1 ? "run" : "runs"}
              </summary>
              <ul className="divide-y divide-line border-t border-line">
                {rest.map((r) => (
                  <RunItem key={r.id} run={r} now={now} />
                ))}
              </ul>
            </details>
          ) : null}
        </div>
      )}
    </Section>
  );
}

// ---- loading and failure ----

export function HealthSkeleton() {
  const block = "animate-pulse rounded-lg bg-line/60";
  return (
    <div aria-busy="true" aria-label="Loading health data">
      <div className="mt-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
        <div className={`${block} h-20`} />
        <div className={`${block} h-20`} />
        <div className={`${block} col-span-2 h-20 lg:col-span-1`} />
        <div className={`${block} col-span-2 h-20 lg:col-span-1`} />
      </div>
      <div className="mt-6 space-y-2">
        <div className={`${block} h-5 w-24`} />
        <div className={`${block} h-24`} />
        <div className={`${block} h-24`} />
      </div>
    </div>
  );
}

export function HealthError({ message }: { message: string }) {
  return (
    <div role="alert" className="mt-4 rounded-lg border border-bad/40 bg-bad-bg px-3 py-2.5 text-sm text-bad">
      Could not read the health data. {message}
    </div>
  );
}
