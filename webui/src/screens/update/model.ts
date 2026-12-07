/* The update notice's page-side model (V1 Auto Update, F-14): the payload Python pushes on the channel "update"
   (msbot/ui/update_commands.py), what the notice shows for each state, the confirmation text and when the page asks
   for a check. Pure (no React, no bridge): unit-tested in webui/tests/update.test.ts. Every decision stays in Python
   and in the update core (signature, verification, install, rollback); the page only shows the state, asks the user
   and sends commands. */

export const UPDATE_STATES = ["idle", "checking", "available", "downloading", "verifying", "ready", "installing", "failed",
  "up_to_date"] as const;
export type UpdateStateName = (typeof UPDATE_STATES)[number];

/** error.code values Python sends; an unknown code is still shown with its message. */
export type UpdateErrorCode = "unavailable" | "farming" | "signature" | "manifest" | "package" | "apply" |
  "manual_required" | "changed" | "rolled_back" | "error" | "relaunch";
export interface UpdateError { code: string; message: string }

/** channel "update" (a full payload every time) */
export interface UpdateInfo {
  state: UpdateStateName;
  current_version: string;              // the running version
  available_version: string | null;     // the offered version
  notes: string | null;                 // the offer's release notes, plain text
  progress: number | null;              // 0..1 while downloading
  error: UpdateError | null;
}

const VERSION = /^(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})$/;
const TEXT_MAX = 20000;                  // the manifest's notes limit (msbot.update.manifest.MAX_NOTES_CHARS)

const isObj = (x: unknown): x is Record<string, unknown> => typeof x === "object" && x !== null && !Array.isArray(x);
const shortText = (x: unknown, max: number): x is string => typeof x === "string" && x.length <= max;

/** The payload as the page uses it, or null when it is not one (the page then ignores it). */
export function normalizeUpdate(raw: unknown): UpdateInfo | null {
  if (!isObj(raw)) return null;
  const { state, current_version: cur, available_version: av, notes, progress: p, error: e } = raw;
  if (!(UPDATE_STATES as readonly unknown[]).includes(state)) return null;
  if (!shortText(cur, 32) || !cur) return null;
  if (av !== null && !(typeof av === "string" && VERSION.test(av))) return null;
  if (notes !== null && !shortText(notes, TEXT_MAX)) return null;
  if (p !== null && !(typeof p === "number" && Number.isFinite(p))) return null;
  let error: UpdateError | null = null;
  if (e !== null) {
    if (!isObj(e) || !shortText(e.code, 40) || !shortText(e.message, 1000)) return null;
    error = { code: e.code, message: e.message };
  }
  return { state: state as UpdateStateName, current_version: cur, available_version: av as string | null,
           notes: notes as string | null, progress: p === null ? null : Math.min(1, Math.max(0, p as number)), error };
}

/** Python says updates cannot work in this build (a run from source, no signing key, no update source). */
export const unavailable = (u: UpdateInfo | null) => !!u && u.error?.code === "unavailable";

/** The app closes right after these: the notice stays visible above everything else. */
export const closing = (u: UpdateInfo | null) => !!u && (u.state === "installing" || u.state === "ready");

/** Installed, and the launcher was started to restart the app once it has closed ("ready" without the "relaunch"
    error). With that error the user starts the app again. */
export const restarts = (u: UpdateInfo | null) => !!u && u.state === "ready" && u.error?.code !== "relaunch";

export type NoticeAction = "install" | "later" | "retry" | "dismiss" | "close_now";
export interface Notice {
  tone: "info" | "ok" | "warn" | "bad";
  title: string;
  text: string;
  progress: number | null;               // a bar (0..1) while downloading
  busy: boolean;                         // a step is running: a spinner, no action
  actions: NoticeAction[];
}

export const percent = (p: number | null) => (p == null ? "" : `${Math.round(Math.min(1, Math.max(0, p)) * 100)} %`);

const FAILED_TITLE: Record<string, string> = {
  farming: "Update not installed", manual_required: "Update needs the installer", rolled_back: "Update undone",
};

/** What the notice shows; null = nothing (idle, a quiet check, up to date, or not available in this build). */
export function notice(u: UpdateInfo | null): Notice | null {
  if (!u) return null;
  const v = u.available_version ?? "?";
  const n = (tone: Notice["tone"], title: string, text: string, actions: NoticeAction[] = [], busy = false,
             progress: number | null = null): Notice => ({ tone, title, text, progress, busy, actions });
  switch (u.state) {
    case "available":
      return n("info", `Update available: version ${v}`, `You have version ${u.current_version}.`, ["install", "later"]);
    case "downloading":
      return n("info", `Downloading version ${v}`, `Downloading the update... ${percent(u.progress ?? 0)}`, [], true,
               u.progress ?? 0);
    case "verifying":
      return n("info", `Checking version ${v}`, "Checking the update's signature and contents.", [], true);
    case "installing":
      return n("info", `Installing version ${v}`, "MS Farm Bot closes when the update is installed.", [], true);
    case "ready":
      return n("ok", `Version ${v} installed`,
               (restarts(u) ? "MS Farm Bot restarts now to finish the update."
                            : u.error?.message ?? "MS Farm Bot closes now. Start it again from the Start menu.") +
               " If the new version cannot start, the previous version comes back by itself.", ["close_now"]);
    case "failed": {
      const code = u.error?.code ?? "error";
      const final = code === "manual_required" || code === "rolled_back";
      return n(code === "rolled_back" || code === "farming" || code === "manual_required" ? "warn" : "bad",
               FAILED_TITLE[code] ?? "Update failed", u.error?.message ?? "The update failed.",
               final ? ["dismiss"] : ["retry", "dismiss"]);
    }
    default:
      return null;                         // idle, checking (quiet), up_to_date
  }
}

/** The confirmation before anything is downloaded or installed: the version and the release notes, as plain text.
    null unless an update is offered. */
export function confirmDialog(u: UpdateInfo | null): { title: string; text: string; confirm: string } | null {
  if (!u || u.state !== "available" || !u.available_version) return null;
  const notes = u.notes?.trim() ? `What's new in ${u.available_version}:\n${u.notes.trim()}` : "No release notes.";
  return {
    title: `Install version ${u.available_version}?`,
    text: [`You have version ${u.current_version}.`, notes,
           "The update is downloaded and its signature and contents are checked before anything is installed. " +
           "Farming must be stopped. MS Farm Bot then restarts by itself. Your settings, profiles and calibration " +
           "are kept."].join("\n\n"),
    confirm: `Install ${u.available_version}`,
  };
}

/* ------------------------------------------------------------------ when the page asks */
export const ASK_STATE_MS = 3000;        // ask for the state at most this often until it arrives
export const ASK_TRIES = 5;              // then stop asking (e.g. the app has no update commands): no log spam
export const AUTO_RETRY_MS = 30000;      // a refused automatic check (e.g. a question was open) is tried again later
export const AUTO_TRIES = 3;
export const CLOSE_AFTER_S = 3;          // "ready": the page closes the app (app.quit) after this countdown; the
                                         // launcher Python started then restarts it

export interface Tries { tries: number; last: number }
export interface AutoCheck extends Tries { done: boolean }
export const ASK_START: Tries = { tries: 0, last: 0 };
export const AUTO_START: AutoCheck = { tries: 0, last: 0, done: false };

/** Ask for the state: a map is open (the update commands need one), no question is open (the app refuses commands
    then), the page has no state yet, and it has not asked ASK_TRIES times already. */
export const wantsState = (u: UpdateInfo | null, phase: string | undefined, promptOpen: boolean, a: Tries,
                           now: number) =>
  phase === "main" && !u && !promptOpen && a.tries < ASK_TRIES && (a.tries === 0 || now - a.last >= ASK_STATE_MS);

/** At most one accepted automatic check per page session, once the main screen shows and the notice is empty (idle,
    no error). Never while a question is open and never when updates are not available in this build; a refused one
    is tried again after AUTO_RETRY_MS, AUTO_TRIES times in all. */
export function shouldAutoCheck(u: UpdateInfo | null, phase: string | undefined, promptOpen: boolean, a: AutoCheck,
                                now: number): boolean {
  if (phase !== "main" || promptOpen || !u || a.done || a.tries >= AUTO_TRIES) return false;
  if (u.state !== "idle" || u.error) return false;
  return a.tries === 0 || now - a.last >= AUTO_RETRY_MS;
}

/** Seconds left before the page closes the app after "ready" (0 = close now). */
export const closeIn = (readySince: number, now: number) =>
  Math.max(0, CLOSE_AFTER_S - Math.floor(Math.max(0, now - readySince) / 1000));
