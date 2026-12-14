import type { Metadata } from "next";
import { unstable_rethrow } from "next/navigation";
import { connection } from "next/server";
import { Suspense } from "react";
import { getSettings, health, type Health } from "@/lib/data";
import { Banners, ClockSection, HealthError, HealthSkeleton, RunsSection, SourcesSection, SummaryTiles } from "./parts";
import { apifySpend, providerUsage, requestTime, summariseRuns } from "./summary";

export const metadata: Metadata = { title: "Health" };

// The page frame is static. Everything that reads data (and so the login cookie)
// sits behind the Suspense boundary and streams in.
export default function HealthPage() {
  return (
    <div>
      <h1 className="text-lg font-semibold">Health</h1>
      <p className="mt-0.5 text-sm text-muted">Is the collector running, and which sources are working. Times are in Karachi time.</p>
      <Suspense fallback={<HealthSkeleton />}>
        <HealthContent />
      </Suspense>
    </div>
  );
}

async function HealthContent() {
  // Wait for the request first, so the clock is read at request time (Cache Components),
  // and use the same instant for the data and the page.
  await connection();
  const asOf = requestTime();
  let data: Health;
  let apifyCap: number;
  try {
    [data, apifyCap] = await Promise.all([health(asOf), getSettings().then((s) => s.apify_monthly_cap_usd)]);
  } catch (error) {
    unstable_rethrow(error); // let the login redirect and Next's own signals through
    // The database errors carry a status and code only (src/lib/supabase.ts), so the text is safe to show.
    return <HealthError message={error instanceof Error ? error.message.slice(0, 200) : "Unknown error."} />;
  }
  const now = asOf.getTime();
  return (
    <>
      <Banners banners={data.banners} />
      <SummaryTiles
        runs={summariseRuns(data.runs, now)}
        providers={providerUsage(data.usage)}
        apify={apifySpend(data.usage, now)}
        apifyCap={apifyCap}
        now={now}
      />
      <SourcesSection sources={data.sources} now={now} />
      <ClockSection clock={data.clock} now={now} />
      <RunsSection runs={data.runs} now={now} />
    </>
  );
}
