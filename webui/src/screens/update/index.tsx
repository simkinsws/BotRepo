/* The update notice (V1 Auto Update, F-14). Mounted once at the app root (App.tsx, the optional "update" plugin), in
   both phases. It shows the state Python pushes on the channel "update" (msbot/ui/update_commands.py) as a small card
   in the bottom-right corner: an available update (Install... / Later), the download progress, the check of the
   signature and contents, the install, and the outcome (installed and closing / failed / rolled back).
   - Nothing is installed without the user's confirmation here: Install... opens the confirmation (the existing modal,
     confirmLocal) with the version, the download size and the release notes as plain text; only its Install button
     sends update.install with that version. Python and the update core decide everything else (signature, farming stopped, apply).
   - Once a map is open the page asks for the state, then checks once by itself (update.check) when updates are
     available in this build. Idle, a quiet check, "up to date" and "not available in this build" show nothing.
   - "ready" (installed, pending its first start): the page closes the application through the normal close (app.quit)
     after a short countdown, or at once with Restart now. The launcher Python started waits for that close, then
     starts the new version (or the previous one when the new one cannot start). With the error "relaunch" the
     launcher could not be started: the card says so and the user starts the app again.
   - While a question is open the card is inert, as the rest of the page. A failure in this card never takes the rest
     of the app down (the boundary shows nothing).
   - The card itself (view.tsx, DS1) shows the download size the signed manifest states, the release notes in their
     sections, the install steps as the updater reports them and, for a failure, what happened and the next step. It
     only presents; the commands are sent here. */
import { Component, useEffect, useRef, useState, type ErrorInfo, type ReactNode } from "react";
import { act, confirmLocal, send, subscribe } from "@/bridge/client";
import { useApp, useNow, usePrompts, useWindowSize } from "@/bridge/hooks";
import { ASK_START, AUTO_START, closeIn, closing, confirmDialog, notice, normalizeUpdate, shouldAutoCheck, wantsState,
  type AutoCheck, type NoticeAction, type Tries, type UpdateInfo } from "./model";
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

function UpdateCard() {
  const u = useUpdate();
  const phase = useApp()?.phase;
  const promptOpen = usePrompts().length > 0;
  const size = useWindowSize();
  const now = useNow(1000);
  const root = useRef<HTMLDivElement>(null);
  const asked = useRef<Tries>(ASK_START);
  const auto = useRef<AutoCheck>(AUTO_START);
  const [readyAt, setReadyAt] = useState<number | null>(null);
  const quitSent = useRef(false);

  useEffect(() => {                                    // the state, once a map is open (the commands need one)
    if (!wantsState(u, phase, promptOpen, asked.current, now)) return;
    asked.current = { tries: asked.current.tries + 1, last: now };
    void send("update.state");
  }, [u, phase, promptOpen, now]);

  useEffect(() => {                                    // one automatic check per page session
    if (!shouldAutoCheck(u, phase, promptOpen, auto.current, now)) return;
    auto.current = { ...auto.current, tries: auto.current.tries + 1, last: now };
    void send("update.check").then((r) => { if (r.ok) auto.current = { ...auto.current, done: true }; });
  }, [u, phase, promptOpen, now]);

  const ready = u?.state === "ready";
  useEffect(() => { setReadyAt(ready ? Date.now() : null); quitSent.current = false; }, [ready]);
  const left = ready && readyAt != null ? closeIn(readyAt, now) : null;
  useEffect(() => {                                    // installed: close the app (the normal close) to finish
    if (left !== 0 || quitSent.current) return;
    quitSent.current = true;
    void act("Close MS Farm Bot", "app.quit");
  }, [left]);

  useEffect(() => {                                    // inert while a question is open, as the rest of the page
    const el = root.current;
    if (!el) return;
    if (promptOpen) el.setAttribute("inert", ""); else el.removeAttribute("inert");
  });

  const n = notice(u);
  const mini = size.w < 520 || size.h < 360;
  if (!u || !n || ((phase !== "main" || mini) && !closing(u))) return null;

  const run = (a: NoticeAction) => {
    if (a === "install") void install(u);
    else if (a === "later" || a === "dismiss") void act("Update", "update.dismiss");
    else if (a === "retry") void act("Update", "update.check");
    else if (a === "close_now") { quitSent.current = true; void act("Close MS Farm Bot", "app.quit"); }
  };
  return <UpdateCardView u={u} n={n} left={left} onAction={run} rootRef={root} />;
}

class Boundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  componentDidCatch(e: Error, info: ErrorInfo) { console.error("update notice failed", e, info.componentStack); }
  render() { return this.state.failed ? null : this.props.children; }
}

export default function UpdateNotice() {
  return <Boundary><UpdateCard /></Boundary>;
}
