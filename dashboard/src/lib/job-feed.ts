import type { Job } from "./data";

export type FeedJob = Job & {
  feed_priority: number;
  feed_posted_at: string;
};

export type FeedCursor = Pick<FeedJob, "feed_priority" | "feed_posted_at" | "id">;
export type FeedBoundary = { direction: "before" | "after"; cursor: FeedCursor };

export function filterBoundary(params: Record<string, string | string[] | undefined>): FeedBoundary | undefined {
  const direction = typeof params.after === "string" ? "after" : "before";
  const value = params[direction];
  if (typeof value !== "string") return;
  const [priority, posted, id, ...rest] = value.split(",");
  if (rest.length || !/^[012]$/.test(priority) ||
      !/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|\+00:00)$/.test(posted ?? "") ||
      !Number.isFinite(Date.parse(posted)) ||
      !/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(id ?? "")) return;
  return { direction, cursor: { feed_priority: Number(priority), feed_posted_at: posted, id } };
}

export function feedCursor(job: FeedJob): string {
  return [job.feed_priority, job.feed_posted_at, job.id].join(",");
}

/** The same lexicographic boundary as the list's ORDER BY, with the UUID as the final tie-breaker. */
export function boundaryFilter({ cursor, direction }: FeedBoundary): string {
  const { feed_priority: priority, feed_posted_at: posted, id } = cursor;
  const [priorityOp, newestOp] = direction === "after" ? ["gt", "lt"] : ["lt", "gt"];
  return `(feed_priority.${priorityOp}.${priority},` +
    `and(feed_priority.eq.${priority},feed_posted_at.${newestOp}."${posted}"),` +
    `and(feed_priority.eq.${priority},feed_posted_at.eq."${posted}",id.${newestOp}.${id}))`;
}
