import "server-only";

import nodemailer from "nodemailer";
import { requireSession } from "./auth";
import { FIXTURES } from "./mode";
import * as db from "./supabase";

// The send route (SPEC.md section 7, step 4). Every send passes through the
// database's claim_send, which holds the cap, the gap, the one-email-per-address
// rule and the pause switch under one lock. Only then is the CV fetched and the
// email sent through Gmail. Nothing here logs an address, a name or a body.

export type SendMode = "test" | "live";

/** Test mode unless SEND_MODE is exactly "live": a typo or a missing value can never send for real. */
export function sendMode(): SendMode {
  return process.env.SEND_MODE === "live" ? "live" : "test";
}

export type SendResult =
  | { ok: true; mode: SendMode; sentToday: number | null; cap: number | null; warning?: string }
  | { ok: false; reason: string; message: string; canRepeat?: boolean };

type Claim =
  | {
      ok: true;
      to_email: string;
      to_name: string | null;
      subject: string;
      body: string;
      cv_file: string;
      sent_today: number;
      cap: number;
    }
  | { ok: false; reason: string; state?: string; cap?: number; sent_today?: number; wait_seconds?: number };

const ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Why claim_send refused, in words for the draft card. */
function refusal(claim: Extract<Claim, { ok: false }>): SendResult {
  const fail = (message: string, canRepeat = false): SendResult => ({ ok: false, reason: claim.reason, message, canRepeat });
  switch (claim.reason) {
    case "paused":
      return fail("Sending is paused. Turn it back on in Settings.");
    case "daily_cap":
      return fail(`Today's limit is reached (${claim.sent_today} of ${claim.cap}). It resets at midnight, Pakistan time.`);
    case "min_gap":
      return fail(`Wait ${claim.wait_seconds ?? 45} more seconds. Sends are kept at least 45 seconds apart.`);
    case "already_emailed":
      return fail("This address has been emailed before.", true);
    case "blocked":
      return fail("This address, its domain or the company is on the blocklist.");
    case "not_ready":
      return fail(`This draft is no longer ready (it is ${claim.state ?? "changed"}). Reload the page.`);
    case "not_found":
      return fail("This draft no longer exists. Reload the page.");
    default:
      return fail("The database refused the send.");
  }
}

/** A short, address-free description of an SMTP failure, saved on the draft and shown on its card. */
export function describeSmtpError(exc: unknown): string {
  const e = (exc ?? {}) as { code?: unknown; responseCode?: unknown; command?: unknown };
  const code = typeof e.code === "string" ? e.code.slice(0, 20) : "";
  const status = typeof e.responseCode === "number" ? e.responseCode : null;
  const tag = [code, status].filter(Boolean).join(" ");
  let advice: string;
  if (code === "EAUTH" || status === 535 || status === 534) {
    advice =
      "Gmail refused the sign-in. Check GMAIL_APP_PASSWORD in Vercel, and look for a blocked sign-in in your Google account's security alerts.";
  } else if (code === "EENVELOPE" || status === 550 || status === 553) {
    advice = "Gmail refused the recipient address.";
  } else if (status === 421 || status === 450 || status === 451 || status === 452 || status === 454) {
    advice = "Gmail asked to try again later (often a sending limit). Wait before retrying.";
  } else if (code === "ETIMEDOUT" || code === "ESOCKET" || code === "ECONNECTION" || code === "ECONNRESET") {
    advice = "The connection to Gmail dropped. The email may have gone out: check your Gmail Sent folder before you retry.";
  } else if (code === "EMESSAGE" || status === 552) {
    advice = "Gmail refused the message (size or content).";
  } else {
    advice = "The send failed.";
  }
  return tag ? `${advice} (${tag})` : advice;
}

/** Subject lines go into a header: no line breaks. */
function oneLine(text: string): string {
  return text.replace(/[\r\n]+/g, " ").trim();
}

async function senderName(): Promise<string> {
  try {
    const rows = await db.select<{ value: unknown }>("settings", { select: "value", key: "eq.sender_name" });
    const value = rows[0]?.value;
    return typeof value === "string" ? oneLine(value).slice(0, 100) : "";
  } catch {
    return "";
  }
}

/**
 * Send one draft. In test mode the email goes to GMAIL_ADDRESS with the intended
 * recipient in the subject, and the draft goes back to ready (it does not count
 * against the cap). allowRepeat is the per-draft override of the
 * one-email-per-address rule; it is only ever set by a second, explicit click.
 */
export async function sendDraft(id: string, allowRepeat = false): Promise<SendResult> {
  await requireSession();
  if (!ID.test(id)) return { ok: false, reason: "bad_id", message: "Bad draft id." };
  const mode = sendMode();

  if (FIXTURES) {
    // Development with made-up data: nothing is claimed and nothing is sent.
    return { ok: true, mode, sentToday: null, cap: null, warning: "Fixture mode: nothing was sent." };
  }

  const address = (process.env.GMAIL_ADDRESS ?? "").trim();
  const password = (process.env.GMAIL_APP_PASSWORD ?? "").replace(/\s+/g, "");
  if (!address || !password) {
    return { ok: false, reason: "not_configured", message: "GMAIL_ADDRESS or GMAIL_APP_PASSWORD is not set in Vercel." };
  }

  const name = await senderName();
  const claim = await db.rpc<Claim>("claim_send", { p_draft_id: id, p_allow_repeat: allowRepeat });
  if (!claim || typeof claim !== "object") return { ok: false, reason: "no_answer", message: "The database gave no answer." };
  if (!claim.ok) return refusal(claim);

  // From here the draft is 'sending'. Every exit records the outcome.
  let cv: Buffer;
  try {
    cv = await db.storageDownload("cvs", claim.cv_file);
  } catch {
    await db.rpc("fail_send", { p_draft_id: id, p_error: "The CV file could not be loaded from storage." }).catch(() => null);
    return { ok: false, reason: "cv_missing", message: `The CV file "${claim.cv_file}" could not be loaded. Nothing was sent.` };
  }

  const transport = nodemailer.createTransport({
    host: "smtp.gmail.com",
    port: 465,
    secure: true,
    auth: { user: address, pass: password },
    connectionTimeout: 15_000,
    greetingTimeout: 10_000,
    socketTimeout: 30_000,
    disableFileAccess: true,
    disableUrlAccess: true,
  });

  const subject = oneLine(claim.subject);
  let messageId: string;
  try {
    const info = await transport.sendMail({
      from: name ? { name, address } : address,
      to: mode === "live" ? (claim.to_name ? { name: oneLine(claim.to_name), address: claim.to_email } : claim.to_email) : address,
      subject: mode === "live" ? subject : `[Test for ${claim.to_email}] ${subject}`,
      text: claim.body,
      attachments: [{ filename: claim.cv_file, content: cv, contentType: "application/pdf" }],
      disableFileAccess: true,
      disableUrlAccess: true,
    });
    messageId = String(info.messageId ?? "");
  } catch (exc) {
    const error = describeSmtpError(exc);
    await db.rpc("fail_send", { p_draft_id: id, p_error: error }).catch(() => null);
    console.error("send failed:", error.match(/\(([^)]*)\)$/)?.[1] ?? "no code");
    return { ok: false, reason: "smtp", message: error };
  } finally {
    transport.close();
  }

  try {
    await db.rpc("finish_send", { p_draft_id: id, p_message_id: messageId, p_test: mode === "test" });
  } catch {
    // The email went out but the record did not save. The draft stays 'sending',
    // which still counts for the cap and the one-per-address rule.
    return {
      ok: true,
      mode,
      sentToday: claim.sent_today,
      cap: claim.cap,
      warning: "The email went out, but saving the result failed. The draft stays in 'sending'.",
    };
  }
  return { ok: true, mode, sentToday: mode === "live" ? claim.sent_today : null, cap: claim.cap };
}

/** Put a failed draft back in the queue (the Retry button). */
export async function retryDraft(id: string): Promise<void> {
  await requireSession();
  if (!ID.test(id)) throw new Error("bad draft id");
  if (FIXTURES) return;
  await db.rpc("retry_draft", { p_draft_id: id });
}
