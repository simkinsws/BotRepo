/* The "dash" channel (session statistics, F-15) for the Dashboard and the Mini Dashboard. One store for both layouts:
   the latest checked payload of the OPEN map. Going back to the map chooser forgets it, so another map never shows
   the previous map's figures; the app pushes the new map's state within a second.
   G9 (display honesty, 2026-12-09): the store also keeps the receive time of the latest push, so that a silent channel
   (no push for more than 3 s) shows the figures as stale with their age (honesty.dashSilence), never blanked. */
import { useSyncExternalStore } from "react";
import { CH, act, confirmLocal, hub } from "@/bridge";
import { useNow } from "@/bridge/hooks";
import { dashSilence } from "./honesty";
import { normalizeDash, type DashState, type Silence } from "./stats";

export const DASH = "dash";

let current: DashState | null = null;
let recv: number | null = null;              // page clock (Date.now()) of the latest push
const listeners = new Set<() => void>();
const emit = () => { for (const l of [...listeners]) l(); };

hub.subscribe(DASH, (p) => { current = normalizeDash(p); recv = Date.now(); emit(); }, { replay: true });
hub.subscribe(CH.app, (a) => {
  if ((a as { phase?: unknown } | undefined)?.phase === "main" || current === null) return;
  current = null; recv = null; emit();
});

const subscribeStore = (cb: () => void) => { listeners.add(cb); return () => { listeners.delete(cb); }; };

/** The open map's session statistics (null: nothing from the app yet). */
export function useDash(): DashState | null {
  return useSyncExternalStore(subscribeStore, () => current);
}

/** The channel's silence now (G9), re-judged every second. */
export function useDashSilence(): Silence {
  useSyncExternalStore(subscribeStore, () => current);       // re-render on every push (recv changes with it)
  return dashSilence(recv, useNow(1000));
}

/** Reset the session figures (asks first). The app decides: while farming a new session starts now, otherwise the
    figures go back to unknown until the next Start. */
export async function resetDash() {
  const ok = await confirmLocal({ title: "Reset session statistics",
    text: "Clear this session's EXP figures? While farming, counting starts again from now.", confirm: "Reset" });
  if (ok) await act("Reset session statistics", "dash.reset");
}
