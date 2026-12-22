import type { Job } from "./data";
import { searchWords } from "./filter-state";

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

/** The search as a PostgREST OR group: the title or the company holds its words, in order
 * (ilike, case-insensitive; * is PostgREST's wildcard). searchWords has already removed every
 * character that could end the value, open a new condition or act as a wildcard. */
export function searchFilter(q: string): string | undefined {
  const words = searchWords(q);
  if (words.length === 0) return;
  const pattern = `*${words.join("*")}*`;
  return `(title.ilike.${pattern},company.ilike.${pattern})`;
}

/** Query params for OR groups that must all hold. A request carries one `or` key, so two
 * groups (the search and the page boundary) go in together as and=(or(...),or(...)). */
export function allOf(...groups: (string | undefined)[]): Record<string, string> {
  const list = groups.filter((group): group is string => !!group);
  if (list.length === 0) return {};
  if (list.length === 1) return { or: list[0] };
  return { and: `(${list.map((group) => `or${group}`).join(",")})` };
}
