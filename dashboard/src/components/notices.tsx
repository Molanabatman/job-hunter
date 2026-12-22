// Small shared pieces for the list pages: empty state, load error and skeletons.

export function EmptyState({ title, hint }: { title: string; hint?: string }) {
  return (
    <div className="rounded-xl border border-dashed border-line px-4 py-10 text-center">
      <p className="font-medium">{title}</p>
      {hint ? <p className="mt-1 text-sm text-muted">{hint}</p> : null}
    </div>
  );
}

/** Shown in place of a list when the data could not be read. Never prints the error itself. */
export function LoadError({ what }: { what: string }) {
  return (
    <p role="alert" className="rounded-xl bg-bad-bg px-4 py-3 text-sm text-bad">
      Could not load {what}. The page tries again in 30 seconds, or reload it.
    </p>
  );
}

function Bar({ className }: { className: string }) {
  return <div className={`rounded bg-line/70 motion-safe:animate-pulse ${className}`} />;
}

export function FilterSkeleton() {
  return (
    <div aria-hidden className="flex h-92 flex-col gap-3 rounded-xl border border-line bg-card p-3 sm:h-56">
      <Bar className="h-10 w-2/3" />
      <Bar className="h-10 w-full" />
      <Bar className="h-10 w-full" />
    </div>
  );
}

export function TabsSkeleton() {
  return (
    <div aria-hidden className="grid grid-cols-5 gap-1">
      {Array.from({ length: 5 }, (_, i) => (
        <Bar key={i} className="h-14" />
      ))}
    </div>
  );
}

export function ListSkeleton({ rows = 3 }: { rows?: number }) {
  return (
    <div aria-hidden className="flex flex-col gap-3">
      <Bar className="h-4 w-24" />
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="flex flex-col gap-3 rounded-xl border border-line bg-card p-4">
          <Bar className="h-5 w-3/4" />
          <Bar className="h-4 w-1/2" />
          <div className="flex gap-2">
            <Bar className="h-5 w-16" />
            <Bar className="h-5 w-20" />
            <Bar className="h-5 w-14" />
          </div>
          <Bar className="h-10 w-full sm:w-64" />
        </div>
      ))}
    </div>
  );
}
