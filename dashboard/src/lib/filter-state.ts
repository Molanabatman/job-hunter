// Filter state shared by the server (filter bar, pages) and the client filter
// controls. Plain functions only: no server-only imports, so both sides can use it.
// The URL names match parseFilters in src/lib/data.ts: remote=1, pakistan=1,
// type, age, track, source, and locked=1 (Apply by hand only: also show
// region-locked jobs).

/** The age filter when the URL and the saved choice say nothing: the last 48 hours (SPEC.md section 4, freshness). */
export const DEFAULT_AGE = 48;

export const FILTER_KEYS = ["remote", "pakistan", "type", "age", "track", "source", "locked"] as const;

export type Option = { value: string; label: string };

export type FilterOptions = {
  types: Option[];
  tracks: Option[];
  sources: Option[];
  /** Age choices in hours; 0 means "any age". */
  ages: number[];
  /** The age when the URL names none: 48 on Apply by hand, 0 ("any") on Ready to send. */
  defaultAge: number;
  manual: boolean;
};

/** What the controls show. An empty string means "any". */
export type FilterState = {
  remote: boolean;
  pakistan: boolean;
  type: string;
  track: string;
  source: string;
  age: number;
  /** Apply by hand: region-locked jobs are listed too. */
  locked: boolean;
};

/** True when the page URL carries any filter key at all (valid or not). */
export function hasFilterParams(params: Record<string, string | string[] | undefined>): boolean {
  return FILTER_KEYS.some((key) => params[key] !== undefined);
}

/** The query string for a state. Defaults are left out, so "no filters" is an empty string. */
export function toQuery(state: FilterState, { defaultAge, manual }: Pick<FilterOptions, "defaultAge" | "manual">): string {
  const p = new URLSearchParams();
  if (state.remote && (!manual || state.pakistan)) p.set("remote", "1");
  if (state.pakistan) p.set("pakistan", "1");
  if (state.type) p.set("type", state.type);
  if (state.track) p.set("track", state.track);
  if (state.source) p.set("source", state.source);
  if (state.age !== defaultAge && !(manual && state.pakistan && !state.remote)) p.set("age", String(state.age));
  if (state.locked && manual) p.set("locked", "1");
  return p.toString();
}

/**
 * Clean a query string read from localStorage: keep only known keys whose value
 * is one of the current options. Returns "" when nothing usable is left, so a
 * damaged or stale saved value can never send the page into a redirect loop.
 */
export function sanitizeQuery(raw: string | null, options: FilterOptions): string {
  if (!raw) return "";
  const from = new URLSearchParams(raw);
  const has = (list: Option[], value: string | null): value is string =>
    value !== null && list.some((o) => o.value === value);
  const age = Number(from.get("age"));
  const pakistan = from.get("pakistan") === "1";
  return toQuery({
    remote: from.get("remote") === "1" || (options.manual && !pakistan),
    pakistan,
    type: has(options.types, from.get("type")) ? from.get("type")! : "",
    track: has(options.tracks, from.get("track")) ? from.get("track")! : "",
    source: has(options.sources, from.get("source")) ? from.get("source")! : "",
    age: from.has("age") && options.ages.includes(age) ? age : options.defaultAge,
    locked: options.manual && from.get("locked") === "1",
  }, options);
}
