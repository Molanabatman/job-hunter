import type { Metadata } from "next";
import Link from "next/link";
import { unstable_rethrow } from "next/navigation";
import { Suspense } from "react";
import { LeadCard } from "@/components/lead-card";
import { EmptyState, ListSkeleton, LoadError, TabsSkeleton } from "@/components/notices";
import {
  LEAD_NOTICES, LEAD_VIEWS, leadCounts, listLeads, outsideContactsToday, type Lead, type LeadNotice, type LeadView,
} from "@/lib/data";

export const metadata: Metadata = { title: "Projects" };

const LIMIT = 100;

const TAB_LABELS: Record<LeadView, string> = {
  new: "New",
  bid_only: "Bid only",
  replied: "Replied",
  won: "Won",
  lost: "Lost",
  skipped: "Skipped",
};

const EMPTY_TITLES: Record<LeadView, string> = {
  new: "No new project leads.",
  bid_only: "No bid-only leads. Upwork posts with no open route land here, fewest applicants first.",
  replied: "Nothing marked replied yet.",
  won: "No wins marked yet.",
  lost: "Nothing marked lost.",
  skipped: "Nothing skipped.",
};

type SearchParams = PageProps<"/projects">["searchParams"];

/** The tab in the URL (?status=replied); anything else means the New tab. */
async function currentStatus(searchParams: SearchParams): Promise<LeadView> {
  const value = (await searchParams).status;
  return typeof value === "string" && (LEAD_VIEWS as readonly string[]).includes(value) ? (value as LeadView) : "new";
}

/** A refused button (?notice=...): only the fixed texts in LEAD_NOTICES are ever shown. */
async function Notice({ searchParams }: { searchParams: SearchParams }) {
  const value = (await searchParams).notice;
  if (typeof value !== "string" || !(value in LEAD_NOTICES)) return null;
  return (
    <p role="alert" className="rounded-lg bg-warn-bg px-3 py-2 text-sm text-warn">
      {LEAD_NOTICES[value as LeadNotice]}
    </p>
  );
}

export default function ProjectsPage(props: PageProps<"/projects">) {
  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-xl font-semibold tracking-tight">Projects</h1>
      <Suspense fallback={null}>
        <Notice searchParams={props.searchParams} />
      </Suspense>
      <Suspense fallback={<TabsSkeleton />}>
        <Tabs searchParams={props.searchParams} />
      </Suspense>
      <Suspense fallback={<ListSkeleton />}>
        <LeadList searchParams={props.searchParams} />
      </Suspense>
    </div>
  );
}

async function Tabs({ searchParams }: { searchParams: SearchParams }) {
  const active = await currentStatus(searchParams);
  let counts: Record<LeadView, number> | null = null;
  try {
    counts = await leadCounts();
  } catch (error) {
    unstable_rethrow(error);
    console.error("Projects: could not load counts.", error instanceof Error ? error.message : "unknown error");
  }
  return (
    <nav aria-label="Status" className="grid grid-cols-3 gap-1 rounded-xl border border-line bg-card p-1 sm:grid-cols-6">
      {LEAD_VIEWS.map((status) => {
        const current = status === active;
        return (
          <Link
            key={status}
            href={status === "new" ? "/projects" : `/projects?status=${status}`}
            scroll={false}
            aria-current={current ? "page" : undefined}
            className={`flex min-h-12 flex-col items-center justify-center rounded-lg px-1 py-1.5 text-sm ${
              current ? "bg-accent font-medium text-accent-ink" : "text-muted hover:bg-line/60 hover:text-ink"
            }`}
          >
            <span>{TAB_LABELS[status]}</span>
            <span className={`text-xs tabular-nums ${current ? "opacity-90" : ""}`}>{counts ? counts[status] : "-"}</span>
          </Link>
        );
      })}
    </nav>
  );
}

async function LeadList({ searchParams }: { searchParams: SearchParams }) {
  const status = await currentStatus(searchParams);
  let leads: Lead[];
  let outsideToday = 0;
  try {
    [leads, outsideToday] = await Promise.all([
      listLeads(status, LIMIT),
      status === "new" ? outsideContactsToday() : Promise.resolve(0),
    ]);
  } catch (error) {
    unstable_rethrow(error);
    console.error("Projects: could not load leads.", error instanceof Error ? error.message : "unknown error");
    return <LoadError what="this list" />;
  }

  if (leads.length === 0) return <EmptyState title={EMPTY_TITLES[status]} />;

  return (
    <section aria-label={`${TAB_LABELS[status]} project leads`} className="flex flex-col gap-3">
      {leads.length >= LIMIT ? <p className="text-sm text-muted">Showing the first {LIMIT}.</p> : null}
      {leads.map((lead) => (
        <LeadCard key={lead.id} lead={lead} outsideToday={outsideToday} />
      ))}
    </section>
  );
}
