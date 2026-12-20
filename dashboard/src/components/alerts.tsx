"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useSyncExternalStore } from "react";

// Desktop alerts (SPEC.md section 6, Alerts). While a dashboard tab is open,
// every 30 seconds: ask /api/poll what is new, raise at most one grouped
// notification, show the count in the tab title, and refresh the lists.
// Switches live in this browser only (localStorage), so each device has its own.

const POLL_MS = 30_000;
const KEY_SINCE = "jh_alert_since";
const KEY_PAKISTAN = "jh_alert_pakistan";
const KEY_SOUND = "jh_alert_sound";

type Counts = { remote: number; pakistan: number; drafts: number; leads?: number; now: string };

// Browser-only values read without setState-in-effect: the server snapshot is the default.
const CHANGED = "jh-alert-settings";
function subscribe(callback: () => void) {
  window.addEventListener(CHANGED, callback);
  window.addEventListener("storage", callback);
  return () => {
    window.removeEventListener(CHANGED, callback);
    window.removeEventListener("storage", callback);
  };
}
function useFlag(key: string): boolean {
  return useSyncExternalStore(subscribe, () => localStorage.getItem(key) === "1", () => false);
}
function usePermission(): NotificationPermission | "unsupported" {
  return useSyncExternalStore(
    subscribe,
    () => (typeof Notification === "undefined" ? "unsupported" : Notification.permission),
    () => "default",
  );
}
function setFlag(key: string, value: boolean) {
  localStorage.setItem(key, value ? "1" : "0");
  window.dispatchEvent(new Event(CHANGED));
}

function plural(n: number, one: string, many: string) {
  return `${n} ${n === 1 ? one : many}`;
}

function beep() {
  try {
    const ctx = new AudioContext();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.frequency.value = 880;
    gain.gain.setValueAtTime(0.15, ctx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + 0.35);
    osc.connect(gain).connect(ctx.destination);
    osc.start();
    osc.stop(ctx.currentTime + 0.35);
  } catch {
    // no audio available
  }
}

export function Alerts() {
  const router = useRouter();
  const permission = usePermission();
  const unseen = useRef(0);
  const baseTitle = useRef("");

  const setTitle = useCallback(() => {
    if (!baseTitle.current || !document.title.startsWith("(")) baseTitle.current = document.title.replace(/^\(\d+\)\s*/, "");
    document.title = unseen.current > 0 ? `(${unseen.current}) ${baseTitle.current}` : baseTitle.current;
  }, []);

  const check = useCallback(async () => {
    const since = localStorage.getItem(KEY_SINCE) ?? new Date().toISOString();
    let counts: Counts;
    try {
      const res = await fetch(`/api/poll?since=${encodeURIComponent(since)}`, { cache: "no-store" });
      if (res.status === 401) {
        router.push("/login");
        return;
      }
      if (!res.ok) return;
      counts = (await res.json()) as Counts;
    } catch {
      return;
    }
    localStorage.setItem(KEY_SINCE, counts.now);
    const wantPakistan = localStorage.getItem(KEY_PAKISTAN) === "1";
    const parts: string[] = [];
    if (counts.remote) parts.push(plural(counts.remote, "new remote job", "new remote jobs"));
    if (wantPakistan && counts.pakistan) parts.push(plural(counts.pakistan, "new Pakistan job", "new Pakistan jobs"));
    if (counts.drafts) parts.push(plural(counts.drafts, "draft ready", "drafts ready"));
    const leads = counts.leads ?? 0;
    if (leads) parts.push(plural(leads, "new project lead", "new project leads"));
    const total = counts.remote + counts.drafts + leads + (wantPakistan ? counts.pakistan : 0);
    if (total > 0) {
      if (document.visibilityState !== "visible") {
        unseen.current += total;
        setTitle();
      }
      if (typeof Notification !== "undefined" && Notification.permission === "granted") {
        const n = new Notification("Job Hunter", { body: parts.join(", "), tag: "job-hunter" });
        n.onclick = () => {
          window.focus();
          n.close();
        };
      }
      if (localStorage.getItem(KEY_SOUND) === "1") beep();
    }
    if (document.visibilityState === "visible") router.refresh();
  }, [router, setTitle]);

  useEffect(() => {
    if (!localStorage.getItem(KEY_SINCE)) localStorage.setItem(KEY_SINCE, new Date().toISOString());
    const timer = window.setInterval(check, POLL_MS);
    const onVisible = () => {
      if (document.visibilityState === "visible") {
        unseen.current = 0;
        setTitle();
        router.refresh();
      }
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [check, router, setTitle]);

  return (
    <details className="relative text-sm">
      <summary className="cursor-pointer list-none rounded-md px-3 py-1.5 text-muted hover:bg-line/60 hover:text-ink">
        Alerts{permission === "granted" ? " ✓" : ""}
      </summary>
      <div className="absolute right-0 z-20 mt-1 w-64 rounded-lg border border-line bg-card p-3 shadow-lg">
        <AlertSwitches />
      </div>
    </details>
  );
}

/** The browser's alert switches: permission, Pakistan jobs, sound. Used in the header and on Settings. */
export function AlertSwitches() {
  const permission = usePermission();
  const pakistan = useFlag(KEY_PAKISTAN);
  const sound = useFlag(KEY_SOUND);

  const enable = async () => {
    if (typeof Notification === "undefined") return;
    await Notification.requestPermission();
    window.dispatchEvent(new Event(CHANGED));
  };

  return (
    <div className="text-sm">
      {permission === "unsupported" ? (
        <p className="text-muted">This browser has no desktop notifications.</p>
      ) : permission === "granted" ? (
        <p className="text-good">Desktop alerts are on in this browser.</p>
      ) : permission === "denied" ? (
        <p className="text-bad">Notifications are blocked. Allow them in the site settings of this browser.</p>
      ) : (
        <button onClick={enable} className="w-full rounded-md bg-accent px-3 py-2 font-medium text-accent-ink">
          Turn on desktop alerts
        </button>
      )}
      <p className="mt-2 text-xs text-muted">New remote jobs, new drafts and new project leads alert by default. These switches are saved in this browser only.</p>
      <label className="mt-3 flex items-center gap-2">
        <input type="checkbox" checked={pakistan} onChange={(e) => setFlag(KEY_PAKISTAN, e.target.checked)} />
        Also new Pakistan jobs
      </label>
      <label className="mt-2 flex items-center gap-2">
        <input type="checkbox" checked={sound} onChange={(e) => setFlag(KEY_SOUND, e.target.checked)} />
        Play a sound
      </label>
    </div>
  );
}
