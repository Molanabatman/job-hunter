import type { Metadata } from "next";
import { unstable_rethrow } from "next/navigation";
import { Suspense } from "react";
import { AlertSwitches } from "@/components/alerts";
import {
  cvFiles,
  getSettings,
  HARD_DAILY_CEILING,
  listBlocklist,
  listSourceSettings,
  listTemplates,
  MIN_GAP_FLOOR,
  TRACK_LABELS,
} from "@/lib/data";
import { sourceLabel } from "@/lib/format";
import { sendMode } from "@/lib/send";
import { BlockAddForm, SettingField, SourceRow, SwitchForm, TemplateCard } from "./forms";
import { BlockList, Card, Empty, ModeNote, PausedNote, Row, Section, SettingsError, SettingsSkeleton } from "./parts";

export const metadata: Metadata = { title: "Settings" };

// The page frame is static. Everything that reads data (and so the login cookie)
// sits behind the Suspense boundary and streams in.
export default function SettingsPage() {
  return (
    <div>
      <h1 className="text-lg font-semibold">Settings</h1>
      <p className="mt-0.5 text-sm text-muted">
        Each setting saves on its own. Switches save the moment you flip them.
      </p>
      <Suspense fallback={<SettingsSkeleton />}>
        <SettingsContent />
      </Suspense>
    </div>
  );
}

type Loaded = {
  settings: Awaited<ReturnType<typeof getSettings>>;
  templates: Awaited<ReturnType<typeof listTemplates>>;
  cvs: string[] | null;
  blocks: Awaited<ReturnType<typeof listBlocklist>>;
  sources: Awaited<ReturnType<typeof listSourceSettings>>;
};

async function load(): Promise<Loaded> {
  const [settings, templates, cvs, blocks, sources] = await Promise.all([
    getSettings(),
    listTemplates(),
    // The CV list comes from storage. If only that fails, the rest of the page still works.
    cvFiles().catch((error: unknown) => {
      unstable_rethrow(error); // let the login redirect and Next's own signals through
      return null;
    }),
    listBlocklist(),
    listSourceSettings(),
  ]);
  return { settings, templates, cvs, blocks, sources };
}

async function SettingsContent() {
  let data: Loaded;
  try {
    data = await load();
  } catch (error) {
    unstable_rethrow(error);
    // The database errors carry a status and code only (src/lib/supabase.ts), so the text is safe to show.
    return <SettingsError message={error instanceof Error ? error.message.slice(0, 200) : "Unknown error."} />;
  }
  const { settings, templates, cvs, blocks, sources } = data;
  // Read after the data above, so it is the value at request time and not a build-time one.
  const mode = sendMode();

  return (
    <>
      {settings.sending_paused ? <PausedNote /> : null}

      <Section title="Sending">
        <ModeNote mode={mode} />
        <div className="mt-2">
          <Card>
            <Row>
              <SwitchForm
                settingKey="sending_paused"
                label="Pause sending"
                hint="While paused, the Send button is refused for every draft. Drafts stay in Ready to send."
                checked={settings.sending_paused}
                onLabel="Paused"
                offLabel="Not paused"
                tone="bad"
              />
            </Row>
            <Row>
              <SettingField
                settingKey="daily_cap"
                label="Daily cap"
                hint={`The most emails sent in one day, from 0 to ${HARD_DAILY_CEILING}. ${HARD_DAILY_CEILING} is a fixed ceiling in the code and the database: a higher number is refused. The day resets at midnight, Pakistan time.`}
                value={settings.daily_cap}
                kind="number"
                min={0}
                max={HARD_DAILY_CEILING}
                step={1}
                inputMode="numeric"
                suffix="emails a day"
              />
            </Row>
            <Row>
              <SettingField
                settingKey="min_gap_seconds"
                label="Minimum gap between sends"
                hint={`Seconds between two emails. Never below ${MIN_GAP_FLOOR}: that floor is fixed in the code and the database.`}
                value={settings.min_gap_seconds}
                kind="number"
                min={MIN_GAP_FLOOR}
                max={3600}
                step={1}
                inputMode="numeric"
                suffix="seconds"
              />
            </Row>
          </Card>
        </div>
      </Section>

      <Section title="Email">
        <Card>
          <Row>
            <SettingField
              settingKey="sender_name"
              label="Sender name"
              hint="The name people see in the From line. One line, up to 100 characters."
              value={settings.sender_name}
              kind="text"
            />
          </Row>
          <Row>
            <SettingField
              settingKey="signature"
              label="Signature"
              hint="Added to the end of every email. Up to 1,000 characters."
              value={settings.signature}
              kind="textarea"
              rows={5}
            />
          </Row>
        </Card>
      </Section>

      <Section title="Templates">
        <p className="mb-2 text-sm text-muted">
          One template per job track. <code className="font-mono text-ink">{"{greeting}"}</code>,{" "}
          <code className="font-mono text-ink">{"{hook}"}</code> and <code className="font-mono text-ink">{"{role}"}</code> are filled in
          automatically for each job. <code className="font-mono text-ink">{"{greeting}"}</code> must stay in the body.
        </p>
        {cvs === null ? (
          <p role="alert" className="mb-2 rounded-lg border border-warn/40 bg-warn-bg px-3 py-2 text-sm text-warn">
            The list of CV files could not be read, so saving a template may be refused. Reload to try again.
          </p>
        ) : null}
        {templates.length === 0 ? (
          <Empty>No templates in the database yet.</Empty>
        ) : (
          <div className="divide-y divide-line rounded-lg border border-line bg-card">
            {templates.map((t) => (
              <TemplateCard
                key={t.track}
                track={t.track}
                label={t.label || TRACK_LABELS[t.track] || t.track}
                subject={t.subject}
                body={t.body}
                cvFile={t.cv_file}
                cvFiles={cvs ?? []}
              />
            ))}
          </div>
        )}
      </Section>

      <Section title="Blocklist">
        <p className="mb-2 text-sm text-muted">
          A send is refused for a blocked company, domain or address. A blocked domain covers every address at it.
        </p>
        <div className="divide-y divide-line rounded-lg border border-line bg-card">
          <BlockList rows={blocks} />
          <Row>
            <BlockAddForm />
          </Row>
        </div>
      </Section>

      <Section title="Sources">
        <p className="mb-2 text-sm text-muted">
          Switch a source off to skip it. The interval is the time between its runs, from 5 to 1440 minutes (one day).
        </p>
        {sources.length === 0 ? (
          <Empty>No sources in the database yet.</Empty>
        ) : (
          <div className="divide-y divide-line rounded-lg border border-line bg-card">
            {sources.map((s) => (
              <SourceRow
                key={s.id}
                id={s.id}
                label={sourceLabel(s.id)}
                enabled={s.enabled}
                intervalMinutes={s.interval_minutes}
                min={5}
                max={1440}
              />
            ))}
          </div>
        )}
      </Section>

      <Section title="Apify">
        <Card>
          <Row>
            <SettingField
              settingKey="apify_monthly_cap_usd"
              label="Monthly cap, live account"
              hint="The most the paid sources on the live Apify account may spend in a month, from 0 to 100 US dollars. They stop when it is reached. The free credit is $5."
              value={settings.apify_monthly_cap_usd}
              kind="number"
              min={0}
              max={100}
              step={0.01}
              inputMode="decimal"
              suffix="US dollars"
            />
          </Row>
          <Row>
            <SettingField
              settingKey="apify2_monthly_cap_usd"
              label="Monthly cap, second account"
              hint="Pays for the Reddit lead watcher, which also has its own fixed cap of $4. The free credit is $5."
              value={settings.apify2_monthly_cap_usd}
              kind="number"
              min={0}
              max={100}
              step={0.01}
              inputMode="decimal"
              suffix="US dollars"
            />
          </Row>
          <Row>
            <SettingField
              settingKey="apify3_monthly_cap_usd"
              label="Monthly cap, third account"
              hint="Pays for tests and later watchers. The free credit is $5."
              value={settings.apify3_monthly_cap_usd}
              kind="number"
              min={0}
              max={100}
              step={0.01}
              inputMode="decimal"
              suffix="US dollars"
            />
          </Row>
          <Row>
            <SwitchForm
              settingKey="linkedin_apify_fallback"
              label="LinkedIn fallback through Apify"
              hint="Costs money. Meant for when LinkedIn has failed for more than 2 hours."
              checked={settings.linkedin_apify_fallback}
              onLabel="On"
              offLabel="Off"
              tone="warn"
            />
          </Row>
        </Card>
      </Section>

      <Section title="Phone alerts for project leads">
        <p className="mb-2 text-sm text-muted">
          Sent through ntfy to your phone. A lead is alerted once, only if it was posted in the last 6 hours, and never when the only way in is a paid bid.
        </p>
        <Card>
          <Row>
            <SettingField
              settingKey="lead_alert_min_score"
              label="Lowest score for an alert"
              hint="Leads score from 0 to 100. Only leads at or above this score alert your phone."
              value={settings.lead_alert_min_score}
              kind="number"
              min={0}
              max={100}
              step={1}
              inputMode="numeric"
              suffix="points"
            />
          </Row>
          <Row>
            <SettingField
              settingKey="lead_alerts_daily_max"
              label="Alerts a day"
              hint="The most phone alerts in one day, from 0 to 20. The day resets at midnight, Pakistan time. 0 turns alerts off."
              value={settings.lead_alerts_daily_max}
              kind="number"
              min={0}
              max={20}
              step={1}
              inputMode="numeric"
              suffix="alerts a day"
            />
          </Row>
          <Row>
            <SettingField
              settingKey="lead_summary_hour"
              label="Daily summary hour"
              hint="One summary of the day's leads goes to your phone at this hour, Pakistan time (0 to 23)."
              value={settings.lead_summary_hour}
              kind="number"
              min={0}
              max={23}
              step={1}
              inputMode="numeric"
              suffix=":00"
            />
          </Row>
        </Card>
      </Section>

      <Section title="Drafts for project leads">
        <p className="mb-2 text-sm text-muted">
          Good leads get a short draft and, when the post links its business site, a brief of that site. Drafts use only the facts in your projects file. Nothing is ever sent: you copy, edit and send each one yourself.
        </p>
        <Card>
          <Row>
            <SettingField
              settingKey="lead_draft_min_score"
              label="Lowest score for a draft"
              hint="Leads at or above this score get a draft, up to 4 each run. From 0 to 100."
              value={settings.lead_draft_min_score}
              kind="number"
              min={0}
              max={100}
              step={1}
              inputMode="numeric"
              suffix="points"
            />
          </Row>
        </Card>
      </Section>

      <Section title="Alerts in this browser">
        <div className="rounded-lg border border-line bg-card p-3">
          <AlertSwitches />
        </div>
      </Section>
    </>
  );
}
