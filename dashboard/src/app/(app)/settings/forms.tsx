"use client";

import { startTransition, useActionState, useId, useState, type FormEvent, type ReactNode } from "react";
import { useFormStatus } from "react-dom";
import {
  addBlockAction,
  removeBlockAction,
  saveSettingAction,
  setSourceAction,
  updateTemplateAction,
  type FormState,
} from "@/app/actions";

// The Settings forms. Each setting has its own small form, so one bad value never
// blocks another. Two choices are deliberate:
// - The fields are controlled and the forms submit through onSubmit, not <form action>.
//   React resets a <form action> to its first values when the action finishes, which
//   would wipe a rejected value (and put a checkbox or select back on its old choice)
//   before it could be fixed.
// - Every form has noValidate, so the data layer's message (not the browser's) is what
//   explains a refused value.

type Action = (prev: FormState, form: FormData) => Promise<FormState>;

const INPUT =
  "rounded-lg border border-line bg-card px-3 py-2 text-base text-ink outline-none focus:border-accent sm:text-sm";
const BUTTON =
  "min-h-10 rounded-lg bg-accent px-4 py-2 text-sm font-medium text-accent-ink disabled:opacity-60";
const LABEL = "block text-sm font-medium";
const HINT = "mt-0.5 text-sm text-muted";

/** A form's result, hidden again as soon as the person edits a field. */
function useSave(action: Action) {
  const [state, formAction, pending] = useActionState<FormState, FormData>(action, {});
  const [dismissed, setDismissed] = useState<FormState | null>(null);
  // Runs the action in a transition and leaves the fields as they are.
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    startTransition(() => formAction(data));
  };
  return {
    state: state === dismissed ? ({} as FormState) : state,
    submit,
    pending,
    dismiss: () => setDismissed(state),
  };
}

/** A value from the server that the person can also edit: follows the server when it changes. */
function useSynced<T extends string | number | boolean>(server: T) {
  const [value, setValue] = useState<T>(server);
  const [seen, setSeen] = useState<T>(server);
  if (seen !== server) {
    setSeen(server);
    setValue(server);
  }
  return [value, setValue] as const;
}

/** The result next to a form. While a save runs it is blank, or says "Saving…" where the form has no button that does. */
function Message({
  state,
  pending,
  saving = false,
  below = false,
}: {
  state: FormState;
  pending: boolean;
  saving?: boolean;
  below?: boolean;
}) {
  const has = pending ? saving : Boolean(state.error || state.saved);
  return (
    <span aria-live="polite" className={`min-w-0 text-sm ${below && has ? "mt-1 block" : ""}`}>
      {pending ? (
        saving ? <span className="text-muted">Saving…</span> : null
      ) : state.error ? (
        <span className="text-bad">{state.error}</span>
      ) : state.saved ? (
        <span className="text-good">Saved</span>
      ) : null}
    </span>
  );
}

function SaveButton({ pending }: { pending: boolean }) {
  return (
    <button type="submit" disabled={pending} className={BUTTON}>
      {pending ? "Saving…" : "Save"}
    </button>
  );
}

// ---- switches ----

export type SwitchTone = "accent" | "warn" | "bad";
const TRACK_ON: Record<SwitchTone, string> = {
  accent: "peer-checked:bg-accent",
  warn: "peer-checked:bg-warn",
  bad: "peer-checked:bg-bad",
};
const WORD_ON: Record<SwitchTone, string> = { accent: "text-good", warn: "text-warn", bad: "text-bad" };

/** An on/off setting that saves the moment it is flipped. An unticked box sends nothing, which the action reads as off. */
export function SwitchForm({
  settingKey,
  label,
  hint,
  checked,
  onLabel,
  offLabel,
  tone = "accent",
}: {
  settingKey: string;
  label: string;
  hint: ReactNode;
  checked: boolean;
  onLabel: string;
  offLabel: string;
  tone?: SwitchTone;
}) {
  const [on, setOn] = useSynced(checked);
  const { state, submit, pending } = useSave(saveSettingAction);
  // After a refused save, show what is really stored instead of the flip that did not stick.
  const shown = pending || !state.error ? on : checked;
  return (
    <form onSubmit={submit} noValidate>
      <input type="hidden" name="key" value={settingKey} />
      <label className="flex cursor-pointer items-start justify-between gap-3">
        <span className="min-w-0">
          <span className={LABEL}>{label}</span>
          <span className={`${HINT} block`}>{hint}</span>
        </span>
        <span className="flex shrink-0 items-center gap-2 pt-0.5">
          <span className={`text-sm font-medium ${shown ? WORD_ON[tone] : "text-muted"}`}>{shown ? onLabel : offLabel}</span>
          <input
            type="checkbox"
            role="switch"
            name="value"
            className="peer sr-only"
            checked={shown}
            onChange={(e) => {
              setOn(e.target.checked);
              e.currentTarget.form?.requestSubmit();
            }}
          />
          <span
            aria-hidden
            className={`relative h-6 w-11 rounded-full bg-muted/50 transition-colors after:absolute after:left-0.5 after:top-0.5 after:size-5 after:rounded-full after:bg-white after:shadow after:transition-transform peer-checked:after:translate-x-5 peer-focus-visible:ring-2 peer-focus-visible:ring-accent peer-focus-visible:ring-offset-2 peer-focus-visible:ring-offset-card ${TRACK_ON[tone]}`}
          />
        </span>
      </label>
      <Message state={state} pending={pending} saving below />
    </form>
  );
}

// ---- one value per form ----

/** A number, a line of text or a block of text for one setting, with its own Save button. */
export function SettingField({
  settingKey,
  label,
  hint,
  value,
  kind,
  min,
  max,
  step,
  inputMode,
  suffix,
  rows = 5,
}: {
  settingKey: string;
  label: string;
  hint: ReactNode;
  value: string | number;
  kind: "number" | "text" | "textarea";
  min?: number;
  max?: number;
  step?: number;
  inputMode?: "numeric" | "decimal";
  suffix?: string;
  rows?: number;
}) {
  const id = useId();
  const [text, setText] = useSynced(String(value));
  const { state, submit, pending, dismiss } = useSave(saveSettingAction);
  const area = kind === "textarea";
  return (
    <form onSubmit={submit} onChange={dismiss} noValidate>
      <input type="hidden" name="key" value={settingKey} />
      <label htmlFor={id} className={LABEL}>
        {label}
      </label>
      <p className={HINT}>{hint}</p>
      <div className={`mt-2 flex flex-wrap gap-2 ${area ? "flex-col items-stretch" : "items-center"}`}>
        {area ? (
          <textarea
            id={id}
            name="value"
            rows={rows}
            value={text}
            onChange={(e) => setText(e.target.value)}
            className={`${INPUT} w-full resize-y`}
          />
        ) : (
          <div className={`flex items-center gap-2 ${kind === "number" ? "" : "min-w-0 flex-1 basis-56"}`}>
            <input
              id={id}
              name="value"
              type={kind === "number" ? "number" : "text"}
              inputMode={inputMode}
              min={min}
              max={max}
              step={step}
              value={text}
              onChange={(e) => setText(e.target.value)}
              className={`${INPUT} ${kind === "number" ? "w-28 shrink-0" : "w-full"}`}
            />
            {suffix ? <span className="whitespace-nowrap text-sm text-muted">{suffix}</span> : null}
          </div>
        )}
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <SaveButton pending={pending} />
          <Message state={state} pending={pending} />
        </div>
      </div>
    </form>
  );
}

// ---- templates ----

/** One template: a closed card that opens into subject, body and CV. */
export function TemplateCard({
  track,
  label,
  subject,
  body,
  cvFile,
  cvFiles,
}: {
  track: string;
  label: string;
  subject: string;
  body: string;
  cvFile: string;
  cvFiles: string[];
}) {
  const id = useId();
  const [subjectText, setSubjectText] = useSynced(subject);
  const [bodyText, setBodyText] = useSynced(body);
  const [cv, setCv] = useSynced(cvFile);
  const { state, submit, pending, dismiss } = useSave(updateTemplateAction);
  // Keep the saved CV selectable even if the storage list does not show it.
  const missing = cvFile !== "" && !cvFiles.includes(cvFile);
  const options = missing ? [cvFile, ...cvFiles] : cvFiles;
  return (
    <details className="group">
      <summary className="flex cursor-pointer list-none items-center gap-3 px-3 py-3 hover:bg-line/30 [&::-webkit-details-marker]:hidden">
        <span aria-hidden className="text-muted transition-transform group-open:rotate-90">
          ▸
        </span>
        <span className="min-w-0 flex-1">
          <span className="block font-medium">{label}</span>
          <span className="block truncate text-xs text-muted">{subjectText}</span>
        </span>
        <span className="hidden max-w-[40%] truncate rounded-full bg-line/60 px-2 py-0.5 text-xs text-muted sm:block">{cv}</span>
      </summary>
      <form onSubmit={submit} onChange={dismiss} noValidate className="space-y-3 border-t border-line p-3">
        <input type="hidden" name="track" value={track} />
        <div>
          <label htmlFor={`${id}-subject`} className={LABEL}>
            Subject
          </label>
          <input
            id={`${id}-subject`}
            name="subject"
            type="text"
            value={subjectText}
            onChange={(e) => setSubjectText(e.target.value)}
            className={`${INPUT} mt-1 w-full`}
          />
        </div>
        <div>
          <label htmlFor={`${id}-body`} className={LABEL}>
            Body
          </label>
          <textarea
            id={`${id}-body`}
            name="body"
            rows={16}
            value={bodyText}
            onChange={(e) => setBodyText(e.target.value)}
            spellCheck
            className={`${INPUT} mt-1 min-h-80 w-full resize-y font-mono leading-relaxed`}
          />
        </div>
        <div>
          <label htmlFor={`${id}-cv`} className={LABEL}>
            CV attached
          </label>
          <select
            id={`${id}-cv`}
            name="cv_file"
            value={cv}
            onChange={(e) => setCv(e.target.value)}
            className={`${INPUT} mt-1 w-full sm:w-auto`}
          >
            {options.length === 0 ? <option value="">No CV files found</option> : null}
            {options.map((file) => (
              <option key={file} value={file}>
                {file}
                {file === cvFile && missing ? " (not found in storage)" : ""}
              </option>
            ))}
          </select>
        </div>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <SaveButton pending={pending} />
          <Message state={state} pending={pending} />
        </div>
      </form>
    </details>
  );
}

// ---- blocklist ----

const KIND_PLACEHOLDER: Record<string, string> = {
  company: "Example Staffing",
  domain: "example.com",
  email: "jobs@example.com",
};

/** Add one entry to the blocklist. The value is cleared only when the entry was accepted. */
export function BlockAddForm() {
  const id = useId();
  const [kind, setKind] = useState("company");
  const [value, setValue] = useState("");
  const { state, submit, pending, dismiss } = useSave(async (prev, form) => {
    const result = await addBlockAction(prev, form);
    if (result.saved) setValue("");
    return result;
  });
  return (
    <form onSubmit={submit} onChange={dismiss} noValidate>
      <label htmlFor={`${id}-value`} className={LABEL}>
        Add to the blocklist
      </label>
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <select
          name="kind"
          aria-label="Kind of entry"
          value={kind}
          onChange={(e) => setKind(e.target.value)}
          className={`${INPUT} w-auto`}
        >
          <option value="company">Company</option>
          <option value="domain">Domain</option>
          <option value="email">Email address</option>
        </select>
        <input
          id={`${id}-value`}
          name="value"
          type="text"
          autoComplete="off"
          autoCapitalize="none"
          spellCheck={false}
          placeholder={KIND_PLACEHOLDER[kind]}
          value={value}
          onChange={(e) => setValue(e.target.value)}
          className={`${INPUT} min-w-0 flex-1 basis-48`}
        />
        <button type="submit" disabled={pending} className={BUTTON}>
          {pending ? "Adding…" : "Add"}
        </button>
        <Message state={state} pending={pending} />
      </div>
    </form>
  );
}

function RemoveButton({ value }: { value: string }) {
  const { pending } = useFormStatus();
  return (
    <button
      type="submit"
      disabled={pending}
      aria-label={`Remove ${value}`}
      className="min-h-9 rounded-lg border border-line px-3 py-1.5 text-sm font-medium text-bad hover:bg-bad-bg disabled:opacity-60"
    >
      {pending ? "Removing…" : "Remove"}
    </button>
  );
}

export function RemoveBlockForm({ kind, value }: { kind: string; value: string }) {
  return (
    <form action={removeBlockAction}>
      <input type="hidden" name="kind" value={kind} />
      <input type="hidden" name="value" value={value} />
      <RemoveButton value={value} />
    </form>
  );
}

// ---- sources ----

/** One source: on or off, how often it runs, and its own Save button. */
export function SourceRow({
  id,
  label,
  enabled,
  intervalMinutes,
  min,
  max,
}: {
  id: string;
  label: string;
  enabled: boolean;
  intervalMinutes: number;
  min: number;
  max: number;
}) {
  const field = useId();
  const [on, setOn] = useSynced(enabled);
  const [minutes, setMinutes] = useSynced(String(intervalMinutes));
  const { state, submit, pending, dismiss } = useSave(setSourceAction);
  return (
    <form onSubmit={submit} onChange={dismiss} noValidate className="px-3 py-3">
      <input type="hidden" name="id" value={id} />
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <span className="min-w-32 flex-1 font-medium">{label}</span>
        <label className="flex cursor-pointer items-center gap-2 text-sm">
          <input
            type="checkbox"
            name="enabled"
            checked={on}
            onChange={(e) => setOn(e.target.checked)}
            className="size-5 accent-accent"
          />
          Enabled
        </label>
        <div className="flex items-center gap-2 text-sm">
          <label htmlFor={field} className="text-muted">
            Every
          </label>
          <input
            id={field}
            name="interval_minutes"
            type="number"
            inputMode="numeric"
            min={min}
            max={max}
            step={1}
            value={minutes}
            onChange={(e) => setMinutes(e.target.value)}
            className={`${INPUT} w-24`}
          />
          <span className="text-muted">min</span>
        </div>
        <SaveButton pending={pending} />
        <Message state={state} pending={pending} />
      </div>
    </form>
  );
}
