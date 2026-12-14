import { unstable_rethrow } from "next/navigation";
import { AGES, JOB_TYPES, JOB_TYPE_LABELS, TRACKS, TRACK_LABELS, parseFilters, sourceIds, type JobFilters } from "@/lib/data";
import { DEFAULT_AGE, hasFilterParams, type FilterOptions, type Option } from "@/lib/filter-state";
import { sourceLabel } from "@/lib/format";
import { JobFilters as JobFilterControls } from "./job-filters";

type SearchParams = Record<string, string | string[] | undefined>;

/** The filters a list page uses: what the URL says, with the page's default age
 * (48 hours; 0 means no age filter, as on Ready to send). */
export function resolveFilters(params: SearchParams, defaultAge: number = DEFAULT_AGE): JobFilters {
  const filters = parseFilters(params);
  return { ...filters, age: filters.age ?? (defaultAge || undefined) };
}

/**
 * Server half of the filters: reads the URL and the source list, then hands
 * both to the client controls. Read it inside a <Suspense> boundary, because it
 * reads request data.
 */
export async function FilterBar({
  searchParams,
  defaultAge = DEFAULT_AGE,
}: {
  searchParams: Promise<SearchParams>;
  /** 0 adds an "Any" age choice and makes it the default. */
  defaultAge?: number;
}) {
  const params = await searchParams;
  const filters = resolveFilters(params, defaultAge);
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
    types: JOB_TYPES.map((t): Option => ({ value: t, label: JOB_TYPE_LABELS[t] })),
    tracks: TRACKS.map((t): Option => ({ value: t, label: TRACK_LABELS[t] })),
    sources: ids.map((id): Option => ({ value: id, label: sourceLabel(id) })),
    ages: defaultAge === 0 ? [0, ...AGES] : [...AGES],
    defaultAge,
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
      }}
      hasParams={hasFilterParams(params)}
      options={options}
    />
  );
}
