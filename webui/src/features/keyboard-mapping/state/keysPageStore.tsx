/* The page store: React's useReducer + context over keysPage.ts, the derived values (memoised, never stored) and the
   asynchronous flows (Save with its re-read, the two import sources) through the injected backend. PREVIEW: the
   backend is a mock; nothing here calls the bridge. */
import { createContext, useCallback, useContext, useMemo, useReducer, useRef, type Dispatch, type ReactNode } from "react";
import {
  type BoardKeyView, type Change, type DraftCheck, type Unavailable, checkDraft, diffKeys, keptDraft, keyViews, sameKeys, unavailableItems,
} from "./characterKeys";
import { type ImportSource, type KeysAction, type KeysBackend, type KeysPageState, editBlock, keysReducer } from "./keysPage";
import { buildSaveArgs, receivedProblems } from "./wire";
import { type ReadBack, SAVE_TIMEOUT_MS, classifyRecheck, classifyReply, outcomeText, storedOf } from "./saveFlow";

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
  const [state, dispatch] = useReducer(keysReducer, initial);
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
  // after "changed elsewhere" another Save on the old base would be refused again: load the saved keys first (5.5)
  const stale = state.save.phase === "done" && state.save.outcome.kind === "changed_elsewhere";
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
    void (async () => {
      const reply = await backend.save(args.value, SAVE_TIMEOUT_MS);
      const outcome = classifyReply(reply, ctx);
      if (outcome.kind === "verified") {
        const v = JSON.parse(reply!.detail) as ReadBack;
        dispatch({ type: "save/done", outcome, stored: storedOf(v, s.received, s.saved.first_from) });
        return;
      }
      if (outcome.kind === "unverified") {
        dispatch({ type: "save/done", outcome, stored: await backend.state(SAVE_TIMEOUT_MS) });
        return;
      }
      if (outcome.kind !== "check") { dispatch({ type: "save/done", outcome }); return; }
      // unknown, no reply or a revision refusal: "Checking what is saved..." and the stored set decides (5.5)
      dispatch({ type: "save/checking" });
      const now = await backend.state(SAVE_TIMEOUT_MS);
      const after = classifyRecheck(now, ctx, outcome);
      dispatch({ type: "save/done", outcome: after, stored: outcomeText(after).baseline === "keep" ? null : now });
    })();
  }, [backend]);

  const picture = useCallback((source: ImportSource) => {
    dispatch({ type: "import/busy", source });
    void (async () => {
      const r = await (source === "game" ? backend.capture() : backend.importFile());
      if (r.ok) dispatch({ type: "import/picture", source, label: r.label, cells: ref.current.page.suggestions ? r.cells : null, notice: r.notice });
      else if ("cancelled" in r) dispatch({ type: "import/idle" });
      else dispatch({ type: "import/error", source, error: r.error });
    })();
  }, [backend]);

  const closeImport = useCallback((apply: boolean) => {
    backend.drop();
    dispatch({ type: apply ? "import/apply" : "import/cancel" });
  }, [backend]);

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
