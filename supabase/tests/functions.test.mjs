// Tests for the sending guards and collector helpers, on an in-process Postgres
// (PGlite). Migration 3 (pg_cron, storage) needs Supabase and is not loaded here.
// Run: cd supabase/tests && npm install && npm test

import { test, beforeEach } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { PGlite } from "@electric-sql/pglite";

const MIGRATIONS = join(dirname(fileURLToPath(import.meta.url)), "..", "migrations");
const SQL = ["20261214000001_schema.sql", "20261214000002_functions.sql"].map((f) =>
  readFileSync(join(MIGRATIONS, f), "utf8"),
);

let db;

beforeEach(async () => {
  db = new PGlite();
  // Supabase's API roles.
  await db.exec(`
    create role anon nologin; create role authenticated nologin;
    create role service_role nologin bypassrls;
  `);
  for (const sql of SQL) await db.exec(sql);
  await db.exec(`insert into sources (id, interval_minutes) values ('hn', 60);`);
});

let n = 0;
async function draft(email, { state = "ready", claimedAgo = null, company = "Acme" } = {}) {
  n += 1;
  const job = await db.query(
    `insert into jobs (source, source_id, fingerprint, url, title, company, tier, kind)
     values ('hn', $1, 'fp', 'https://example.com', 'Engineer', $2, 1, 'email') returning id`,
    [`id${n}`, company],
  );
  const claimed = claimedAgo === null ? null : `now() - interval '${claimedAgo} seconds'`;
  const res = await db.query(
    `insert into drafts (job_id, to_email, subject, body, cv_file, state, claimed_at)
     values ($1, $2, 's', 'b', 'cv.pdf', $3, ${claimed ?? "null"}) returning id`,
    [job.rows[0].id, email, state],
  );
  return res.rows[0].id;
}

const claim = async (id, allowRepeat = false) =>
  (await db.query("select claim_send($1, $2) as r", [id, allowRepeat])).rows[0].r;
const setting = (key, value) =>
  db.query("update settings set value = $2::jsonb where key = $1", [key, JSON.stringify(value)]);
const stateOf = async (id) =>
  (await db.query("select state from drafts where id = $1", [id])).rows[0].state;

test("a ready draft is claimed and moves to sending", async () => {
  const id = await draft("a@example.com");
  const r = await claim(id);
  assert.equal(r.ok, true);
  assert.equal(r.to_email, "a@example.com");
  assert.equal(await stateOf(id), "sending");
});

test("a second click on the same draft is refused", async () => {
  const id = await draft("a@example.com");
  assert.equal((await claim(id)).ok, true);
  const r = await claim(id);
  assert.equal(r.ok, false);
  assert.equal(r.reason, "not_ready");
});

test("a second draft right after the first waits for the gap", async () => {
  const a = await draft("a@example.com");
  const b = await draft("b@example.com");
  assert.equal((await claim(a)).ok, true);
  const r = await claim(b);
  assert.equal(r.reason, "min_gap");
  assert.ok(r.wait_seconds > 40 && r.wait_seconds <= 45);
});

test("the gap cannot be set below 45 seconds", async () => {
  await setting("min_gap_seconds", 5);
  await draft("old@example.com", { state: "sent", claimedAgo: 20 });
  const r = await claim(await draft("b@example.com"));
  assert.equal(r.reason, "min_gap");
});

test("a raised gap is respected", async () => {
  await setting("min_gap_seconds", 120);
  await draft("old@example.com", { state: "sent", claimedAgo: 60 });
  assert.equal((await claim(await draft("b@example.com"))).reason, "min_gap");
});

test("after the gap the next send is allowed", async () => {
  await draft("old@example.com", { state: "sent", claimedAgo: 50 });
  assert.equal((await claim(await draft("b@example.com"))).ok, true);
});

test("the daily cap from settings is enforced", async () => {
  await setting("daily_cap", 2);
  await draft("x1@example.com", { state: "sent", claimedAgo: 300 });
  await draft("x2@example.com", { state: "sent", claimedAgo: 200 });
  const r = await claim(await draft("b@example.com"));
  assert.equal(r.reason, "daily_cap");
  assert.equal(r.cap, 2);
});

test("the cap never goes above 50, whatever the setting", async () => {
  await setting("daily_cap", 500);
  // 50 sends today, spaced out; keep them inside today's Asia/Karachi day.
  await db.exec(`
    insert into jobs (source, source_id, fingerprint, url, title, tier, kind)
      select 'hn', 'bulk' || g, 'fp', 'https://example.com', 'Engineer', 1, 'email' from generate_series(1, 50) g;
    insert into drafts (job_id, to_email, subject, body, cv_file, state, claimed_at)
      select j.id, 'bulk' || row_number() over () || '@example.com', 's', 'b', 'cv.pdf', 'sent',
             greatest(date_trunc('day', now() at time zone 'Asia/Karachi') at time zone 'Asia/Karachi',
                      now() - interval '1 hour')
        from jobs j where j.source_id like 'bulk%';
  `);
  const r = await claim(await draft("b@example.com"));
  assert.equal(r.reason, "daily_cap");
  assert.equal(r.cap, 50);
});

test("sends from an earlier Asia/Karachi day do not count", async () => {
  await setting("daily_cap", 1);
  await draft("y@example.com", { state: "sent", claimedAgo: 60 * 60 * 25 });
  assert.equal((await claim(await draft("b@example.com"))).ok, true);
});

test("an address already emailed is refused unless overridden", async () => {
  await draft("same@example.com", { state: "sent", claimedAgo: 100 });
  const id = await draft("SAME@example.com");
  assert.equal((await claim(id)).reason, "already_emailed");
  assert.equal((await claim(id, true)).ok, true);
});

test("paused sending refuses everything", async () => {
  await setting("sending_paused", true);
  assert.equal((await claim(await draft("a@example.com"))).reason, "paused");
});

test("a blocked domain, subdomain, address or company is refused", async () => {
  await db.exec(`insert into blocklist values ('domain', 'blocked.example'), ('email', 'who@example.org'),
                                              ('company', 'Blocked Co')`);
  assert.equal((await claim(await draft("x@blocked.example"))).reason, "blocked");
  assert.equal((await claim(await draft("x@mail.blocked.example"))).reason, "blocked");
  assert.equal((await claim(await draft("who@example.org"))).reason, "blocked");
  assert.equal((await claim(await draft("x@fine.example", { company: "blocked co" }))).reason, "blocked");
});

test("finish_send records the send and moves the job to sent", async () => {
  const id = await draft("a@example.com");
  await claim(id);
  const r = (await db.query("select finish_send($1, 'msg-1') as r", [id])).rows[0].r;
  assert.equal(r.ok, true);
  const row = (await db.query(
    "select d.state, d.message_id, d.sent_at, j.status from drafts d join jobs j on j.id = d.job_id where d.id = $1",
    [id],
  )).rows[0];
  assert.deepEqual([row.state, row.message_id, row.status], ["sent", "msg-1", "sent"]);
  assert.ok(row.sent_at);
});

test("a test-mode send leaves the draft ready and the job new", async () => {
  const id = await draft("a@example.com");
  await claim(id);
  await db.query("select finish_send($1, 'msg-t', true)", [id]);
  const row = (await db.query(
    "select d.state, d.claimed_at, j.status from drafts d join jobs j on j.id = d.job_id where d.id = $1",
    [id],
  )).rows[0];
  assert.deepEqual([row.state, row.claimed_at, row.status], ["ready", null, "new"]);
});

test("fail_send marks failed, and retry puts it back", async () => {
  const id = await draft("a@example.com");
  await claim(id);
  await db.query("select fail_send($1, 'smtp 535')", [id]);
  assert.equal(await stateOf(id), "failed");
  assert.equal((await db.query("select retry_draft($1) as r", [id])).rows[0].r.ok, true);
  assert.equal(await stateOf(id), "ready");
});

test("finish and fail only act on a draft that is sending", async () => {
  const id = await draft("a@example.com");
  assert.equal((await db.query("select finish_send($1, 'm') as r", [id])).rows[0].r.reason, "not_sending");
  assert.equal((await db.query("select fail_send($1, 'e') as r", [id])).rows[0].r.reason, "not_sending");
});

test("seen helpers and usage counter", async () => {
  await db.query("select mark_seen($1)", [["hn:1", "hn:2", "hn:2"]]);
  const unseen = (await db.query("select * from filter_unseen($1) as k order by k", [["hn:1", "hn:3", "hn:4"]]))
    .rows.map((r) => r.k);
  assert.deepEqual(unseen, ["hn:3", "hn:4"]);
  await db.query("select add_usage(current_date, 'gemini', 1)");
  const total = (await db.query("select add_usage(current_date, 'gemini', 2) as t")).rows[0].t;
  assert.equal(Number(total), 3);
});

test("the manual feed ranks eligibility and clears legacy Apify remote labels", async () => {
  await db.exec(`
    insert into sources (id, interval_minutes) values ('linkedin_apify', 120);
    insert into jobs (source, source_id, fingerprint, url, title, tier, kind, is_remote, remote_scope, tags, country)
    values
      ('hn', 'worldwide', 'a', 'https://example.com', 'Worldwide role', 1, 'manual', true, 'worldwide', '{remote}', null),
      ('hn', 'pakistan', 'b', 'https://example.com', 'Pakistan role', 3, 'manual', false, null, '{}', 'PK'),
      ('hn', 'restricted', 'c', 'https://example.com', 'Restricted role', 2, 'manual', true, 'region', '{remote}', null),
      ('linkedin_apify', 'legacy', 'd', 'https://example.com', 'Legacy role', 1, 'manual', true, 'worldwide', '{remote}', null),
      ('linkedin_apify', 'verified', 'e', 'https://example.com', 'Verified role', 1, 'manual', true, 'worldwide', '{remote,remote_evidence}', null),
      ('hn', 'draft', 'f', 'https://example.com', 'Draft role', 1, 'email', true, 'worldwide', '{remote}', null);
  `);
  await db.exec(readFileSync(join(MIGRATIONS, "20261216000005_job_feed.sql"), "utf8"));
  await db.exec("set role service_role");
  const feed = await db.query(`
    select source_id, feed_pakistan, feed_remote, feed_priority, is_remote
    from manual_job_feed order by feed_priority, source_id
  `);
  assert.deepEqual(feed.rows, [
    { source_id: "pakistan", feed_pakistan: true, feed_remote: false, feed_priority: 0, is_remote: false },
    { source_id: "verified", feed_pakistan: false, feed_remote: true, feed_priority: 0, is_remote: true },
    { source_id: "worldwide", feed_pakistan: false, feed_remote: true, feed_priority: 0, is_remote: true },
    { source_id: "legacy", feed_pakistan: false, feed_remote: true, feed_priority: 1, is_remote: false },
    { source_id: "restricted", feed_pakistan: false, feed_remote: true, feed_priority: 2, is_remote: true },
  ]);
  await db.exec("set role anon");
  await assert.rejects(db.query("select * from manual_job_feed"), { code: "42501" });
  await db.exec("set role authenticated");
  await assert.rejects(db.query("select * from manual_job_feed"), { code: "42501" });
});

test("the public API roles can read no table and call no function", async () => {
  const id = await draft("a@example.com");
  for (const role of ["anon", "authenticated"]) {
    await db.exec(`set role ${role}`);
    await assert.rejects(db.query("select * from drafts"), /permission denied/);
    await assert.rejects(db.query("select claim_send($1)", [id]), /permission denied/);
    await assert.rejects(db.query("select filter_unseen(array['x'])"), /permission denied/);
    await db.exec("reset role");
  }
  await db.exec("set role service_role");
  assert.equal((await claim(id)).ok, true);
  await db.exec("reset role");
});

test("review drafts update eligible jobs atomically and are safe to retry", async () => {
  await db.exec(readFileSync(join(MIGRATIONS, "20261217000006_cooldown_evidence.sql"), "utf8"));
  const jobs = (await db.query(`
    insert into jobs (source, source_id, fingerprint, url, title, tier, kind, status)
    values ('hn', 'new', 'a', 'https://example.com', 'Engineer', 1, 'manual', 'new'),
           ('hn', 'skipped', 'b', 'https://example.com', 'Designer', 1, 'manual', 'skipped')
    returning id, status
  `)).rows;
  const rows = jobs.map(({ id }) => ({ job_id: id, to_email: "jobs@example.com", subject: "Application", body: "Body",
    cv_file: "cv.pdf", application_evidence: "Apply by email to jobs@example.com" }));
  const eligible = jobs.find((job) => job.status === "new").id;
  await db.exec("set role service_role");
  const create = () => db.query("select * from create_review_drafts($1::jsonb)", [JSON.stringify(rows)]);
  assert.deepEqual((await create()).rows.map((row) => row.job_id), [eligible]);
  assert.deepEqual((await create()).rows, []);
  const review = await db.query(`select job_id, application_evidence, kind, state
    from drafts d join jobs j on j.id = d.job_id`);
  assert.deepEqual(review.rows, [{ job_id: eligible, application_evidence: rows[0].application_evidence,
    kind: "email", state: "ready" }]);
});

test("only the service role can create review drafts", async () => {
  await db.exec(readFileSync(join(MIGRATIONS, "20261217000006_cooldown_evidence.sql"), "utf8"));
  for (const role of ["anon", "authenticated"]) {
    await db.exec(`set role ${role}`);
    await assert.rejects(db.query("select create_review_drafts('[]')"), { code: "42501" });
  }
  await db.exec("set role service_role");
  assert.deepEqual((await db.query("select * from create_review_drafts('[]')")).rows, []);
});

// ---- Project leads (migration 7) ----

async function loadLeads() {
  for (const f of ["20261216000005_job_feed.sql", "20261217000006_cooldown_evidence.sql", "20261220000007_leads.sql",
                   "20261220000008_lead_drafts.sql", "20261221000009_upwork_lane.sql"]) {
    await db.exec(readFileSync(join(MIGRATIONS, f), "utf8"));
  }
  await db.exec(`insert into sources (id, interval_minutes, kind) values ('forum_a', 15, 'leads'), ('forum_b', 15, 'leads');`);
}

function leadRow(source, sourceId, extra = {}) {
  return {
    source, source_id: sourceId, fingerprint: "fp1", url: `https://forum.example.com/${source}/${sourceId}`,
    place: "Example forum", title: "Need a booking site", body: "Made-up request text.",
    posted_at: new Date().toISOString(), replies: 2, work_kind: "website", summary: "A booking website",
    budget_text: "$500", budget_usd: 500, budget_type: "fixed", deadline_text: null, location_limit: null,
    flags: [], route: "email_or_form", route_detail: "hello@example.com", score: 81, classified_by: "test",
    ...extra,
  };
}

const events = async () =>
  (await db.query("select source, event, score, route from lead_events order by id")).rows;

test("create_leads saves new leads once and logs each as found", async () => {
  await loadLeads();
  await db.exec("set role service_role");
  const rows = [leadRow("forum_a", "1"), leadRow("forum_a", "2", { fingerprint: "fp2", score: 40, route: "reply_on_post" })];
  const first = (await db.query("select * from create_leads($1::jsonb)", [JSON.stringify(rows)])).rows;
  assert.deepEqual(first.map((r) => r.source_id).sort(), ["1", "2"]);
  const again = (await db.query("select * from create_leads($1::jsonb)", [JSON.stringify(rows)])).rows;
  assert.deepEqual(again, []);
  assert.deepEqual(await events(), [
    { source: "forum_a", event: "found", score: 81, route: "email_or_form" },
    { source: "forum_a", event: "found", score: 40, route: "reply_on_post" },
  ]);
  const lead = (await db.query("select status, flags, other_urls, alerted_at from leads where source_id = '1'")).rows[0];
  assert.deepEqual(lead, { status: "new", flags: [], other_urls: [], alerted_at: null });
});

test("a cross-post adds its link to the earliest lead, once", async () => {
  await loadLeads();
  await db.exec("set role service_role");
  await db.query("select * from create_leads($1::jsonb)", [JSON.stringify([leadRow("forum_a", "1")])]);
  const copy = [{ fingerprint: "fp1", url: "https://forum.example.com/forum_b/9" }];
  assert.equal((await db.query("select add_lead_copies($1::jsonb) as n", [JSON.stringify(copy)])).rows[0].n, 1);
  assert.equal((await db.query("select add_lead_copies($1::jsonb) as n", [JSON.stringify(copy)])).rows[0].n, 0);
  const own = [{ fingerprint: "fp1", url: "https://forum.example.com/forum_a/1" }];
  assert.equal((await db.query("select add_lead_copies($1::jsonb) as n", [JSON.stringify(own)])).rows[0].n, 0);
  const urls = (await db.query("select other_urls from leads")).rows[0].other_urls;
  assert.deepEqual(urls, ["https://forum.example.com/forum_b/9"]);
});

test("an alert is recorded once per lead", async () => {
  await loadLeads();
  await db.exec("set role service_role");
  const [{ id }] = (await db.query("select * from create_leads($1::jsonb)", [JSON.stringify([leadRow("forum_a", "1")])])).rows;
  assert.equal((await db.query("select mark_lead_alerted($1) as r", [id])).rows[0].r, true);
  assert.equal((await db.query("select mark_lead_alerted($1) as r", [id])).rows[0].r, false);
  assert.deepEqual((await events()).map((e) => e.event), ["found", "alerted"]);
});

test("the owner's lead buttons change the status and log each change", async () => {
  await loadLeads();
  await db.exec("set role service_role");
  const [{ id }] = (await db.query("select * from create_leads($1::jsonb)", [JSON.stringify([leadRow("forum_a", "1")])])).rows;
  const act = async (action) => (await db.query("select lead_action($1, $2) as r", [id, action])).rows[0].r;
  assert.deepEqual(await act("answered"), { ok: true, status: "replied", changed: true });
  assert.deepEqual(await act("replied"), { ok: true, status: "replied", changed: false });
  assert.deepEqual(await act("won"), { ok: true, status: "won", changed: true });
  assert.deepEqual(await act("reopen"), { ok: true, status: "new", changed: true });
  assert.deepEqual(await act("delete"), { ok: false, reason: "unknown_action" });
  assert.deepEqual((await db.query("select lead_action(gen_random_uuid(), 'won') as r")).rows[0].r, { ok: false, reason: "not_found" });
  const lead = (await db.query("select status, answered_at is not null as answered from leads")).rows[0];
  assert.deepEqual(lead, { status: "new", answered: true });
  assert.deepEqual((await events()).map((e) => e.event), ["found", "answered", "won", "reopened"]);
});

test("the public API roles cannot touch leads", async () => {
  await loadLeads();
  for (const role of ["anon", "authenticated"]) {
    await db.exec(`set role ${role}`);
    await assert.rejects(db.query("select * from leads"), { code: "42501" });
    await assert.rejects(db.query("select * from lead_events"), { code: "42501" });
    await assert.rejects(db.query("select * from create_leads('[]')"), { code: "42501" });
    await assert.rejects(db.query("select add_lead_copies('[]')"), { code: "42501" });
    await assert.rejects(db.query("select mark_lead_alerted(gen_random_uuid())"), { code: "42501" });
    await assert.rejects(db.query("select lead_action(gen_random_uuid(), 'won')"), { code: "42501" });
    await db.exec("reset role");
  }
  const settings = (await db.query(
    "select key, value from settings where key like 'lead_%' order by key")).rows;
  assert.deepEqual(settings, [
    { key: "lead_alert_min_score", value: 70 },
    { key: "lead_alerts_daily_max", value: 5 },
    { key: "lead_draft_min_score", value: 60 },
    { key: "lead_summary_hour", value: 21 },
  ]);
});

// ---- M15: drafts, briefs and the owner's projects (migration 8) ----

function project(id, extra = {}) {
  return {
    id, title: `Made-up project ${id}`, link: `https://portfolio.example.com/${id}`, kinds: ["website"],
    stack: ["Next.js"], built: "A made-up booking site.", price_min_usd: 300, price_max_usd: 900,
    delivery_min_days: 5, delivery_max_days: 14, ...extra,
  };
}

test("create_leads saves the business, the reply instruction and the quote flag", async () => {
  await loadLeads();
  await db.exec("set role service_role");
  const row = leadRow("forum_a", "1", {
    business_name: "Example Studio", business_url: "https://studio.example.com", reply_instruction: "Start with the word blue",
    quote_expected: true,
  });
  await db.query("select * from create_leads($1::jsonb)", [JSON.stringify([row, leadRow("forum_a", "2", { fingerprint: "fp2" })])]);
  const rows = (await db.query(
    "select source_id, business_name, business_url, reply_instruction, quote_expected, draft, draft_tries from leads order by source_id")).rows;
  assert.deepEqual(rows, [
    { source_id: "1", business_name: "Example Studio", business_url: "https://studio.example.com",
      reply_instruction: "Start with the word blue", quote_expected: true, draft: null, draft_tries: 0 },
    { source_id: "2", business_name: null, business_url: null, reply_instruction: null, quote_expected: false,
      draft: null, draft_tries: 0 },
  ]);
});

test("replace_owner_projects mirrors the file: adds, updates and removes", async () => {
  await loadLeads();
  await db.exec("set role service_role");
  const load = async (rows) => (await db.query("select replace_owner_projects($1::jsonb) as n", [JSON.stringify(rows)])).rows[0].n;
  assert.equal(await load([project("alpha"), project("beta")]), 2);
  assert.equal(await load([project("beta", { title: "Renamed", stack: ["Django", "Postgres"] }), project("gamma")]), 2);
  const rows = (await db.query("select id, title, stack from owner_projects order by id")).rows;
  assert.deepEqual(rows, [
    { id: "beta", title: "Renamed", stack: ["Django", "Postgres"] },
    { id: "gamma", title: "Made-up project gamma", stack: ["Next.js"] },
  ]);
  await assert.rejects(load([project("Bad Id")]), { code: "23514" });
  await assert.rejects(load([project("delta", { link: "javascript:alert(1)" })]), { code: "23514" });
  await assert.rejects(load([project("delta", { price_min_usd: 900, price_max_usd: 300 })]), { code: "23514" });
});

test("the public API roles cannot touch projects or briefs", async () => {
  await loadLeads();
  for (const role of ["anon", "authenticated"]) {
    await db.exec(`set role ${role}`);
    await assert.rejects(db.query("select * from owner_projects"), { code: "42501" });
    await assert.rejects(db.query("select * from business_briefs"), { code: "42501" });
    await assert.rejects(db.query("select replace_owner_projects('[]')"), { code: "42501" });
    await db.exec("reset role");
  }
});

// ---- M17: the Upwork lane (migration 9) ----

async function upworkLead(sourceId, extra = {}) {
  const row = leadRow("forum_a", sourceId, { fingerprint: `fp-${sourceId}`, route: "bid_only", route_detail: null, ...extra });
  const [{ id }] = (await db.query("select * from create_leads($1::jsonb)", [JSON.stringify([row])])).rows;
  return id;
}
const lane = async (id, result, route, detail = null, key = null, brief = null) =>
  (await db.query("select save_lane_result($1, $2, $3, $4, $5, $6, $7::jsonb) as r",
    [id, result, route, detail, "https://shop.example.com", key, brief === null ? null : JSON.stringify(brief)])).rows[0].r;
const act = async (id, action) => (await db.query("select lead_action($1, $2) as r", [id, action])).rows[0].r;

test("the lane result is saved once, with its route, and logged as routed", async () => {
  await loadLeads();
  await db.exec("set role service_role");
  const id = await upworkLead("1");
  assert.equal(await lane(id, "named_business", "outside_contact", "info@shop.example.com", "shop.example.com", { host: "shop.example.com" }), true);
  assert.equal(await lane(id, "bid_only", "bid_only"), false);                // once only
  const lead = (await db.query(
    "select route, route_detail, lane_result, contact_key, business_url, brief->>'host' as host, lane_at is not null as done from leads")).rows[0];
  assert.deepEqual(lead, { route: "outside_contact", route_detail: "info@shop.example.com", lane_result: "named_business",
    contact_key: "shop.example.com", business_url: "https://shop.example.com", host: "shop.example.com", done: true });
  assert.deepEqual((await events()).map((e) => [e.event, e.route]), [["found", "bid_only"], ["routed", "outside_contact"]]);
});

test("a lane result must match its route", async () => {
  await loadLeads();
  await db.exec("set role service_role");
  const id = await upworkLead("1");
  assert.equal(await lane(id, "bid_only", "outside_contact", "info@shop.example.com"), false);
  assert.equal(await lane(id, "named_business", "bid_only"), false);
  assert.equal(await lane(id, "named_business", "reply_on_post"), false);
  assert.equal(await lane(id, "guessed", "outside_contact"), false);
  assert.equal(await lane(id, "business_contacted", "bid_only", null, "shop.example.com"), true);
  assert.deepEqual((await db.query("select route, route_detail from leads")).rows[0], { route: "bid_only", route_detail: null });
});

test("outside contacts: at most 5 replied a day, and one per business", async () => {
  await loadLeads();
  await db.exec("set role service_role");
  const ids = [];
  for (let i = 1; i <= 7; i += 1) {
    const id = await upworkLead(String(i));
    await lane(id, "named_business", "outside_contact", `info@shop${i}.example.com`, `shop${i}.example.com`);
    ids.push(id);
  }
  for (const id of ids.slice(0, 5)) assert.equal((await act(id, "replied")).ok, true);
  assert.equal((await db.query("select outside_contacts_today() as n")).rows[0].n, 5);
  assert.deepEqual(await act(ids[5], "replied"), { ok: false, reason: "outside_contact_daily_limit" });
  // Contacts from an earlier Karachi day do not count.
  await db.exec("update lead_events set at = now() - interval '2 days' where event = 'replied'");
  assert.equal((await act(ids[5], "replied")).ok, true);
  // A second lead from a business already contacted is refused, even on a new day.
  const again = await upworkLead("8");
  await lane(again, "named_business", "outside_contact", "info@shop1.example.com", "shop1.example.com");
  assert.deepEqual(await act(again, "replied"), { ok: false, reason: "business_already_contacted" });
  // Skip, won and lost are never limited; other routes are never limited.
  assert.equal((await act(again, "skipped")).ok, true);
  const other = (await db.query("select * from create_leads($1::jsonb)", [JSON.stringify([leadRow("forum_b", "9", { fingerprint: "fp9" })])])).rows[0].id;
  await db.exec("update lead_events set at = now() where event = 'replied'");
  assert.equal((await act(other, "replied")).ok, true);
});

test("the public API roles cannot call the lane functions", async () => {
  await loadLeads();
  for (const role of ["anon", "authenticated"]) {
    await db.exec(`set role ${role}`);
    await assert.rejects(db.query("select save_lane_result(gen_random_uuid(), 'bid_only', 'bid_only', null, null, null, null)"), { code: "42501" });
    await assert.rejects(db.query("select outside_contacts_today()"), { code: "42501" });
    await db.exec("reset role");
  }
});

// ---- Home worker (migration 10) ----

test("a home round can be recorded, and an unknown trigger is still refused", async () => {
  const add = (trigger) => db.query("insert into runs (trigger) values ($1) returning id", [trigger]);
  await assert.rejects(add("home"), { code: "23514" });
  await db.exec(readFileSync(join(MIGRATIONS, "20261222000010_home_worker.sql"), "utf8"));
  assert.equal((await add("home")).rows.length, 1);
  for (const trigger of ["clock", "backup", "manual"]) assert.equal((await add(trigger)).rows.length, 1);
  await assert.rejects(add("laptop"), { code: "23514" });
});

// ---- Company boards at scale (migration 11) ----

test("boards of the new systems can be added, each with its own next poll time", async () => {
  const add = (ats, slug, addedBy = "list") =>
    db.query("insert into ats_boards (ats, slug, added_by) values ($1, $2, $3)", [ats, slug, addedBy]);
  await assert.rejects(add("workable", "acme"), { code: "23514" });
  await db.exec(`
    insert into ats_boards (ats, slug, added_by, last_polled_at) values
      ('greenhouse', 'polled', 'seed', now() - interval '3 hours'),
      ('lever', 'never', 'auto', null);
  `);
  await db.exec(readFileSync(join(MIGRATIONS, "20261223000011_board_scale.sql"), "utf8"));

  for (const ats of ["workable", "smartrecruiters", "recruitee", "breezy", "teamtailor", "ashby"]) await add(ats, "acme");
  await assert.rejects(add("workday", "acme"), { code: "23514" });
  await assert.rejects(add("ashby", "other", "guess"), { code: "23514" });

  // Boards from before the change are due at once, the one polled longest ago first.
  const due = await db.query(`
    select slug from ats_boards where enabled and next_poll_at <= now() order by next_poll_at`);
  assert.deepEqual(due.rows.slice(0, 2).map((r) => r.slug), ["never", "polled"]);
  assert.equal(due.rows.length, 8);   // new boards are due from the moment they are added

  const later = await db.query(`
    update ats_boards set next_poll_at = now() + interval '1 day', jobs_open = 12, relevant_open = 2,
      last_fresh_at = now(), last_match_at = now(), last_error = 'HTTPStatusError status=503'
    where slug = 'polled' returning jobs_open, relevant_open`);
  assert.deepEqual(later.rows, [{ jobs_open: 12, relevant_open: 2 }]);
  const left = await db.query("select count(*)::int as n from ats_boards where enabled and next_poll_at <= now()");
  assert.equal(left.rows[0].n, 7);
});

// ---- Open to Pakistan (migration 12) ----

test("a remote job opened to Pakistan ranks with the worldwide jobs", async () => {
  await db.exec(`
    insert into jobs (source, source_id, fingerprint, url, title, tier, kind, is_remote, remote_scope, region_note, tags, country)
    values
      ('hn', 'apac', 'a', 'https://example.com', 'APAC role', 1, 'manual', true, 'region', 'Remote - APAC', '{remote,pk_open}', null),
      ('hn', 'unclear_open', 'b', 'https://example.com', 'Open role', 1, 'manual', true, 'unclear', null, '{remote,pk_open}', null),
      ('hn', 'us_only', 'c', 'https://example.com', 'US role', 2, 'manual', true, 'region', 'US only', '{remote,region}', null),
      ('hn', 'unclear', 'd', 'https://example.com', 'Unclear role', 1, 'manual', true, 'unclear', null, '{remote}', null),
      ('hn', 'open_but_citizens', 'e', 'https://example.com', 'Citizens role', 1, 'manual', true, 'unclear', null, '{remote,pk_open,citizenship}', null),
      ('hn', 'worldwide', 'f', 'https://example.com', 'Worldwide role', 1, 'manual', true, 'worldwide', null, '{remote}', null);
  `);
  await db.exec(readFileSync(join(MIGRATIONS, "20261216000005_job_feed.sql"), "utf8"));
  const priorities = async () => Object.fromEntries((await db.query(
    "select source_id, feed_priority from manual_job_feed")).rows.map((r) => [r.source_id, r.feed_priority]));
  assert.equal((await priorities()).apac, 2);                     // before: every region job is locked
  await db.exec(readFileSync(join(MIGRATIONS, "20261223000012_open_to_pakistan.sql"), "utf8"));
  assert.deepEqual(await priorities(), {
    apac: 0, unclear_open: 0, worldwide: 0, unclear: 1, open_but_citizens: 1, us_only: 2,
  });
  // The Pakistan view still means "in Pakistan": an open remote job is not listed there.
  const inPakistan = await db.query("select count(*)::int as n from manual_job_feed where feed_pakistan");
  assert.equal(inPakistan.rows[0].n, 0);
  for (const role of ["anon", "authenticated"]) {
    await db.exec(`set role ${role}`);
    await assert.rejects(db.query("select * from manual_job_feed"), { code: "42501" });
    await db.exec("reset role");
  }
});

// ---- Fit score (migration 13) ----

test("a job can carry its skills, pay and fit, and the feed shows them", async () => {
  for (const f of ["20261216000005_job_feed.sql", "20261223000012_open_to_pakistan.sql", "20261223000013_fit.sql"]) {
    await db.exec(readFileSync(join(MIGRATIONS, f), "utf8"));
  }
  await db.exec(`
    insert into jobs (source, source_id, fingerprint, url, title, tier, kind, is_remote, remote_scope, tags,
                      skills, salary, fit, fit_missing)
    values ('hn', 'scored', 'a', 'https://example.com', 'Backend Engineer', 1, 'manual', true, 'worldwide', '{remote}',
            '{Python,Go}', '$50 an hour', 50, '{Go}');
    insert into jobs (source, source_id, fingerprint, url, title, tier, kind, is_remote, remote_scope, tags)
    values ('hn', 'plain', 'b', 'https://example.com', 'Engineer', 1, 'manual', true, 'region', '{remote,pk_open}');
  `);
  const rows = (await db.query(
    "select source_id, skills, salary, fit, fit_missing, feed_priority from manual_job_feed order by source_id")).rows;
  assert.deepEqual(rows, [
    { source_id: "plain", skills: null, salary: null, fit: null, fit_missing: null, feed_priority: 0 },
    { source_id: "scored", skills: ["Python", "Go"], salary: "$50 an hour", fit: 50, fit_missing: ["Go"], feed_priority: 0 },
  ]);
  await assert.rejects(db.query("update jobs set fit = 101"), { code: "23514" });
  for (const role of ["anon", "authenticated"]) {
    await db.exec(`set role ${role}`);
    await assert.rejects(db.query("select * from manual_job_feed"), { code: "42501" });
    await db.exec("reset role");
  }
});

// ---- Keeping the database small (migration 14) ----

test("the nightly clean-up drops old unseen rows and keeps what the owner acted on", async () => {
  await db.exec(readFileSync(join(MIGRATIONS, "20261223000014_keep_small.sql"), "utf8"));
  const add = (id, days, status, kind = "manual") => db.query(
    `insert into jobs (source, source_id, fingerprint, url, title, tier, kind, status, description, first_seen_at)
     values ('hn', $1, $1, 'https://example.com', 'Engineer', 1, $4, $3, 'The post text.', now() - make_interval(days => $2))`,
    [id, days, status, kind]);
  await add("fresh", 2, "new");
  await add("three_weeks", 22, "new");
  await add("skipped_old", 30, "skipped");
  await add("applied_old", 90, "applied");
  await add("never_opened", 46, "new");
  await add("email_old", 46, "new", "email");
  await db.exec(`
    insert into seen (key, first_seen_at) values ('hn:old', now() - interval '46 days'), ('hn:new', now());
    insert into runs (trigger, started_at) values ('clock', now() - interval '31 days'), ('clock', now());
  `);
  const result = (await db.query("select prune_old_rows() as r")).rows[0].r;
  assert.deepEqual(result, { seen: 1, runs: 1, job_texts: 4, jobs: 1 });   // the deleted job lost its text first
  const left = (await db.query("select source_id, description is not null as has_text from jobs order by source_id")).rows;
  assert.deepEqual(left, [
    { source_id: "applied_old", has_text: true },      // acted on: kept whole
    { source_id: "email_old", has_text: false },       // a job with a draft is never deleted here
    { source_id: "fresh", has_text: true },
    { source_id: "skipped_old", has_text: false },
    { source_id: "three_weeks", has_text: false },
  ]);
  assert.deepEqual((await db.query("select prune_old_rows() as r")).rows[0].r, { seen: 0, runs: 0, job_texts: 0, jobs: 0 });
  const mb = (await db.query("select database_mb() as mb")).rows[0].mb;
  assert.ok(Number.isInteger(mb) && mb >= 0);
  for (const role of ["anon", "authenticated"]) {
    await db.exec(`set role ${role}`);
    await assert.rejects(db.query("select prune_old_rows()"), { code: "42501" });
    await assert.rejects(db.query("select database_mb()"), { code: "42501" });
    await db.exec("reset role");
  }
});
