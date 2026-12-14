import type { Metadata } from "next";
import Link from "next/link";
import { unstable_rethrow } from "next/navigation";
import { Suspense } from "react";
import { JobCard, type CardAction } from "@/components/job-card";
import { EmptyState, ListSkeleton, LoadError, TabsSkeleton } from "@/components/notices";
import { STATUSES, listJobsByStatus, statusCounts, type Job, type JobStatus } from "@/lib/data";

export const metadata: Metadata = { title: "Tracker" };

const LIMIT = 200;

const TAB_LABELS: Record<JobStatus, string> = {
  new: "New",
  sent: "Sent",
  applied: "Applied",
  skipped: "Skipped",
  replied: "Replied",
};

// The status moves each tab offers. "Replied" is set by hand; "sent" is never set
// here, only by the send route, and a sent job can only move on to replied.
const TAB_ACTIONS: Record<JobStatus, CardAction[]> = {
  new: ["applied", "skipped"],
  sent: ["replied"],
  applied: ["replied", "new"],
  skipped: ["new"],
  replied: ["new"],
};

const EMPTY_TITLES: Record<JobStatus, string> = {
  new: "No new jobs.",
  sent: "Nothing sent yet.",
  applied: "Nothing marked applied yet.",
  skipped: "Nothing skipped.",
  replied: "No replies marked yet.",
};

type SearchParams = PageProps<"/tracker">["searchParams"];

/** The tab in the URL (?status=applied); anything else means the New tab. */
async function currentStatus(searchParams: SearchParams): Promise<JobStatus> {
  const value = (await searchParams).status;
  return typeof value === "string" && (STATUSES as readonly string[]).includes(value) ? (value as JobStatus) : "new";
}

export default function TrackerPage(props: PageProps<"/tracker">) {
  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-xl font-semibold tracking-tight">Tracker</h1>
      <Suspense fallback={<TabsSkeleton />}>
        <Tabs searchParams={props.searchParams} />
      </Suspense>
      <Suspense fallback={<ListSkeleton />}>
        <StatusList searchParams={props.searchParams} />
      </Suspense>
    </div>
  );
}

async function Tabs({ searchParams }: { searchParams: SearchParams }) {
  const active = await currentStatus(searchParams);
  let counts: Record<JobStatus, number> | null = null;
  try {
    counts = await statusCounts();
  } catch (error) {
    unstable_rethrow(error);
    console.error("Tracker: could not load counts.", error instanceof Error ? error.message : "unknown error");
  }
  return (
    <nav aria-label="Status" className="grid grid-cols-5 gap-1 rounded-xl border border-line bg-card p-1">
      {STATUSES.map((status) => {
        const current = status === active;
        return (
          <Link
            key={status}
            href={status === "new" ? "/tracker" : `/tracker?status=${status}`}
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

async function StatusList({ searchParams }: { searchParams: SearchParams }) {
  const status = await currentStatus(searchParams);
  let jobs: Job[];
  try {
    jobs = await listJobsByStatus(status, LIMIT);
  } catch (error) {
    unstable_rethrow(error);
    console.error("Tracker: could not load jobs.", error instanceof Error ? error.message : "unknown error");
    return <LoadError what="this list" />;
  }

  if (jobs.length === 0) return <EmptyState title={EMPTY_TITLES[status]} />;

  return (
    <section aria-label={`${TAB_LABELS[status]} jobs`} className="flex flex-col gap-3">
      {jobs.length >= LIMIT ? <p className="text-sm text-muted">Showing the latest {LIMIT}.</p> : null}
      {jobs.map((job) => (
        <JobCard key={job.id} job={job} actions={TAB_ACTIONS[status]} />
      ))}
    </section>
  );
}
