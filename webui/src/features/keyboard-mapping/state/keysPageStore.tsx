/* The page store: React's useReducer + context over keysPage.ts, the derived values (memoised, never stored) and the
   two asynchronous flows (Save, the import scan) through the injected backend. PREVIEW: the backend is a mock. */
import { createContext, useCallback, useContext, useMemo, useReducer, useRef, type Dispatch, type ReactNode } from "react";
import { type BoardKeyView, type Change, type DraftCheck, checkDraft, diffKeys, keyViews } from "./characterKeys";
import { type KeysAction, type KeysBackend, type KeysPageState, canEdit, keysReducer } from "./keysPage";
import { buildSaveArgs, setOfEcho } from "./saveEncoding";
import { classifyRecheck, classifyReply } from "./saveFlow";

export interface KeysDerived {
  check: DraftCheck;
  changes: Change[];
  dirty: boolean;
  views: Map<string, BoardKeyView>;
  editable: boolean;
  /** Save is possible: a changed, valid draft and editing allowed */
  canSave: boolean;
  saveBlocked: string | null;
}

interface Ctx {
  state: KeysPageState;
  dispatch: Dispatch<KeysAction>;
  d: KeysDerived;
  save: () => void;
  scan: () => void;
  loadSaved: () => void;
}

const KeysCtx = createContext<Ctx | null>(null);

export function KeysPageProvider({ initial, backend, children }: { initial: KeysPageState; backend: KeysBackend; children: ReactNode }) {
  const [state, dispatch] = useReducer(keysReducer, initial);
  const ref = useRef(state);
  ref.current = state;
  const check = useMemo(() => checkDraft(state.draft, state.page.rules, state.catalog), [state.draft, state.page.rules, state.catalog]);
  const changes = useMemo(() => diffKeys(state.saved, state.draft), [state.saved, state.draft]);
  const views = useMemo(() => keyViews(state.draft, state.saved, state.page.rules, state.catalog, check),
    [state.draft, state.saved, state.page.rules, state.catalog, check]);
  const editable = canEdit(state);
  const saveBlocked = state.page.running ? "Stop farming to change keys."
    : !changes.length ? "No unsaved changes."
      : check.errors.length ? check.errors[0].text
        : !editable ? "Saving…" : null;

  const save = useCallback(() => {
    const s = ref.current;
    const args = buildSaveArgs(s.draft, { character: s.page.character, baseRev: s.saved.rev, catalog: s.catalog });
    if (!args.ok) { dispatch({ type: "toast", kind: "error", text: `Nothing was saved: ${args.error}` }); return; }
    const ctx = { draft: s.draft, baseRev: s.saved.rev, character: s.page.character, catalog: s.catalog };
    dispatch({ type: "save/start" });
    void (async () => {
      const reply = await backend.save(args.value);
      const outcome = classifyReply(reply, ctx);
      if (outcome.kind !== "no_answer") {
        // the new baseline is the reply's own echo (already compared value by value); the reducer keeps it only for
        // an outcome that commits (saved, saved with a warning)
        const echoed = reply?.ok ? setOfEcho(reply.echo, s.catalog) : null;
        dispatch({ type: "save/done", outcome, saved: echoed?.ok ? echoed.value : undefined });
        return;
      }
      dispatch({ type: "save/checking" });
      const now = await backend.state();
      const after = classifyRecheck(now, ctx);
      dispatch({ type: "save/done", outcome: after, saved: now ?? undefined });
    })();
  }, [backend]);

  const scan = useCallback(() => {
    const im = ref.current.importing;
    if (!im) return;
    dispatch({ type: "import/busy" });
    void (async () => {
      const level = ref.current.page.client === "classic" ? 1 : im.level;
      const r = await backend.scan(im.source, level);
      if (!r.ok) dispatch({ type: "import/error", error: r.error });
      else dispatch({ type: "import/scanned", level, cells: r.cells, picture: r.picture });
    })();
  }, [backend]);

  const loadSaved = useCallback(() => {
    void (async () => {
      const now = await backend.state();
      if (now) dispatch({ type: "load", saved: now });
      else dispatch({ type: "toast", kind: "error", text: "The saved keys could not be read." });
    })();
  }, [backend]);

  const d = useMemo<KeysDerived>(() => ({ check, changes, dirty: changes.length > 0, views, editable,
    canSave: saveBlocked === null, saveBlocked }), [check, changes, views, editable, saveBlocked]);
  const value = useMemo<Ctx>(() => ({ state, dispatch, d, save, scan, loadSaved }), [state, d, save, scan, loadSaved]);
  return <KeysCtx.Provider value={value}>{children}</KeysCtx.Provider>;
}

export function useKeys(): Ctx {
  const c = useContext(KeysCtx);
  if (!c) throw new Error("useKeys outside KeysPageProvider");
  return c;
}
