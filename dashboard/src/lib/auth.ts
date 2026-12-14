import "server-only";
import { createHash, timingSafeEqual } from "node:crypto";
import { io } from "next/cache";
import { cookies, headers } from "next/headers";
import { redirect } from "next/navigation";
import { FIXTURES } from "./mode";
import { SESSION_COOKIE, createSessionToken, verifySessionToken } from "./session";
import * as db from "./supabase";

// Login rules (SPEC.md section 6): one password, five wrong tries per 15
// minutes per IP, then a lockout; a signed http-only cookie for 30 days.

const MAX_WRONG = 5;
const WINDOW_MINUTES = 15;

/** For pages and Server Actions: go to the login page unless signed in. */
export async function requireSession(): Promise<void> {
  if (!(await hasSession())) redirect("/login");
}

/** For Route Handlers, which answer 401 instead of redirecting. */
export async function hasSession(): Promise<boolean> {
  const token = (await cookies()).get(SESSION_COOKIE)?.value;
  await io(); // the token check reads the clock: request time only (Cache Components)
  return verifySessionToken(token);
}

/** The caller's IP. Vercel sets these headers itself; the first is not
 * forwarded from the client. */
async function clientIp(): Promise<string> {
  const h = await headers();
  const ip =
    h.get("x-vercel-forwarded-for")?.split(",")[0] ||
    h.get("x-real-ip") ||
    h.get("x-forwarded-for")?.split(",")[0] ||
    "unknown";
  return ip.trim().slice(0, 64);
}

function digest(value: string): Buffer {
  return createHash("sha256").update(value, "utf8").digest();
}

export type LoginResult = { error: string } | { ok: true };

export async function attemptLogin(password: string): Promise<LoginResult> {
  const expected = process.env.DASHBOARD_PASSWORD ?? "";
  if (expected.length < 12 || (process.env.SESSION_SECRET ?? "").length < 32) {
    return { error: "The dashboard is not set up yet: DASHBOARD_PASSWORD or SESSION_SECRET is missing." };
  }
  const ip = await clientIp();
  const since = new Date(Date.now() - WINDOW_MINUTES * 60_000).toISOString();
  // Dev fixture mode has no database: no lockout counting there.
  const wrong = FIXTURES ? 0 : await db.count("login_attempts", { ip: `eq.${ip}`, at: `gt.${since}` });
  if (wrong >= MAX_WRONG) {
    return { error: `Too many wrong tries. Wait ${WINDOW_MINUTES} minutes.` };
  }
  // Hashing first makes both sides the same length, so the comparison is constant-time.
  if (!timingSafeEqual(digest(password), digest(expected))) {
    if (!FIXTURES) await db.insert("login_attempts", { ip });
    const left = MAX_WRONG - wrong - 1;
    return { error: left > 0 ? `Wrong password. ${left} ${left === 1 ? "try" : "tries"} left.` : `Wrong password. Locked for ${WINDOW_MINUTES} minutes.` };
  }
  const { token, expires } = await createSessionToken();
  (await cookies()).set(SESSION_COOKIE, token, {
    httpOnly: true,
    secure: process.env.NODE_ENV === "production",
    sameSite: "lax",
    path: "/",
    expires,
  });
  return { ok: true };
}

export async function logout(): Promise<void> {
  (await cookies()).delete(SESSION_COOKIE);
}
