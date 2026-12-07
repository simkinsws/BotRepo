/* The wizard's view of the existing calibration session (channel "calib", msbot/ui/calibration_commands.py) and of
   the onboarding state (channel "onboarding"). Nothing new on the Python side: the wizard sends the same calib.*
   commands as the calibration screen and waits for the state they produce.

   Gap 4 (calib.save closes the session) is handled here, page-side: a character step opens its own session, saves it
   when the user moves on (Next = save and continue), and the next step opens a new one. Leaving a step with changes
   that are not saved asks first; nothing saved is ever lost, and nothing is saved without the user's Next. */
import { useEffect, useSyncExternalStore } from "react";
import { act, send, subscribe } from "@/bridge/client";
import type { Reply } from "@/bridge/types";
import { incomplete, merge, type CalibState, type Frame } from "@/screens/calibration/model";
import { normalize, type ObState } from "./model";

// ------------------------------------------------------------------------------------------------ calibration
let calib: CalibState = { open: false };
let raw: Frame | null = null;            // the last picture itself (after a Test the view is the app's own drawing)
const calibSubs = new Set<() => void>();
let started = false;
let asked = 0;

function start() {
  if (started) return;
  started = true;
  subscribe("calib", (p) => {
    calib = merge<CalibState>("calib", calib, p);
    if (calib.frame && calib.frame.raw !== false) raw = calib.frame;
    if (incomplete("calib", calib) && Date.now() - asked > 3000) { asked = Date.now(); void send("calib.state"); }
    calibSubs.forEach((f) => f());
  }, { replay: true });
}

export const calibStore = {
  get: (): CalibState => calib,
  subscribe(f: () => void) {
    start(); calibSubs.add(f);
    return () => { calibSubs.delete(f); };
  },
  /** back at the map chooser: no session */
  reset() { calib = { open: false }; raw = null; calibSubs.forEach((f) => f()); },
};

/** The picture the wizard shows: the last real picture, never the Test's drawing (the wizard draws its own marks). */
export const shownFrame = (s: CalibState): Frame | null => (s.frame?.raw === false ? raw ?? s.frame : s.frame ?? null);

export const useCalib = (): CalibState => useSyncExternalStore(calibStore.subscribe, calibStore.get, calibStore.get);

/** The first state after `seq` with the session no longer busy (or closed); null after `ms`. Every calib action is
    done after the command's reply and then pushes the state once (calibration_commands._defer). */
export function settled(seq: number | undefined, ms = 20000): Promise<CalibState | null> {
  return new Promise((resolve) => {
    let un: () => void = () => undefined;
    const done = (v: CalibState | null) => { clearTimeout(timer); un(); resolve(v); };
    const check = () => {
      const s = calibStore.get();
      if (!s.open || ((s.seq ?? 0) > (seq ?? 0) && !s.busy)) done(s);
    };
    const timer = setTimeout(() => done(null), ms);
    un = calibStore.subscribe(check);
  });
}

/** One calib action and the state it produced. The app's refusal shows as a toast (act) and resolves {reply, state:
    null}; a state with an error message is the flow's own refusal (shown by the step). */
export async function calibDo(label: string, name: string, args?: Record<string, unknown>): Promise<{ reply: Reply; state: CalibState | null }> {
  const seq = calibStore.get().seq;
  const reply = await act(label, `calib.${name}`, args);
  if (!reply.ok) return { reply, state: null };
  return { reply, state: await settled(seq) };
}

/** A selection command (target, rect, point, clear): answered at once with the new state (no wait for a message). */
export async function calibSet(label: string, name: string, args?: Record<string, unknown>): Promise<boolean> {
  const seq = calibStore.get().seq;
  const reply = await act(label, `calib.${name}`, args);
  if (!reply.ok) return false;
  await settled(seq, 3000);
  return true;
}

/** Open a calibration session on a new picture (refused while farming, without a game picture, or while the Monster
    Wizard is open: the reply says why). */
export async function openSession(): Promise<Reply> {
  if (calibStore.get().open) return { id: null, cmd: "calib.open", ok: true, detail: "calibration is already open" };
  const seq = calibStore.get().seq;
  const r = await send("calib.open");
  if (r.ok) await settled(seq, 8000);
  return r;
}

/** Unsaved changes in the open session (the flow keeps an undo step for every applied change). */
export const dirty = (s: CalibState) => s.open && !!s.undo;

// ------------------------------------------------------------------------------------------------ onboarding
let ob: ObState | null = null;
let obError: string | null = null;
const obSubs = new Set<() => void>();
let obStarted = false;

function obStart() {
  if (obStarted) return;
  obStarted = true;
  subscribe("onboarding", (p) => {
    const n = normalize(p);
    obError = n ? null : (typeof (p as { error?: unknown })?.error === "string" ? (p as { error: string }).error : "The setup state could not be read.");
    if (n) ob = n;
    obSubs.forEach((f) => f());
  }, { replay: true });
}

export const obStore = {
  get: () => ob,
  error: () => obError,
  subscribe(f: () => void) {
    obStart(); obSubs.add(f);
    return () => { obSubs.delete(f); };
  },
};

export const useOnboarding = (): ObState | null => useSyncExternalStore(obStore.subscribe, obStore.get, obStore.get);
export const useOnboardingError = (): string | null => useSyncExternalStore(obStore.subscribe, obStore.error, obStore.error);

/** Ask for the state now and then every `ms` while `on` (readiness reads the live picture: it changes by itself). */
export function usePollState(on: boolean, ms: number) {
  useEffect(() => {
    void send("onboarding.state");
    if (!on) return;
    const id = setInterval(() => void send("onboarding.state"), ms);
    return () => clearInterval(id);
  }, [on, ms]);
}
