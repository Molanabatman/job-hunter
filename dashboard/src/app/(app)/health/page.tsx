import type { Metadata } from "next";
import { unstable_rethrow } from "next/navigation";
import { connection } from "next/server";
import { Suspense } from "react";
import { getSettings, health, type Health } from "@/lib/data";
import { Banners, ClockSection, HealthError, HealthSkeleton, HomeWorkerSection, RunsSection, SourcesSection, SummaryTiles } from "./parts";
import { apifySpend, leadsFound, providerUsage, requestTime, summariseRuns, type ApifyAccount } from "./summary";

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
  let settings: Awaited<ReturnType<typeof getSettings>>;
  try {
    [data, settings] = await Promise.all([health(asOf), getSettings()]);
  } catch (error) {
    unstable_rethrow(error); // let the login redirect and Next's own signals through
    // The database errors carry a status and code only (src/lib/supabase.ts), so the text is safe to show.
    return <HealthError message={error instanceof Error ? error.message.slice(0, 200) : "Unknown error."} />;
  }
  const now = asOf.getTime();
  // The three Apify accounts and what each pays for (SCOPE.md section 3).
  const apify: ApifyAccount[] = [
    { label: "Live account", spent: apifySpend(data.usage, now, "apify:"), cap: settings.apify_monthly_cap_usd },
    { label: "Second (Reddit)", spent: apifySpend(data.usage, now, "apify2:"), cap: settings.apify2_monthly_cap_usd },
    { label: "Third (tests)", spent: apifySpend(data.usage, now, "apify3:"), cap: settings.apify3_monthly_cap_usd },
  ];
  return (
    <>
      <Banners banners={data.banners} />
      <SummaryTiles
        runs={summariseRuns(data.runs, now)}
        providers={providerUsage(data.usage)}
        apify={apify}
        leads={{ found: leadsFound(data.runs), alertsToday: data.leadAlertsToday, minScore: settings.lead_alert_min_score, dailyMax: settings.lead_alerts_daily_max }}
        now={now}
      />
      <SourcesSection sources={data.sources} now={now} />
      <HomeWorkerSection worker={data.homeWorker} now={now} />
      <ClockSection clock={data.clock} now={now} />
      <RunsSection runs={data.runs} now={now} />
    </>
  );
}
