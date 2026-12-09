/* Bot controls. Every handler sends ONE command that calls the existing controller method; every gate and safety
   decision stays in Python. The page only mirrors the Qt Dashboard's enable rules; a refused command shows the app's
   reason (toast or next to the button). */
import { createContext, useContext, useEffect, useState } from "react";
import { AlertTriangle, Info, Play, RotateCcw, Square } from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { act, confirmLocal, send } from "@/bridge/client";
import type { Reply, ReceivedSnapshot } from "@/bridge/types";
import type { Icon } from "./common";

/* F-13: Smart Patrol is the ONE customer mode; the others are internal development / lab tools (Python decides which
   modes a configuration accepts: settings_model.mode_allowed). */
export const MODE_PY: Record<string, string> = { practice: "dry_run", walk: "movement_only", attack: "attack",
  patrol: "smart_patrol", patrol_dry: "smart_patrol_dry" };
export const MODE_KEY: Record<string, string> = { dry_run: "practice", movement_only: "walk", attack: "attack",
  smart_patrol: "patrol", smart_patrol_dry: "patrol_dry" };
export const MODE_NAME: Record<string, string> = { practice: "Practice", walk: "Walk only", attack: "Walk + attack",
  patrol: "Smart Patrol", patrol_dry: "Smart Patrol - no keys" };
/* the FarmLoop modes: only these farm between the LEFT / RIGHT edges */
export const EDGE_MODES = ["dry_run", "movement_only", "attack"];

export interface Ctl {
  farming: boolean; connected: boolean; latched: boolean; mode: string;
  start: () => void; stop: () => void; reset: () => void; setMode: (v: string) => void; setWatching: (v: boolean) => void;
  toggleConn: () => void; setting: (name: string, v: unknown, label: string) => void;
}
export const CtlCtx = createContext<Ctl | null>(null);
export const useCtl = () => useContext(CtlCtx);

export function makeCtl(s: ReceivedSnapshot): Ctl {
  const connected = s.view.capturing;
  return {
    farming: s.view.farming, connected, latched: !!s.view.estop, mode: MODE_KEY[s.mode] ?? s.mode,
    start: () => void act("Start", "farm.start"),
    stop: () => void act("Stop", "farm.stop"),
    reset: () => void act("Reset emergency stop", "estop.reset"),
    setMode: (v) => void act("Mode", "settings.set", { name: "mode", value: MODE_PY[v] ?? v }),
    setWatching: (v) => void act("I'm watching the game", "settings.set", { name: "watching", value: v }),
    toggleConn: () => void (connected ? act("Disconnect", "capture.disconnect") : act("Connect", "capture.connect")),
    setting: (name, v, label) => void act(label, "settings.set", { name, value: v }),
  };
}

export function StartStop({ big, small }: { big?: boolean; small?: boolean }) {
  const c = useCtl(); const size = big ? "lg" : small ? "sm" : undefined;
  return <>
    <Button variant="success" size={size} disabled={!c || c.latched || c.farming} onClick={c?.start}
      title={c?.mode === "practice" ? "Start (Practice: no keys are pressed)" : "Start farming in the selected mode"}><Play className="fill-current" />Start</Button>
    <Button size={size} disabled={!c || !(c.farming || c.connected)} onClick={c?.stop}
      title="Stop farming and send a release for every held key. If the game may have missed one, the status names the key to press."><Square />Stop</Button>
  </>;
}

/* One more trigger of the engine-side emergency stop (the same latch as F12). Works without a status snapshot.
   R-7 (W1, owner decision W-D4): the label is never cut. It wraps onto a second line when the room is short; the small
   and default buttons grow with it (the old fixed 36 px height is now their minimum height). The large one keeps its
   size (two lines fit in it): the Dashboard's large button looks as before. Same control, same command. No
   hook here: a test calls it as a plain function to reach its command (the Import dialog cases). */
export function EstopButton({ big, small, label = "Emergency stop", className }: { big?: boolean; small?: boolean; label?: string; className?: string }) {
  return <Button variant="danger" size={big ? "lg" : small ? "sm" : undefined} className={cn(!big && "h-auto min-h-9 py-1", className)}
    onClick={() => void act("Emergency stop", "estop.trigger")}
    title="Stops everything at once and sends a release for every held key. F12 does the same during a run."><AlertTriangle /><span className="whitespace-normal">{label}</span></Button>;
}

export function ResetEstopButton({ big, small, label = "Reset emergency stop", className }: { big?: boolean; small?: boolean; label?: string; className?: string }) {
  const c = useCtl();
  return <Button size={big ? "lg" : small ? "sm" : undefined} className={cn("border-danger/50", small && "h-9", className)}
    onClick={() => (c ? c.reset() : void act("Reset emergency stop", "estop.reset"))}><RotateCcw />{label}</Button>;
}

/* W1 fix round item 9 (review B-1, owner option A): F12 is watched while a run is active (FarmPanel starts and stops
   its hotkey with the run), so every F12 text says it stops a RUN - never "at any time". The button works always. */
export const F12_TEXT = "Press F12 during a run to stop it at once (emergency stop)";

export function F12Notice({ small }: { small?: boolean }) {
  return (
    <div className={cn("flex items-center gap-2 rounded-md border border-warning/35 bg-warning/8 font-medium text-warning",
      small ? "px-2.5 py-1 text-[12px]" : "rounded-lg px-3 py-2 text-[13px]")}>
      <Info className={cn("shrink-0", small ? "size-3.5" : "size-4")} /><span>{F12_TEXT}</span>
    </div>
  );
}

/* The other screens: emergency stop (or its reset) and the F12 notice in the screen header, always on screen. */
/* The header's F12 notice without a button: the Dashboard and the Mini have ONE emergency stop, in their own control
   area (owner specification 2026-12-09, A.5). Every other screen keeps EstopBar. */
export function F12Hint() {
  return (
    <span className="flex min-w-0 items-center gap-1 text-[12px] font-medium text-warning">
      <Info className="size-3.5 shrink-0" /><span>{F12_TEXT}</span></span>
  );
}

export function EstopBar({ latched }: { latched: boolean }) {
  return (
    <div className="flex min-w-0 items-center gap-2">
      <span className="flex min-w-0 items-center gap-1 text-[12px] font-medium text-warning" title={F12_TEXT}>
        <Info className="size-3.5 shrink-0" /><span>F12 stops a run</span></span>
      {latched ? <ResetEstopButton small label="Reset e-stop" className="shrink-0" /> : <EstopButton small className="shrink-0" />}
    </div>
  );
}

/* Only the most recent action's answer is shown (app-wide), and it fades after a few seconds - no stale
   "... requested" notes next to other buttons. */
let latestOwner = 0; let ownerSeq = 0; const msgListeners = new Set<() => void>();
export function useLatestMsg(ms = 5000): [Reply | null, (r: Reply) => void] {
  const [id] = useState(() => ++ownerSeq);
  const [r, setR] = useState<Reply | null>(null); const [, force] = useState(0);
  useEffect(() => { const f = () => force((x) => x + 1); msgListeners.add(f); return () => { msgListeners.delete(f); }; }, []);
  useEffect(() => { if (!r) return; const t = setTimeout(() => setR(null), r.ok ? ms : ms * 2); return () => clearTimeout(t); }, [r, ms]);
  const set = (x: Reply) => { latestOwner = id; setR(x); msgListeners.forEach((f) => f()); };
  return [latestOwner === id ? r : null, set];
}

export function ReplyNote({ r, className }: { r: Reply | null; className?: string }) {
  if (!r) return null;
  return <span className={cn("max-w-[340px] truncate text-[12px]", r.ok ? "text-success" : "text-warning", className)} title={r.detail}>
    {r.ok ? r.detail : "Not done: " + r.detail}</span>;
}

/* One command button; the app's answer (or refusal) shows next to it. ask: the page's own confirmation first. */
export function ActionButton({ label, icon: I, cmd, args, disabled, ask, destructive, onDone }: {
  label: string; icon: Icon; cmd: string; args?: Record<string, unknown>; disabled?: boolean; ask?: string; destructive?: boolean;
  onDone?: (r: Reply) => void;
}) {
  const [r, setR] = useLatestMsg(); const [busy, setBusy] = useState(false);
  return (
    <span className="inline-flex items-center gap-2">
      <Button size="sm" disabled={disabled || busy} title={label}
        onClick={async () => {
          if (ask && !(await confirmLocal({ title: label, text: ask, confirm: label.replace(/\.\.\.$/, ""), destructive }))) return;
          setBusy(true); const x = await send(cmd, args); setBusy(false); setR(x); onDone?.(x);
        }}><I />{label}</Button>
      <ReplyNote r={r} />
    </span>
  );
}
