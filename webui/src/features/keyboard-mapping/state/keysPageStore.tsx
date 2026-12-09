/* The page store: React's useReducer + context over keysPage.ts, the derived values (memoised, never stored) and the
   asynchronous flows (Save with its re-read; the import dialog's exchange, importFlow.ts) through the injected backend:
   the app's real one (realBindings.ts, created by the screen that hosts the page) or the preview's mock. Nothing here
   calls the bridge. */
import { createContext, useCallback, useContext, useEffect, useMemo, useReducer, useRef, type Dispatch, type ReactNode } from "react";
import {
  type BoardKeyView, type Change, type DraftCheck, type Unavailable, checkDraft, diffKeys, keptDraft, keyViews, sameKeys, unavailableItems,
} from "./characterKeys";
import { createImportFlow } from "./importFlow";
import { type ImportSource, type KeysAction, type KeysBackend, type KeysPageState, editBlock, keysReducer, staleBase } from "./keysPage";
import { buildSaveArgs, receivedProblems } from "./wire";
import { SAVE_TIMEOUT_MS, runSave } from "./saveKeys";

export interface KeysDerived {
  check: DraftCheck;
  /** what the next Save changes against the stored set, the dropped unavailable items included (spec 4.1) */
  changes: Change[];
  /** there are changes to save */
  dirty: boolean;
  /** the draft differs from the stored set as loaded (Discard has something to undo) */
  edited: boolean;
  /** the draft's items that are no longer available (the next Save drops them) */
  unavailable: Unavailable[];
  views: Map<string, BoardKeyView>;
  /** why nothing can be edited (null = editable) */
  blocked: string | null;
  /** the received tables do not fit this page (layout vs board, key names, catalog): Save is disabled */
  outOfDate: boolean;
  /** Save is possible: a valid draft that differs from the stored set (or no saved set yet, or a recalibration to confirm), editing allowed */
  canSave: boolean;
  saveBlocked: string | null;
}

interface Ctx {
  state: KeysPageState;
  dispatch: Dispatch<KeysAction>;
  d: KeysDerived;
  save: () => void;
  picture: (source: ImportSource) => void;
  loadSaved: () => void;
  closeImport: (apply: boolean) => void;
}

const KeysCtx = createContext<Ctx | null>(null);

export function KeysPageProvider({ initial, backend, children }: { initial: KeysPageState; backend: KeysBackend; children: ReactNode }) {
  // whether Import works is the backend's (MAJOR-1): the app's real one and the preview's mock both offer it (C-7)
  const [state, dispatch] = useReducer(keysReducer, initial, (i) => ({ ...i, importAvailable: backend.importAvailable }));
  const ref = useRef(state);
  ref.current = state;
  const { draft, saved, page, received } = state;
  const check = useMemo(() => checkDraft(draft, page.rules, received.catalog), [draft, page.rules, received.catalog]);
  const unavailable = useMemo(() => unavailableItems(draft.items, received.catalog), [draft.items, received.catalog]);
  const changes = useMemo(() => diffKeys(saved, keptDraft(draft, received.catalog)), [saved, draft, received.catalog]);
  const edited = useMemo(() => !sameKeys(saved, draft), [saved, draft]);
  const views = useMemo(() => keyViews(draft, saved, page.rules, received.catalog, check, page.client),
    [draft, saved, page.rules, received.catalog, check, page.client]);
  const outOfDate = useMemo(() => receivedProblems(received).length > 0, [received]);
  const blocked = editBlock(state);
  // Save is possible without a change when nothing is saved for the character yet, after a recalibration (saving
  // confirms the keys for the character now and re-stamps them, spec 4.3, which ends the advisory) and when the stored
  // items could not be read (the next Save writes them anew, 4.1)
  const saveUnchanged = saved.rev <= 0 || !!saved.calibration_changed || !!saved.items_unreadable;
  // after "changed elsewhere" another Save on the old base would be refused again: load the saved keys first (5.5); the
  // state lasts through edits and Discard until "Load the saved keys" (keysPage.staleBase, N-2)
  const stale = staleBase(state);
  const saveBlocked = blocked ?? (!page.profile ? "This data folder has no character profile yet."
    : outOfDate ? "This page is out of date: close and reopen it."
    : stale ? "The keys were changed in another place: load the saved keys first."
    : check.errors.length ? check.errors[0].text
      : !changes.length && !saveUnchanged ? "No unsaved changes." : null);

  const save = useCallback(() => {
    const s = ref.current;
    // what the Save writes: the draft without the items that are no longer available (listed in the diff first)
    const sent = keptDraft(s.draft, s.received.catalog);
    const args = buildSaveArgs(sent, s.saved.rev, s.received);
    if (!args.ok) { dispatch({ type: "toast", kind: "error", text: `Not saved: ${args.error}. Nothing was written.` }); return; }
    const ctx = { draft: sent, baseRev: s.saved.rev, received: s.received, baseline: s.saved };
    dispatch({ type: "save/start" });
    // the whole Save (saveKeys.runSave): keys.save, then for an unknown reply, no reply or a revision refusal
    // "Checking what is saved..." and the keys.state re-read decides (5.5)
    void runSave(args.value, ctx, backend, () => dispatch({ type: "save/checking" }))
      .then(({ outcome, stored }) => dispatch({ type: "save/done", outcome, stored }),
        // the bridge never throws (bridge/core.ts); if anything did, nothing is confirmed and the changes stay
        () => dispatch({ type: "save/done", outcome: { kind: "silent" } }));
  }, [backend]);

  // the import dialog's exchange with the bot (importFlow.ts): the picture requests; drop() once whenever the dialog
  // closes (Cancel, Apply, its own close) and when the editor unmounts with it open; the bot's `cleared` -> the reducer
  const flow = useMemo(() => createImportFlow(backend, dispatch, () => ref.current), [backend]);
  const importOpen = state.importing !== null;
  useEffect(() => { flow.open(importOpen); }, [flow, importOpen]);
  useEffect(() => { const off = flow.listen(); return () => { off(); flow.left(); }; }, [flow]);
  const picture = useCallback((source: ImportSource) => flow.picture(source), [flow]);
  // Apply and Cancel close the dialog through the reducer; the drop follows from the close (flow.open). An Apply the
  // reducer refuses (editing blocked) keeps the dialog and its picture.
  const closeImport = useCallback((apply: boolean) => dispatch({ type: apply ? "import/apply" : "import/cancel" }), []);

  const loadSaved = useCallback(() => {
    void (async () => {
      const now = await backend.state(SAVE_TIMEOUT_MS);
      if (now) dispatch({ type: "load", saved: now });
      else dispatch({ type: "toast", kind: "error", text: "The bot does not answer: the saved keys could not be read." });
    })();
  }, [backend]);

  const d = useMemo<KeysDerived>(() => ({ check, changes, dirty: changes.length > 0, edited, unavailable, views, blocked, outOfDate,
    canSave: saveBlocked === null, saveBlocked }), [check, changes, edited, unavailable, views, blocked, outOfDate, saveBlocked]);
  const value = useMemo<Ctx>(() => ({ state, dispatch, d, save, picture, loadSaved, closeImport }),
    [state, d, save, picture, loadSaved, closeImport]);
  return <KeysCtx.Provider value={value}>{children}</KeysCtx.Provider>;
}

export function useKeys(): Ctx {
  const c = useContext(KeysCtx);
  if (!c) throw new Error("useKeys outside KeysPageProvider");
  return c;
}
