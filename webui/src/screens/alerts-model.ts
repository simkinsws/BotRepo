/* v0.1.7 phone notifications: the Alerts page's data (msbot/ui/page_data.py PageData.alerts: "prefs", "status_minutes",
   "last"; msbot/run_notices.py). Pure, so it is unit-tested. A part the app does not send (an older app) is null and its
   controls are not shown - never guessed. "Sent" means ntfy.sh accepted the message: the page never says the phone
   showed it. */

export interface NotifyPrefs { started: boolean; finished: boolean; stops: boolean; status: boolean; statusMin: number }
export type PrefName = "started" | "finished" | "stops" | "status";
export interface Delivery { label: string; at: string; state: "sending" | "sent" | "failed"; detail: string; kind: string }

type Obj = Record<string, unknown>;
const isObj = (x: unknown): x is Obj => typeof x === "object" && x !== null && !Array.isArray(x);
const NAMES: PrefName[] = ["started", "finished", "stops", "status"];
export const STATUS_MINUTES = [15, 30, 60];

/** The app's preferences, or null when it sends none (or anything not understood). */
export function normalizePrefs(raw: unknown): NotifyPrefs | null {
  if (!isObj(raw) || !NAMES.every((n) => typeof raw[n] === "boolean")) return null;
  const m = raw.status_min;
  if (typeof m !== "number" || !STATUS_MINUTES.includes(m)) return null;
  return { started: raw.started as boolean, finished: raw.finished as boolean, stops: raw.stops as boolean,
    status: raw.status as boolean, statusMin: m };
}

/** The periodic status choices the app offers (its STATUS_MINUTES), else the built-in list. */
export function statusMinutes(raw: unknown): number[] {
  return Array.isArray(raw) && raw.length && raw.every((x) => typeof x === "number" && x > 0) ? (raw as number[]) : STATUS_MINUTES;
}

/** The last notification's delivery status, or null (none yet, or an older app). */
export function normalizeDelivery(raw: unknown): Delivery | null {
  if (!isObj(raw) || typeof raw.label !== "string" || typeof raw.at !== "string") return null;
  const state = raw.state;
  if (state !== "sending" && state !== "sent" && state !== "failed") return null;
  return { label: raw.label, at: raw.at, state, detail: typeof raw.detail === "string" ? raw.detail : "",
    kind: typeof raw.kind === "string" ? raw.kind : "" };
}

export const SENT_TEST = "sent - ntfy.sh accepted it. Check that your phone shows it.";
export const SENT = "sent (accepted by ntfy.sh)";

/** "Session finished at 14:03:12: sent (accepted by ntfy.sh)", "Test at ...: failed - timed out after 8 s", ... */
export function deliveryText(d: Delivery): string {
  const what = d.state === "sending" ? "sending..." : d.state === "sent" ? (d.kind === "test" ? SENT_TEST : SENT)
    : `failed - ${d.detail || "unknown reason"}`;
  return `${d.label} at ${d.at}: ${what}`;
}

/** The text tone of a delivery status line. */
export const deliveryTone = (d: Delivery): "ok" | "bad" | "muted" => (d.state === "sent" ? "ok" : d.state === "failed" ? "bad" : "muted");

/* What the phone gets, in the trigger list's order; pref null = always (with a channel). */
export interface Trigger { key: string; title: string; text: string; pref: PrefName | null }
export const TRIGGERS: Trigger[] = [
  { key: "lie_detector", title: "Lie Detector on screen", pref: null,
    text: "The bot stops at once and sends a release for every held key. Pass it by hand." },
  { key: "wrong_map", title: "Wrong map or map not confirmed", pref: null,
    text: "You left the map this setup belongs to (portal, town), or the minimap is closed. The bot stops." },
  { key: "key", title: "A key may still be held down", pref: null,
    text: "After a stop where the game may have missed a key release: the alert names the key and what to press." },
  { key: "stops", title: "Unexpected stop", pref: "stops",
    text: "Smart Patrol stopped by itself: character lost, HP limit, game window closed, a safety check. Not your own Stop or F12." },
  { key: "started", title: "Session started", pref: "started", text: "Smart Patrol is running." },
  { key: "finished", title: "Session finished", pref: "finished",
    text: "The session time is over: how long it ran and the EXP gained, as the Dashboard shows it." },
  { key: "status", title: "Status updates", pref: "status",
    text: "While a run is active, every 15, 30 or 60 minutes: time, running or paused, EXP gained and level." },
];

/** A trigger's state word: "No channel" (nothing is sent), "Always", "On" or "Off" (the user's preference); without
    the app's preferences an optional trigger reads "Not available". */
export function triggerState(t: Trigger, channel: boolean, prefs: NotifyPrefs | null): "No channel" | "Always" | "On" | "Off" | "Not available" {
  if (!channel) return "No channel";
  if (t.pref === null) return "Always";
  if (!prefs) return "Not available";
  return prefs[t.pref] ? "On" : "Off";
}

/** The page's names -> the app's (alerts.prefs). */
export const prefArg = (name: PrefName | "statusMin", v: boolean | number): Record<string, unknown> =>
  (name === "statusMin" ? { status_min: v } : { [name]: v });
