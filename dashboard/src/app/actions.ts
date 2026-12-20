"use server";

import { refresh } from "next/cache";
import { redirect, unstable_rethrow } from "next/navigation";
import { logout } from "@/lib/auth";
import {
  addBlock,
  leadAction,
  LeadRefused,
  removeBlock,
  setJobStatus,
  setSetting,
  setSource,
  skipDraft,
  updateDraft,
  updateTemplate,
  type JobStatus,
  type LeadAction,
  type Settings,
} from "@/lib/data";
import { retryDraft, sendDraft, type SendResult } from "@/lib/send";

/** Mark a job applied, skipped, replied or new again. The data layer checks the session. */
export async function setStatusAction(form: FormData): Promise<void> {
  const id = String(form.get("id") ?? "");
  const status = String(form.get("status") ?? "") as JobStatus;
  await setJobStatus(id, status);
  refresh();
}

/** A lead card's button: replied, skipped, won, lost, answered (they wrote back) or reopen.
 * The data layer checks the session and the values. */
export async function leadActionAction(form: FormData): Promise<void> {
  try {
    await leadAction(String(form.get("id") ?? ""), String(form.get("action") ?? "") as LeadAction);
  } catch (error) {
    // The Upwork lane's limits (5 outside contacts a day, one per business): say why on the page.
    if (error instanceof LeadRefused) redirect(`/projects?notice=${error.notice}`);
    throw error;
  }
  refresh();
}

export async function logoutAction(): Promise<void> {
  await logout();
  redirect("/login");
}

export type DraftEditState = { error?: string; saved?: boolean };

/** Save an edited draft (recipient, subject, body, CV). Validation lives in the data layer. */
export async function updateDraftAction(_prev: DraftEditState, form: FormData): Promise<DraftEditState> {
  try {
    await updateDraft(String(form.get("id") ?? ""), {
      to_email: String(form.get("to_email") ?? ""),
      subject: String(form.get("subject") ?? ""),
      body: String(form.get("body") ?? ""),
      cv_file: String(form.get("cv_file") ?? ""),
    });
  } catch (exc) {
    return { error: exc instanceof Error ? exc.message : "Could not save the draft." };
  }
  refresh();
  return { saved: true };
}

/** Skip a draft: it leaves Ready to send and its job is marked skipped. */
export async function skipDraftAction(form: FormData): Promise<void> {
  await skipDraft(String(form.get("id") ?? ""));
  refresh();
}

export type SendState = SendResult | null;

/** Send one draft (the card's Send button). allow_repeat=1 comes only from the
 * second button shown after an "already emailed" refusal. */
export async function sendDraftAction(_prev: SendState, form: FormData): Promise<SendState> {
  let result: SendResult;
  try {
    result = await sendDraft(String(form.get("id") ?? ""), form.get("allow_repeat") === "1");
  } catch (exc) {
    unstable_rethrow(exc);
    return { ok: false, reason: "error", message: exc instanceof Error ? exc.message : "The send failed." };
  }
  refresh();
  return result;
}

/** Put a failed draft back in Ready to send. */
export async function retryDraftAction(form: FormData): Promise<void> {
  await retryDraft(String(form.get("id") ?? ""));
  refresh();
}

// ---- Settings ----

export type FormState = { error?: string; saved?: boolean };

/** Run a change for a form with useActionState: the data layer's message on failure, saved on success. */
async function attempt(change: () => Promise<void>, fallback: string): Promise<FormState> {
  try {
    await change();
  } catch (exc) {
    unstable_rethrow(exc);
    return { error: exc instanceof Error ? exc.message : fallback };
  }
  refresh();
  return { saved: true };
}

/** One setting per form: fields "key" and "value" (a checkbox sends "on" when ticked). */
export async function saveSettingAction(_prev: FormState, form: FormData): Promise<FormState> {
  const key = String(form.get("key") ?? "") as keyof Settings;
  let value: unknown = form.get("value");
  if (key === "sending_paused" || key === "linkedin_apify_fallback") value = value === "on" || value === "true";
  return attempt(() => setSetting(key, value), "Could not save the setting.");
}

export async function setSourceAction(_prev: FormState, form: FormData): Promise<FormState> {
  return attempt(
    () => setSource(String(form.get("id") ?? ""), form.get("enabled") === "on", Number(form.get("interval_minutes"))),
    "Could not save the source.",
  );
}

export async function addBlockAction(_prev: FormState, form: FormData): Promise<FormState> {
  return attempt(() => addBlock(String(form.get("kind") ?? ""), String(form.get("value") ?? "")), "Could not add the entry.");
}

export async function removeBlockAction(form: FormData): Promise<void> {
  await removeBlock(String(form.get("kind") ?? ""), String(form.get("value") ?? ""));
  refresh();
}

export async function updateTemplateAction(_prev: FormState, form: FormData): Promise<FormState> {
  return attempt(
    () =>
      updateTemplate(String(form.get("track") ?? ""), {
        subject: String(form.get("subject") ?? ""),
        body: String(form.get("body") ?? ""),
        cv_file: String(form.get("cv_file") ?? ""),
      }),
    "Could not save the template.",
  );
}
