// Shared display helpers. All times are stored in UTC and shown in
// Asia/Karachi (SPEC.md section 5). Safe on server and client.

export const TIME_ZONE = "Asia/Karachi";

const dateTime = new Intl.DateTimeFormat("en-GB", {
  timeZone: TIME_ZONE,
  day: "numeric",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});

/** "14 Dec, 15:42" in Karachi time, or "never". */
export function karachiTime(iso: string | null | undefined): string {
  if (!iso) return "never";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "unknown" : dateTime.format(d);
}

/** "just now", "12 min ago", "3 h ago", "2 d ago". */
export function ago(iso: string | null | undefined, now: number = Date.now()): string {
  if (!iso) return "never";
  const ms = now - new Date(iso).getTime();
  if (!Number.isFinite(ms)) return "unknown";
  const minutes = Math.floor(ms / 60_000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 48) return `${hours} h ago`;
  return `${Math.floor(hours / 24)} d ago`;
}

/** Public source names, for attribution on job cards (several boards ask for it). */
export const SOURCE_LABELS: Record<string, string> = {
  linkedin: "LinkedIn",
  linkedin_home: "LinkedIn (home worker)",
  indeed: "Indeed",
  hn: "Hacker News",
  ats: "Company board",
  remoteok: "Remote OK",
  remotive: "Remotive",
  wwr: "We Work Remotely",
  workingnomads: "Working Nomads",
  himalayas: "Himalayas",
  arbeitnow: "Arbeitnow",
  jobicy: "Jobicy",
  glassdoor: "Glassdoor",
  linkedin_apify: "LinkedIn (Apify)",
  reddit: "Reddit jobs",
  x: "X",
  wordpress_jobs: "jobs.wordpress.net",
  reddit_hiring: "Reddit hiring",
  reddit_hiring_slow: "Reddit hiring (quiet)",
  reddit_phrases: "Reddit search",
  freelancer: "Freelancer.com",
  peopleperhour: "PeoplePerHour",
  linkedin_posts: "LinkedIn posts",
  facebook_groups: "Facebook groups",
};

export function sourceLabel(id: string): string {
  return SOURCE_LABELS[id] ?? id;
}
