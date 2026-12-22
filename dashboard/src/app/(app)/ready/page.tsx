import type { Metadata } from "next";
import { unstable_rethrow } from "next/navigation";
import { Suspense } from "react";
import { FilterBar, resolveFilters } from "@/components/filter-bar";
import { EmptyState, FilterSkeleton, ListSkeleton, LoadError } from "@/components/notices";
import {
  cvFiles,
  getSettings,
  hasEmailTemplates,
  listProblemDrafts,
  listReadyDrafts,
  sendCounter,
} from "@/lib/data";
import { sendMode } from "@/lib/send";
import { DraftCard, ModeBanner, PauseNote, ProblemList, SendCounter, StatusSkeleton } from "./parts";

export const metadata: Metadata = { title: "Ready to send" };

type SearchParams = PageProps<"/ready">["searchParams"];

// The page itself is static. Everything that reads the URL, the login cookie or the
// database streams in behind a <Suspense> boundary, each part on its own, so one
// failed read does not take the others down.
export default function ReadyPage(props: PageProps<"/ready">) {
  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-xl font-semibold tracking-tight">Ready to send</h1>
      <Suspense fallback={<StatusSkeleton />}>
        <SendStatus />
      </Suspense>
      <Suspense fallback={<FilterSkeleton />}>
        <FilterBar searchParams={props.searchParams} defaultAge={0} />
      </Suspense>
      <Suspense fallback={null}>
        <Problems />
      </Suspense>
      <Suspense fallback={<ListSkeleton />}>
        <Drafts searchParams={props.searchParams} />
      </Suspense>
    </div>
  );
}

/** Run one read; on failure log a short, content-free line and answer null. */
async function soft<T>(what: string, read: () => Promise<T>): Promise<T | null> {
  try {
    return await read();
  } catch (error) {
    unstable_rethrow(error);
    console.error(`Ready to send: could not load ${what}.`, error instanceof Error ? error.message : "unknown error");
    return null;
  }
}

/** Sends today, the send mode and the pause switch. */
async function SendStatus() {
  const [counter, settings] = await Promise.all([soft("the send counter", sendCounter), soft("the settings", getSettings)]);
  // Read after the data above, so it is the value at request time and not a build-time one.
  const mode = sendMode();
  return (
    <div className="flex flex-col gap-2">
      <SendCounter counter={counter} />
      <ModeBanner mode={mode} />
      <PauseNote paused={settings?.sending_paused ?? false} known={settings !== null} />
    </div>
  );
}

/** Failed sends and sends that never finished. Nothing at all when there are none. */
async function Problems() {
  const drafts = await soft("the failed sends", listProblemDrafts);
  if (drafts === null) return <LoadError what="the failed sends" />;
  return <ProblemList drafts={drafts} />;
}

async function Drafts({ searchParams }: { searchParams: SearchParams }) {
  const params = await searchParams;
  // A draft goes stale after 48 hours and its post is older than that too, so a
  // 48-hour default would hide every stale draft for good. Here the default is
  // "Any": drafts of every age are listed, stale ones last.
  const filters = resolveFilters(params, 0);

  const [drafts, cvs] = await Promise.all([
    soft("the drafts", () => listReadyDrafts(filters)),
    soft("the CV list", cvFiles),
  ]);
  if (drafts === null) return <LoadError what="the drafts" />;

  if (drafts.length === 0) {
    const templates = await soft("email template status", hasEmailTemplates);
    if (templates === false) {
      return <EmptyState title="Email templates need approval." hint="Drafts can start once the approved templates are loaded. Manual applications are under Apply by hand." />;
    }
    const narrowed = !!(filters.remote || filters.pakistan || filters.type || filters.track || filters.source || filters.age ||
      filters.fit || filters.q);
    return narrowed ? (
      <EmptyState title="No drafts match these filters." hint="Clear the filters to see every draft that is waiting." />
    ) : (
      <EmptyState title="No drafts waiting." hint="Eligible jobs with an email application option appear here." />
    );
  }

  return (
    <section aria-label="Drafts" className="flex flex-col gap-3">
      <p className="text-sm text-muted">
        {drafts.length} {drafts.length === 1 ? "draft" : "drafts"} · best first, stale last
      </p>
      {drafts.map((draft) => (
        <DraftCard key={draft.id} draft={draft} cvFiles={cvs ?? []} />
      ))}
    </section>
  );
}
