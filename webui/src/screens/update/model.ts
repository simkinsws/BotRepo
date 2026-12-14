/* The update notice's page-side model (V1 Auto Update, F-14): the payload Python pushes on the channel "update"
   (msbot/ui/update_commands.py), what the notice shows for each state, the confirmation text and when the page asks
   for a check. Pure (no React, no bridge): unit-tested in webui/tests/update.test.ts. Every decision stays in Python
   and in the update core (signature, verification, install, rollback); the page only shows the state, asks the user
   and sends commands. */

/** The product's display name: src/lib/brand.ts PRODUCT_NAME, repeated because this module has no imports (the node
    tests load it directly); webui/tests/branding.test.ts pins the two equal. */
export const APP_NAME = "VORQETIX";

export const UPDATE_STATES = ["idle", "checking", "available", "downloading", "verifying", "ready", "installing", "failed",
  "up_to_date", "updated"] as const;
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
  size: number | null;                  // the offer's exact package size in bytes (the VERIFIED manifest's signed size)
  progress: number | null;              // 0..1 while downloading
  /** "updated" only: the version this start replaced. Python sends it once the new version is READY (the page's
      update.ready came back and the start was recorded), never because the process merely started. */
  updated_from: string | null;
  error: UpdateError | null;
}

const VERSION = /^(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})$/;
/** the manifest's notes limit (msbot.update.manifest.MAX_NOTES_CHARS), in characters as Python counts them */
export const MAX_NOTES_CHARS = 20000;
/** the manifest's package limit (msbot.update.manifest.MAX_PACKAGE_BYTES): a signed size is 1 .. this */
export const MAX_PACKAGE_BYTES = 2 * 1024 ** 3;

const isObj = (x: unknown): x is Record<string, unknown> => typeof x === "object" && x !== null && !Array.isArray(x);
const shortText = (x: unknown, max: number): x is string => typeof x === "string" && x.length <= max;
/** At most `max` characters as Python's len() counts them: Unicode code points (an emoji is 1, not 2 UTF-16 units; a
    lone surrogate is 1), so the page accepts exactly the notes the signed manifest may carry. */
export const notesFit = (x: unknown, max = MAX_NOTES_CHARS): x is string => {
  if (typeof x !== "string") return false;
  if (x.length <= max) return true;          // never more code points than UTF-16 units
  if (x.length > 2 * max) return false;      // never more than 2 units per code point
  return [...x].length <= max;
};
const validSize = (x: unknown): x is number => typeof x === "number" && Number.isSafeInteger(x) && x >= 1 && x <= MAX_PACKAGE_BYTES;

/** The payload as the page uses it, or null when it is not one (the page then ignores it). A size comes only with an
    offered version (Python sends it only then); an invalid one refuses the whole payload. updated_from is a version
    exactly with state "updated" (absent counts as null). */
export function normalizeUpdate(raw: unknown): UpdateInfo | null {
  if (!isObj(raw)) return null;
  const { state, current_version: cur, available_version: av, notes, size, progress: p, error: e } = raw;
  const from = raw.updated_from === undefined ? null : raw.updated_from;
  if ((state === "updated") !== (typeof from === "string" && VERSION.test(from))) return null;
  if (from !== null && state !== "updated") return null;
  if (!(UPDATE_STATES as readonly unknown[]).includes(state)) return null;
  if (!shortText(cur, 32) || !cur) return null;
  if (av !== null && !(typeof av === "string" && VERSION.test(av))) return null;
  if (notes !== null && !notesFit(notes)) return null;
  if (size !== null && !(validSize(size) && av !== null)) return null;
  if (p !== null && !(typeof p === "number" && Number.isFinite(p))) return null;
  let error: UpdateError | null = null;
  if (e !== null) {
    if (!isObj(e) || !shortText(e.code, 40) || !shortText(e.message, 1000)) return null;
    error = { code: e.code, message: e.message };
  }
  return { state: state as UpdateStateName, current_version: cur, available_version: av as string | null,
           notes: notes as string | null, size: size as number | null,
           progress: p === null ? null : Math.min(1, Math.max(0, p as number)), updated_from: from as string | null, error };
}

/* ------------------------------------------------------------------ the download size (UP-1 / U-1) */
const grouped = (n: number) => String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ",");

/** MB = 1,000,000 bytes, one decimal ("231.4 MB"); below 0.1 MB "less than 0.1 MB". */
export const megabytes = (bytes: number) => (bytes < 50_000 ? "less than 0.1 MB" : `${(bytes / 1e6).toFixed(1)} MB`);

/** "231.4 MB (231,412,345 bytes)": the rounded size and the exact signed byte count. */
export const formatSize = (bytes: number) => `${megabytes(bytes)} (${grouped(bytes)} ${bytes === 1 ? "byte" : "bytes"})`;

/** The size as the card shows it and the confirmation's line. */
export const sizeText = (u: UpdateInfo) => (u.size == null ? "not reported" : formatSize(u.size));
export const sizeLine = (u: UpdateInfo) => `Download size: ${sizeText(u)}`;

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
  progress: number | null;               // a bar (0..1) while downloading: the only measured progress there is
  busy: boolean;                         // a step is running: a spinner, no action
  actions: NoticeAction[];
  stage: StageId | null;                 // the step under way (download .. restart); null outside the install steps
  steps: Step[] | null;                  // the steps as the card shows them (installSteps)
  size: string | null;                   // an offer: its download size ("231.4 MB (231,412,345 bytes)" or "not reported")
  next: string | null;                   // a failure: what the user can do next
  details: string | null;                // a failure: the app's own message, when the page's plain text replaces it
}

export const percent = (p: number | null) => (p == null ? "" : `${Math.round(Math.min(1, Math.max(0, p)) * 100)} %`);

/* ------------------------------------------------------------------ the install steps (UP-3, as reported) */
/** The steps the updater really reports, in order: "downloading" (with its measured share of the signed size),
    "verifying" (the downloaded package checked again against the signed size and SHA-256), "installing" (one call of
    the update core on the UI thread: unpack, then switch to the new version; no progress is reported inside it) and
    "ready" (installed, the restart pending). Only the download has a percentage; nothing is estimated. */
export const STAGES = ["download", "verify", "install", "restart"] as const;
export type StageId = (typeof STAGES)[number];
export const STAGE_LABEL: Record<StageId, string> = { download: "Download", verify: "Check", install: "Install", restart: "Restart" };
const STAGE_OF: Partial<Record<UpdateStateName, StageId>> = {
  downloading: "download", verifying: "verify", installing: "install", ready: "restart",
};
export const stageOf = (u: UpdateInfo | null): StageId | null => (u ? STAGE_OF[u.state] ?? null : null);
export type StepState = "done" | "current" | "todo";
/** "done", "current" or "todo" for a step, given the step under way. */
export const stepState = (step: StageId, current: StageId): StepState => {
  const a = STAGES.indexOf(step), b = STAGES.indexOf(current);
  return a < b ? "done" : a === b ? "current" : "todo";
};
export interface Step { id: StageId; label: string; state: StepState }
/** The steps the card shows, or null outside them. Installed, but the app could not start its own restart ("ready"
    with the "relaunch" error): no restart is under way, so the last step is the user's "Start again", shown as next
    (never "in progress"). "updated" (the new version is running and ready): every step done. */
export function installSteps(u: UpdateInfo | null): Step[] | null {
  if (u?.state === "updated") return STAGES.map((s): Step => ({ id: s, label: STAGE_LABEL[s], state: "done" }));
  const cur = stageOf(u);
  if (!u || !cur) return null;
  const userStarts = u.state === "ready" && !restarts(u);
  return STAGES.map((s): Step => (s === "restart" && userStarts
    ? { id: s, label: "Start again", state: "todo" }
    : { id: s, label: STAGE_LABEL[s], state: stepState(s, cur) }));
}

/* ------------------------------------------------------------------ failures (UP-4: as the user sees them) */
/** The page's plain text for each failure code Python sends (msbot/ui/update_commands.py): a title, what happened,
    what it means for the installed version and the next step. Text only: every decision (refusal, rollback, what is
    offered again) stays in Python and the update core. `own`: the app's message is itself the plain text (it carries
    the versions), so it is shown as the text rather than under Details. */
export interface FailureCopy { title: string; text: string; next: string; tone: "warn" | "bad"; final: boolean; own?: boolean }
export const FAILURES: Record<string, FailureCopy> = {
  farming: { title: "Update not installed", tone: "warn", final: false,          // also: the bot's state was unreadable (fail closed)
    text: "Farming was running, or the bot's state could not be read, at the install step, so nothing was installed. Your installed version is unchanged.",
    next: "Make sure farming is stopped and a map is open, then choose Try again." },
  signature: { title: "Update refused", tone: "bad", final: false,               // also: no or a malformed signature, no usable key or verifier
    text: `The update could not be verified as signed by the ${APP_NAME} update key, so it was refused. Nothing was installed and your installed version is unchanged.`,
    next: "Wait a while, then choose Try again. If it is refused again, keep using your current version." },
  manifest: { title: "Update information unreadable", tone: "bad", final: false,
    text: "The update information could not be downloaded or read. Nothing was installed and your installed version is unchanged.",
    next: "Check your internet connection, then choose Try again." },
  package: { title: "Update package refused", tone: "bad", final: false,
    text: "The update package could not be downloaded, or it failed a check, so it was removed. Nothing was installed and your installed version is unchanged.",
    next: "Check your internet connection and free disk space, then choose Try again." },
  apply: { title: "Update not installed", tone: "bad", final: false,
    text: "The update could not be installed. Your installed version is unchanged.",
    next: "Choose Try again. If it fails again, install the new version with the full installer." },
  changed: { title: "Update offer changed", tone: "warn", final: false,
    text: "The update offer changed after you confirmed it, so nothing was installed. Your installed version is unchanged.",
    next: "Choose Try again to see the current offer before installing." },
  error: { title: "Update failed", tone: "bad", final: false,
    text: "Something went wrong during the update. Nothing was installed and your installed version is unchanged.",
    next: "Wait a while, then choose Try again." },
  manual_required: { title: "Update needs the installer", tone: "warn", final: true, own: true, text: "",
    next: "Install the new version with the full installer." },
  rolled_back: { title: "Previous version restored", tone: "warn", final: true, own: true, text: "",
    next: "Nothing to do: keep using this version. The version that did not finish starting is not offered again; a newer version will be." },
};

/** What the notice shows; null = nothing (idle, a quiet check, up to date, or not available in this build).
    `manual`: the user asked for this check (Try again): then the check and its "up to date" result are shown too. */
export function notice(u: UpdateInfo | null, manual = false): Notice | null {
  if (!u) return null;
  const v = u.available_version ?? "?";
  const n = (tone: Notice["tone"], title: string, text: string, o: Partial<Notice> = {}): Notice =>
    ({ tone, title, text, progress: null, busy: false, actions: [], stage: stageOf(u), steps: installSteps(u), size: null,
       next: null, details: null, ...o });
  switch (u.state) {
    case "available":
      return n("info", `Update available: version ${v}`, `You have version ${u.current_version}.`,
               { actions: ["install", "later"], size: sizeText(u) });
    case "downloading": {
      const of = u.size == null ? "" : ` of ${megabytes(u.size)}`;
      return n("info", `Downloading version ${v}`, `Downloaded ${percent(u.progress ?? 0)}${of}.`,
               { busy: true, progress: u.progress ?? 0 });
    }
    case "verifying":
      return n("info", `Checking version ${v}`, "Checking that the download matches the signed update.", { busy: true });
    case "installing":
      return n("info", `Installing version ${v}`, `${APP_NAME} closes when the update is installed.`, { busy: true });
    case "ready":
      return n("ok", `Version ${v} installed`,
               (restarts(u) ? `${APP_NAME} restarts now to finish the update.`
                            : u.error?.message ?? `${APP_NAME} closes now. Start it again from the Start menu.`) +
               " If the new version cannot start, the previous version comes back by itself.",
               { actions: ["close_now"] });
    case "updated":
      return n("ok", `Updated to version ${u.current_version}`,
               `${APP_NAME} was updated from version ${u.updated_from ?? "?"} and has started correctly. Your ` +
               "settings, profiles and calibration are kept.", { actions: ["dismiss"] });
    case "checking":
      return manual ? n("info", "Checking for updates", `Looking for a new version of ${APP_NAME}.`, { busy: true }) : null;
    case "up_to_date":
      return manual ? n("ok", `${APP_NAME} is up to date`, `You have the latest version, ${u.current_version}.`,
                        { actions: ["dismiss"] }) : null;
    case "failed": {
      const code = u.error?.code ?? "error";
      const message = u.error?.message ?? "The update failed.";
      const f = Object.prototype.hasOwnProperty.call(FAILURES, code) ? FAILURES[code] : undefined;   // own codes only
      if (!f) return n("bad", "Update failed", message, { actions: ["retry", "dismiss"] });     // a code this page does not know: as sent
      return n(f.tone, f.title, f.own ? message : f.text, {
        actions: f.final ? ["dismiss"] : ["retry", "dismiss"], next: f.next, details: f.own ? null : message,
      });
    }
    default:
      return null;                         // idle (and a quiet check, up to date: above)
  }
}

/** The confirmation before anything is downloaded or installed: the version, the download size and the release notes,
    as plain text. null unless an update is offered. */
export function confirmDialog(u: UpdateInfo | null): { title: string; text: string; confirm: string } | null {
  if (!u || u.state !== "available" || !u.available_version) return null;
  const notes = u.notes?.trim() ? `What's new in ${u.available_version}:\n${u.notes.trim()}` : "No release notes.";
  return {
    title: `Install version ${u.available_version}?`,
    text: [`You have version ${u.current_version}.\n${sizeLine(u)}`, notes,
           "The update is downloaded and its signature and contents are checked before anything is installed. " +
           `Farming must be stopped. ${APP_NAME} then restarts by itself. The previous version is kept until the new ` +
           "one has started correctly, and comes back by itself if it cannot start. Your settings, profiles and " +
           "calibration are kept."].join("\n\n"),
    confirm: `Install ${u.available_version}`,
  };
}

/* ------------------------------------------------------------------ when the page asks */
export const ASK_STATE_MS = 3000;        // ask for the state at most this often until it arrives
export const ASK_TRIES = 5;              // then stop asking (e.g. the app has no update commands): no log spam
export const AUTO_RETRY_MS = 30000;      // a refused automatic check (e.g. a question was open) is tried again later
export const AUTO_TRIES = 3;
export const AUTO_WAIT_MS = 3000;        // a check refused because Python still records the start: tried again this
export const AUTO_WAITS = 40;            // soon, without counting a try, at most this many times (2 minutes)
/** Python's refusal while it records the start (msbot/ui/update_commands.py READINESS_RUNNING; a test pins it). Matched
    by its exact text, so it is a protocol token as well as a message: it keeps the former product name (the
    2026-12-14 rename is display only). */
export const READINESS_RUNNING = "MS Farm Bot is still recording its start - try again in a moment";
export const CLOSE_AFTER_S = 3;          // "ready": the page closes the app (app.quit) after this countdown; the
                                         // launcher Python started then restarts it

export interface Tries { tries: number; last: number }
/** `wait`: the last refusal was READINESS_RUNNING (retried after AUTO_WAIT_MS, no try counted); `waits`: how many. */
export interface AutoCheck extends Tries { done: boolean; wait?: boolean; waits?: number }
export const ASK_START: Tries = { tries: 0, last: 0 };
export const AUTO_START: AutoCheck = { tries: 0, last: 0, done: false, wait: false, waits: 0 };

/** Ask for the state: a map is open (the update commands need one), no question is open (the app refuses commands
    then), the page has no state yet, and it has not asked ASK_TRIES times already. */
export const wantsState = (u: UpdateInfo | null, phase: string | undefined, promptOpen: boolean, a: Tries,
                           now: number) =>
  phase === "main" && !u && !promptOpen && a.tries < ASK_TRIES && (a.tries === 0 || now - a.last >= ASK_STATE_MS);

/** At most one accepted automatic check per page session, once the main screen shows, readiness was settled
    (`readied`: update.ready accepted or given up; review M-1 - a check started before readiness would take the place
    of the "updated" confirmation) and the notice is empty (idle, no error: after "updated" only once it is
    dismissed). Never while a question is open and never when updates are not available in this build; a refused one
    is tried again after AUTO_RETRY_MS, AUTO_TRIES times in all. A refusal because Python still records the start
    (update.ready was accepted, its thread runs: review round 2, MINOR-1) is tried again after AUTO_WAIT_MS and counts
    no try, AUTO_WAITS times at most (afterAutoCheck). */
export function shouldAutoCheck(u: UpdateInfo | null, phase: string | undefined, promptOpen: boolean, a: AutoCheck,
                                now: number, readied: boolean): boolean {
  if (phase !== "main" || !readied || promptOpen || !u || a.done || a.tries >= AUTO_TRIES) return false;
  if (u.state !== "idle" || u.error) return false;
  if (a.wait) return now - a.last >= AUTO_WAIT_MS;
  return a.tries === 0 || now - a.last >= AUTO_RETRY_MS;
}

/** The automatic check's state after Python's reply to it (the try was counted when it was sent): accepted = done;
    READINESS_RUNNING = the try is given back and it waits AUTO_WAIT_MS (bounded by AUTO_WAITS, then it counts as an
    ordinary refusal); any other refusal = an ordinary one (AUTO_RETRY_MS). */
export function afterAutoCheck(a: AutoCheck, ok: boolean, detail: string, now: number): AutoCheck {
  if (ok) return { ...a, done: true, wait: false };
  const waits = a.waits ?? 0;
  if (detail === READINESS_RUNNING && waits < AUTO_WAITS) {
    return { ...a, tries: Math.max(0, a.tries - 1), last: now, wait: true, waits: waits + 1 };
  }
  return { ...a, wait: false };
}

/* ------------------------------------------------------------------ readiness (update.ready) */
export const READY_RETRY_MS = 3000;      // a refused update.ready (e.g. the rate limit) is sent again after this
export const READY_TRIES = 20;           // then stop: the launcher's count decides at the next start
export interface ReadyTries extends Tries { done: boolean }
export const READY_START: ReadyTries = { tries: 0, last: 0, done: false };

/** The current phase's screen has its data (review M-2), as App.tsx chooses the screen: the account screens and
    the map chooser need the app state; the main screen needs a snapshot too (until one arrives App shows "Waiting"). */
export const screenHasData = (phase: string | undefined, appReceived: boolean, snapshot: boolean) =>
  appReceived && (phase === "account" || phase === "choose_map" || snapshot);

/** Send update.ready: the current phase's screen has rendered with its data (`shown`: screenHasData; any phase - the
    account screens and the map chooser count, the commands work there), no question is open (the app refuses
    commands then), it was not yet accepted and not tried READY_TRIES times. This, answered through the bridge, is
    the application's READINESS: only then does Python record that a newly installed version starts
    (msbot/update/startup.py). */
export const wantsReady = (shown: boolean, promptOpen: boolean, r: ReadyTries, now: number) =>
  shown && !promptOpen && !r.done && r.tries < READY_TRIES && (r.tries === 0 || now - r.last >= READY_RETRY_MS);

/** Seconds left before the page closes the app after "ready" (0 = close now). */
export const closeIn = (readySince: number, now: number) =>
  Math.max(0, CLOSE_AFTER_S - Math.floor(Math.max(0, now - readySince) / 1000));
