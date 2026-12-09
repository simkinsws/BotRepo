/* The character key set (spec revision 2, 4.1; <data>/character/keys.json) and the page's pure rules over it. PREVIEW:
   nothing here reads or writes a file, calls the bridge or reaches the runtime.

   Two layers, kept apart (spec 3):
   - ROLES (`attack_key`, `hp_potion_key`, `hp_potion_pct`): the only values the bot uses. Backend key names.
   - ITEMS (`items`): what the user's keyboard holds, by layout key id (KeyboardEvent.code) -> catalog id. Labels only:
     the bot never presses a key because of an item, and an item never sets a role.
   The fixed keys (arrows, Alt), the reserved F12 and the MP potion are never stored here. Which role keys are allowed,
   the HP level bounds and what the bot uses now all come from PAGE DATA (KeyRules, RoleStatus), never from constants. */
import { KEYS, KEY_BY_ID } from "./keyboardLayout";
import { backendOf, codeOf } from "./backendKeys";
import { type CatalogItem, type ItemCatalog, itemsById, placeable } from "./itemCatalog";

export const KEYS_SCHEMA = 1;
export const RESERVED_CODE = "F12";

/** which character a key set belongs to: a fingerprint of the calibration and a readable label (never the character's
    in-game name or appearance: character independence) */
export interface CharacterRef { fp: string; label: string }

export interface KeyRoles {
  /** backend name; always set */
  attack_key: string;
  /** backend name; "" = no HP potion key */
  hp_potion_key: string;
  /** drink one potion below this HP % */
  hp_potion_pct: number;
}

export type ItemMap = Readonly<Record<string, string>>;

export interface KeyDraft extends KeyRoles { items: ItemMap }

/** keys.json */
export interface CharacterKeySet extends KeyDraft {
  schema: number;
  /** 0 = no file yet (the keys come from a map's settings) */
  rev: number;
  saved_at: number | null;
  first_from: string | null;
  character: CharacterRef;
}

/** page data: the backend's own rules for the roles */
export interface KeyRules {
  allowedAttack: readonly string[];
  allowedHp: readonly string[];
  /** the HP safety stop: the potion level must be above it */
  minHpPct: number;
  maxHpPct: number;
  /** backend names the bot can press */
  pressable: readonly string[];
  /** backend names of the fixed movement keys and the fixed jump key */
  fixedMove: readonly string[];
  fixedJump: string;
  defaults: KeyRoles;
}

/** page data: what the bot uses NOW (Farming switches, approvals) */
export interface RoleStatus {
  attack: "on" | "off" | "not_approved";
  hp_potion: "on" | "off";
  mp_potion: "not_authorized";
}

export const draftOf = (s: KeyDraft): KeyDraft =>
  ({ attack_key: s.attack_key, hp_potion_key: s.hp_potion_key, hp_potion_pct: s.hp_potion_pct, items: { ...s.items } });

/** Reset to defaults: the backend defaults and no items (spec 13, decided default). Draft only. */
export const defaultDraft = (r: KeyRules): KeyDraft => ({ ...r.defaults, items: {} });

export function withItem(d: KeyDraft, code: string, id: string | null): KeyDraft {
  const items = { ...d.items };
  if (id) items[code] = id; else delete items[code];
  return { ...d, items };
}

export type RoleField = "attack_key" | "hp_potion_key" | "hp_potion_pct";

export const ROLE_LABEL: Readonly<Record<RoleField, string>> = {
  attack_key: "Attack key", hp_potion_key: "HP potion key", hp_potion_pct: "HP potion level",
};

/** a key's short text ("Z", "L Ctrl", "Delete"; "none" for no key) from a backend name */
export function keyText(name: string): string {
  const code = codeOf(name);
  return code ? KEY_BY_ID.get(code)?.display ?? name : name ? name : "none";
}

// ------------------------------------------------------------------------------------------------ diff
export type Change =
  | { kind: "role"; field: RoleField; from: string | number; to: string | number }
  | { kind: "item"; code: string; from: string | null; to: string | null };

const LAYOUT_ORDER: ReadonlyMap<string, number> = new Map(KEYS.map((k, i) => [k.id, i]));

/** Every difference between two key sets: the roles first, then the items in layout order. */
export function diffKeys(base: KeyDraft, next: KeyDraft): Change[] {
  const out: Change[] = [];
  for (const field of ["attack_key", "hp_potion_key", "hp_potion_pct"] as const) {
    if (base[field] !== next[field]) out.push({ kind: "role", field, from: base[field], to: next[field] });
  }
  const codes = [...new Set([...Object.keys(base.items), ...Object.keys(next.items)])]
    .sort((a, b) => (LAYOUT_ORDER.get(a) ?? 1e9) - (LAYOUT_ORDER.get(b) ?? 1e9) || a.localeCompare(b));
  for (const code of codes) {
    const from = base.items[code] ?? null, to = next.items[code] ?? null;
    if (from !== to) out.push({ kind: "item", code, from, to });
  }
  return out;
}

export const sameKeys = (a: KeyDraft, b: KeyDraft): boolean => diffKeys(a, b).length === 0;

/** "Attack key: Z → L Ctrl", "1: Orange Potion", "X: Dark Sight → none" */
export function describeChange(c: Change, catalog: ItemCatalog): string {
  if (c.kind === "role") {
    if (c.field === "hp_potion_pct") return `HP potion level: ${c.from} % → ${c.to} %`;
    return `${ROLE_LABEL[c.field]}: ${keyText(String(c.from))} → ${keyText(String(c.to))}`;
  }
  const names = itemsById(catalog);
  const name = (id: string | null) => (id ? names.get(id)?.name ?? id : "none");
  const key = KEY_BY_ID.get(c.code)?.display ?? c.code;
  return c.from ? `${key}: ${name(c.from)} → ${name(c.to)}` : `${key}: ${name(c.to)}`;
}

// ------------------------------------------------------------------------------------------------ validation
export interface Problem {
  code: string;
  /** the layout keys it concerns (outlined on the board) */
  keys: string[];
  text: string;
}
export interface DraftCheck { errors: Problem[]; advisories: Problem[] }

/** The draft's errors (Save stays disabled) and advisories (text only, never blocking, never fixed automatically).
    The role rules use the allowed sets and bounds from page data. */
export function checkDraft(d: KeyDraft, r: KeyRules, catalog: ItemCatalog): DraftCheck {
  const errors: Problem[] = [], advisories: Problem[] = [];
  const names = itemsById(catalog);
  const atk = codeOf(d.attack_key), hp = codeOf(d.hp_potion_key);
  const label = (code: string | null) => (code ? KEY_BY_ID.get(code)?.display ?? code : "");
  for (const [code, id] of Object.entries(d.items)) {
    const x = names.get(id);
    if (code === RESERVED_CODE) errors.push({ code: "reserved", keys: [code], text: "F12 is the bot's emergency stop: it can never hold an item." });
    else if (!KEY_BY_ID.has(code)) errors.push({ code: "unknown-key", keys: [], text: `${code} is not a key of the layout.` });
    if (!x) errors.push({ code: "unknown-item", keys: [code], text: `${label(code)} holds an item that is not in the catalog (${id}).` });
    else if (!placeable(x)) errors.push({ code: "not-placeable", keys: [code], text: `${x.name} cannot be placed on a key.` });
  }
  if (!r.allowedAttack.includes(d.attack_key)) {
    errors.push({ code: "attack-key", keys: atk ? [atk] : [], text: `The bot cannot attack with ${keyText(d.attack_key)}. Choose another attack key.` });
  }
  if (d.hp_potion_key) {
    if (!r.allowedHp.includes(d.hp_potion_key)) {
      errors.push({ code: "hp-key", keys: hp ? [hp] : [], text: `The bot cannot use ${keyText(d.hp_potion_key)} for HP potions. Choose another key.` });
    }
    if (d.hp_potion_key === d.attack_key) {
      errors.push({ code: "role-conflict", keys: atk ? [atk] : [],
        text: `${keyText(d.attack_key)} is both the attack key and the HP potion key. Give one of them another key.` });
    }
    if (!Number.isFinite(d.hp_potion_pct) || d.hp_potion_pct <= r.minHpPct || d.hp_potion_pct > r.maxHpPct) {
      errors.push({ code: "hp-level", keys: [],
        text: `The HP potion level must be above the safety stop (${r.minHpPct} %) and at most ${r.maxHpPct} %.` });
    }
  }
  const itemOn = (code: string | null): CatalogItem | undefined => (code ? names.get(d.items[code] ?? "") : undefined);
  const onAttack = itemOn(atk);
  if (onAttack && onAttack.kind === "potion") {
    advisories.push({ code: "attack-on-potion", keys: [atk!],
      text: `The attack key ${label(atk)} holds ${onAttack.name}. The bot presses ${label(atk)} to attack.` });
  }
  const onHp = d.hp_potion_key ? itemOn(hp) : undefined;
  if (onHp && (onHp.kind !== "potion" || onHp.role === "mp_potion")) {
    advisories.push({ code: "hp-on-other", keys: [hp!],
      text: `The HP potion key ${label(hp)} holds ${onHp.name}${onHp.role === "mp_potion" ? " (an MP potion)" : ""}. The bot presses ${label(hp)} when HP is low.` });
  }
  const jump = codeOf(r.fixedJump);
  const onJump = itemOn(jump);
  if (onJump && onJump.id !== "jump") {
    advisories.push({ code: "jump-key", keys: [jump!], text: `The bot jumps with ${label(jump)}. In your keyboard ${label(jump)} holds ${onJump.name}.` });
  }
  return { errors, advisories };
}

// ------------------------------------------------------------------------------------------------ save echo
/** Compare EVERY value of a saved key set (a save echo or a re-read) with the draft: character, schema, revision, each
    role and the full item map in both directions. Returns the differing fields (empty = identical). A count is never
    compared in place of the values. */
export function echoMismatches(saved: CharacterKeySet, draft: KeyDraft, expect: { character: CharacterRef; rev: number }): string[] {
  const out: string[] = [];
  if (saved.schema !== KEYS_SCHEMA) out.push("schema");
  if (saved.character.fp !== expect.character.fp) out.push("character");
  if (saved.rev !== expect.rev) out.push("revision");
  for (const c of diffKeys(draft, saved)) out.push(c.kind === "role" ? c.field : `item ${c.code}`);
  return out;
}

// ------------------------------------------------------------------------------------------------ key views
/** One key's state for the board (KeyboardBoard): the category attribute, the icon, the marks and the tooltip. */
export interface BoardKeyView {
  /** data-cat: bot | fixed | reserved | item | unassigned (a free key), and the import picture's results */
  visual: string;
  conflict: boolean;
  tip: string;
  iconId?: string | null;
  assigned?: boolean;
  /** the bot presses this key (a role) */
  bot?: boolean;
  /** fixed or reserved: a lock */
  lock?: boolean;
  /** the bot cannot press this key */
  dim?: boolean;
  /** an advisory concerns this key (amber dot) */
  advisory?: boolean;
  /** differs from the saved keys */
  changed?: boolean;
}

export type KeyRole = "attack" | "hp_potion" | "move" | "jump" | "reserved" | null;

/** The bot's use of one layout key under a draft. */
export function roleOf(code: string, d: KeyDraft, r: KeyRules): KeyRole {
  if (code === RESERVED_CODE) return "reserved";
  const name = backendOf(code);
  if (!name) return null;
  if (r.fixedMove.includes(name)) return "move";
  if (name === r.fixedJump) return "jump";
  if (name === d.attack_key) return "attack";
  if (d.hp_potion_key && name === d.hp_potion_key) return "hp_potion";
  return null;
}

export const pressable = (code: string, r: KeyRules): boolean => {
  const name = backendOf(code);
  return !!name && r.pressable.includes(name);
};

/** WHEN a role is used, from page data ("Used while Combat is On", "Not used now: HP potions are Off") */
export function whenUsed(role: "attack" | "hp_potion" | "mp_potion", s: RoleStatus): { used: boolean; text: string } {
  if (role === "attack") {
    return s.attack === "on" ? { used: true, text: "Used while Combat is On" }
      : s.attack === "off" ? { used: false, text: "Not used now: Combat is Off (Farming)" }
        : { used: false, text: "Not used: combat is not approved" };
  }
  if (role === "hp_potion") {
    return s.hp_potion === "on" ? { used: true, text: "Used while HP potions are On" }
      : { used: false, text: "Not used now: HP potions are Off (Farming)" };
  }
  return { used: false, text: "Not authorized" };
}

/** What the bot does with one key, in words (the Selected key card). Never claims a skill or an item is used. */
export function botUseText(code: string, d: KeyDraft, r: KeyRules, s: RoleStatus): string {
  const k = KEY_BY_ID.get(code)?.display ?? code;
  switch (roleOf(code, d, r)) {
    case "reserved": return "Emergency stop. F12 never holds an item or a role.";
    case "move": return "Fixed: the bot moves with this key.";
    case "jump": return `Fixed: the bot jumps with ${k}.`;
    case "attack": return `The bot presses ${k} to attack. What ${k} does is set in the game. ${whenUsed("attack", s).text}.`;
    case "hp_potion": return `The bot presses ${k} once when HP falls below ${d.hp_potion_pct} %. ${whenUsed("hp_potion", s).text}.`;
    default: return pressable(code, r) ? "Not used by the bot." : "The bot never presses this key.";
  }
}

/** The board state of every layout key. */
export function keyViews(d: KeyDraft, saved: KeyDraft, r: KeyRules, catalog: ItemCatalog, check: DraftCheck): Map<string, BoardKeyView> {
  const names = itemsById(catalog);
  const bad = new Set(check.errors.flatMap((p) => p.keys));
  const advice = new Set(check.advisories.flatMap((p) => p.keys));
  const changed = new Set(diffKeys(saved, d).flatMap((c) => (c.kind === "item" ? [c.code]
    : c.field === "attack_key" ? [codeOf(String(c.from)), codeOf(String(c.to))]
      : c.field === "hp_potion_key" ? [codeOf(String(c.from)), codeOf(String(c.to))] : [])).filter((x): x is string => !!x));
  const out = new Map<string, BoardKeyView>();
  for (const k of KEYS) {
    const x = names.get(d.items[k.id] ?? "");
    const role = roleOf(k.id, d, r);
    const canPress = pressable(k.id, r);
    const itemText = x ? ` · your item: ${x.name}` : "";
    let view: BoardKeyView;
    if (role === "reserved") {
      view = { visual: "reserved", conflict: bad.has(k.id), tip: "F12: the bot's emergency stop. Never assignable.", lock: true, assigned: false };
    } else if (role === "move" || role === "jump") {
      view = { visual: "fixed", conflict: bad.has(k.id), lock: true, iconId: x?.icon ?? null, assigned: !!x,
        tip: `${k.name}: fixed, the bot ${role === "jump" ? "jumps" : "moves"} with this key${itemText}` };
    } else if (role === "attack" || role === "hp_potion") {
      view = { visual: "bot", conflict: bad.has(k.id), bot: true, iconId: x?.icon ?? null, assigned: true,
        tip: `${k.name}: the bot presses it ${role === "attack" ? "to attack" : "for HP potions"}${itemText}` };
    } else if (x) {
      view = { visual: "item", conflict: bad.has(k.id), iconId: x.icon, assigned: true, dim: !canPress,
        tip: `${k.name}: ${x.name} · ${canPress ? "not used by the bot" : "the bot never presses this key"}` };
    } else {
      view = { visual: "unassigned", conflict: false, assigned: false, dim: !canPress,
        tip: `${k.name}: free${canPress ? "" : " · the bot never presses this key"}` };
    }
    if (advice.has(k.id)) view.advisory = true;
    if (changed.has(k.id)) view.changed = true;
    out.set(k.id, view);
  }
  return out;
}
