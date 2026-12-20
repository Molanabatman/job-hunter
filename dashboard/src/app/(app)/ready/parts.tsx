import Link from "next/link";
import type { ReactNode } from "react";
import { TRACK_LABELS, type DraftWithJob, type ProblemDraft } from "@/lib/data";
import { jobTypeLabel } from "@/lib/job-types";
import { ago, sourceLabel } from "@/lib/format";
import type { SendMode } from "@/lib/send";
import { StatusButton } from "@/components/status-button";
import { retryDraftAction, skipDraftAction } from "@/app/actions";
import { DraftActions } from "./draft-actions";
import { BUTTON_SECONDARY, SECTION_LABEL } from "./styles";

// Presentational pieces of the Ready to send page. Server components: the only
// client code is the buttons in draft-actions.tsx.

// ---- the top of the page ----

export function SendCounter({ counter }: { counter: { sent: number; cap: number } | null }) {
  return (
    <p className="text-sm">
      <span className="text-muted">Sent today:</span>{" "}
      <span className="font-semibold tabular-nums">{counter ? `${counter.sent} of ${counter.cap}` : "unknown"}</span>
    </p>
  );
}

export function ModeBanner({ mode }: { mode: SendMode }) {
  const live = mode === "live";
  return (
    <p
      className={`rounded-lg border px-3 py-2.5 text-sm ${
        live ? "border-line bg-card text-ink" : "border-warn/40 bg-warn-bg text-warn"
      }`}
    >
      {live
        ? "Live: emails go to the recipients."
        : "Test mode: every email goes to your own inbox, with the real recipient in the subject."}
    </p>
  );
}

/** `known` is false when the setting could not be read: say so rather than stay silent. */
export function PauseNote({ paused, known }: { paused: boolean; known: boolean }) {
  if (!known) {
    return (
      <p role="alert" className="rounded-lg border border-warn/40 bg-warn-bg px-3 py-2.5 text-sm text-warn">
        Could not check whether sending is paused.
      </p>
    );
  }
  if (!paused) return null;
  return (
    <p role="alert" className="rounded-lg border border-bad/40 bg-bad-bg px-3 py-2.5 text-sm text-bad">
      <strong className="font-semibold">Sending is paused.</strong> Send is refused until you turn it back on in{" "}
      <Link href="/settings" className="font-medium underline underline-offset-2">
        Settings
      </Link>
      .
    </p>
  );
}

export function StatusSkeleton() {
  return <div aria-hidden className="h-24 rounded-xl bg-line/70 motion-safe:animate-pulse" />;
}

// ---- failed and unfinished sends ----

function ProblemFrame({ tone, draft, children }: { tone: "bad" | "warn"; draft: ProblemDraft; children: ReactNode }) {
  return (
    <article
      aria-label={`Send problem: ${draft.job?.title ?? "job no longer listed"}`}
      className={`flex flex-col gap-2 rounded-xl border p-4 ${
        tone === "bad" ? "border-bad/40 bg-bad-bg" : "border-warn/40 bg-warn-bg"
      }`}
    >
      <div className="min-w-0">
        <h3 className="break-words text-base font-semibold leading-snug text-ink">
          {draft.job?.title ?? "Job no longer listed"}
        </h3>
        <p className="mt-0.5 break-words text-sm text-muted">
          {draft.job?.company ?? <span className="italic">Company not named</span>}
          {" · "}
          <span className="break-all">{draft.to_email}</span>
        </p>
      </div>
      {children}
    </article>
  );
}

export function ProblemList({ drafts }: { drafts: ProblemDraft[] }) {
  if (drafts.length === 0) return null;
  return (
    <section aria-label="Needs attention" className="flex flex-col gap-2">
      <h2 className={SECTION_LABEL}>Needs attention</h2>
      {drafts.map((draft) =>
        draft.state === "failed" ? (
          <ProblemFrame key={draft.id} tone="bad" draft={draft}>
            <p className="break-words text-sm text-bad">{draft.error ?? "The send failed."}</p>
            <div className="flex gap-2 sm:justify-start [&>*]:flex-1 sm:[&>*]:min-w-24 sm:[&>*]:flex-none">
              <form action={retryDraftAction}>
                <input type="hidden" name="id" value={draft.id} />
                <StatusButton className={`${BUTTON_SECONDARY} w-full`}>
                  Retry
                  <span className="sr-only">: {draft.job?.title ?? "this draft"}</span>
                </StatusButton>
              </form>
              <form action={skipDraftAction}>
                <input type="hidden" name="id" value={draft.id} />
                <StatusButton className={`${BUTTON_SECONDARY} w-full`}>
                  Skip
                  <span className="sr-only">: {draft.job?.title ?? "this draft"}</span>
                </StatusButton>
              </form>
            </div>
          </ProblemFrame>
        ) : (
          <ProblemFrame key={draft.id} tone="warn" draft={draft}>
            <p className="text-sm text-warn">This send did not finish. Check your Gmail Sent folder.</p>
          </ProblemFrame>
        ),
      )}
    </section>
  );
}

// ---- one draft ----

/** Only web links become links: scraped data must never produce a javascript: or data: href. */
function webUrl(value: string | null): string | null {
  if (!value) return null;
  try {
    const url = new URL(value);
    return url.protocol === "https:" || url.protocol === "http:" ? url.href : null;
  } catch {
    return null;
  }
}

/** "Karachi, Pakistan" becomes "Karachi". */
function city(location: string | null): string | null {
  const first = location?.split(",")[0]?.trim();
  return first ? first : null;
}

type Tone = "neutral" | "strong" | "accent" | "warn" | "bad";

const TONES: Record<Tone, string> = {
  neutral: "border border-line text-muted",
  strong: "bg-line/60 text-ink",
  accent: "bg-accent/10 text-accent",
  warn: "bg-warn-bg text-warn",
  bad: "bg-bad-bg text-bad",
};

function Badge({ tone, children }: { tone: Tone; children: ReactNode }) {
  return <li className={`rounded-md px-2 py-0.5 text-xs font-medium ${TONES[tone]}`}>{children}</li>;
}

// Job types whose drafts use wording written for a job application.
const LOOSE_TYPES = new Set(["gig", "part_time", "internship"]);

/** The post text, short enough to scan: the first part shows, the rest opens with "Show more". */
const PREVIEW_CHARS = 700;

function splitPost(raw: string): { start: string; rest: string } {
  const text = raw.replace(/\r\n?/g, "\n").replace(/\n{3,}/g, "\n\n").trim();
  // Do not hide a few lines behind a button.
  if (text.length <= PREVIEW_CHARS + 250) return { start: text, rest: "" };
  const head = text.slice(0, PREVIEW_CHARS);
  const cut = Math.max(head.lastIndexOf("\n"), head.lastIndexOf(" "));
  const at = cut > PREVIEW_CHARS * 0.6 ? cut : PREVIEW_CHARS;
  return { start: text.slice(0, at).trimEnd(), rest: text.slice(at).trimStart() };
}

function PostText({ text }: { text: string | null }) {
  if (!text || !text.trim()) return <p className="text-sm italic text-muted">No post text was saved.</p>;
  const { start, rest } = splitPost(text);
  return (
    <div className="text-sm leading-relaxed">
      <p className="whitespace-pre-wrap break-words">{start}</p>
      {rest ? (
        <details className="group mt-1">
          <summary className="cursor-pointer list-none text-muted hover:text-ink [&::-webkit-details-marker]:hidden">
            <span className="underline underline-offset-2 group-open:hidden">Show more</span>
            <span className="hidden underline underline-offset-2 group-open:inline">Show less</span>
          </summary>
          <p className="mt-1 whitespace-pre-wrap break-words">{rest}</p>
        </details>
      ) : null}
    </div>
  );
}

function EmailPane({ draft }: { draft: DraftWithJob }) {
  const { job } = draft;
  const type = jobTypeLabel(job.employment_type) ?? job.employment_type;
  const loose = job.employment_type !== null && LOOSE_TYPES.has(job.employment_type);

  return (
    <section aria-label="The email" className="flex min-w-0 flex-col gap-3">
      <h3 className={SECTION_LABEL}>Email</h3>

      <ul className="flex flex-wrap gap-1.5" aria-label="Draft tags">
        <Badge tone={loose ? "warn" : "neutral"}>{type ? `Job type: ${type}` : "Job type not set"}</Badge>
        {draft.edited ? <Badge tone="accent">Edited</Badge> : null}
        {draft.stale ? <Badge tone="warn">Stale</Badge> : null}
      </ul>
      {loose ? (
        <p className="text-sm text-warn">
          {type} post: the draft uses job-application wording, so check that it reads right.
        </p>
      ) : null}

      <div className="min-w-0 text-sm">
        <p className="break-words">
          <span className="text-muted">To:</span>{" "}
          {draft.to_name ? `${draft.to_name} <${draft.to_email}>` : draft.to_email}
        </p>
        <p className="mt-1 break-words">
          <span className="text-muted">Subject:</span> <span className="font-semibold">{draft.subject}</span>
        </p>
      </div>

      {draft.application_evidence ? (
        <div className="border-l-2 border-line pl-3 text-sm">
          <p className="font-medium">Application instructions from the post</p>
          <blockquote className="mt-1 whitespace-pre-wrap break-words text-muted">{draft.application_evidence}</blockquote>
        </div>
      ) : null}
      <div className="whitespace-pre-wrap break-words rounded-lg bg-page p-3 text-sm leading-relaxed">{draft.body}</div>

      <p className="break-words text-sm">
        <span className="text-muted">Attached:</span> <span className="font-mono text-xs">{draft.cv_file}</span>
      </p>
      <p className="text-xs text-muted">Drafted {ago(draft.created_at)}</p>
    </section>
  );
}

function PostPane({ job }: { job: DraftWithJob["job"] }) {
  const boardUrl = webUrl(job.url);

  // Where the job is: tier 1 shows the place, tier 2 the region limit, tiers 3 and 4 the city (SPEC.md section 4, Ranking).
  const place = job.tier === 1 ? (job.location ?? "Remote") : null;
  const pakistanCity = job.tier >= 3 ? city(job.location) : null;
  const region = job.tier === 2 ? `Remote: ${job.region_note ?? "limited to a region"}` : null;
  const track = job.track ? TRACK_LABELS[job.track] : undefined;
  const posted = job.posted_at ? `posted ${ago(job.posted_at)}` : `first seen ${ago(job.first_seen_at)}`;

  return (
    <section
      aria-label="The original post"
      className="flex min-w-0 flex-col gap-3 border-t border-line pt-4 lg:border-l lg:border-t-0 lg:pl-6 lg:pt-0"
    >
      <h3 className={SECTION_LABEL}>Original post</h3>

      <div className="min-w-0">
        <p className="break-words text-base font-semibold leading-snug">{job.title}</p>
        <p className="mt-0.5 break-words text-sm text-muted">
          {job.company ?? <span className="italic">Company not named</span>}
          {place ? <> · {place}</> : null}
        </p>
      </div>

      <ul className="flex flex-wrap gap-1.5 empty:hidden" aria-label="Post tags">
        {region ? <Badge tone="warn">{region}</Badge> : null}
        {pakistanCity ? <Badge tone="strong">{pakistanCity}</Badge> : null}
        {track ? <Badge tone="accent">{track}</Badge> : null}
        {job.tags.includes("citizenship") ? <Badge tone="bad">Citizenship required</Badge> : null}
      </ul>

      <PostText text={job.description} />

      <p className="text-xs text-muted">
        {posted} · via{" "}
        {boardUrl ? (
          <a
            href={boardUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="font-medium text-ink underline decoration-line underline-offset-2 hover:decoration-ink"
          >
            {sourceLabel(job.source)}
          </a>
        ) : (
          <span className="font-medium text-ink">{sourceLabel(job.source)}</span>
        )}
      </p>
    </section>
  );
}

export function DraftCard({ draft, cvFiles }: { draft: DraftWithJob; cvFiles: string[] }) {
  return (
    <article aria-label={`Draft: ${draft.job.title}`} className="flex flex-col gap-4 rounded-xl border border-line bg-card p-4">
      {/* The email first, so on a phone it comes before the post. Side by side from lg. */}
      <div className="grid gap-4 lg:grid-cols-2 lg:gap-6">
        <EmailPane draft={draft} />
        <PostPane job={draft.job} />
      </div>
      <DraftActions
        id={draft.id}
        title={draft.job.title}
        toEmail={draft.to_email}
        subject={draft.subject}
        body={draft.body}
        cvFile={draft.cv_file}
        cvFiles={cvFiles}
      />
    </article>
  );
}
