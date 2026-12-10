/* Keyboard Mapping in the app (spec revision 3.3, 7.6 / C-8): the one-page editor of features/keyboard-mapping over the
   real bridge, as its own screen and as the wizard's Keys step (the same editor). The module itself never calls the
   bridge: this host hands it bridge/client's send + subscribe (realBindings.KeysIo) and keeps its page data current from
   the app's own state (a run, the game connection, the client, the character calibration).

   Loading: keys.catalog then keys.state (each answered by its push). Until both arrived the page shows the editor's
   own loading state; a refusal or no answer shows why, with Try again. Every later keys_state push (Python sends one
   after a verified Save, and on every keys.state) refreshes the page data; the stored set itself changes only through
   the editor's Save flow or "Load the saved keys". Import from the game goes through the same real backend:
   keys.capture / keys.scan / keys.import_drop and the `keys_import` push (C-7 picture + manual mapping; C-9 automatic
   suggestions, confirmed by the user). The From PC / file source (keys.import_file) is removed (INV-67, owner
   2026-12-10).

   Leaving the screen unmounts the editor: its unsaved draft stays in draftKeeper and comes back when the editor opens
   again, in the page or in the wizard's Keys step (MAJOR-2). Each host is its own keeper owner (N-1): it notes its
   state on every change and when it unmounts, and useLeaveWithoutSaving drops only its own draft. */
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Missing } from "@/components/common";
import { Button } from "@/components/ui/button";
import { useCtl } from "@/components/controls";
import { send, subscribe } from "@/bridge/client";
import { usePages, useSnapshot } from "@/bridge/hooks";
import { KeyboardMappingEditor, KeyboardMappingPage } from "@/features/keyboard-mapping/KeyboardMappingPage";
import { KeysPageProvider, useKeys } from "@/features/keyboard-mapping/state/keysPageStore";
import type { KeysAction } from "@/features/keyboard-mapping/state/keysPage";
import { type DraftOwner, draftKeeper, newOwner } from "@/features/keyboard-mapping/state/draftKeeper";
import {
  type KeysIo, type KeysStateView, decodeState, loadFailureText, loadKeys, pageDataOf, realBackend,
} from "@/features/keyboard-mapping/state/realBindings";
import { STATE_CHANNEL, type Received } from "@/features/keyboard-mapping/state/wire";

/** the read-only key rows of Farming and Settings (7.6) */
export { EDIT_HINT, type KeysRow, attackRow, potionRow } from "@/features/keyboard-mapping/state/keysSummary";

/** the bridge as the page needs it: commands with their own time limit, pushes by channel */
const io: KeysIo = { send: (cmd, args, timeoutMs) => send(cmd, args, timeoutMs), subscribe: (channel, cb) => subscribe(channel, cb) };

/** what the host knows from the app (not from keys.state) */
function useHostState() {
  const ctl = useCtl(); const snap = useSnapshot(); const pages = usePages();
  const settings = pages?.settings as { client?: { variant?: unknown }; character?: { calibrated?: unknown } | null } | undefined;
  const sp = (pages?.farming as { smart_patrol?: { running?: unknown } } | undefined)?.smart_patrol;
  return {
    // the live run state from the app's status (keys.state's own `running` is only used until a status arrived)
    running: ctl ? ctl.farming || sp?.running === true : undefined,
    connected: !!snap?.view.capturing,
    client: settings?.client?.variant === "classic" ? "classic" as const : "cosmic" as const,
    calibrated: settings?.character?.calibrated === true,
  };
}

/** Keeps the page data current inside the provider: the app's state, and every keys_state push; and the editor's
    unsaved draft in draftKeeper (as `owner`). */
function Sync({ received, onSaved, owner }: { received: Received; onSaved?: () => void; owner: DraftOwner }) {
  const { state, dispatch } = useKeys();
  const last = useRef(state);
  last.current = state;
  const host = useHostState();
  const view = useRef<KeysStateView | null>(null);
  const put = useCallback((d: (a: KeysAction) => void, v: KeysStateView | null) => {
    if (v) view.current = v;
    if (view.current) d({ type: "page", page: pageDataOf(view.current, received, host) });
  }, [received, host.running, host.connected, host.client, host.calibrated]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { put(dispatch, null); }, [put, dispatch]);
  useEffect(() => subscribe(STATE_CHANNEL, (p) => {
    if (p === undefined) return;
    const v = decodeState(p);
    if (v.ok) put(dispatch, v.value);
  }), [put, dispatch]);
  // the unsaved draft survives leaving the screen (draftKeeper): noted on every change and once more on unmount (its
  // last state, unless it was left without saving); forgotten once nothing is unsaved
  useEffect(() => { draftKeeper.note(owner, state); }, [state.saved, state.draft, state.save]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => draftKeeper.closed(owner, last.current), [owner]);
  // the wizard re-reads its own state after a Save (its Keys item)
  const done = state.save.phase === "done" ? state.save.outcome : null;
  useEffect(() => { if (done) onSaved?.(); }, [done]); // eslint-disable-line react-hooks/exhaustive-deps
  return null;
}

/** "Continue without saving" inside a KeysEditorHost (the wizard's question): drops that host's own draft only (N-1) */
const LeaveCtx = createContext<() => void>(() => undefined);
export const useLeaveWithoutSaving = (): (() => void) => useContext(LeaveCtx);

type Load = { phase: "loading" } | { phase: "failed"; detail: string } | { phase: "ready"; received: Received; view: KeysStateView };

/** the waiting / failed text as a legacy screen shows it (the wizard passes its own) */
const screenStatus = (text: string, retry?: () => void) => (
  <div className="flex flex-col gap-2">
    <Missing what={text} />
    {retry && <div><Button size="sm" onClick={retry}>Try again</Button></div>}
  </div>
);

/** The editor over the real bridge. `variant`: the page or the wizard's Keys step. `children` render inside the
    editor's store (the wizard's unsaved-keys question). `status`: how the host shows the waiting / failed text. */
export function KeysEditorHost({ variant, onSaved, status = screenStatus, children }: {
  variant: "page" | "wizard"; onSaved?: () => void; status?: (text: string, retry?: () => void) => ReactNode; children?: ReactNode;
}) {
  const [load, setLoad] = useState<Load>({ phase: "loading" });
  const [attempt, setAttempt] = useState(0);
  const host = useHostState();
  useEffect(() => {
    let live = true;
    setLoad({ phase: "loading" });
    void loadKeys(io).then((r) => { if (live) setLoad(r.ok ? { phase: "ready", received: r.received, view: r.view } : { phase: "failed", detail: r.detail }); });
    return () => { live = false; };
  }, [attempt]);
  const backend = useMemo(() => realBackend(io), []);
  // this editor in draftKeeper (N-1): its own draft only
  const [owner] = useState(newOwner);
  const leave = useCallback(() => draftKeeper.drop(owner), [owner]);
  // the editor opens on the stored set just read, with a kept unsaved draft restored (once per load: the provider takes
  // its initial state on mount only)
  const initial = useMemo(() => (load.phase === "ready"
    ? draftKeeper.open(pageDataOf(load.view, load.received, host), load.view.stored, load.received) : null), [load]); // eslint-disable-line react-hooks/exhaustive-deps
  if (load.phase === "failed") return status(loadFailureText(load.detail), () => setAttempt((n) => n + 1));
  if (load.phase === "loading" || !initial) return status("Waiting for your keys from the bot...");
  return (
    <LeaveCtx.Provider value={leave}>
      <KeysPageProvider key={attempt} initial={initial} backend={backend}>
        <Sync received={load.received} onSaved={onSaved} owner={owner} />
        {variant === "page" ? <KeyboardMappingPage /> : <KeyboardMappingEditor variant="wizard" tooltips={false} fill />}
        {children}
      </KeysPageProvider>
    </LeaveCtx.Provider>
  );
}

/** The Keyboard Mapping screen (its own sidebar entry, 7.6). */
export function KeyboardScreen() {
  return <KeysEditorHost variant="page" />;
}
