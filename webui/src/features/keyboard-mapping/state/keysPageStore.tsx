/* The page store: React's useReducer + context over keysPage.ts, the derived values (memoised, never stored) and the
   asynchronous flows (Save with its re-read, the two import sources) through the injected backend. PREVIEW: the
   backend is a mock; nothing here calls the bridge. */
import { createContext, useCallback, useContext, useMemo, useReducer, useRef, type Dispatch, type ReactNode } from "react";
import { type BoardKeyView, type Change, type DraftCheck, checkDraft, diffKeys, keyViews } from "./characterKeys";
import { type ImportSource, type KeysAction, type KeysBackend, type KeysPageState, editBlock, keysReducer } from "./keysPage";
import { buildSaveArgs, layoutProblems } from "./saveEncoding";
import { type ReadBack, classifyRecheck, classifyReply, outcomeText, storedOf } from "./saveFlow";

export interface KeysDerived {
  check: DraftCheck;
  changes: Change[];
  dirty: boolean;
  views: Map<string, BoardKeyView>;
  /** why nothing can be edited (null = editable) */
  blocked: string | null;
  /** the received layout table does not match this page's board */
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
  const changes = useMemo(() => diffKeys(saved, draft), [saved, draft]);
  const views = useMemo(() => keyViews(draft, saved, page.rules, received.catalog, check), [draft, saved, page.rules, received.catalog, check]);
  const outOfDate = useMemo(() => layoutProblems(received.layout).length > 0, [received.layout]);
  const blocked = editBlock(state);
  // Save is possible without a change when nothing is saved for the character yet, and after a recalibration: saving
  // confirms the keys for the character now and re-stamps them (spec 4.3), which ends the advisory
  const saveUnchanged = saved.rev <= 0 || !!saved.calibration_changed;
  // after "changed elsewhere" another Save on the old base would be refused again: load the saved keys first (5.5)
  const stale = state.save.phase === "done" && state.save.outcome.kind === "changed_elsewhere";
  const saveBlocked = blocked ?? (outOfDate ? "This page is out of date: close and reopen it."
    : stale ? "The keys were changed in another place: load the saved keys first."
    : check.errors.length ? check.errors[0].text
      : !changes.length && !saveUnchanged ? "No unsaved changes." : null);

  const save = useCallback(() => {
    const s = ref.current;
    const args = buildSaveArgs(s.draft, s.saved.rev, s.received);
    if (!args.ok) { dispatch({ type: "toast", kind: "error", text: `Not saved: ${args.error}. Nothing was written.` }); return; }
    const ctx = { draft: s.draft, baseRev: s.saved.rev, received: s.received, baseline: s.saved };
    dispatch({ type: "save/start" });
    void (async () => {
      const reply = await backend.save(args.value);
      const outcome = classifyReply(reply, ctx);
      if (outcome.kind === "verified" || outcome.kind === "step_failed") {
        const v = JSON.parse(reply!.detail) as ReadBack;
        dispatch({ type: "save/done", outcome, stored: storedOf(v, s.received, s.saved.first_from) });
        return;
      }
      if (outcome.kind === "unverified") {
        dispatch({ type: "save/done", outcome, stored: await backend.state() });
        return;
      }
      if (outcome.kind !== "no_answer") { dispatch({ type: "save/done", outcome }); return; }
      dispatch({ type: "save/checking" });
      const now = await backend.state();
      const after = classifyRecheck(now, ctx);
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
      const now = await backend.state();
      if (now) dispatch({ type: "load", saved: now });
      else dispatch({ type: "toast", kind: "error", text: "The bot does not answer: the saved keys could not be read." });
    })();
  }, [backend]);

  const d = useMemo<KeysDerived>(() => ({ check, changes, dirty: changes.length > 0, views, blocked, outOfDate,
    canSave: saveBlocked === null, saveBlocked }), [check, changes, views, blocked, outOfDate, saveBlocked]);
  const value = useMemo<Ctx>(() => ({ state, dispatch, d, save, picture, loadSaved, closeImport }),
    [state, d, save, picture, loadSaved, closeImport]);
  return <KeysCtx.Provider value={value}>{children}</KeysCtx.Provider>;
}

export function useKeys(): Ctx {
  const c = useContext(KeysCtx);
  if (!c) throw new Error("useKeys outside KeysPageProvider");
  return c;
}
