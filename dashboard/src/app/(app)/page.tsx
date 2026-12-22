import type { Metadata } from "next";
import Link from "next/link";
import { unstable_rethrow } from "next/navigation";
import { Suspense } from "react";
import { FilterBar, resolveFilters } from "@/components/filter-bar";
import { JobCard } from "@/components/job-card";
import { EmptyState, FilterSkeleton, ListSkeleton, LoadError } from "@/components/notices";
import { listManualJobs } from "@/lib/data";
import { DEFAULT_AGE, toQuery } from "@/lib/filter-state";
import { feedCursor, filterBoundary } from "@/lib/job-feed";

export const metadata: Metadata = { title: "Apply by hand" };

const PAGE_LINK = "inline-flex min-h-11 items-center rounded-lg border border-line px-4 text-sm font-medium hover:bg-line/60";

// The page itself is static; everything that reads the
// URL or the database streams in behind a <Suspense> boundary.
export default function ApplyByHandPage(props: PageProps<"/">) {
  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-xl font-semibold tracking-tight">Apply by hand</h1>
      <Suspense fallback={<FilterSkeleton />}>
        <FilterBar searchParams={props.searchParams} manual />
      </Suspense>
      <Suspense fallback={<ListSkeleton />}>
        <ManualJobs searchParams={props.searchParams} />
      </Suspense>
    </div>
  );
}

async function ManualJobs({ searchParams }: { searchParams: PageProps<"/">["searchParams"] }) {
  const params = await searchParams;
  const filters = resolveFilters(params, DEFAULT_AGE, true);
  const boundary = filterBoundary(params);
  const query = toQuery({
    remote: !!filters.remote,
    pakistan: !!filters.pakistan,
    type: filters.type ?? "",
    source: filters.source ?? "",
    track: filters.track ?? "",
    age: filters.age ?? DEFAULT_AGE,
    locked: !!filters.locked,
    fit: filters.fit ?? 0,
    q: filters.q ?? "",
  }, { defaultAge: DEFAULT_AGE, manual: true });

  let page: Awaited<ReturnType<typeof listManualJobs>>;
  try {
    page = await listManualJobs(filters, boundary);
  } catch (error) {
    unstable_rethrow(error);
    console.error("Apply by hand: could not load jobs.", error instanceof Error ? error.message : "unknown error");
    return <LoadError what="the jobs" />;
  }
  const { jobs, hasPrevious, hasNext } = page;
  if (jobs.length === 0) {
    return (
      <div className="flex flex-col items-start gap-3">
        <EmptyState
          title="No jobs match this page."
          hint={boundary ? "The list may have changed since you opened it." : "Try a different view or clear the filters."}
        />
        {boundary ? (
          <Link href={`/?${query || "remote=1"}`} className={PAGE_LINK}>Back to first page</Link>
        ) : null}
      </div>
    );
  }

  function pageHref(direction: "before" | "after", edge: string) {
    const next = new URLSearchParams(query);
    next.set(direction, edge);
    return `/?${next.toString()}`;
  }

  return (
    <section aria-label="Jobs" className="flex flex-col gap-3">
      {jobs.map((job) => (
        <JobCard key={job.id} job={job} actions={["applied", "skipped"]} />
      ))}
      {hasPrevious || hasNext ? (
        <nav aria-label="Job pages" className="flex flex-wrap justify-end gap-2 pt-1">
          {hasPrevious ? (
            <Link href={pageHref("before", feedCursor(jobs[0]))} className={PAGE_LINK} prefetch={false}>
              Previous page
            </Link>
          ) : null}
          {hasNext ? (
            <Link href={pageHref("after", feedCursor(jobs[jobs.length - 1]))} className={PAGE_LINK} prefetch={false}>
              Next page
            </Link>
          ) : null}
        </nav>
      ) : null}
    </section>
  );
}
