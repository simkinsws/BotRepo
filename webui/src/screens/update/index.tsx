/* The update notice (V1 Auto Update, F-14). Mounted once at the app root (App.tsx, the optional "update" plugin), in
   both phases. It shows the state Python pushes on the channel "update" (msbot/ui/update_commands.py) as a small card
   in the bottom-right corner: an available update (Install... / Later), the download progress, the check of the
   signature and contents, the install, and the outcome (installed and closing / updated and running / failed /
   rolled back).
   - READINESS: once the current phase's screen has rendered with its data (model.screenHasData: the account screens
     and the map chooser with the app state; the main screen with a snapshot too - review M-2), it sends update.ready
     (ReadySignal, outside the card's error boundary, so a fault in the card never withholds it). It is sent on the
     next task after that render, so a screen that throws on its data (no root error boundary: the page unmounts)
     cancels it. Python records only then that a newly installed version starts; until then the previous version is
     kept and the launcher counts the start as unproven (msbot/update/startup.py, READINESS). A version whose page
     never gets this far is rolled back. The card's own automatic check waits until readiness is settled (accepted,
     given up, or ReadySignal itself failed; review M-1 and round 2 NIT-1), so it never takes the place of the
     "updated" confirmation. While Python still records the start it refuses the check (READINESS_RUNNING); that
     refusal is retried after a few seconds and counts no try (model.afterAutoCheck; round 2 MINOR-1).
   - Nothing is installed without the user's confirmation here: Install... opens the confirmation (the existing modal,
     confirmLocal) with the version, the download size and the release notes as plain text; only its Install button
     sends update.install with that version. Python and the update core decide everything else (signature, farming stopped, apply).
   - Once a map is open the page asks for the state, then checks once by itself (update.check) when updates are
     available in this build. Idle, that quiet check, its "up to date" and "not available in this build" show
     nothing; a check the user asked for (Try again) shows "Checking" and "up to date" too.
   - "ready" (installed, pending its first start): the page closes the application through the normal close (app.quit)
     after a short countdown, or at once with Restart now. The launcher Python started waits for that close, then
     starts the new version (or the previous one when the new one cannot start). With the error "relaunch" the
     launcher could not be started: the card says so and the user starts the app again.
   - While a question is open the card is inert, as the rest of the page. A failure in this card never takes the rest
     of the app down (the boundary shows nothing).
   - The card itself (view.tsx, DS1) shows the download size the signed manifest states, the release notes in their
     sections, the install steps as the updater reports them and, for a failure, what happened and the next step. It
     only presents; the commands are sent here. */
import { Component, useCallback, useEffect, useRef, useState, useSyncExternalStore, type ErrorInfo,
  type ReactNode } from "react";
import { CH, act, confirmLocal, hub, send, subscribe } from "@/bridge/client";
import { useApp, useNow, usePrompts, useWindowSize } from "@/bridge/hooks";
import { APP_NAME, ASK_START, AUTO_START, READY_RETRY_MS, READY_START, READY_TRIES, afterAutoCheck, closeIn, closing,
  confirmDialog, notice, normalizeUpdate, screenHasData, shouldAutoCheck, wantsReady, wantsState, type AutoCheck, type NoticeAction,
  type ReadyTries, type Tries, type UpdateInfo } from "./model";
import { UpdateCardView } from "./view";

/** The latest "update" payload (null until Python sent a valid one; back to null when the hub forgets it). */
function useUpdate(): UpdateInfo | null {
  const [u, setU] = useState<UpdateInfo | null>(null);
  useEffect(() => subscribe("update", (p) => {
    const n = normalizeUpdate(p);
    if (n || p === undefined) setU(n);
    else console.warn("msbot update: payload not understood");
  }, { replay: true }), []);
  return u;
}

async function install(u: UpdateInfo) {
  const d = confirmDialog(u);
  if (!d || !u.available_version) return;
  if (!(await confirmLocal({ title: d.title, text: d.text, confirm: d.confirm }))) return;
  await act("Update", "update.install", { version: u.available_version });
}

function UpdateCard({ readied }: { readied: boolean }) {
  const u = useUpdate();
  const phase = useApp()?.phase;
  const promptOpen = usePrompts().length > 0;
  const size = useWindowSize();
  const now = useNow(1000);
  const root = useRef<HTMLDivElement>(null);
  const asked = useRef<Tries>(ASK_START);
  const auto = useRef<AutoCheck>(AUTO_START);
  const [readyAt, setReadyAt] = useState<number | null>(null);
  const [manual, setManual] = useState(false);          // the user asked for the current check (Try again)
  const quitSent = useRef(false);

  useEffect(() => {                                    // the state, once a map is open (the commands need one)
    if (!wantsState(u, phase, promptOpen, asked.current, now)) return;
    asked.current = { tries: asked.current.tries + 1, last: now };
    void send("update.state");
  }, [u, phase, promptOpen, now]);

  useEffect(() => {                                    // one automatic check per page session, after readiness
    if (!shouldAutoCheck(u, phase, promptOpen, auto.current, now, readied)) return;
    auto.current = { ...auto.current, tries: auto.current.tries + 1, last: now };
    void send("update.check").then((r) => { auto.current = afterAutoCheck(auto.current, r.ok, r.detail, Date.now()); });
  }, [u, phase, promptOpen, now, readied]);

  const ready = u?.state === "ready";
  useEffect(() => { setReadyAt(ready ? Date.now() : null); quitSent.current = false; }, [ready]);
  const left = ready && readyAt != null ? closeIn(readyAt, now) : null;
  useEffect(() => {                                    // installed: close the app (the normal close) to finish
    if (left !== 0 || quitSent.current) return;
    quitSent.current = true;
    void act(`Close ${APP_NAME}`, "app.quit");
  }, [left]);

  useEffect(() => {                                    // inert while a question is open, as the rest of the page
    const el = root.current;
    if (!el) return;
    if (promptOpen) el.setAttribute("inert", ""); else el.removeAttribute("inert");
  });

  const n = notice(u, manual);
  const mini = size.w < 520 || size.h < 360;
  if (!u || !n || ((phase !== "main" || mini) && !closing(u))) return null;

  const run = (a: NoticeAction) => {
    if (a === "install") void install(u);
    else if (a === "later" || a === "dismiss") { setManual(false); void act("Update", "update.dismiss"); }
    else if (a === "retry") { setManual(true); void act("Update", "update.check"); }
    else if (a === "close_now") { quitSent.current = true; void act(`Close ${APP_NAME}`, "app.quit"); }
  };
  return <UpdateCardView u={u} n={n} left={left} onAction={run} rootRef={root} />;
}

/** Whether a channel has a payload. It re-renders only when that changes, not on every push (the snapshot arrives
    several times a second). */
function useHas(channel: string) {
  const sub = useCallback((cb: () => void) => hub.subscribe(channel, cb), [channel]);
  return useSyncExternalStore(sub, () => hub.latest(channel) != null);
}

/** update.ready, once (model.wantsReady): the current phase's screen has rendered with its data
    (model.screenHasData; review M-2). Sent on the next task after that render, so a screen that throws on its data
    (the page unmounts: no root error boundary) cancels it in the cleanup. A refused one is sent again after
    READY_RETRY_MS. `onSettled` once it was accepted or given up (the card's automatic check waits for it). No timer
    runs then, so it costs nothing for the rest of the session. */
function ReadySignal({ onSettled }: { onSettled: () => void }) {
  const app = useApp();
  const shown = screenHasData(app?.phase, app !== null, useHas(CH.snapshot));
  const promptOpen = usePrompts().length > 0;
  const r = useRef<ReadyTries>(READY_START);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    const now = Date.now();
    const c = r.current;
    if (c.done || c.tries >= READY_TRIES) { onSettled(); return; }
    if (!wantsReady(shown, promptOpen, c, now)) {
      if (!shown || promptOpen || c.tries === 0) return;
      const id = setTimeout(() => setTick((t) => t + 1), Math.max(0, READY_RETRY_MS - (now - c.last)));
      return () => clearTimeout(id);                    // a refused one: try again when its slot opens
    }
    const id = setTimeout(() => {                       // after this render was committed (review M-2)
      r.current = { ...r.current, tries: r.current.tries + 1, last: Date.now() };
      void send("update.ready").then((x) => {
        if (x.ok) r.current = { ...r.current, done: true };
        setTick((t) => t + 1);                          // accepted: settled; refused: tried again in its slot
      });
    }, 0);
    return () => clearTimeout(id);
  }, [shown, promptOpen, tick, onSettled]);
  return null;
}

/** Shows nothing after a fault in its children; `onError` is told once (the readiness signal's boundary settles
    readiness with it, so the card's automatic check still runs: review round 2, NIT-1). */
class Boundary extends Component<{ children: ReactNode; onError?: () => void }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  componentDidCatch(e: Error, info: ErrorInfo) {
    console.error("update notice failed", e, info.componentStack);
    this.props.onError?.();
  }
  render() { return this.state.failed ? null : this.props.children; }
}

export default function UpdateNotice() {
  const [readied, setReadied] = useState(false);       // readiness accepted, given up or failed: the card may check
  const settled = useCallback(() => setReadied(true), []);
  return <><Boundary onError={settled}><ReadySignal onSettled={settled} /></Boundary><Boundary><UpdateCard readied={readied} /></Boundary></>;
}
