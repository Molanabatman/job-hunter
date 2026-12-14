"use client";

// Shown when a signed-in page fails to render. The message never includes
// data: database errors carry a status and code only (src/lib/supabase.ts),
// and production builds replace server error text with a digest.
export default function AppError({ error, retry }: { error: Error & { digest?: string }; retry: () => void }) {
  return (
    <div className="rounded-xl border border-bad/40 bg-bad-bg p-4 text-sm">
      <p className="font-semibold text-bad">This page could not load.</p>
      <p className="mt-1 text-muted">{error.digest ? `Error reference: ${error.digest}` : error.message.slice(0, 200)}</p>
      <button onClick={() => retry()} className="mt-3 rounded-md bg-accent px-3 py-1.5 font-medium text-accent-ink">
        Try again
      </button>
    </div>
  );
}
