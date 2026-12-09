/* PREVIEW ONLY: mock page data, a mock saved key set, mock scan results and a mock backend for the one-page Keyboard
   Mapping preview. Nothing here reaches the bridge, Python, a file, the game or the input layer. The allowed role keys
   mirror the backend's own lists at 6c2a34f (farm/config.py KEY_NAMES / POTION_KEY_NAMES); in the product they arrive as
   page data. The character labels are calibration times, never a character's name or appearance. */
import { PRESSABLE_NAMES } from "../state/backendKeys";
import { type CharacterKeySet, type CharacterRef, type KeyRules, KEYS_SCHEMA } from "../state/characterKeys";
import { MOCK_CATALOG } from "../state/itemCatalog";
import type { ScanCell } from "../state/keysImport";
import type { KeysBackend, KeysPageData } from "../state/keysPage";
import { type SaveArgs, echoOf, parseSaveArgs } from "../state/saveEncoding";
import type { SaveReply } from "../state/saveFlow";

export const MOCK_CHARACTER: CharacterRef = { fp: "c41f2a9e07d3b5c1", label: "calibrated 8 Dec, 18:05" };
export const OTHER_CHARACTER: CharacterRef = { fp: "9b0e77d41c2af368", label: "calibrated 9 Dec, 21:40" };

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
};

export const MOCK_PAGE: KeysPageData = {
  character: MOCK_CHARACTER,
  client: "cosmic",
  running: false,
  connected: true,
  status: { attack: "on", hp_potion: "off", mp_potion: "not_authorized" },
  rules: MOCK_RULES,
  firstFrom: null,
  differing: [],
};

export const MOCK_SAVED: CharacterKeySet = {
  schema: KEYS_SCHEMA, rev: 7, saved_at: 1765300000, first_from: "map settings 100040000", character: MOCK_CHARACTER,
  attack_key: "z", hp_potion_key: "delete", hp_potion_pct: 50,
  items: {
    KeyZ: "lucky_seven", ControlLeft: "basic_attack", ShiftLeft: "haste", AltLeft: "jump", KeyX: "dark_sight",
    KeyC: "claw_booster", KeyA: "pick_up", Delete: "red_potion", Insert: "blue_potion", End: "orange_potion",
    KeyI: "inventory", KeyK: "skill_window",
  },
};

/** the same character's keys as changed in another place (the "changed elsewhere" mock) */
export const MOCK_ELSEWHERE: CharacterKeySet = { ...MOCK_SAVED, rev: 9, attack_key: "x", items: { ...MOCK_SAVED.items, Digit2: "white_potion" } };
/** the keys file of another character (the "different character" mock) */
export const MOCK_OTHER_SET: CharacterKeySet = { ...MOCK_SAVED, rev: 3, character: OTHER_CHARACTER, attack_key: "ctrl", items: { ControlLeft: "basic_attack" } };

/** a first open before any character save: the draft comes from a map's keys (spec 6) */
export const MOCK_PER_MAP: CharacterKeySet = { ...MOCK_SAVED, rev: 0, saved_at: null, first_from: null, attack_key: "ctrl", hp_potion_key: "delete", items: {} };

const empty = (codes: string[]): ScanCell[] => codes.map((code) => ({ code, status: "empty" as const }));

/** MOCK Level 2 scan of the game's keyboard settings window (no recognition runs; no picture exists) */
export const MOCK_SCAN: ScanCell[] = [
  { code: "KeyZ", status: "found", item: "lucky_seven" },
  { code: "ControlLeft", status: "found", item: "basic_attack" },
  { code: "ShiftLeft", status: "found", item: "haste" },
  { code: "KeyA", status: "found", item: "pick_up" },
  { code: "Delete", status: "found", item: "red_potion" },
  { code: "Insert", status: "found", item: "blue_potion" },
  { code: "End", status: "found", item: "orange_potion" },
  { code: "PageDown", status: "found", item: "white_potion" },
  { code: "Digit1", status: "found", item: "orange_potion" },
  { code: "KeyX", status: "check", candidates: ["dark_sight", "other_skill"] },
  { code: "KeyC", status: "check", candidates: [] },
  { code: "Home", status: "check", candidates: ["mana_elixir", "blue_potion"] },
  { code: "F12", status: "found", item: "skill_window" },
  { code: "AltLeft", status: "found", item: "other_skill" },
  ...empty(["Digit2", "Digit3", "Digit4", "Digit5", "Digit6", "KeyQ", "KeyW", "KeyE", "KeyR", "KeyF", "KeyG", "KeyV",
    "KeyB", "KeyS", "KeyD", "Space", "PageUp", "KeyI", "KeyK", "KeyJ", "KeyL"]),
];

export type MockOutcome = "saved" | "refused" | "warning" | "noanswer" | "noanswer-saved" | "stale" | "character";
export const MOCK_OUTCOMES: { value: MockOutcome; label: string }[] = [
  { value: "saved", label: "Saved" },
  { value: "refused", label: "Refused before commit" },
  { value: "warning", label: "Saved with a warning" },
  { value: "noanswer", label: "No answer (not saved)" },
  { value: "noanswer-saved", label: "No answer (saved)" },
  { value: "stale", label: "Changed elsewhere" },
  { value: "character", label: "Different character" },
];

/** The mock bot's answer to one keys.save, and what a re-read returns afterwards. Synchronous, so the preview fixtures
    can build each outcome directly; the interactive backend below adds the waits. */
export function mockReply(args: SaveArgs, outcome: MockOutcome, saved: CharacterKeySet): { reply: SaveReply; after: CharacterKeySet | null } {
  const parsed = parseSaveArgs(args, MOCK_CATALOG);
  if (!parsed.ok) return { reply: { ok: false, code: "refused", reason: parsed.error }, after: saved };
  const written: CharacterKeySet = { ...saved, ...parsed.value, rev: args.base_rev + 1, saved_at: 1765390000 };
  const echo = (set: CharacterKeySet) => { const e = echoOf(set, MOCK_CATALOG); if (!e.ok) throw new Error(e.error); return e.value; };
  switch (outcome) {
    case "saved": return { reply: { ok: true, echo: echo(written) }, after: written };
    case "warning": return { reply: { ok: true, echo: echo(written), warning: { step: "the open map's attack key for this session was not updated",
      todo: "Close the map and open it again before you start farming." } }, after: written };
    case "refused": return { reply: { ok: false, code: "refused", reason: "the key file could not be written (the disk is full). Free some disk space, then save again." }, after: saved };
    case "noanswer": return { reply: null, after: saved };
    case "noanswer-saved": return { reply: null, after: written };
    case "stale": return { reply: { ok: false, code: "stale", reason: "changed elsewhere", rev: MOCK_ELSEWHERE.rev }, after: MOCK_ELSEWHERE };
    case "character": {
      const other = { ...written, character: OTHER_CHARACTER, rev: MOCK_OTHER_SET.rev + 1 };
      return { reply: { ok: true, echo: echo(other) }, after: other };
    }
  }
}

const wait = (ms: number) => new Promise<void>((r) => window.setTimeout(r, ms));

/** The interactive mock: Save answers after a short wait (no answer: after the bridge's 3 s), the outcome chosen in the
    preview header. */
export function createMockBackend(outcome: () => MockOutcome, initial: CharacterKeySet = MOCK_SAVED): KeysBackend {
  let saved = initial;
  return {
    async save(args) {
      const r = mockReply(args, outcome(), saved);
      await wait(r.reply === null ? 3000 : 700);
      if (r.after) saved = r.after;
      return r.reply;
    },
    async state() { await wait(400); return saved; },
    async scan(source, level) {
      await wait(600);
      if (source === "game" && outcome() === "refused") return { ok: false, error: "The game picture is older than 1 second. Bring the game to the front, then scan again." };
      return { ok: true, cells: MOCK_SCAN, picture: source === "game" ? "Game window, 800 × 600 (mock)" : "keyboard_settings.png, 800 × 600 (mock)" };
    },
  };
}
