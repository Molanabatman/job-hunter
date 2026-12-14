"use client";

import { useActionState, useId, useState, useTransition, type ReactNode } from "react";
import { useFormStatus } from "react-dom";
import {
  sendDraftAction,
  skipDraftAction,
  updateDraftAction,
  type DraftEditState,
  type SendState,
} from "@/app/actions";
import { StatusButton } from "@/components/status-button";
import { BUTTON_PRIMARY, BUTTON_SECONDARY, INPUT } from "./styles";

// The buttons on a draft card: Send, Edit and Skip, plus the inline edit form.
// There is no "send all" anywhere: every send is one click on one card.

type SendAction = (prev: SendState, form: FormData) => Promise<SendState>;

/** A submit button that shows its own label while its form runs, and is disabled while any send runs. */
function SubmitButton({
  className,
  label,
  busyLabel,
  disabled,
  children,
}: {
  className: string;
  label: string;
  busyLabel: string;
  disabled: boolean;
  children?: ReactNode;
}) {
  const { pending } = useFormStatus();
  return (
    <button type="submit" disabled={disabled || pending} className={className}>
      {pending ? busyLabel : label}
      {children}
    </button>
  );
}

/**
 * Send one draft. The second button ("Send anyway") exists only after the server
 * refused with "this address was emailed before": it posts the same draft with
 * allow_repeat=1. Both forms share one action state, so one message is shown.
 */
export function SendControl({
  id,
  title,
  action = sendDraftAction,
}: {
  id: string;
  /** The job title, for screen readers: several cards have a Send button. */
  title: string;
  /** Only a test replaces this. */
  action?: SendAction;
}) {
  const [state, formAction, pending] = useActionState<SendState, FormData>(action, null);
  const canRepeat = state !== null && !state.ok && state.canRepeat === true;
  // The last answer stays in state while the next send runs; do not show it as if it were the new one.
  const answer = pending ? null : state;

  return (
    <div className="flex min-w-0 flex-col gap-2 sm:flex-1">
      <div className="flex flex-col gap-2 sm:flex-row sm:flex-wrap">
        <form action={formAction} className="sm:min-w-32">
          <input type="hidden" name="id" value={id} />
          <SubmitButton className={`${BUTTON_PRIMARY} w-full`} label="Send" busyLabel="Sending…" disabled={pending}>
            <span className="sr-only">: {title}</span>
          </SubmitButton>
        </form>
        {canRepeat ? (
          <form action={formAction}>
            <input type="hidden" name="id" value={id} />
            <input type="hidden" name="allow_repeat" value="1" />
            <SubmitButton
              className={`${BUTTON_SECONDARY} w-full whitespace-normal py-2 text-center`}
              label="Send anyway (this address was emailed before)"
              busyLabel="Sending…"
              disabled={pending}
            />
          </form>
        ) : null}
      </div>

      <div aria-live="polite" className="min-w-0 text-sm">
        {answer?.ok ? (
          <>
            <p className="font-medium text-good">
              {answer.mode === "test" ? "Test email sent to your inbox" : "Sent"}
            </p>
            {answer.warning ? <p className="mt-0.5 break-words text-warn">{answer.warning}</p> : null}
          </>
        ) : answer ? (
          <p className="break-words text-bad">{answer.message}</p>
        ) : null}
      </div>
    </div>
  );
}

/** A value from the server that the person can also edit: follows the server when it changes. */
function useSynced(server: string) {
  const [value, setValue] = useState(server);
  const [seen, setSeen] = useState(server);
  if (seen !== server) {
    setSeen(server);
    setValue(server);
  }
  return [value, setValue] as const;
}

const LABEL = "block text-sm font-medium";

/**
 * Edit a draft: recipient, subject, body and CV. The fields are controlled, and the
 * form is submitted by hand (not through <form action>) on purpose: React resets a
 * <form action> when the action ends. That reset puts a <select> back on its first
 * option, so the CV would silently change, and a refused value would vanish instead
 * of staying on screen to be fixed.
 */
function EditForm({
  panelId,
  id,
  toEmail,
  subject,
  body,
  cvFile,
  cvFiles,
}: {
  panelId: string;
  id: string;
  toEmail: string;
  subject: string;
  body: string;
  cvFile: string;
  cvFiles: string[];
}) {
  const field = useId();
  const [emailText, setEmailText] = useSynced(toEmail);
  const [subjectText, setSubjectText] = useSynced(subject);
  const [bodyText, setBodyText] = useSynced(body);
  const [cv, setCv] = useSynced(cvFile);
  const [state, saveAction, pending] = useActionState<DraftEditState, FormData>(updateDraftAction, {});
  const [, startTransition] = useTransition();
  // The result is hidden again as soon as a field changes.
  const [dismissed, setDismissed] = useState<DraftEditState | null>(null);
  const shown = state === dismissed ? {} : state;

  // The draft's own CV stays selectable even if the storage list does not show it.
  const options = cvFile !== "" && !cvFiles.includes(cvFile) ? [cvFile, ...cvFiles] : cvFiles;

  return (
    <form
      id={panelId}
      onSubmit={(event) => {
        event.preventDefault();
        const data = new FormData(event.currentTarget);
        startTransition(() => saveAction(data));
      }}
      onChange={() => setDismissed(state)}
      noValidate
      aria-label="Edit this draft"
      className="flex flex-col gap-3 rounded-lg border border-line bg-page p-3"
    >
      <input type="hidden" name="id" value={id} />
      <div>
        <label htmlFor={`${field}-to`} className={LABEL}>
          Recipient email
        </label>
        <input
          id={`${field}-to`}
          name="to_email"
          type="email"
          inputMode="email"
          autoComplete="off"
          autoCapitalize="none"
          spellCheck={false}
          value={emailText}
          onChange={(e) => setEmailText(e.target.value)}
          className={`${INPUT} mt-1`}
        />
      </div>
      <div>
        <label htmlFor={`${field}-subject`} className={LABEL}>
          Subject
        </label>
        <input
          id={`${field}-subject`}
          name="subject"
          type="text"
          value={subjectText}
          onChange={(e) => setSubjectText(e.target.value)}
          className={`${INPUT} mt-1`}
        />
      </div>
      <div>
        <label htmlFor={`${field}-body`} className={LABEL}>
          Body
        </label>
        <textarea
          id={`${field}-body`}
          name="body"
          rows={14}
          value={bodyText}
          onChange={(e) => setBodyText(e.target.value)}
          spellCheck
          className={`${INPUT} mt-1 min-h-72 resize-y font-mono leading-relaxed`}
        />
      </div>
      <div>
        <label htmlFor={`${field}-cv`} className={LABEL}>
          CV attached
        </label>
        <select
          id={`${field}-cv`}
          name="cv_file"
          value={cv}
          onChange={(e) => setCv(e.target.value)}
          className={`${INPUT} mt-1 sm:w-auto`}
        >
          {options.length === 0 ? <option value="">No CV files found</option> : null}
          {options.map((file) => (
            <option key={file} value={file}>
              {file}
            </option>
          ))}
        </select>
      </div>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <button type="submit" disabled={pending} className={BUTTON_PRIMARY}>
          {pending ? "Saving…" : "Save changes"}
        </button>
        <span aria-live="polite" className="min-w-0 text-sm">
          {pending ? null : shown.error ? (
            <span className="break-words text-bad">{shown.error}</span>
          ) : shown.saved ? (
            <span className="text-good">Saved</span>
          ) : null}
        </span>
      </div>
    </form>
  );
}

export function DraftActions({
  id,
  title,
  toEmail,
  subject,
  body,
  cvFile,
  cvFiles,
}: {
  id: string;
  title: string;
  toEmail: string;
  subject: string;
  body: string;
  cvFile: string;
  cvFiles: string[];
}) {
  const [editing, setEditing] = useState(false);
  const panelId = useId();

  return (
    <div className="flex flex-col gap-3 border-t border-line pt-4">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-start">
        {/* Keyed by the recipient: a new address starts with a clean answer, so an old
            "emailed before" refusal can never carry over to a different address. */}
        <SendControl key={toEmail} id={id} title={title} />
        <div className="flex gap-2 sm:shrink-0 [&>*]:flex-1 sm:[&>*]:min-w-24 sm:[&>*]:flex-none">
          <button
            type="button"
            aria-expanded={editing}
            aria-controls={editing ? panelId : undefined}
            onClick={() => setEditing((open) => !open)}
            className={BUTTON_SECONDARY}
          >
            {editing ? "Close editor" : "Edit"}
            <span className="sr-only">: {title}</span>
          </button>
          <form action={skipDraftAction}>
            <input type="hidden" name="id" value={id} />
            <StatusButton className={`${BUTTON_SECONDARY} w-full`}>
              Skip
              <span className="sr-only">: {title}</span>
            </StatusButton>
          </form>
        </div>
      </div>
      {editing ? (
        <EditForm
          panelId={panelId}
          id={id}
          toEmail={toEmail}
          subject={subject}
          body={body}
          cvFile={cvFile}
          cvFiles={cvFiles}
        />
      ) : null}
    </div>
  );
}
