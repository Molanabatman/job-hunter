import { hasSession } from "@/lib/auth";
import { pollCounts } from "@/lib/data";

// The alert poller (src/components/alerts.tsx) asks here every 30 seconds:
// how many new remote jobs, Pakistan jobs and drafts since a time.
export async function GET(request: Request) {
  if (!(await hasSession())) {
    return Response.json({ error: "not signed in" }, { status: 401 });
  }
  const param = new URL(request.url).searchParams.get("since");
  const since = param ? new Date(param) : new Date(Date.now() - 60_000);
  if (Number.isNaN(since.getTime())) {
    return Response.json({ error: "bad since" }, { status: 400 });
  }
  // Never look back more than 2 days: an old "since" would count everything.
  const floor = new Date(Date.now() - 2 * 86400_000);
  try {
    const counts = await pollCounts(since < floor ? floor : since);
    return Response.json(counts, { headers: { "Cache-Control": "no-store" } });
  } catch {
    return Response.json({ error: "database unavailable" }, { status: 503 });
  }
}
