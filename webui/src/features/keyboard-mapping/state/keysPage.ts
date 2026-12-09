/* The one-page Keyboard Mapping state (spec revision 2, sections 1, 7; owner corrections 2026-12-09): one draft of the
   character's key set, one baseline (the saved set), the selected key, the item picker, the import session and the save
   state. A pure reducer. PREVIEW: mock data only; the page's save goes through an injected backend (KeysBackend), which
   the preview implements with mock replies. */
import {
  type CharacterKeySet, type CharacterRef, type ItemMap, type KeyDraft, type KeyRules, type RoleStatus,
  RESERVED_CODE, defaultDraft, draftOf, withItem,
} from "./characterKeys";
import type { GameClient, ItemCatalog } from "./itemCatalog";
import { type ImportReview, type ScanCell, applyReview, buildReview, chooseRow, setRoleUse, tickRow } from "./keysImport";
import { type SaveOutcome, type SaveReply, outcomeText } from "./saveFlow";
import type { SaveArgs } from "./saveEncoding";

/** page data (keys.state in the proposal): everything the page shows that it does not decide itself */
export interface KeysPageData {
  character: CharacterRef;
  client: GameClient;
  /** a run is active: every control is disabled (the backend refusal stays authoritative) */
  running: boolean;
  /** the bot holds a recent game picture (the import's game source) */
  connected: boolean;
  status: RoleStatus;
  rules: KeyRules;
  /** rev 0 only: the map the draft was taken from, and the maps whose saved keys differ (spec 6) */
  firstFrom: string | null;
  differing: { map: string; keys: string }[];
}

/** what the page needs from the bot (the proposal's keys.save / keys.state); the preview passes a mock */
export interface KeysBackend {
  save(args: SaveArgs): Promise<SaveReply>;
  /** the saved key set now (a re-read), or null when it cannot be read */
  state(): Promise<CharacterKeySet | null>;
  /** one picture for the import (mock): the scan cells, or an error to show */
  scan(source: "game" | "file", level: 1 | 2): Promise<{ ok: true; cells: ScanCell[]; picture: string } | { ok: false; error: string }>;
}

export type ImportStep = "source" | "review" | "level1";

export interface ImportState {
  step: ImportStep;
  source: "game" | "file";
  /** the chosen screenshot file's name (mock: no file is read) */
  file: string | null;
  level: 1 | 2;
  picture: string | null;
  review: ImportReview | null;
  /** Level 1: the user's own picks, key by key, applied together */
  items: ItemMap;
  selected: string | null;
  error: string | null;
  busy: boolean;
}

export type SaveState =
  | { phase: "idle" }
  | { phase: "saving" }
  | { phase: "checking" }
  | { phase: "done"; outcome: SaveOutcome };

export interface PickerState { target: "draft" | "import"; code: string; query: string }

export type DialogState = null | { kind: "roleKey"; role: "attack" | "hp_potion" };

export interface Toast { id: number; kind: "success" | "warning" | "error" | "info"; text: string }

export interface KeysPageState {
  page: KeysPageData;
  catalog: ItemCatalog;
  saved: CharacterKeySet;
  draft: KeyDraft;
  selected: string | null;
  picker: PickerState | null;
  dialog: DialogState;
  importing: ImportState | null;
  save: SaveState;
  toasts: Toast[];
  seq: number;
}

export type KeysAction =
  | { type: "select"; code: string | null }
  | { type: "picker/open"; target: "draft" | "import"; code: string }
  | { type: "picker/query"; query: string }
  | { type: "picker/close" }
  | { type: "item"; target: "draft" | "import"; code: string; id: string | null }
  | { type: "role"; role: "attack" | "hp_potion"; name: string }
  | { type: "hp/pct"; value: number }
  | { type: "discard" }
  | { type: "reset" }
  | { type: "dialog"; dialog: DialogState }
  | { type: "save/start" }
  | { type: "save/checking" }
  | { type: "save/done"; outcome: SaveOutcome; saved?: CharacterKeySet }
  | { type: "load"; saved: CharacterKeySet }
  | { type: "import/open" }
  | { type: "import/source"; source: "game" | "file" }
  | { type: "import/file"; name: string | null }
  | { type: "import/busy" }
  | { type: "import/scanned"; level: 1 | 2; cells: ScanCell[]; picture: string }
  | { type: "import/error"; error: string }
  | { type: "import/back" }
  | { type: "import/tick"; code: string; on: boolean }
  | { type: "import/choose"; code: string; id: string | null }
  | { type: "import/role"; index: number; on: boolean }
  | { type: "import/select"; code: string | null }
  | { type: "import/apply" }
  | { type: "import/cancel" }
  | { type: "page"; page: Partial<KeysPageData> }
  | { type: "toast"; kind: Toast["kind"]; text: string }
  | { type: "toast/dismiss"; id: number };

export function initialKeysState(page: KeysPageData, saved: CharacterKeySet, catalog: ItemCatalog): KeysPageState {
  return { page, catalog, saved, draft: draftOf(saved), selected: null, picker: null, dialog: null, importing: null,
    save: { phase: "idle" }, toasts: [], seq: 1 };
}

const toast = (s: KeysPageState, kind: Toast["kind"], text: string): KeysPageState =>
  ({ ...s, toasts: [...s.toasts, { id: s.seq, kind, text }].slice(-3), seq: s.seq + 1 });

/** editing is possible: no run, no save in flight */
export const canEdit = (s: KeysPageState): boolean => !s.page.running && s.save.phase !== "saving" && s.save.phase !== "checking";

/** a changed draft clears a finished save's message (the message describes the previous draft) */
const edited = (s: KeysPageState, draft: KeyDraft): KeysPageState =>
  ({ ...s, draft, save: s.save.phase === "done" ? { phase: "idle" } : s.save });

const newImport = (connected: boolean): ImportState => ({ step: "source", source: connected ? "game" : "file", file: null, level: 2,
  picture: null, review: null, items: {}, selected: null, error: null, busy: false });

export function keysReducer(s: KeysPageState, a: KeysAction): KeysPageState {
  switch (a.type) {
    case "select": return { ...s, selected: a.code, picker: null };
    case "picker/open":
      if (a.code === RESERVED_CODE || (a.target === "draft" && !canEdit(s))) return s;
      return { ...s, picker: { target: a.target, code: a.code, query: "" } };
    case "picker/query": return s.picker ? { ...s, picker: { ...s.picker, query: a.query } } : s;
    case "picker/close": return { ...s, picker: null };
    case "item": {
      if (a.code === RESERVED_CODE) return s;
      if (a.target === "import") {
        const im = s.importing;
        if (!im) return s;
        if (im.step === "review" && im.review) return { ...s, picker: null, importing: { ...im, review: chooseRow(im.review, a.code, a.id) } };
        const items = { ...im.items };
        if (a.id) items[a.code] = a.id; else delete items[a.code];
        return { ...s, picker: null, importing: { ...im, items } };
      }
      if (!canEdit(s)) return s;
      return { ...edited(s, withItem(s.draft, a.code, a.id)), picker: null };
    }
    case "role":
      if (!canEdit(s)) return s;
      return { ...edited(s, a.role === "attack" ? { ...s.draft, attack_key: a.name } : { ...s.draft, hp_potion_key: a.name }), dialog: null };
    case "hp/pct": return canEdit(s) ? edited(s, { ...s.draft, hp_potion_pct: a.value }) : s;
    case "discard": return canEdit(s) ? { ...s, draft: draftOf(s.saved), save: { phase: "idle" }, picker: null } : s;
    case "reset": return canEdit(s) ? { ...edited(s, defaultDraft(s.page.rules)), picker: null } : s;
    case "dialog": return { ...s, dialog: a.dialog, picker: null };
    case "save/start": return canEdit(s) ? { ...s, save: { phase: "saving" }, picker: null } : s;
    case "save/checking": return { ...s, save: { phase: "checking" } };
    case "save/done": {
      const t = outcomeText(a.outcome);
      const next: KeysPageState = { ...s, save: { phase: "done", outcome: a.outcome } };
      if (t.commit && a.saved) {
        const committed = { ...next, saved: a.saved, draft: draftOf(a.saved) };
        return t.tone === "success" ? toast(committed, "success", "Saved for your character, used on every map.") : committed;
      }
      return next;
    }
    case "load": return { ...s, saved: a.saved, draft: draftOf(a.saved), save: { phase: "idle" }, picker: null, selected: s.selected };
    case "import/open": return canEdit(s) ? { ...s, importing: newImport(s.page.connected), picker: null } : s;
    case "import/source": return s.importing ? { ...s, importing: { ...s.importing, source: a.source, error: null } } : s;
    case "import/file": return s.importing ? { ...s, importing: { ...s.importing, file: a.name, error: null } } : s;
    case "import/busy": return s.importing ? { ...s, importing: { ...s.importing, busy: true, error: null } } : s;
    case "import/error": return s.importing ? { ...s, importing: { ...s.importing, busy: false, error: a.error } } : s;
    case "import/scanned": {
      if (!s.importing) return s;
      const review = a.level === 2 ? buildReview(a.cells, s.draft, s.page.rules, s.catalog) : null;
      return { ...s, importing: { ...s.importing, busy: false, level: a.level, picture: a.picture, review,
        step: a.level === 2 ? "review" : "level1", items: { ...s.draft.items }, selected: null, error: null } };
    }
    case "import/back": return s.importing ? { ...s, picker: null, importing: { ...newImport(s.page.connected), source: s.importing.source, file: s.importing.file } } : s;
    case "import/tick": {
      const im = s.importing;
      return im?.review ? { ...s, importing: { ...im, review: tickRow(im.review, a.code, a.on) } } : s;
    }
    case "import/choose": {
      const im = s.importing;
      return im?.review ? { ...s, importing: { ...im, review: chooseRow(im.review, a.code, a.id) } } : s;
    }
    case "import/role": {
      const im = s.importing;
      return im?.review ? { ...s, importing: { ...im, review: setRoleUse(im.review, a.index, a.on) } } : s;
    }
    case "import/select": return s.importing ? { ...s, picker: null, importing: { ...s.importing, selected: a.code } } : s;
    case "import/apply": {
      const im = s.importing;
      if (!im || !canEdit(s)) return s;
      const draft = im.step === "review" && im.review ? applyReview(s.draft, im.review)
        : im.step === "level1" ? { ...s.draft, items: { ...im.items } } : s.draft;
      return toast({ ...edited(s, draft), importing: null, picker: null }, "info", "Import applied to your unsaved keys. Review them, then Save.");
    }
    case "import/cancel": return { ...s, importing: null, picker: null };
    case "page": return { ...s, page: { ...s.page, ...a.page } };
    case "toast": return toast(s, a.kind, a.text);
    case "toast/dismiss": return { ...s, toasts: s.toasts.filter((t) => t.id !== a.id) };
  }
}
