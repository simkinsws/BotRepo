/* The one-page Keyboard Mapping state (spec revision 3.3, sections 1, 5.5, 7.5): one draft of the character's key set,
   one baseline (the stored set), the selected key, the item picker, the import session and the save state. A pure
   reducer. The page's commands go through an injected backend (KeysBackend): the app's real one (realBindings.ts) or
   the preview's mock. */
import {
  type ItemMap, type KeyDraft, type KeyRules, type RoleStatus, type StoredKeys,
  RESERVED_CODE, defaultDraft, draftOf, withItem,
} from "./characterKeys";
import type { GameClient } from "./itemCatalog";
import { type ImportReview, type ScanCell, applyReview, buildReview, chooseRow, setRoleUse, tickRow } from "./keysImport";
import { type SaveOutcome, type SaveReply, outcomeText } from "./saveKeys";
import type { Received, SaveArgs } from "./wire";

/** page data (`keys.state` in the design): everything the page shows that it does not decide itself */
export interface KeysPageData {
  /** the bot's data has arrived (`keys.state` and `keys.catalog`) */
  loaded: boolean;
  /** a map is open (every keys.* command needs one) */
  mapOpen: boolean;
  /** a run is active: every control is disabled (the backend refusal stays authoritative) */
  running: boolean;
  /** the bot holds a current game picture */
  connected: boolean;
  client: GameClient;
  status: RoleStatus;
  rules: KeyRules;
  /** the character calibration is complete (header chip) */
  calibrated: boolean;
  /** the data folder has a character profile (`CP.enabled`); without one each map keeps its own keys and Save is
      disabled (spec 7.5; P0 refuses it anyway) */
  profile: boolean;
  /** rev 0: the maps whose saved keys differ (spec 6.2) */
  differing: { map: string; keys: string }[];
  /** Level 2: the bot has scan reference data for this game client (keys.state `suggestions`); the picture is then
      scanned (keys.scan) and its suggestions reviewed. Never a claim that the D-4 accuracy gate passed. */
  suggestions: boolean;
}

/** a backend without Import (importAvailable false): "Import from game..." is disabled with this text and its dialog
    cannot open (review MAJOR-1). The app's real backend offers Import since C-7. */
export const IMPORT_UNAVAILABLE = "Import from the game is not available in this version yet. Label your keys on the keyboard instead.";

/** what the page needs from the bot (keys.save / keys.state / keys.capture / keys.scan / keys.import_drop and the
    `keys_import` push). INV-67 (owner, 2026-12-10): the customer From file source is removed; the game window is the
    only picture source. The preview passes a mock. */
export interface KeysBackend {
  /** "Import from game..." works with this backend; false: the button is disabled with IMPORT_UNAVAILABLE and the import
      dialog cannot open */
  readonly importAvailable: boolean;
  /** keys.save, answered within `timeoutMs` (saveKeys.SAVE_TIMEOUT_MS) or null */
  save(args: SaveArgs, timeoutMs: number): Promise<SaveReply>;
  /** the stored set now (a re-read), or null when the bot does not answer within `timeoutMs` */
  state(timeoutMs: number): Promise<StoredKeys | null>;
  /** "Use the game window now": the picture the bot holds (keys.capture) */
  capture(): Promise<PictureResult>;
  /** C-9: automatic suggestions for the picture capture() gave (keys.scan). Without it: Level 1 only. Never applies
      anything: the page shows the review and the user confirms. */
  scan?(): Promise<ScanOutcome>;
  /** drop the held picture (keys.import_drop): the import dialog closed (Cancel, Apply, its own close) or the editor
      left */
  drop(): void;
  /** the bot cleared the picture this backend gave the page (dropped elsewhere, 10 minutes, a map change): `reason` as
      sent. Returns the unsubscribe. */
  cleared(cb: (reason: string) => void): () => void;
}

/** ok: the picture to show. `image` is the display copy (a PNG or JPEG data URL; null: the preview's mock holds no
    picture), `width` / `height` the held picture's size; `suggestions`: the bot can scan this picture (keys.scan);
    `notice`: why there are none (Level 1). */
export type PictureResult =
  | { ok: true; label: string; image: string | null; width: number; height: number; suggestions: boolean; notice: string | null }
  | { ok: false; error: string };

/** keys.scan's result: the cells for the review, or (Level 1) why there are none */
export type ScanOutcome = { ok: true; cells: ScanCell[] } | { ok: false; notice: string };

/** the one picture source: the game window (INV-67: no file source) */
export type ImportSource = "game";

/** the picture the dialog shows */
export interface ImportPicture { source: ImportSource; label: string; image: string | null; width: number; height: number }

/** the bot's `cleared` reasons in the page's words */
const CLEARED_WORDS: ReadonlyMap<string, string> = new Map([
  ["dropped", "it was dropped"], ["timeout", "it was kept for 10 minutes"], ["map", "the map changed"],
]);
/** "The picture was cleared (‹reason words›). Choose it again." (C-7 contract, Page) */
export const clearedText = (reason: string): string =>
  `The picture was cleared (${CLEARED_WORDS.get(reason) ?? "by the bot"}). Choose it again.`;

export interface ImportState {
  step: "source" | "level1" | "review";
  /** a picture is being taken (its source), or the held one scanned ("scan") */
  busy: ImportSource | "scan" | null;
  error: { source: ImportSource; text: string } | null;
  /** the bot cleared the picture that was shown: why (clearedText); the dialog is back at "Choose the picture" */
  cleared: string | null;
  picture: ImportPicture | null;
  review: ImportReview | null;
  /** Level 1: why there are no suggestions (null = Level 1 by the user's choice of the fallback) */
  notice: string | null;
  /** Level 1: the user's own picks, key by key, applied together */
  items: ItemMap;
  selected: string | null;
  /** the Level 1 picks (`items`, `selected`) were kept when the bot cleared the picture (review M4): the next picture
      continues from them instead of the draft */
  kept: boolean;
}

export type SaveState =
  | { phase: "idle" }
  | { phase: "saving" }
  | { phase: "checking" }
  | { phase: "done"; outcome: SaveOutcome };

export interface PickerState { target: "draft" | "import"; code: string; query: string }

export type DialogState = null | { kind: "roleKey"; role: "attack" | "hp_potion" } | { kind: "leave" };

export interface Toast { id: number; kind: "success" | "warning" | "error" | "info"; text: string }

export interface KeysPageState {
  page: KeysPageData;
  received: Received;
  saved: StoredKeys;
  draft: KeyDraft;
  selected: string | null;
  picker: PickerState | null;
  dialog: DialogState;
  importing: ImportState | null;
  save: SaveState;
  toasts: Toast[];
  seq: number;
  /** the backend offers Import (KeysBackend.importAvailable; KeysPageProvider sets it from its backend) */
  importAvailable: boolean;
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
  | { type: "save/done"; outcome: SaveOutcome; stored?: StoredKeys | null }
  | { type: "load"; saved: StoredKeys }
  | { type: "import/open" }
  | { type: "import/busy"; source: ImportSource }
  | { type: "import/scanning" }
  | { type: "import/error"; source: ImportSource; error: string }
  | { type: "import/idle" }
  | { type: "import/picture"; source: ImportSource; label: string; image: string | null; width: number; height: number;
      cells: ScanCell[] | null; notice: string | null }
  | { type: "import/cleared"; reason: string }
  | { type: "import/back" }
  | { type: "import/tick"; code: string; on: boolean }
  | { type: "import/role"; index: number; on: boolean }
  | { type: "import/select"; code: string | null }
  | { type: "import/apply" }
  | { type: "import/cancel" }
  | { type: "page"; page: Partial<KeysPageData> }
  | { type: "toast"; kind: Toast["kind"]; text: string }
  | { type: "toast/dismiss"; id: number };

export function initialKeysState(page: KeysPageData, saved: StoredKeys, received: Received): KeysPageState {
  return { page, received, saved, draft: draftOf(saved), selected: null, picker: null, dialog: null, importing: null,
    save: { phase: "idle" }, toasts: [], seq: 1, importAvailable: true };
}

const toast = (s: KeysPageState, kind: Toast["kind"], text: string): KeysPageState =>
  ({ ...s, toasts: [...s.toasts, { id: s.seq, kind, text }].slice(-3), seq: s.seq + 1 });

/** why nothing can be edited now (null = editing is possible) */
export function editBlock(s: KeysPageState): string | null {
  if (!s.page.loaded) return "Waiting for the bot's data.";
  if (!s.page.mapOpen) return "Open your map first.";
  if (s.page.running) return "Stop farming to change keys.";
  if (s.save.phase === "saving" || s.save.phase === "checking") return "Saving…";
  return null;
}
export const canEdit = (s: KeysPageState): boolean => editBlock(s) === null;

/** The stored set changed in another place (a revision refusal's check, or found when the editor opened again with a
    kept draft): the draft's base is old. This state lasts until "Load the saved keys" (review N-2): an edit or Discard
    keeps its warning and Save stays blocked (Python's revision check would refuse it anyway). */
export const staleBase = (s: KeysPageState): boolean => s.save.phase === "done" && s.save.outcome.kind === "changed_elsewhere";

/** a changed draft clears a finished save's message (the message describes the previous draft), except a stale base */
const edited = (s: KeysPageState, draft: KeyDraft): KeysPageState =>
  ({ ...s, draft, save: s.save.phase === "done" && !staleBase(s) ? { phase: "idle" } : s.save });

/** The HP potion level once the HP potion is Off (review MINOR-2): the level is hidden then and not checked by the page,
    but the bot still checks it on Save, so it goes back to the stored level, or to the default when the stored one is
    not valid under today's rules. A hidden level can never block Save. */
function offLevel(s: KeysPageState): number {
  const r = s.page.rules, v = s.saved.hp_potion_pct;
  return Number.isFinite(v) && v > r.minHpPct && v <= r.maxHpPct ? v : r.defaults.hp_potion_pct;
}

const newImport = (): ImportState => ({ step: "source", busy: null, error: null, cleared: null, picture: null, review: null,
  notice: null, items: {}, selected: null, kept: false });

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
      return { ...edited(s, a.role === "attack" ? { ...s.draft, attack_key: a.name }
        : a.name ? { ...s.draft, hp_potion_key: a.name } : { ...s.draft, hp_potion_key: "", hp_potion_pct: offLevel(s) }), dialog: null };
    case "hp/pct": return canEdit(s) ? edited(s, { ...s.draft, hp_potion_pct: a.value }) : s;
    case "discard": return canEdit(s) ? { ...s, draft: draftOf(s.saved), save: staleBase(s) ? s.save : { phase: "idle" }, picker: null } : s;
    case "reset": return canEdit(s) ? { ...edited(s, defaultDraft(s.page.rules)), picker: null } : s;
    case "dialog": return { ...s, dialog: a.dialog, picker: null };
    case "save/start": return canEdit(s) ? { ...s, save: { phase: "saving" }, picker: null } : s;
    case "save/checking": return { ...s, save: { phase: "checking" } };
    case "save/done": {
      const t = outcomeText(a.outcome);
      const next: KeysPageState = { ...s, save: { phase: "done", outcome: a.outcome } };
      // the outcome's message stays on the page (a banner) until the next edit; no toast repeats it
      if (t.baseline === "draft" && a.stored) return { ...next, saved: a.stored, draft: draftOf(a.stored) };
      if (t.baseline === "stored" && a.stored) return { ...next, saved: a.stored };
      return next;
    }
    case "load": return { ...s, saved: a.saved, draft: draftOf(a.saved), save: { phase: "idle" }, picker: null };
    case "import/open": return canEdit(s) && s.importAvailable ? { ...s, importing: newImport(), picker: null } : s;
    case "import/busy": return s.importing ? { ...s, importing: { ...s.importing, busy: a.source, error: null, cleared: null } } : s;
    case "import/scanning": return s.importing?.busy ? { ...s, importing: { ...s.importing, busy: "scan" } } : s;
    case "import/idle": return s.importing ? { ...s, importing: { ...s.importing, busy: null } } : s;
    case "import/error":
      return s.importing ? { ...s, importing: { ...s.importing, busy: null, cleared: null, error: { source: a.source, text: a.error } } } : s;
    case "import/picture": {
      if (!s.importing) return s;
      const review = a.cells ? buildReview(a.cells, s.draft, s.page.rules, s.received.catalog) : null;
      const picture: ImportPicture = { source: a.source, label: a.label, image: a.image, width: a.width, height: a.height };
      // nothing pre-selected: Level 1 starts from the draft's own items (review: buildReview ticks nothing uncertain),
      // or from the picks kept when the bot cleared the previous picture (review M4)
      const im = s.importing;
      return { ...s, importing: { ...im, busy: null, error: null, cleared: null, picture, review,
        notice: review ? null : a.notice, step: review ? "review" : "level1",
        items: im.kept ? { ...im.items } : { ...s.draft.items }, selected: im.kept ? im.selected : null, kept: false } };
    }
    // the bot no longer holds the picture shown (and the page drops its copy): back to "Choose the picture" with the
    // reason. Review M4 (lead decision): the user's Level 1 picks and the selected key are KEPT for the next picture; only
    // the picture, the review and the step go. Nothing is applied: the draft is unchanged. Without a picture shown there
    // is nothing to clear - except the one being scanned (C-9): its scan's answer is then never shown.
    case "import/cleared": {
      const im = s.importing;
      if (!im?.picture && im?.busy !== "scan") return s;
      const level1 = im.step === "level1";
      return { ...s, picker: null, importing: { ...newImport(), cleared: clearedText(a.reason),
        items: level1 ? im.items : {}, selected: level1 ? im.selected : null, kept: level1 } };
    }
    case "import/back": return s.importing ? { ...s, picker: null, importing: newImport() } : s;
    case "import/tick": {
      const im = s.importing;
      return im?.review ? { ...s, importing: { ...im, review: tickRow(im.review, a.code, a.on) } } : s;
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
      return toast({ ...edited(s, draft), importing: null, picker: null }, "info", "Import applied to your unsaved keys. Check them, then Save.");
    }
    case "import/cancel": return { ...s, importing: null, picker: null };
    case "page": return { ...s, page: { ...s.page, ...a.page } };
    case "toast": return toast(s, a.kind, a.text);
    case "toast/dismiss": return { ...s, toasts: s.toasts.filter((t) => t.id !== a.id) };
  }
}
