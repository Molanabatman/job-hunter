import type { Metadata } from "next";
import Link from "next/link";
import { unstable_rethrow } from "next/navigation";
import { Suspense } from "react";
import { LeadCard } from "@/components/lead-card";
import { EmptyState, ListSkeleton, LoadError, TabsSkeleton } from "@/components/notices";
import { LEAD_STATUSES, leadCounts, listLeads, type Lead, type LeadStatus } from "@/lib/data";

export const metadata: Metadata = { title: "Projects" };

const LIMIT = 100;

const TAB_LABELS: Record<LeadStatus, string> = {
  new: "New",
  replied: "Replied",
  won: "Won",
  lost: "Lost",
  skipped: "Skipped",
};

const EMPTY_TITLES: Record<LeadStatus, string> = {
  new: "No new project leads.",
  replied: "Nothing marked replied yet.",
  won: "No wins marked yet.",
  lost: "Nothing marked lost.",
  skipped: "Nothing skipped.",
};

type SearchParams = PageProps<"/projects">["searchParams"];

/** The tab in the URL (?status=replied); anything else means the New tab. */
async function currentStatus(searchParams: SearchParams): Promise<LeadStatus> {
  const value = (await searchParams).status;
  return typeof value === "string" && (LEAD_STATUSES as readonly string[]).includes(value) ? (value as LeadStatus) : "new";
}

export default function ProjectsPage(props: PageProps<"/projects">) {
  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-xl font-semibold tracking-tight">Projects</h1>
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
  let counts: Record<LeadStatus, number> | null = null;
  try {
    counts = await leadCounts();
  } catch (error) {
    unstable_rethrow(error);
    console.error("Projects: could not load counts.", error instanceof Error ? error.message : "unknown error");
  }
  return (
    <nav aria-label="Status" className="grid grid-cols-5 gap-1 rounded-xl border border-line bg-card p-1">
      {LEAD_STATUSES.map((status) => {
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
  try {
    leads = await listLeads(status, LIMIT);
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
        <LeadCard key={lead.id} lead={lead} />
      ))}
    </section>
  );
}
