/* The update notice (V1 Auto Update, F-14). Mounted once at the app root (App.tsx, the optional "update" plugin), in
   both phases. It shows the state Python pushes on the channel "update" (msbot/ui/update_commands.py) as a small card
   in the bottom-right corner: an available update (Install... / Later), the download progress, the check of the
   signature and contents, the install, and the outcome (installed and closing / failed / rolled back).
   - Nothing is installed without the user's confirmation here: Install... opens the confirmation (the existing modal,
     confirmLocal) with the version and the release notes as plain text; only its Install button sends update.install
     with that version. Python and the update core decide everything else (signature, farming stopped, apply).
   - Once a map is open the page asks for the state, then checks once by itself (update.check) when updates are
     available in this build. Idle, a quiet check, "up to date" and "not available in this build" show nothing.
   - "ready" (installed, pending its first start): the page closes the application through the normal close (app.quit)
     after a short countdown, or at once with Restart now. The launcher Python started waits for that close, then
     starts the new version (or the previous one when the new one cannot start). With the error "relaunch" the
     launcher could not be started: the card says so and the user starts the app again.
   - While a question is open the card is inert, as the rest of the page. A failure in this card never takes the rest
     of the app down (the boundary shows nothing). */
import { Component, useEffect, useRef, useState, type ErrorInfo, type ReactNode } from "react";
import { AlertTriangle, CircleCheck, Download, Loader2, RefreshCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { act, confirmLocal, send, subscribe } from "@/bridge/client";
import { useApp, useNow, usePrompts, useWindowSize } from "@/bridge/hooks";
import { cn } from "@/lib/utils";
import { ASK_START, AUTO_START, closeIn, closing, confirmDialog, notice, normalizeUpdate, restarts, shouldAutoCheck,
  wantsState, type AutoCheck, type Notice, type NoticeAction, type Tries, type UpdateInfo } from "./model";

const TONE: Record<Notice["tone"], string> = {
  info: "border-primary/45", ok: "border-success/45", warn: "border-warning/50", bad: "border-danger/55",
};
const ICON_TONE: Record<Notice["tone"], string> = {
  info: "text-primary", ok: "text-success", warn: "text-warning", bad: "text-danger",
};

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
  const label: Record<NoticeAction, string> = {
    install: "Install...", later: "Later", retry: "Try again", dismiss: "Dismiss",
    close_now: restarts(u) ? "Restart now" : "Close now",
  };
  const I = n.busy ? Loader2 : n.tone === "ok" ? CircleCheck : n.tone === "info" ? Download : AlertTriangle;
  return (
    <div ref={root} className={cn("fixed bottom-3 right-3 w-[min(360px,calc(100%-24px))]", closing(u) ? "z-[45]" : "z-20")}>
      <Card role="status" aria-live="polite" aria-label="Update"
        className={cn("flex flex-col gap-2 bg-card/95 px-3 py-2.5 shadow-xl backdrop-blur", TONE[n.tone])}>
        <div className="flex items-start gap-2">
          <I className={cn("mt-0.5 size-4 shrink-0", ICON_TONE[n.tone], n.busy && "animate-spin")} />
          <div className="min-w-0 flex-1">
            <div className="text-[13px] font-semibold leading-snug">{n.title}</div>
            <div className="whitespace-pre-line break-words text-[12.5px] leading-snug text-foreground/85">{n.text}</div>
            {left != null && left > 0 && (
              <div className="mt-1 text-[11.5px] text-faint">{restarts(u) ? "Restarting" : "Closing"} in {left} s</div>
            )}
          </div>
        </div>
        {n.progress != null && (
          <div role="progressbar" aria-label="Download" aria-valuemin={0} aria-valuemax={100}
            aria-valuenow={Math.round(n.progress * 100)} className="h-2 w-full overflow-hidden rounded-full border border-border bg-card-2">
            <div className="h-full bg-primary transition-[width]" style={{ width: `${Math.round(n.progress * 100)}%` }} />
          </div>
        )}
        {n.actions.length > 0 && (
          <div className="flex flex-wrap justify-end gap-2">
            {n.actions.map((a) => (
              <Button key={a} type="button" size="sm" variant={a === "install" || a === "close_now" ? "primary" : "default"}
                onClick={() => run(a)}>{a === "retry" && <RefreshCw />}{label[a]}</Button>
            ))}
          </div>
        )}
      </Card>
    </div>
  );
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
