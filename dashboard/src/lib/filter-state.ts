// Filter state shared by the server (filter bar, pages) and the client filter
// controls. Plain functions only: no server-only imports, so both sides can use it.
// The URL names match parseFilters in src/lib/data.ts: remote=1, pakistan=1,
// type, age, track, source, locked=1 (Apply by hand only: also show
// region-locked jobs), fit (40, 60 or 80: the lowest fit score shown) and
// q (search in the title or the company).

/** The age filter when the URL and the saved choice say nothing: the last 48 hours (SPEC.md section 4, freshness). */
export const DEFAULT_AGE = 48;

export const FILTER_KEYS = ["remote", "pakistan", "type", "age", "track", "source", "locked", "fit", "q"] as const;

/** The minimum fit choices (migration 13's fit score, 0 to 100). Any other value in a URL is ignored. */
export const FIT_LEVELS = [40, 60, 80] as const;

/** The longest search the box takes, in characters. */
export const SEARCH_MAX = 60;

/** Characters with a meaning in a PostgREST filter (, ( ) * " \ : .) or in an SQL LIKE pattern
 * (% _). They never reach the database: the search splits into words there instead. */
const SEARCH_BREAKS = /[,()*"\\:.%_]/g;

/** The words of a search. A job matches when its title, or its company, holds every word in
 * this order, with anything in between ("node.js" finds "Node.js" and "Node JS"). */
export function searchWords(q: string): string[] {
  return q.replace(SEARCH_BREAKS, " ").split(/\s+/).filter(Boolean);
}

/** A search as the URL carries it: one line, spaces collapsed, at most SEARCH_MAX characters.
 * "" when nothing searchable is left (blank, or only the characters above). */
export function cleanSearch(raw: string | null | undefined): string {
  if (typeof raw !== "string") return "";
  const line = raw.replace(/[\p{Cc}\s]+/gu, " ").trim();
  const text = Array.from(line).slice(0, SEARCH_MAX).join("").trim();
  return searchWords(text).length > 0 ? text : "";
}

/** A fit level from a URL or saved value, or 0 ("any fit") for anything else. */
export function fitLevel(raw: string | null | undefined): number {
  return FIT_LEVELS.find((level) => String(level) === raw) ?? 0;
}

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
  /** The lowest fit score shown (one of FIT_LEVELS); 0 means any, jobs without a score included. */
  fit: number;
  /** Search in the title or the company (cleanSearch); "" means none. */
  q: string;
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
  const fit = fitLevel(String(state.fit));
  if (fit) p.set("fit", String(fit));
  const q = cleanSearch(state.q);
  if (q) p.set("q", q);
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
    fit: fitLevel(from.get("fit")),
    q: cleanSearch(from.get("q")),
  }, options);
}
