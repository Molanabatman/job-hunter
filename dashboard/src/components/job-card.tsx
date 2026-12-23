import type { ReactNode } from "react";
import { setStatusAction } from "@/app/actions";
import { TRACK_LABELS, type Job, type JobStatus } from "@/lib/data";
import { ago, sourceLabel } from "@/lib/format";
import { jobTypeLabel } from "@/lib/job-types";
import { StatusButton } from "./status-button";

// One job, phone-first (SPEC.md section 4 Ranking tags, section 6 Apply by hand).
// A server component: the only client piece is the submit button's pending state.
// `actions` picks the status buttons, so Apply by hand shows Applied and Skip
// while the Tracker shows Replied or Back to new.

/** The status moves a card can offer. Each one is allowed by setJobStatus in src/lib/data.ts. */
export type CardAction = "applied" | "skipped" | "replied" | "new";

const ACTION_LABELS: Record<CardAction, string> = {
  applied: "Applied",
  skipped: "Skip",
  replied: "Replied",
  new: "Back to new",
};

const STATUS_WORDS: Record<JobStatus, string> = {
  new: "New",
  sent: "Sent",
  applied: "Applied",
  skipped: "Skipped",
  replied: "Replied",
};

const BUTTON = "inline-flex min-h-11 w-full items-center justify-center whitespace-nowrap rounded-lg px-3 text-sm font-medium";
const BUTTON_PRIMARY = `${BUTTON} bg-accent text-accent-ink hover:opacity-90`;
const BUTTON_SECONDARY = `${BUTTON} border border-line bg-card text-ink hover:bg-line/60`;

/** Only web links become links: scraped data must never produce a javascript: or data: href. */
export function webUrl(value: string | null): string | null {
  if (!value) return null;
  try {
    const url = new URL(value);
    return url.protocol === "https:" || url.protocol === "http:" ? url.href : null;
  } catch {
    return null;
  }
}

function yearsText(years: number): string {
  if (years <= 0) return "No years asked";
  return `${years}+ ${years === 1 ? "year" : "years"}`;
}

/** "Karachi, Pakistan" becomes "Karachi". */
function city(location: string | null): string | null {
  const first = location?.split(",")[0]?.trim();
  return first ? first : null;
}

type Tone = "neutral" | "strong" | "accent" | "good" | "warn" | "bad";

const TONES: Record<Tone, string> = {
  neutral: "border border-line text-muted",
  strong: "bg-line/60 text-ink",
  accent: "bg-accent/10 text-accent",
  good: "bg-good-bg text-good",
  warn: "bg-warn-bg text-warn",
  bad: "bg-bad-bg text-bad",
};

function Badge({ tone, className = "", children }: { tone: Tone; className?: string; children: ReactNode }) {
  return <li className={`rounded-md px-2 py-0.5 text-xs font-medium ${TONES[tone]} ${className}`}>{children}</li>;
}

/** The fit score's colour: 70 and up good, 40 to 69 neutral, below 40 a warning. */
function fitTone(fit: number): Tone {
  return fit >= 70 ? "good" : fit >= 40 ? "neutral" : "warn";
}

/** A skill list as stored (null for a job no model has read): text items only, blanks and repeats left out. */
function skillList(value: string[] | null | undefined): string[] {
  if (!Array.isArray(value)) return [];
  const seen = new Set<string>();
  const out: string[] = [];
  for (const item of value) {
    if (typeof item !== "string") continue;
    const name = item.trim();
    if (!name || seen.has(name.toLowerCase())) continue;
    seen.add(name.toLowerCase());
    out.push(name);
  }
  return out;
}

/** "Python, FastAPI, Docker", cut after `max` names: "... +3 more". */
function namesText(names: string[], max: number): string {
  const extra = names.length - max;
  return names.slice(0, max).join(", ") + (extra > 0 ? ` +${extra} more` : "");
}

export function JobCard({
  job,
  actions,
}: {
  job: Job;
  /** Status buttons to show, left to right, after Open. */
  actions: CardAction[];
}) {
  const applicationUrl = job.source === "himalayas" ? null : webUrl(job.apply_url);
  const boardUrl = webUrl(job.url);
  const openUrl = applicationUrl ?? boardUrl;
  const source = sourceLabel(job.source);

  const pakistan = job.country === "PK" || job.tags.includes("pakistan");
  const place = job.location ?? (job.is_remote ? "Remote" : null);
  const pakistanCity = pakistan && !job.is_remote ? city(job.location) : null;
  const region = job.is_remote && job.remote_scope === "region"
    ? `Remote: ${job.region_note ?? "limited to a region"}` : null;
  // The collector's pk_open tag: the region or the post takes Pakistan in, so the region is no problem here.
  const pkOpen = job.is_remote && job.tags.includes("pk_open");
  const unclear = job.tags.includes("work_arrangement_unclear") ||
    (job.is_remote && !pakistan && !pkOpen && (!job.remote_scope || job.remote_scope === "unclear"));

  const type = jobTypeLabel(job.employment_type);
  const track = job.track ? TRACK_LABELS[job.track] : undefined;

  // What the AI step read (migration 13); all empty for a job no model has read.
  const fit = typeof job.fit === "number" && Number.isFinite(job.fit) ? Math.round(job.fit) : null;
  const salary = typeof job.salary === "string" && job.salary.trim() ? job.salary.trim() : null;
  const stack = skillList(job.skills);
  const missing = skillList(job.fit_missing);

  const posted = job.posted_at
    ? `${job.source === "himalayas" ? "updated" : "posted"} ${ago(job.posted_at)}`
    : `first seen ${ago(job.first_seen_at)}`;
  const moved = job.status !== "new" && job.status_at ? `${STATUS_WORDS[job.status]} ${ago(job.status_at)}` : null;

  return (
    <article className="flex flex-col gap-2.5 rounded-xl border border-line bg-card p-4">
      <div className="min-w-0">
        <h2 className="break-words text-base font-semibold leading-snug">{job.title}</h2>
        <p className="mt-0.5 break-words text-sm text-muted">
          {job.company ?? <span className="italic">Company not named</span>}
          {place && !pakistanCity ? <> · {place}</> : null}
        </p>
      </div>

      <ul className="flex flex-wrap gap-1.5" aria-label="Tags">
        {fit !== null ? <Badge tone={fitTone(fit)}>Fit {fit}%</Badge> : null}
        {/* The pay as the post words it, which can be long: it wraps inside the card. */}
        {salary ? <Badge tone="strong" className="max-w-full break-words">{salary}</Badge> : null}
        {pkOpen ? <Badge tone="good">Open to Pakistan</Badge> : null}
        {region ? <Badge tone={pkOpen ? "neutral" : "warn"}>{region}</Badge> : null}
        {unclear ? <Badge tone="warn">Eligibility unclear</Badge> : null}
        {pakistanCity ? <Badge tone="strong">{pakistanCity}</Badge> : null}
        {type ? <Badge tone="neutral">{type}</Badge> : null}
        {job.min_years !== null ? <Badge tone="neutral">{yearsText(job.min_years)}</Badge> : null}
        {track ? <Badge tone="accent">{track}</Badge> : null}
        {job.tags.includes("citizenship") ? <Badge tone="bad">Citizenship required</Badge> : null}
        {job.tags.includes("unclassified") ? <Badge tone="neutral">Unclassified</Badge> : null}
        {/* The home worker saved it from LinkedIn's search card: the post itself was not read. */}
        {job.tags.includes("card_only") ? <Badge tone="neutral">No post text</Badge> : null}
        {job.kind === "email" ? <Badge tone="neutral">By email</Badge> : null}
      </ul>

      {stack.length > 0 || missing.length > 0 ? (
        <div className="-mt-1 flex flex-col gap-0.5 text-xs text-muted">
          {stack.length > 0 ? <p className="break-words">Stack: {namesText(stack, 8)}</p> : null}
          {missing.length > 0 ? <p className="break-words">Missing: {namesText(missing, 6)}</p> : null}
        </div>
      ) : null}

      <div className="mt-1 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <p className="min-w-0 text-xs text-muted">
          {moved ? <>{moved} · </> : null}
          {posted} · via{" "}
          {boardUrl ? (
            <a
              href={boardUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="font-medium text-ink underline decoration-line underline-offset-2 hover:decoration-ink"
            >
              {source}
            </a>
          ) : (
            <span className="font-medium text-ink">{source}</span>
          )}
        </p>

        <div className="flex gap-2 sm:shrink-0 [&>*]:flex-1 sm:[&>*]:w-auto sm:[&>*]:min-w-24 sm:[&>*]:flex-none">
          {openUrl ? (
            <a href={openUrl} target="_blank" rel="noopener noreferrer" className={BUTTON_PRIMARY}>
              {applicationUrl ? "Open application" : "Open posting"}<span className="sr-only">: {job.title}</span>
            </a>
          ) : (
            <span className={`${BUTTON} border border-dashed border-line text-muted`}>No link</span>
          )}
          {actions.map((action) => (
            <form key={action} action={setStatusAction}>
              <input type="hidden" name="id" value={job.id} />
              <input type="hidden" name="status" value={action} />
              <StatusButton className={BUTTON_SECONDARY}>
                {ACTION_LABELS[action]}
                <span className="sr-only">: {job.title}</span>
              </StatusButton>
            </form>
          ))}
        </div>
      </div>
    </article>
  );
}
