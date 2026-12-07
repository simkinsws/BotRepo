/* The "dash" channel (session statistics, F-15) for the Dashboard and the Mini Dashboard. One store for both layouts:
   the latest checked payload of the OPEN map. Going back to the map chooser forgets it, so another map never shows
   the previous map's figures; the app pushes the new map's state within a second. */
import { useSyncExternalStore } from "react";
import { CH, act, confirmLocal, hub } from "@/bridge";
import { normalizeDash, type DashState } from "./stats";

export const DASH = "dash";

let current: DashState | null = null;
const listeners = new Set<() => void>();
const emit = () => { for (const l of [...listeners]) l(); };

hub.subscribe(DASH, (p) => { current = normalizeDash(p); emit(); }, { replay: true });
hub.subscribe(CH.app, (a) => {
  if ((a as { phase?: unknown } | undefined)?.phase === "main" || current === null) return;
  current = null; emit();
});

const subscribeStore = (cb: () => void) => { listeners.add(cb); return () => { listeners.delete(cb); }; };

/** The open map's session statistics (null: nothing from the app yet). */
export function useDash(): DashState | null {
  return useSyncExternalStore(subscribeStore, () => current);
}

/** Reset the session figures (asks first). The app decides: while farming a new session starts now, otherwise the
    figures go back to unknown until the next Start. */
export async function resetDash() {
  const ok = await confirmLocal({ title: "Reset session statistics",
    text: "Clear this session's EXP figures? While farming, counting starts again from now.", confirm: "Reset" });
  if (ok) await act("Reset session statistics", "dash.reset");
}
