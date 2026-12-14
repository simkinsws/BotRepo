/* The session history list's data hook (0.1.7, non-visual; the screen waits for the owner's design). It only wires the
   HistoryLoader (./loader.ts: the request rules, the typed states) to React, the bridge and the page's timers:
   - dash.history through the bridge client, one page at a time (showPage(offset); state.view.more: older runs exist);
   - the result from the "history" channel (the command's reply only echoes the request);
   - live refresh: "history_changed" (the app announces a run's start, progress and end, at most once per second) and a
     change of the app's phase (a map opened or closed) ask again, at most once per second;
   - no reading is replayed from an earlier mount: the hook starts at "loading". */
import { useEffect, useState } from "react";
import { CH, hub, send, subscribe } from "@/bridge";
import { HistoryLoader, initialState, type HistoryState } from "./loader";
import { HISTORY_CH, HISTORY_CHANGED_CH, PAGE, type HistoryFilter } from "./model";

export interface UseHistory {
  state: HistoryState;
  /** Show the page of runs starting at `offset` (0: the newest; the next page: view.offset + view.limit). */
  showPage: (offset: number) => void;
  /** Filter the runs (applied by the app; back to the first page). */
  setFilter: (f: HistoryFilter) => void;
  /** Ask the current page again now (e.g. after refused / no_answer). */
  refresh: () => void;
}

export function useHistory(limit: number = PAGE): UseHistory {
  const [loader, setLoader] = useState<HistoryLoader | null>(null);
  const [state, setState] = useState<HistoryState>(() => initialState(limit));
  useEffect(() => {
    const l = new HistoryLoader({
      send: (cmd, args) => send(cmd, args), set: (f, ms) => setTimeout(f, ms), clear: (t) => clearTimeout(t as number),
      now: () => Date.now(), emit: setState,
    }, limit);
    let phase = hub.latest<{ phase?: unknown }>(CH.app)?.phase;
    const offResult = subscribe(HISTORY_CH, (p) => l.result(p));
    const offChanged = subscribe(HISTORY_CHANGED_CH, (p) => l.changed(p));
    const offApp = subscribe(CH.app, (p) => {                  // a map opened or closed: ask again
      const now = (p as { phase?: unknown } | undefined)?.phase;
      if (now !== phase) { phase = now; l.changed(); }
    });
    setLoader(l);
    setState(l.state());
    l.start();
    return () => { l.stop(); offResult(); offChanged(); offApp(); setLoader(null); };
  }, [limit]);
  return { state, showPage: (offset) => loader?.page(offset), setFilter: (f) => loader?.setFilter(f), refresh: () => loader?.refresh() };
}
