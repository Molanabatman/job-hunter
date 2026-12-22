import "server-only";
import type { Draft, HomeWorker, Job, Lead, RunRow, SourceRow, UsageRow } from "./data";

// Made-up data for building pages without the database: `DASHBOARD_FIXTURES=1 npm run dev`.
// Never used in production builds (see FIXTURES in data.ts). All names and
// links are invented; addresses use example.com.

const now = Date.now();
const ago = (minutes: number) => new Date(now - minutes * 60_000).toISOString();

function job(n: number, j: Partial<Job>): Job {
  return {
    id: `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`,
    source: "wwr",
    title: "Backend Engineer",
    company: "Acme Analytics",
    location: "Remote",
    country: null,
    is_remote: true,
    remote_scope: "worldwide",
    region_note: null,
    employment_type: "full_time",
    min_years: 2,
    track: "backend",
    tier: 1,
    tags: ["remote"],
    url: `https://jobs.example.com/${n}`,
    apply_url: null,
    posted_at: ago(n * 37),
    first_seen_at: ago(n * 30),
    status: "new",
    status_at: null,
    kind: "manual",
    // Most jobs stay unread by the AI step, as old rows are: no skills, pay or fit.
    skills: null,
    salary: null,
    fit: null,
    fit_missing: null,
    ...j,
  };
}

export const FIXTURE_JOBS: Job[] = [
  job(1, {
    title: "AI Engineer (LLM apps)", company: "Quillfeather Labs", track: "ai_llm", source: "hn", min_years: 1,
    skills: ["Python", "FastAPI", "LangChain", "PostgreSQL", "Docker"], fit: 92, fit_missing: [],
    salary: "$4,000 - $5,500 a month",
  }),
  job(2, {
    title: "Full Stack Developer", company: "Brightpath Health", track: "fullstack", source: "linkedin", employment_type: "contract",
    skills: ["TypeScript", "React", "Node.js", "PostgreSQL", "AWS"], fit: 76, fit_missing: ["AWS"],
  }),
  job(3, {
    title: "React Developer", company: "Northwind Studio", track: "frontend", source: "remoteok", remote_scope: "unclear",
    skills: ["React", "TypeScript", "Next.js", "Tailwind CSS"], fit: 95, fit_missing: [],
  }),
  job(4, {
    title: "Python Automation Developer", company: "Tallgrass Logistics", track: "automation", source: "himalayas",
    tier: 2, remote_scope: "region", region_note: "EU time zones", tags: ["remote", "region"], location: "Remote, Europe",
  }),
  job(5, {
    title: "Backend Engineer, Payments", company: "Ledgerline", track: "backend", source: "ats", tier: 2,
    remote_scope: "region", region_note: "US only", tags: ["remote", "region", "citizenship"], location: "Remote - US",
    apply_url: "https://careers.example.com/ledgerline/5",
  }),
  job(6, {
    title: "MERN Stack Developer", company: "Indus Byte", track: "mern", source: "indeed", tier: 3, is_remote: false,
    remote_scope: null, location: "Lahore, Pakistan", country: "PK", tags: ["pakistan"],
  }),
  job(7, {
    title: "Shopify Developer", company: "Saffron Commerce", track: "seo_web", source: "linkedin", tier: 4, is_remote: false,
    remote_scope: null, location: "Karachi, Pakistan", country: "PK", tags: ["pakistan"], employment_type: "part_time",
  }),
  // A low fit: the post asks mostly for skills the owner lacks (long lists, cut on the card).
  job(8, {
    title: "Junior Software Engineer", company: "Orbit Forms", track: "fullstack", source: "jobicy", min_years: null, employment_type: "internship",
    skills: ["Go", "Kubernetes", "gRPC", "PostgreSQL", "Docker", "Terraform", "Kafka", "Prometheus", "Linux", "Python"],
    fit: 28, fit_missing: ["Go", "Kubernetes", "gRPC", "Terraform", "Kafka", "Prometheus", "Linux"],
  }),
  job(9, {
    title: "n8n Automation Specialist", company: null, track: "ai_automation", source: "wwr", employment_type: "gig",
    tags: ["remote", "unclassified"],
  }),
  job(10, { title: "Computer Vision Engineer", company: "Lumen Robotics", track: "computer_vision", source: "ats", status: "applied", status_at: ago(90) }),
  job(11, { title: "Frontend Engineer", company: "Pinecrest Apps", track: "frontend", status: "skipped", status_at: ago(300) }),
  job(12, { title: "Backend Developer", company: "Harbor Data", track: "backend", status: "sent", status_at: ago(1440), kind: "email" }),
  job(13, { title: "AI Automation Engineer", company: "Kestrel Ops", track: "ai_automation", status: "replied", status_at: ago(2880), kind: "email" }),
  job(17, {
    title: "Engineering role with unconfirmed eligibility", source: "linkedin_apify", location: "Paris, France",
    is_remote: false, remote_scope: null, tags: ["work_arrangement_unclear"], tier: 3,
  }),
  // Remote in a region that takes Pakistan in (pk_open): ranked with the worldwide jobs.
  // Job 4 above is the same track but locked to the EU, so it is hidden by default.
  job(18, {
    title: "Workflow Automation Engineer", company: "Coralbay Works", track: "automation", source: "jobicy",
    remote_scope: "region", region_note: "Remote - APAC", location: "Remote - APAC", tags: ["remote", "region", "pk_open"],
    posted_at: ago(50), first_seen_at: ago(45),
    // A middling fit, and pay worded at length (it must wrap on a phone).
    skills: ["n8n", "Python", "Zapier", "REST APIs", "PostgreSQL"], fit: 64, fit_missing: ["Zapier"],
    salary: "$30 - $45 an hour, paid monthly, for up to 40 hours a week depending on the project load",
  }),
  ...Array.from({ length: 23 }, (_, index) => job(100 + index, {
    title: `Remote Developer ${index + 1}`,
    employment_type: "full-time",
    posted_at: ago(100 + index * 16),
    first_seen_at: ago(100 + index * 16),
  })),
];

export const FIXTURE_SOURCES: SourceRow[] = [
  { id: "arbeitnow", enabled: true, interval_minutes: 60, last_run_at: ago(12), last_ok_at: ago(12), last_count: 300, fail_streak: 0, last_error: null },
  { id: "ats", enabled: true, interval_minutes: 5, last_run_at: ago(2), last_ok_at: ago(2), last_count: 412, fail_streak: 0, last_error: null },
  { id: "hn", enabled: true, interval_minutes: 60, last_run_at: ago(40), last_ok_at: ago(40), last_count: 2, fail_streak: 0, last_error: null },
  { id: "indeed", enabled: true, interval_minutes: 30, last_run_at: ago(7), last_ok_at: ago(7), last_count: 88, fail_streak: 0, last_error: null },
  { id: "linkedin", enabled: true, interval_minutes: 5, last_run_at: ago(2), last_ok_at: ago(185), last_count: 31, fail_streak: 37, last_error: "HTTPStatusError (HTTP 429)" },
  { id: "remotive", enabled: false, interval_minutes: 360, last_run_at: ago(900), last_ok_at: ago(900), last_count: 12, fail_streak: 0, last_error: null },
  { id: "wwr", enabled: true, interval_minutes: 30, last_run_at: ago(20), last_ok_at: ago(20), last_count: 516, fail_streak: 0, last_error: null },
  { id: "wordpress_jobs", kind: "leads", enabled: true, interval_minutes: 30, last_run_at: ago(9), last_ok_at: ago(9), last_nonempty_at: ago(9), last_count: 9, fail_streak: 0, last_error: null },
  { id: "reddit_hiring", kind: "leads", enabled: true, interval_minutes: 30, last_run_at: ago(14), last_ok_at: ago(14), last_nonempty_at: ago(60 * 30), last_count: 0, fail_streak: 0, last_error: null },
  { id: "reddit_phrases", kind: "leads", enabled: false, interval_minutes: 120, last_run_at: null, last_ok_at: null, last_nonempty_at: null, last_count: null, fail_streak: 0, last_error: null },
];

export const FIXTURE_RUNS: RunRow[] = Array.from({ length: 30 }, (_, i) => ({
  id: 1000 - i,
  started_at: ago(2 + i * 5),
  finished_at: ago(1 + i * 5),
  trigger: i % 3 === 2 ? "backup" : "clock",
  stats: { totals: { sources: 3 + (i % 4), failed: i % 7 === 0 ? 1 : 0, written: i % 5, unclassified: 0, leads: i % 3 === 0 ? 1 : 0, alerted: 0 } },
}));

export const FIXTURE_HOME_WORKER: HomeWorker = {
  seen_at: ago(4), ok_at: ago(4), last: "ok", rounds_24h: 96, requests_24h: 1010, refused_24h: 7, written_24h: 41,
};

const today = new Date().toISOString().slice(0, 10);
export const FIXTURE_USAGE: UsageRow[] = [
  { day: today, key: "llm:gemini", amount: 143 },
  { day: today, key: "llm:openrouter", amount: 4 },
  { day: today, key: "apify:usd", amount: 1.25 },
  { day: today, key: "apify2:reddit_leads", amount: 0.84 },
  { day: today, key: "apify3:tests", amount: 0.01 },
];

// Made-up project leads: invented posts, example.com links, no real people or businesses.
function lead(n: number, l: Partial<Lead>): Lead {
  return {
    id: `00000000-0000-4000-9000-${String(n).padStart(12, "0")}`,
    source: "reddit_hiring",
    url: `https://forum.example.com/t/${n}`,
    place: "r/example_hiring",
    title: "Need a booking website for a small studio",
    body: "We run a small studio and want online booking with payments.\n\nBudget around $600. DM me with past work.",
    posted_at: ago(n * 23),
    first_seen_at: ago(n * 23 - 3),
    replies: n % 4,
    other_urls: [],
    work_kind: "website",
    summary: "A booking website with online payments for a small studio.",
    budget_text: "$600",
    budget_usd: 600,
    budget_type: "fixed",
    deadline_text: null,
    location_limit: null,
    flags: [],
    route: "direct_message",
    route_detail: null,
    score: 70,
    alerted_at: null,
    status: "new",
    status_at: null,
    answered_at: null,
    business_name: null,
    business_url: null,
    reply_instruction: null,
    lane_result: null,
    brief: null,
    draft: null,
    ...l,
  };
}

// A made-up brief and drafts (portfolio.example.com stands in for the owner's projects file).
const SHOP_BRIEF: Lead["brief"] = {
  host: "shop.example.com",
  url: "https://shop.example.com/",
  lines: [
    { label: "Sells", text: "Handmade candles and gift boxes", url: "https://shop.example.com/" },
    { label: "Customers", text: "Gift buyers ordering online", url: "https://shop.example.com/about" },
    { label: "Problem", text: "The checkout page asks for an account before payment", url: "https://shop.example.com/checkout" },
    { label: "Built with", text: "WordPress", url: "https://shop.example.com/" },
    { label: "Built with", text: "WooCommerce", url: "https://shop.example.com/" },
    { label: "Contact", text: "Contact form", url: "https://shop.example.com/contact" },
    { label: "Mobile scores", text: "speed 38/100, SEO 91/100", url: "https://pagespeed.web.dev/analysis?url=https%3A%2F%2Fshop.example.com%2F" },
  ],
  contact: { kind: "form", value: "Contact form", url: "https://shop.example.com/contact" },
  speed: { performance: 38, seo: 91, url: "https://pagespeed.web.dev/analysis?url=https%3A%2F%2Fshop.example.com%2F" },
  pages: ["https://shop.example.com/", "https://shop.example.com/about", "https://shop.example.com/contact"],
  stopped: null,
  read_at: ago(15),
};

const SHOP_DRAFT: Lead["draft"] = {
  first_lines: [
    "A checkout that fails on mobile usually loses the sale at the payment step, so I'd start by testing that on a real phone.",
    "Your checkout asks for an account before payment; letting guests pay first often fixes mobile drop-off on its own.",
  ],
  first_line_source: "post",
  parts: [
    { text: "I built a WooCommerce shop with a one-page checkout and card payments. https://portfolio.example.com/shop-checkout", source: "project:shop-checkout" },
    { text: "How I'd do it: 1) Reproduce the mobile failure and read the error logs. 2) Fix it and enable guest checkout. 3) Cut slow plugins and test the speed again.", source: "post" },
  ],
  project_id: "shop-checkout",
  words: 74,
  model: "gemini:flash-lite",
  made_at: ago(14),
};

export const FIXTURE_LEADS: Lead[] = [
  lead(1, { score: 92, alerted_at: ago(20), source: "wordpress_jobs", place: "jobs.wordpress.net",
    title: "WooCommerce checkout fix and speed-up", work_kind: "website", budget_text: "$800 - $1,200 USD", budget_usd: 1200,
    summary: "Fix a failing mobile checkout and speed up a WooCommerce shop.", route: "email_or_form",
    route_detail: "shop-jobs@example.com", replies: null, deadline_text: "Within two weeks",
    body: "Company: Example Shop\nJob type: Project\nBudget: $800 - $1,200 USD\n\nOur checkout fails on mobile. We need it fixed and the shop made faster. Site: https://shop.example.com",
    business_name: "Example Shop", business_url: "https://shop.example.com/", brief: SHOP_BRIEF, draft: SHOP_DRAFT }),
  lead(2, { score: 81, title: "[Hiring] n8n workflow to sync orders to a sheet", work_kind: "automation", place: "r/example_automation",
    summary: "An n8n flow that copies new shop orders into a spreadsheet and sends a daily email.", budget_text: "$40/hr", budget_usd: 40,
    budget_type: "hourly", route: "reply_on_post", other_urls: ["https://other.example.com/p/2"],
    reply_instruction: "Start your reply with the word pineapple",
    draft: {
      first_lines: [
        "Copying new orders into a sheet is a good first n8n flow; the daily email can read the same sheet.",
        "Should the daily email list every order, or only totals per product?",
      ],
      first_line_source: "post",
      parts: [
        { text: "I built an n8n flow that copies shop orders into a shared sheet within a minute. https://portfolio.example.com/order-sync", source: "project:order-sync" },
        { text: "Which shop platform are the orders coming from?", source: "post" },
      ],
      project_id: "order-sync",
      words: 49,
      model: "openrouter:free",
      made_at: ago(40),
    } }),
  lead(3, { score: 74, title: "Looking for someone to build an AI receptionist", work_kind: "ai_automation", source: "reddit_phrases",
    place: "r/example_smallbusiness", summary: "A voice agent that answers calls and books appointments for a clinic.",
    budget_text: null, budget_usd: null, budget_type: null, location_limit: "EST overlap", flags: ["location_limit"],
    business_url: "https://clinic.example.org/",
    brief: { host: "clinic.example.org", url: "https://clinic.example.org/", lines: [], contact: null, speed: null, pages: [],
      stopped: "robots", read_at: ago(60) } }),
  lead(4, { score: 52, title: "need app dev", work_kind: "mobile_app", summary: "A mobile app; few details given.", budget_text: null,
    budget_usd: null, budget_type: null, flags: ["vague"], replies: 14 }),
  lead(5, { score: 38, title: "Website for my agency (bids only)", route: "bid_only", work_kind: "website",
    summary: "A five-page site for a small agency.", budget_text: "₹15k", budget_usd: 172, replies: 6 }),
  lead(6, { status: "replied", status_at: ago(90), score: 77, title: "Shopify theme tweaks", work_kind: "website",
    summary: "Small changes to a Shopify theme's product page.", route: "direct_message" }),
  lead(7, { status: "replied", status_at: ago(300), answered_at: ago(200), score: 85, title: "Make.com scenario for lead intake",
    work_kind: "automation", summary: "Route form leads from a website into a CRM with Make.", route: "email_or_form",
    route_detail: "https://forms.example.com/apply" }),
  lead(8, { status: "won", status_at: ago(2000), answered_at: ago(2500), score: 88, title: "Internal dashboard for a small team",
    work_kind: "fullstack", summary: "A small web dashboard over an existing database." }),
  lead(9, { status: "skipped", status_at: ago(400), score: 45, title: "Logo and website", work_kind: "website",
    summary: "A logo and a one-page site.", flags: ["copy_paste"] }),
  lead(10, { score: 66, title: "Booking form for a tutoring site", work_kind: "website", source: "freelancer",
    place: "Freelancer.com", route: "free_bid", summary: "Add a lesson booking form with card payments to a tutoring site.",
    budget_text: "$250 - $750 USD, fixed price", budget_usd: 750, budget_type: "fixed", replies: 6,
    draft: {
      first_lines: [
        "Lesson booking with payment up front cuts no-shows, so the form should take the card before it confirms a slot.",
        "Should students pick a tutor first, or just a time slot?",
      ],
      first_line_source: "post",
      parts: [
        { text: "I built a booking website for a small studio with a class timetable and card payments.", source: "project:studio-booking" },
        { text: "Which payment provider does the site use today?", source: "post" },
      ],
      project_id: "studio-booking",
      no_link: true,
      words: 45,
      model: "gemini:free",
      made_at: ago(30),
    } }),
  // The Upwork lane: a named business with a public contact route, a bid-only lead, and a
  // business already contacted (all made up).
  lead(11, { score: 78, title: "Online booking for our yoga studio", source: "upwork", place: "Upwork", work_kind: "website",
    url: "https://www.upwork.com/jobs/~021000000000000000011", summary: "Online booking with card payments for a yoga studio.",
    budget_text: "$800, fixed price", budget_usd: 800, budget_type: "fixed", replies: 3, route: "outside_contact",
    route_detail: "info@lotus.example.com", business_name: "Lotus Example Studio", business_url: "https://lotus.example.com/",
    lane_result: "named_business",
    draft: {
      seen_line: "I saw your post about online booking for your studio.",
      subject: "Online booking for your studio",
      first_lines: [
        "Double bookings usually come from two calendars, so one schedule for every room fixes most of it.",
        "Do members book single classes, or buy packs first?",
      ],
      first_line_source: "post",
      parts: [
        { text: "I built a booking website for a small studio with a class timetable and card payments. https://portfolio.example.com/studio-booking", source: "project:studio-booking" },
        { text: "Which payment provider do you use today?", source: "post" },
      ],
      project_id: "studio-booking",
      no_link: false,
      words: 62,
      model: "gemini:free",
      made_at: ago(25),
    } }),
  lead(12, { score: 64, title: "Fix a slow WooCommerce checkout", source: "upwork", place: "Upwork", work_kind: "website",
    url: "https://www.upwork.com/jobs/~021000000000000000012", summary: "Speed up a slow WooCommerce checkout.",
    budget_text: "$300, fixed price", budget_usd: 300, replies: 2, route: "bid_only", lane_result: "bid_only" }),
  lead(13, { score: 71, title: "Bakery order form with delivery slots", source: "upwork", place: "Upwork", work_kind: "website",
    url: "https://www.upwork.com/jobs/~021000000000000000013", summary: "An order form with delivery slots for a bakery.",
    replies: 1, route: "outside_contact", route_detail: "https://bakery.example.net/contact",
    business_name: "Example Bakery", business_url: "https://bakery.example.net/", lane_result: "named_business" }),
  lead(14, { status: "replied", status_at: ago(2000), score: 69, title: "Bakery website refresh", source: "upwork", place: "Upwork",
    route: "outside_contact", route_detail: "https://bakery.example.net/contact", business_url: "https://bakery.example.net/",
    lane_result: "named_business" }),
];

export const FIXTURE_DRAFTS: Draft[] = [14, 15, 16].map((n, i) => ({
  id: `11111111-0000-4000-8000-${String(n).padStart(12, "0")}`,
  job_id: `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`,
  to_email: ["jobs@acme.example.com", "dana@brightpath.example.com", "hiring@ledgerline.example.com"][i],
  to_name: [null, "Dana", null][i],
  subject: ["Backend Engineer: backend engineer", "AI Engineer: AI engineer", "React Developer: React developer"][i],
  body: [
    "Hi Acme team,\n\nI saw you are moving billing to event queues.\n\nMade-up body text.\n\nSam Example",
    "Hi Dana,\n\nMade-up body text without a hook.\n\nSam Example",
    "Hi there,\n\nI saw your checkout is moving to Next.js.\n\nMade-up body text.\n\nSam Example",
  ][i],
  hook: ["I saw you are moving billing to event queues.", null, "I saw your checkout is moving to Next.js."][i],
  cv_file: ["Backend_CV.pdf", "AI_Engineer_CV.pdf", "Frontend_CV.pdf"][i],
  state: "ready",
  edited: false,
  error: null,
  created_at: ago([20, 90, 3000][i]),
}));

FIXTURE_JOBS.push(
  job(14, { title: "Backend Engineer", company: "Acme Analytics", kind: "email", source: "hn",
    skills: ["Python", "Django", "PostgreSQL", "Redis"], fit: 81, fit_missing: ["Redis"] }),
  job(15, { title: "AI Engineer", company: "Brightpath Health", track: "ai_llm", kind: "email", tier: 2,
    remote_scope: "region", region_note: "EU time zones", tags: ["remote", "region"] }),
  job(16, { title: "React Developer", company: "Ledgerline", track: "frontend", kind: "email", posted_at: ago(3000) }),
);
