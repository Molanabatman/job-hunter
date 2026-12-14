import type { ReactNode } from "react";
import type { BlockKind, BlockRow } from "@/lib/data";
import { RemoveBlockForm } from "./forms";

// Presentational pieces of the Settings page. Server components with no state;
// the forms themselves live in forms.tsx. Colours come from the tokens in globals.css.

const CARD = "rounded-lg border border-line bg-card";

export function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="mt-6">
      <h2 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted">{title}</h2>
      {children}
    </section>
  );
}

/** A card whose children are separated by lines. Each child is one setting. */
export function Card({ children }: { children: ReactNode }) {
  return <div className={`${CARD} divide-y divide-line`}>{children}</div>;
}

export function Row({ children }: { children: ReactNode }) {
  return <div className="p-3">{children}</div>;
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className={`${CARD} p-3 text-sm text-muted`}>{children}</p>;
}

// ---- sending ----

export function PausedNote() {
  return (
    <div role="alert" className="mt-4 flex items-start gap-2 rounded-lg border border-bad/40 bg-bad-bg px-3 py-2.5 text-sm text-bad">
      <span aria-hidden className="mt-px font-bold">
        !
      </span>
      <span>
        <strong className="font-semibold">Sending is paused.</strong> No email goes out until you turn sending back on in the
        Sending section below.
      </span>
    </div>
  );
}

export function ModeNote({ mode }: { mode: "test" | "live" }) {
  const live = mode === "live";
  return (
    <div
      className={`flex items-start gap-3 rounded-lg border px-3 py-2.5 text-sm ${
        live ? "border-warn/40 bg-warn-bg text-warn" : "border-line bg-card"
      }`}
    >
      <span
        className={`mt-px inline-block whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset ring-current/20 ${
          live ? "bg-warn/15 text-warn" : "bg-good-bg text-good"
        }`}
      >
        {live ? "Live" : "Test"}
      </span>
      <div className="min-w-0">
        <p className="font-medium">
          {live ? "Live: emails go to the recipients" : "Test mode: every email goes to your own inbox"}
        </p>
        <p className={`mt-0.5 ${live ? "" : "text-muted"}`}>
          This follows the SEND_MODE variable in Vercel. It cannot be changed from this page.
        </p>
      </div>
    </div>
  );
}

// ---- blocklist ----

const KINDS: { kind: BlockKind; title: string }[] = [
  { kind: "company", title: "Companies" },
  { kind: "domain", title: "Domains" },
  { kind: "email", title: "Email addresses" },
];

export function BlockList({ rows }: { rows: BlockRow[] }) {
  return (
    <div className="divide-y divide-line">
      {KINDS.map(({ kind, title }) => {
        const entries = rows.filter((r) => r.kind === kind);
        return (
          <div key={kind} className="p-3">
            <h3 className="text-sm font-medium">
              {title} <span className="font-normal text-muted">({entries.length})</span>
            </h3>
            {entries.length === 0 ? (
              <p className="mt-1 text-sm text-muted">None.</p>
            ) : (
              <ul className="mt-1 divide-y divide-line">
                {entries.map((e) => (
                  <li key={e.value} className="flex items-center justify-between gap-3 py-1.5">
                    <span className="min-w-0 break-all text-sm">{e.value}</span>
                    <RemoveBlockForm kind={e.kind} value={e.value} />
                  </li>
                ))}
              </ul>
            )}
          </div>
        );
      })}
    </div>
  );
}

// ---- loading and failure ----

export function SettingsSkeleton() {
  const block = "animate-pulse rounded-lg bg-line/60";
  return (
    <div aria-busy="true" aria-label="Loading settings">
      {["Sending", "Email", "Templates"].map((name) => (
        <div key={name} className="mt-6 space-y-2">
          <div className={`${block} h-4 w-24`} />
          <div className={`${block} h-28`} />
        </div>
      ))}
    </div>
  );
}

export function SettingsError({ message }: { message: string }) {
  return (
    <div role="alert" className="mt-4 rounded-lg border border-bad/40 bg-bad-bg px-3 py-2.5 text-sm text-bad">
      Could not read the settings. {message}
    </div>
  );
}
