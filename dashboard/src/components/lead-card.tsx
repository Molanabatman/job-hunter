import type { ReactNode } from "react";
import { leadActionAction } from "@/app/actions";
import {
  OUTSIDE_CONTACTS_DAILY, ROUTE_LABELS, WORK_KIND_LABELS, type Brief, type Lead, type LeadAction, type LeadStatus,
} from "@/lib/data";
import { ago } from "@/lib/format";
import { DraftBox } from "./draft-box";
import { webUrl } from "./job-card";
import { StatusButton } from "./status-button";

// One project lead, phone-first. A server component: the only client piece is the
// submit button's pending state. Lead text comes from public posts and is untrusted:
// it is rendered as text only, and every link goes through webUrl.

const ACTION_LABELS: Record<LeadAction, string> = {
  replied: "Replied",
  skipped: "Skip",
  won: "Won",
  lost: "Lost",
  answered: "They answered",
  reopen: "Back to new",
};

const BUTTON = "inline-flex min-h-11 w-full items-center justify-center whitespace-nowrap rounded-lg px-3 text-sm font-medium";
const BUTTON_PRIMARY = `${BUTTON} bg-accent text-accent-ink hover:opacity-90`;
const BUTTON_SECONDARY = `${BUTTON} border border-line bg-card text-ink hover:bg-line/60`;
const LINK = "font-medium text-ink underline decoration-line underline-offset-2 hover:decoration-ink";

type Tone = "neutral" | "strong" | "accent" | "warn" | "good" | "muted";

const TONES: Record<Tone, string> = {
  neutral: "border border-line text-muted",
  strong: "bg-line/60 text-ink",
  accent: "bg-accent/10 text-accent",
  warn: "bg-warn-bg text-warn",
  good: "bg-accent/10 text-accent",
  muted: "border border-dashed border-line text-muted",
};

function Badge({ tone, children }: { tone: Tone; children: ReactNode }) {
  return <li className={`rounded-md px-2 py-0.5 text-xs font-medium ${TONES[tone]}`}>{children}</li>;
}

function scoreTone(score: number): Tone {
  if (score >= 70) return "accent";
  if (score >= 50) return "neutral";
  return "muted";
}

function repliesText(replies: number, source: string): string {
  const [one, many] = source === "upwork" ? ["applicant", "applicants"] : ["reply", "replies"];
  if (replies <= 0) return `No ${many} yet`;
  return replies === 1 ? `1 ${one}` : `${replies} ${many}`;
}

function budgetText(lead: Lead): string {
  if (lead.budget_text === null) return "No budget stated";
  return lead.budget_type ? `${lead.budget_text} (${lead.budget_type})` : lead.budget_text;
}

function hostName(href: string): string {
  try {
    return new URL(href).hostname.replace(/^www\./, "");
  } catch {
    return href;
  }
}

const STOPPED: Record<NonNullable<Brief["stopped"]>, string> = {
  robots: "The site's robots.txt does not allow reading it.",
  not_allowed: "The site's address is not one the brief may read.",
  unreadable: "The site could not be read in time.",
  unreachable: "The site did not answer.",
  other_business: "The site found does not show this business's name, so it was not used.",
};

/** The Upwork lane's outside contact (SCOPE.md section 4): where the route came from and the
 * day's count. The database enforces the limits. */
function OutsideContact({ lead, today }: { lead: Lead; today: number }) {
  // The route itself shows under "Reply by"; this line says where it was found.
  const href = webUrl(lead.route_detail) ?? webUrl(lead.business_url);
  const sameRequest = lead.lane_result === "same_request";
  return (
    <div className="flex flex-col gap-1 rounded-md bg-warn-bg px-2 py-1.5 text-sm text-warn">
      <p className="break-words">
        <span className="font-medium">Outside contact:</span>{" "}
        {sameRequest ? "the same request is posted openly at " : "the public contact route on the business's own site: "}
        {href ? (
          <a href={href} target="_blank" rel="noopener noreferrer" className={LINK}>
            {hostName(href)}
          </a>
        ) : (
          <span className="font-medium">{lead.business_name ?? "not recorded"}</span>
        )}
        {sameRequest ? ". Check it is the same client before you write." : "."}
      </p>
      <p>
        Read your own notes on this lane before you write. One short
        message, no follow-up unless they answer. Today: {today} of {OUTSIDE_CONTACTS_DAILY}.
      </p>
    </div>
  );
}

/** The business brief: what the business's own site shows. Every line links its page. */
function BriefBox({ brief, name }: { brief: Brief; name: string | null }) {
  const lines = brief.lines.filter((l) => l.text);
  return (
    <details className="text-sm">
      <summary className="min-h-8 cursor-pointer text-muted">
        Business brief: {name ? `${name} (${brief.host})` : brief.host}
      </summary>
      <div className="mt-1 flex flex-col gap-1 rounded-lg bg-line/30 p-3">
        {brief.stopped ? <p className="text-muted">{STOPPED[brief.stopped] ?? "The site was not read."}</p> : null}
        {!brief.stopped && lines.length === 0 ? <p className="text-muted">Nothing useful on the site&apos;s pages.</p> : null}
        {lines.length > 0 ? (
          <ul className="flex flex-col gap-1">
            {lines.map((line, i) => {
              const href = webUrl(line.url);
              return (
                <li key={i} className="break-words">
                  <span className="font-medium">{line.label}:</span> {line.text}
                  {href ? (
                    <>
                      {" "}
                      <a href={href} target="_blank" rel="noopener noreferrer" className={`text-xs ${LINK}`}>
                        source<span className="sr-only">: {line.label}</span>
                      </a>
                    </>
                  ) : null}
                </li>
              );
            })}
          </ul>
        ) : null}
        <p className="text-xs text-muted">Read {ago(brief.read_at)}. Only the business&apos;s public pages.</p>
      </div>
    </details>
  );
}

/** The buttons each tab offers, left to right, after "Open post". */
function actionsFor(status: LeadStatus, answered: boolean): LeadAction[] {
  switch (status) {
    case "new":
      return ["replied", "skipped"];
    case "replied":
      return answered ? ["won", "lost", "reopen"] : ["answered", "won", "lost", "reopen"];
    default:
      return ["reopen"];
  }
}

export function LeadCard({ lead, outsideToday = 0 }: { lead: Lead; outsideToday?: number }) {
  const postUrl = webUrl(lead.url);
  const formUrl = webUrl(lead.route_detail);
  const otherUrls = lead.other_urls
    .map((u) => webUrl(u))
    .filter((u): u is string => u !== null);
  const outside = lead.route === "outside_contact";
  const limitReached = outside && lead.status === "new" && outsideToday >= OUTSIDE_CONTACTS_DAILY;
  const actions = actionsFor(lead.status, lead.answered_at !== null).filter((a) => !(limitReached && a === "replied"));
  const kind = WORK_KIND_LABELS[lead.work_kind] ?? "Software";
  const routeLabel = ROUTE_LABELS[lead.route] ?? lead.route;

  return (
    <article className="flex flex-col gap-2.5 rounded-xl border border-line bg-card p-4">
      <div className="min-w-0">
        <h2 className="break-words text-base font-semibold leading-snug">
          {postUrl ? (
            <a href={postUrl} target="_blank" rel="noopener noreferrer" className="hover:underline">
              {lead.title}
            </a>
          ) : (
            lead.title
          )}
        </h2>
        <p className="mt-0.5 break-words text-sm text-muted">
          {lead.place} · {ago(lead.posted_at)} · {kind}
          {lead.replies !== null ? <> · {repliesText(lead.replies, lead.source)}</> : null}
        </p>
      </div>

      <ul className="flex flex-wrap gap-1.5" aria-label="Tags">
        <Badge tone={scoreTone(lead.score)}>Score {lead.score}</Badge>
        {lead.alerted_at ? <Badge tone="neutral">Alerted</Badge> : null}
        {lead.answered_at ? <Badge tone="good">They answered</Badge> : null}
        {lead.flags.includes("vague") ? <Badge tone="warn">Vague</Badge> : null}
        {lead.flags.includes("copy_paste") ? <Badge tone="warn">Looks copy-pasted</Badge> : null}
        {lead.location_limit ? <Badge tone="warn">Limit: {lead.location_limit}</Badge> : null}
      </ul>

      <p className="break-words text-sm">
        <span className="font-medium">{budgetText(lead)}</span>
        {lead.deadline_text ? <span className="text-muted"> · {lead.deadline_text}</span> : null}
      </p>

      {lead.summary ? <p className="break-words text-sm text-muted">{lead.summary}</p> : null}

      {outside && lead.status === "new" ? <OutsideContact lead={lead} today={outsideToday} /> : null}
      {limitReached ? (
        <p className="text-sm text-muted">The daily limit of {OUTSIDE_CONTACTS_DAILY} outside contacts is reached. Leave this one for tomorrow.</p>
      ) : null}

      <p className={`break-words text-sm ${lead.route === "bid_only" ? "rounded-md bg-warn-bg px-2 py-1 text-warn" : ""}`}>
        <span className="font-medium">Reply by: {routeLabel}</span>
        {lead.route === "bid_only" && lead.source === "upwork" ? (
          <span> · no open route found{lead.lane_result === "business_contacted" ? " (you already contacted this business)" : ""}</span>
        ) : null}
        {lead.route_detail ? (
          <>
            {" · "}
            {formUrl ? (
              <a href={formUrl} target="_blank" rel="noopener noreferrer" className={LINK}>
                {outside ? (lead.lane_result === "same_request" ? "Open that post" : "Open the contact page") : "Open the form"}
              </a>
            ) : (
              <span className="select-text">{lead.route_detail}</span>
            )}
          </>
        ) : null}
      </p>

      {lead.reply_instruction ? (
        <p className="break-words rounded-md bg-warn-bg px-2 py-1 text-sm text-warn">
          <span className="font-medium">The post asks:</span> &ldquo;{lead.reply_instruction}&rdquo;. The draft ignores
          it: add it yourself if you reply.
        </p>
      ) : null}

      {otherUrls.length > 0 ? (
        <p className="break-words text-xs text-muted">
          Also posted at:{" "}
          {otherUrls.map((href, i) => (
            <span key={href}>
              {i > 0 ? ", " : null}
              <a href={href} target="_blank" rel="noopener noreferrer" className={LINK}>
                {hostName(href)}
              </a>
            </span>
          ))}
        </p>
      ) : null}

      {lead.brief ? <BriefBox brief={lead.brief} name={lead.business_name} /> : null}

      {lead.draft && lead.status === "new" ? <DraftBox draft={lead.draft} title={lead.title} /> : null}

      <details className="text-sm">
        <summary className="min-h-8 cursor-pointer text-muted">Full post</summary>
        <div className="mt-1 max-h-72 overflow-y-auto whitespace-pre-wrap break-words rounded-lg bg-line/30 p-3 text-sm">
          {lead.body}
        </div>
      </details>

      <div className="mt-1 grid grid-cols-2 gap-2 sm:grid-cols-4">
        {postUrl ? (
          <a href={postUrl} target="_blank" rel="noopener noreferrer" className={BUTTON_SECONDARY}>
            Open post<span className="sr-only">: {lead.title}</span>
          </a>
        ) : (
          <span className={`${BUTTON} border border-dashed border-line text-muted`}>No link</span>
        )}
        {actions.map((action, i) => (
          <form key={action} action={leadActionAction}>
            <input type="hidden" name="id" value={lead.id} />
            <input type="hidden" name="action" value={action} />
            <StatusButton className={lead.status === "new" && i === 0 ? BUTTON_PRIMARY : BUTTON_SECONDARY}>
              {ACTION_LABELS[action]}
              <span className="sr-only">: {lead.title}</span>
            </StatusButton>
          </form>
        ))}
      </div>
    </article>
  );
}
