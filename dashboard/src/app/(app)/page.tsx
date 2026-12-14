import type { Metadata } from "next";
import { unstable_rethrow } from "next/navigation";
import { Suspense } from "react";
import { FilterBar, resolveFilters } from "@/components/filter-bar";
import { JobCard } from "@/components/job-card";
import { EmptyState, FilterSkeleton, ListSkeleton, LoadError } from "@/components/notices";
import { listManualJobs, type Job } from "@/lib/data";

export const metadata: Metadata = { title: "Apply by hand" };

const LIMIT = 200;

// Jobs with no email to write to, in ranking order: tier, then newest first
// (SPEC.md section 4). The page itself is static; everything that reads the
// URL or the database streams in behind a <Suspense> boundary.
export default function ApplyByHandPage(props: PageProps<"/">) {
  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-xl font-semibold tracking-tight">Apply by hand</h1>
      <Suspense fallback={<FilterSkeleton />}>
        <FilterBar searchParams={props.searchParams} />
      </Suspense>
      <Suspense fallback={<ListSkeleton />}>
        <ManualJobs searchParams={props.searchParams} />
      </Suspense>
    </div>
  );
}

async function ManualJobs({ searchParams }: { searchParams: PageProps<"/">["searchParams"] }) {
  const filters = resolveFilters(await searchParams);
  let jobs: Job[];
  try {
    jobs = await listManualJobs(filters, LIMIT);
  } catch (error) {
    unstable_rethrow(error);
    console.error("Apply by hand: could not load jobs.", error instanceof Error ? error.message : "unknown error");
    return <LoadError what="the jobs" />;
  }
  if (jobs.length === 0) {
    const narrowed = !!(filters.remote || filters.pakistan || filters.type || filters.track || filters.source);
    return narrowed ? (
      <EmptyState title="No jobs match these filters." hint="Try a longer time window, or clear the filters." />
    ) : (
      <EmptyState
        title={`No jobs to apply to by hand from the last ${filters.age} hours.`}
        hint="New ones show up here as the collector finds them."
      />
    );
  }

  return (
    <section aria-label="Jobs" className="flex flex-col gap-3">
      <p className="text-sm text-muted">
        {jobs.length >= LIMIT ? `${LIMIT}+` : jobs.length} {jobs.length === 1 ? "job" : "jobs"} · remote first, newest on top
      </p>
      {jobs.map((job) => (
        <JobCard key={job.id} job={job} actions={["applied", "skipped"]} />
      ))}
    </section>
  );
}
