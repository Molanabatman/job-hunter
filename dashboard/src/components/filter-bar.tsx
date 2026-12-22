import { unstable_rethrow } from "next/navigation";
import { AGES, TRACKS, TRACK_LABELS, parseFilters, sourceIds } from "@/lib/data";
import { DEFAULT_AGE, hasFilterParams, type FilterOptions } from "@/lib/filter-state";
import { sourceLabel } from "@/lib/format";
import { JOB_TYPES, jobTypeLabel } from "@/lib/job-types";
import { JobFilters as JobFilterControls } from "./job-filters";

type SearchParams = Record<string, string | string[] | undefined>;

/** The filters a list page uses: what the URL says, with the page's default age
 * (48 hours; 0 means no age filter, as on Ready to send). "locked" (show
 * region-locked jobs) is an Apply by hand choice only. */
export function resolveFilters(params: SearchParams, defaultAge: number = DEFAULT_AGE, manual = false) {
  const filters = parseFilters(params);
  if (manual) {
    const remote = filters.remote || !filters.pakistan;
    const age = filters.age === 24 && remote ? 24 : DEFAULT_AGE;
    return { ...filters, remote, age };
  }
  return { ...filters, locked: undefined, age: filters.age ?? (defaultAge || undefined) };
}

/**
 * Server half of the filters: reads the URL and the source list, then hands
 * both to the client controls. Read it inside a <Suspense> boundary, because it
 * reads request data.
 */
export async function FilterBar({
  searchParams,
  defaultAge = DEFAULT_AGE,
  manual = false,
}: {
  searchParams: Promise<SearchParams>;
  /** 0 adds an "Any" age choice and makes it the default. */
  defaultAge?: number;
  manual?: boolean;
}) {
  const params = await searchParams;
  const filters = resolveFilters(params, defaultAge, manual);
  // If the source list cannot be read, the other filters still work; only the Source choices are missing.
  let ids: string[] = [];
  try {
    ids = [...(await sourceIds())];
  } catch (error) {
    unstable_rethrow(error);
    console.error("Filters: could not load the source list.", error instanceof Error ? error.message : "unknown error");
  }
  // A source named in the URL stays selectable even if the sources table no longer lists it.
  if (filters.source && !ids.includes(filters.source)) ids.push(filters.source);

  const options: FilterOptions = {
    types: JOB_TYPES.map((t) => ({ value: t, label: jobTypeLabel(t) ?? t })),
    tracks: TRACKS.map((t) => ({ value: t, label: TRACK_LABELS[t] })),
    sources: ids.map((id) => ({ value: id, label: sourceLabel(id) })),
    ages: manual ? [24, 48] : [0, ...AGES],
    defaultAge,
    manual,
  };

  return (
    <JobFilterControls
      current={{
        remote: !!filters.remote,
        pakistan: !!filters.pakistan,
        type: filters.type ?? "",
        track: filters.track ?? "",
        source: filters.source ?? "",
        age: filters.age ?? defaultAge,
        locked: !!filters.locked,
        fit: filters.fit ?? 0,
        q: filters.q ?? "",
      }}
      hasParams={hasFilterParams(params) || !!(params.after || params.before)}
      options={options}
    />
  );
}
