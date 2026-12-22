"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect, useEffectEvent, useId, useOptimistic, useState, useTransition } from "react";
import {
  FIT_LEVELS,
  SEARCH_MAX,
  cleanSearch,
  fitLevel,
  sanitizeQuery,
  toQuery,
  type FilterOptions,
  type FilterState,
  type Option,
} from "@/lib/filter-state";

// Filters for the job lists (SPEC.md section 6, Apply by hand). The URL is the
// source of truth, so the server renders the right list and links can be shared.
// This browser also remembers the last choice: when the page opens with no
// filter in the URL, the saved choice is put back. Nothing here sets React
// state from an effect: one effect only reads localStorage and navigates, the
// other only starts the search timer. The search box keeps what is typed in
// its own state and applies it after a short pause, or at once on Enter.

const STORAGE_KEY = "jh_filters";

/** How long the search waits after the last key before it changes the list. */
const SEARCH_DELAY_MS = 500;

const FIT_OPTIONS: Option[] = FIT_LEVELS.map((level) => ({ value: String(level), label: `${level}%+` }));

const DRAFT_PLACES = [
  { value: "any", label: "Any" },
  { value: "remote", label: "Remote" },
  { value: "pakistan", label: "Pakistan" },
];

const MANUAL_PLACES = [
  { value: "remote", label: "Remote" },
  { value: "both", label: "Remote + Pakistan" },
  { value: "pakistan", label: "Pakistan only" },
];

export function JobFilters({
  current,
  hasParams,
  options,
}: {
  /** The filters the server used for the list on this page. */
  current: FilterState;
  /** True when the URL had at least one filter key. */
  hasParams: boolean;
  options: FilterOptions;
}) {
  const router = useRouter();
  const pathname = usePathname();
  const [pending, startTransition] = useTransition();
  const [shown, setShown] = useOptimistic(current);

  // Each list page remembers its own choice (Apply by hand keeps the original key).
  const storageKey = pathname === "/" ? STORAGE_KEY : `${STORAGE_KEY}:${pathname}`;

  // No filter in the URL: bring back what this browser saved last time.
  useEffect(() => {
    if (hasParams) return;
    let saved: string | null = null;
    try {
      saved = localStorage.getItem(storageKey);
    } catch {
      // storage blocked: the defaults stay
    }
    const query = sanitizeQuery(saved, options);
    if (query) router.replace(`${pathname}?${query}`, { scroll: false });
  }, [hasParams, options, pathname, router, storageKey]);

  function apply(patch: Partial<FilterState>) {
    const next = { ...shown, ...patch };
    const query = toQuery(next, options);
    try {
      localStorage.setItem(storageKey, query);
    } catch {
      // storage blocked: the URL still carries the choice
    }
    startTransition(() => {
      setShown(next);
      router.replace(query ? `${pathname}?${query}` : pathname, { scroll: false });
    });
  }

  // What is typed in the search box. When the search changes from outside the box
  // (Clear filters, a saved choice put back, back or forward), the box shows it, unless
  // the typed text already means the same search (a trailing space is not lost).
  const [text, setText] = useState(current.q);
  const [lastQ, setLastQ] = useState(shown.q);
  if (lastQ !== shown.q) {
    setLastQ(shown.q);
    if (cleanSearch(text) !== shown.q) setText(shown.q);
  }

  // The search is applied after a pause in typing. An effect event, so it reads the
  // latest filters, not those of the moment the timer started.
  const applySearch = useEffectEvent((q: string) => apply({ q }));
  useEffect(() => {
    const q = cleanSearch(text);
    if (q === shown.q) return;
    const timer = setTimeout(() => applySearch(q), SEARCH_DELAY_MS);
    return () => clearTimeout(timer);
  }, [text, shown.q]);

  const place =
    shown.remote && shown.pakistan ? "both" : shown.remote ? "remote" : shown.pakistan ? "pakistan" : "any";
  const filtered = toQuery(shown, options) !== "" || text.trim() !== "";
  const pakistanOnly = options.manual && place === "pakistan";
  const searchId = useId();

  return (
    <section
      aria-label="Filters"
      aria-busy={pending}
      className="flex flex-col gap-3 rounded-xl border border-line bg-card p-3"
    >
      <div className="flex flex-wrap items-end gap-x-3 gap-y-3">
        <Segmented
          label="Place"
          options={options.manual ? MANUAL_PLACES : DRAFT_PLACES}
          value={place}
          onChange={(v) => apply({
            remote: v === "remote" || v === "both",
            pakistan: v === "pakistan" || v === "both",
            age: options.manual && v === "pakistan" ? options.defaultAge : shown.age,
          })}
        />
        {pakistanOnly ? <span className="self-end pb-2 text-sm text-muted">Last 48 hours</span> : <Segmented
          label="Posted in the last"
          options={options.ages.map((h) => ({ value: String(h), label: h === 0 ? "Any" : `${h} h` }))}
          value={String(shown.age)}
          onChange={(v) => apply({ age: options.ages.includes(Number(v)) ? Number(v) : options.defaultAge })}
        />}
        {/* Apply by hand only: remote jobs locked to a region (US only, EU only...) are hidden until this is on. */}
        {options.manual ? (
          <button
            type="button"
            aria-pressed={shown.locked}
            onClick={() => apply({ locked: !shown.locked })}
            className={`min-h-10 rounded-lg border px-2 text-sm ${
              shown.locked
                ? "border-accent bg-accent font-medium text-accent-ink"
                : "border-line bg-card text-ink hover:bg-line/60"
            }`}
          >
            Show region-locked
          </button>
        ) : null}
      </div>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <SelectField
          label="Job type"
          anyLabel="All types"
          options={options.types}
          value={shown.type}
          onChange={(v) => apply({ type: v })}
        />
        <SelectField
          label="Track"
          anyLabel="All tracks"
          options={options.tracks}
          value={shown.track}
          onChange={(v) => apply({ track: v })}
        />
        <SelectField
          label="Source"
          anyLabel="All sources"
          options={options.sources}
          value={shown.source}
          onChange={(v) => apply({ source: v })}
        />
        {/* The collector's fit score (0 to 100). Jobs without a score are hidden while this is set. */}
        <SelectField
          label="Fit"
          anyLabel="Any fit"
          options={FIT_OPTIONS}
          value={shown.fit ? String(shown.fit) : ""}
          onChange={(v) => apply({ fit: fitLevel(v) })}
        />
      </div>
      <div className="flex items-end gap-2">
        <form
          role="search"
          className="flex min-w-0 flex-1 flex-col gap-1"
          onSubmit={(e) => {
            e.preventDefault();
            const q = cleanSearch(text);
            if (q !== shown.q) apply({ q });
          }}
        >
          <label htmlFor={searchId} className="text-xs text-muted">
            Search
          </label>
          <input
            id={searchId}
            type="search"
            value={text}
            onChange={(e) => setText(e.target.value)}
            maxLength={SEARCH_MAX}
            placeholder="Title or company"
            enterKeyHint="search"
            autoComplete="off"
            spellCheck={false}
            className="min-h-10 w-full rounded-lg border border-line bg-card px-2 text-sm text-ink outline-none placeholder:text-muted focus:border-accent"
          />
        </form>
        <button
          type="button"
          disabled={!filtered}
          onClick={() => {
            setText("");
            apply({
              remote: options.manual, pakistan: false, type: "", track: "", source: "", age: options.defaultAge, locked: false,
              fit: 0, q: "",
            });
          }}
          className="min-h-10 shrink-0 rounded-lg border border-line px-3 text-sm text-muted enabled:hover:bg-line/60 enabled:hover:text-ink disabled:opacity-50"
        >
          Clear filters
        </button>
      </div>
    </section>
  );
}

function Segmented({
  label,
  options,
  value,
  onChange,
}: {
  label: string;
  options: Option[];
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <div role="group" aria-label={label} className="flex flex-col gap-1">
      <span className="text-xs text-muted">{label}</span>
      <div className="inline-flex overflow-hidden rounded-lg border border-line">
        {options.map((o) => {
          const active = o.value === value;
          return (
            <button
              key={o.value}
              type="button"
              aria-pressed={active}
              onClick={() => onChange(o.value)}
              className={`min-h-10 px-2 text-sm ${
                active ? "bg-accent font-medium text-accent-ink" : "bg-card text-ink hover:bg-line/60"
              }`}
            >
              {o.label}
            </button>
          );
        })}
      </div>
    </div>
  );
}

function SelectField({
  label,
  anyLabel,
  options,
  value,
  onChange,
}: {
  label: string;
  anyLabel: string;
  options: Option[];
  value: string;
  onChange: (value: string) => void;
}) {
  const id = useId();
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <label htmlFor={id} className="text-xs text-muted">
        {label}
      </label>
      <select
        id={id}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="min-h-10 w-full rounded-lg border border-line bg-card px-2 text-sm text-ink outline-none focus:border-accent"
      >
        <option value="">{anyLabel}</option>
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
    </div>
  );
}
