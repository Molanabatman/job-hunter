"use client";

import { useId, useState } from "react";
import type { LeadDraft } from "@/lib/data";

// The first-message draft on a lead card (SCOPE.md section 5). The owner picks one of the two
// first lines, copies the message, rewrites the opening and sends it by hand. Nothing here
// sends anything. Draft text is model output from a public post: rendered as text only.

const BUTTON = "inline-flex min-h-11 items-center justify-center whitespace-nowrap rounded-lg px-4 text-sm font-medium";

/** Where a part of the draft came from, in plain words. */
export function sourceLabel(source: string): string {
  if (source === "post") return "From the post";
  const m = /^project:([a-z0-9_-]+)(:price)?$/.exec(source);
  if (m) return m[2] ? `Price from projects file: ${m[1]}` : `Projects file: ${m[1]}`;
  return "Unknown source";
}

/** The message as the owner copies it: one first line (after the "I saw your post" line of an
 * outside contact), then each part as its own paragraph. */
export function draftMessage(draft: LeadDraft, choice: number): string {
  const chosen = draft.first_lines[choice] ?? draft.first_lines[0] ?? "";
  const first = draft.seen_line ? `${draft.seen_line} ${chosen}` : chosen;
  return [first, ...draft.parts.map((p) => p.text)].join("\n\n");
}

export function DraftBox({ draft, title }: { draft: LeadDraft; title: string }) {
  const [choice, setChoice] = useState(0);
  const [copied, setCopied] = useState<"idle" | "done" | "subject" | "failed">("idle");
  const group = useId();

  async function copy(text: string, done: "done" | "subject") {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(done);
    } catch {
      setCopied("failed");
    }
  }

  return (
    <section className="flex flex-col gap-2 rounded-lg border border-line p-3" aria-label={`Draft for ${title}`}>
      <h3 className="text-sm font-semibold">Draft message</h3>
      {draft.subject ? (
        <p className="break-words text-sm">
          <span className="font-medium">Subject:</span> {draft.subject}
        </p>
      ) : null}
      {draft.seen_line ? (
        <p className="break-words text-sm">
          {draft.seen_line}
          <span className="ml-1.5 inline-block rounded bg-line/60 px-1.5 py-0.5 align-middle text-[11px] text-muted">
            Opens the message
          </span>
        </p>
      ) : null}
      <fieldset className="flex flex-col gap-1.5">
        <legend className="mb-1 text-xs text-muted">Pick a first line, then rewrite it in your own words.</legend>
        {draft.first_lines.slice(0, 2).map((line, i) => (
          <label key={i} className="flex cursor-pointer items-start gap-2 rounded-md p-1 text-sm hover:bg-line/40">
            <input
              type="radio"
              name={group}
              className="mt-1 size-4 shrink-0"
              checked={choice === i}
              onChange={() => {
                setChoice(i);
                setCopied("idle");
              }}
            />
            <span className="break-words">{line}</span>
          </label>
        ))}
      </fieldset>
      <ul className="flex flex-col gap-2">
        {draft.parts.map((part, i) => (
          <li key={i} className="break-words text-sm">
            <span className="whitespace-pre-wrap">{part.text}</span>
            <span className="ml-1.5 inline-block rounded bg-line/60 px-1.5 py-0.5 align-middle text-[11px] text-muted">
              {sourceLabel(part.source)}
            </span>
          </li>
        ))}
      </ul>
      {draft.no_link ? (
        <p className="text-xs text-muted">
          No project link: this site bans links and contact details before you are hired. Share the link after.
        </p>
      ) : null}
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" onClick={() => copy(draftMessage(draft, choice), "done")}
          className={`${BUTTON} bg-accent text-accent-ink hover:opacity-90`}>
          Copy message<span className="sr-only">: {title}</span>
        </button>
        {draft.subject ? (
          <button type="button" onClick={() => copy(draft.subject ?? "", "subject")}
            className={`${BUTTON} border border-line bg-card text-ink hover:bg-line/60`}>
            Copy subject<span className="sr-only">: {title}</span>
          </button>
        ) : null}
        <span className="text-xs text-muted" aria-live="polite">
          {copied === "done" ? "Copied. Edit it before you send."
            : copied === "subject" ? "Subject copied."
            : copied === "failed" ? "Could not copy: select the text and copy it." : `${draft.words} words`}
        </span>
      </div>
    </section>
  );
}
