/* PREVIEW ONLY: mock page data, a mock stored key set, mock received catalog and layout table, mock scan results and a
   mock backend for the one-page Keyboard Mapping preview. Nothing here reaches the bridge, Python, a file, the game or
   the input layer. The allowed role keys mirror the backend's own lists at 6c2a34f (farm/config.py KEY_NAMES /
   POTION_KEY_NAMES); in the product they arrive as page data (`keys.state`), and the layout table and catalog arrive
   once per session (`keys.catalog`). The stored set follows the example of spec revision 3, 4.1. */
import { BACKEND_TO_CODE, PRESSABLE_NAMES } from "../state/backendKeys";
import { type KeyDraft, type KeyRules, type StoredKeys, draftOf } from "../state/characterKeys";
import { MOCK_CATALOG } from "./mockCatalog";
import { KEYS } from "../state/keyboardLayout";
import type { ScanCell } from "../state/keysImport";
import type { KeysBackend, KeysPageData, PictureResult } from "../state/keysPage";
import { type Received, type SaveArgs, type WireLayout, encodeItems, parseSaveArgs } from "../state/wire";
import { type ReadBack, type SaveReply, nextRev } from "../state/saveKeys";

/** MOCK of the layout table `keys.catalog` pushes: the 103 codes in wire order (F12 is not a cell) */
export const MOCK_LAYOUT: WireLayout = { version: "ansi104.1", codes: Object.freeze(KEYS.filter((k) => k.id !== "F12").map((k) => k.id)) };
/** MOCK of the rest of that push: the backend name table and the D-7 (c) attack-label rule (as msbot/character_keys.py
    BACKEND_CODE / ATTACK_LABEL_FUNCTIONS / ATTACK_LABEL_KINDS send them) */
export const MOCK_RECEIVED: Received = {
  layout: MOCK_LAYOUT, catalog: MOCK_CATALOG, codes: BACKEND_TO_CODE, attackLabel: { functions: ["attack"], kinds: ["skill"] },
};

export const MOCK_RULES: KeyRules = {
  allowedAttack: ["ctrl", "shift", "space", "z", "x", "c", "a", "s", "d"],
  allowedHp: ["insert", "delete", "home", "end", "pageup", "pagedown", "1", "2", "3", "4", "5", "6", "7", "8", "9", "0",
    "shift", "space", "z", "x", "c", "a", "s", "d", "q", "w", "e", "r", "f", "g", "v", "b"],
  minHpPct: 30,
  maxHpPct: 95,
  pressable: PRESSABLE_NAMES,
  fixedMove: ["left", "right", "up", "down"],
  fixedJump: "alt",
  defaults: { attack_key: "ctrl", hp_potion_key: "", hp_potion_pct: 50 },
  attackLabel: MOCK_RECEIVED.attackLabel,
};

export const MOCK_PAGE: KeysPageData = {
  loaded: true,
  mapOpen: true,
  running: false,
  connected: true,
  client: "cosmic",
  status: { attack: "on", hp_potion: "on", mp_potion: "not_authorized" },
  rules: MOCK_RULES,
  calibrated: true,
  profile: true,
  differing: [],
  suggestions: true,
};

/** the stored set (spec 4.1's example, plus a few reference items) */
export const MOCK_SAVED: StoredKeys = {
  rev: 7, layout: "ansi104.1", catalog: "items.3", first_from: "map settings 100040000",
  calibration_changed: false, calibrated_at: new Date(2026, 11, 1, 18, 5).getTime() / 1000,
  attack_key: "ctrl", hp_potion_key: "delete", hp_potion_pct: 50,
  items: {
    ControlLeft: "attack", AltLeft: "jump", KeyZ: "pick_up", Delete: "red_potion", ShiftLeft: "haste", KeyA: "lucky_seven",
    Insert: "blue_potion", KeyX: "dark_sight", KeyI: "item_inventory",
  },
};

/** rev 0: no keys file yet; the keys the run uses today, taken from the Smart Patrol map (spec 6) */
export const MOCK_PER_MAP: StoredKeys = { ...MOCK_SAVED, rev: 0, first_from: "The Forest South of Ellinia", items: {} };
export const MOCK_DIFFERING = [{ map: "Henesys Hunting Ground II", keys: "attack X" }, { map: "Ant Tunnel I", keys: "HP potion End, below 60 %" }];
/** rev -1: the keys file could not be read; the draft starts from the backend defaults */
export const MOCK_UNREADABLE: StoredKeys = { ...MOCK_SAVED, rev: -1, ...MOCK_RULES.defaults, items: {}, first_from: null };
/** the same set after the character was calibrated again */
export const MOCK_RECALIBRATED: StoredKeys = { ...MOCK_SAVED, calibration_changed: true, calibrated_at: new Date(2026, 11, 9, 21, 40).getTime() / 1000 };
/** the stored set as changed in another place (the wizard), revision 9 */
export const MOCK_ELSEWHERE: StoredKeys = { ...MOCK_SAVED, rev: 9, items: { ...MOCK_SAVED.items, Digit2: "white_potion" } };
/** a page-only field of the file is malformed (4.1): the roles and rev as stored, no items */
export const MOCK_ITEMS_UNREADABLE: StoredKeys = { ...MOCK_SAVED, items: {}, items_unreadable: true };
/** after an update: X's label is an item the catalog retired, and the file names a key this keyboard does not have */
export const MOCK_GONE: StoredKeys = { ...MOCK_SAVED, items: { ...MOCK_SAVED.items, KeyX: "double_stab", IntlBackslash: "haste" } };
/** S is labelled with an item of the other client (a label like any other, shown "(Classic)") */
export const MOCK_OTHER_CLIENT: StoredKeys = { ...MOCK_SAVED, items: { ...MOCK_SAVED.items, KeyS: "power_guard" } };

/** the "unsaved" example: two items and the HP level changed */
export function unsavedDraft(): KeyDraft {
  const d = draftOf(MOCK_SAVED);
  const items = { ...d.items, Digit1: "white_potion" } as Record<string, string>;
  delete items.KeyX;
  return { ...d, hp_potion_pct: 40, items };
}

/** MOCK Level 2 result of one picture of the game's key settings window (no recognition runs; no picture exists) */
export const MOCK_SCAN: ScanCell[] = [
  { code: "ControlLeft", status: "found", item: "attack" },
  { code: "KeyZ", status: "found", item: "pick_up" },
  { code: "ShiftLeft", status: "found", item: "haste" },
  { code: "KeyA", status: "found", item: "lucky_seven" },
  { code: "Delete", status: "found", item: "red_potion" },
  { code: "Insert", status: "found", item: "blue_potion" },
  { code: "End", status: "found", item: "orange_potion" },
  { code: "Digit1", status: "found", item: "white_potion" },
  { code: "KeyS", status: "found", item: "claw_booster" },
  { code: "KeyX", status: "check", candidates: ["dark_sight", "other_skill"] },
  { code: "KeyC", status: "check", candidates: [] },
  { code: "PageDown", status: "check", candidates: ["white_potion", "red_potion"] },
  { code: "F12", status: "found", item: "skill_window" },
  { code: "AltLeft", status: "found", item: "jump" },
  ...(["Digit2", "Digit3", "Digit4", "Digit5", "Digit6", "KeyQ", "KeyW", "KeyE", "KeyR", "KeyF", "KeyG", "KeyV", "KeyB",
    "KeyD", "Space", "PageUp", "Home", "KeyI", "KeyK", "KeyJ", "KeyL"] as const).map((code) => ({ code, status: "empty" as const })),
];

// ------------------------------------------------------------------------------------------------ mock save replies
export type MockSave = "verified" | "unverified" | "refused" | "not-saved" | "unknown" | "no-answer" | "no-answer-saved"
  | "no-answer-silent" | "changed-elsewhere" | "earlier-landed";
export const MOCK_SAVES: { value: MockSave; label: string }[] = [
  { value: "verified", label: "Saved and confirmed" },
  { value: "unverified", label: "Not confirmed" },
  { value: "refused", label: "Refused (nothing written)" },
  { value: "not-saved", label: "Not saved (file not written)" },
  { value: "unknown", label: "Unknown reply, not saved" },
  { value: "no-answer", label: "No answer, not saved" },
  { value: "no-answer-saved", label: "No answer, saved" },
  { value: "no-answer-silent", label: "No answer at all" },
  { value: "changed-elsewhere", label: "Changed elsewhere" },
  { value: "earlier-landed", label: "Revision refused, earlier save landed" },
];

const readBack = (set: StoredKeys, r: Received): ReadBack => {
  const items = encodeItems(set.items, r);
  if (!items.ok) throw new Error(items.error);
  return { outcome: "verified", rev: set.rev, layout: set.layout, catalog: set.catalog, attack_key: set.attack_key,
    hp_potion_key: set.hp_potion_key, hp_potion_pct: set.hp_potion_pct, items: items.value, calibration_changed: set.calibration_changed };
};

/** The mock bot's reply to one keys.save, and what `keys.state` returns afterwards (null = no answer). Synchronous, so
    the preview fixtures can build each outcome directly; the interactive backend adds the waits. */
export function mockReply(args: SaveArgs, mode: MockSave, stored: StoredKeys, r: Received = MOCK_RECEIVED): { reply: SaveReply; after: StoredKeys | null } {
  const p = parseSaveArgs(args, r);
  if (!p.ok) return { reply: { ok: false, detail: JSON.stringify({ outcome: "refused", reason: p.error }) }, after: stored };
  const written: StoredKeys = { ...stored, attack_key: p.value.attack_key, hp_potion_key: p.value.hp_potion_key,
    hp_potion_pct: p.value.hp_potion_pct, items: p.value.items, rev: nextRev(args.base_rev), layout: r.layout.version,
    catalog: r.catalog.version, calibration_changed: false, items_unreadable: undefined };
  switch (mode) {
    case "verified": return { reply: { ok: true, detail: JSON.stringify(readBack(written, r)) }, after: written };
    case "unverified": {
      const odd = { ...written, hp_potion_pct: stored.hp_potion_pct };
      return { reply: { ok: false, detail: JSON.stringify({ outcome: "unverified", reason: "the HP potion level read back differs" }) }, after: odd };
    }
    case "refused": return { reply: { ok: false, detail: JSON.stringify({ outcome: "refused", reason: "farming started while you were saving" }) }, after: stored };
    case "not-saved": return { reply: { ok: false, detail: JSON.stringify({ outcome: "not_saved", reason: "the disk is full" }) }, after: stored };
    // the bridge's own plain-text failure (command_bridge.py:204-206): not on the "nothing written" list, so checked
    case "unknown": return { reply: { ok: false, detail: "failed: OSError" }, after: stored };
    case "no-answer": return { reply: null, after: stored };
    case "no-answer-saved": return { reply: null, after: written };
    case "no-answer-silent": return { reply: null, after: null };
    case "changed-elsewhere": return { reply: { ok: false, detail: JSON.stringify({ outcome: "refused", reason: "the keys were changed in another place", stored_rev: MOCK_ELSEWHERE.rev }) }, after: MOCK_ELSEWHERE };
    // the page's own earlier, unanswered Save landed: this one (same base) is refused on the revision
    case "earlier-landed": return { reply: { ok: false, detail: JSON.stringify({ outcome: "refused", reason: "the keys were changed in another place", stored_rev: written.rev }) }, after: written };
  }
}

// ------------------------------------------------------------------------------------------------ mock pictures
export type MockPicture = "ok" | "other-scale" | "refused";
/** two of the bot's refusal reasons, as Python sends them (C-7 contract) */
export const GAME_NOT_CONNECTED = "the bot has no current game picture";
export const FILE_REFUSED = "not a PNG, JPEG or BMP picture";
export const OTHER_SCALE = "Suggestions need a screenshot at the game's normal size.";
/** the bot's Level 1 notice in this version (C-7 contract) */
export const LEVEL1_NOTICE = "Automatic suggestions are not available yet. Choose each key's item yourself while you look at the picture.";
/** the labels as Python words them (C-7 contract: never a file name or path) */
export const MOCK_GAME_LABEL = "Game window, 14:05:09 (mock picture)";
export const mockFileLabel = (w: number, h: number) => `Screenshot file, ${w} x ${h} (mock picture)`;

/** a mock picture: no image (the preview's frame shows its stand-in, preview/MockPicture.tsx) */
export function mockPicture(source: "game" | "file", page: KeysPageData, file: MockPicture): PictureResult {
  if (source === "game") {
    return page.connected ? { ok: true, label: MOCK_GAME_LABEL, image: null, width: 800, height: 600, cells: MOCK_SCAN, notice: null }
      : { ok: false, error: GAME_NOT_CONNECTED };
  }
  if (file === "refused") return { ok: false, error: FILE_REFUSED };
  if (file === "other-scale") return { ok: true, label: mockFileLabel(1600, 1200), image: null, width: 1600, height: 1200, cells: null, notice: OTHER_SCALE };
  return { ok: true, label: mockFileLabel(800, 600), image: null, width: 800, height: 600, cells: MOCK_SCAN, notice: null };
}

const wait = (ms: number) => new Promise<void>((res) => window.setTimeout(res, ms));

/** The interactive mock: Save answers after a short wait (no answer: after the page's whole timeout, 10 s); the outcomes
    are chosen in the preview header. No file dialog opens: "Open a screenshot file..." returns a mock picture. */
export function createMockBackend(opts: { save: () => MockSave; file: () => MockPicture; page: () => KeysPageData }, initial: StoredKeys): KeysBackend {
  let stored: StoredKeys | null = initial;
  let next: StoredKeys | null = initial;
  return {
    // the preview shows the import dialog's design (its pictures are mock results)
    importAvailable: true,
    async save(args, timeoutMs) {
      const r = mockReply(args, opts.save(), stored ?? initial);
      await wait(r.reply === null ? timeoutMs : 700);
      next = r.after;
      if (r.after) stored = r.after;
      return r.reply;
    },
    async state(timeoutMs) { const r = next; await wait(r === null ? timeoutMs : 400); next = stored; return r; },
    async capture() { await wait(500); return mockPicture("game", opts.page(), opts.file()); },
    async importFile() { await wait(500); return mockPicture("file", opts.page(), opts.file()); },
    drop() { /* the mock holds no picture */ },
    cleared() { return () => undefined; },   // the mock never clears one
  };
}
