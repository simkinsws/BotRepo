/* The character key set (spec revision 3, 4.1; <data>/character/profiles/character/keys.json) and the page's pure
   rules over it. PREVIEW: nothing here reads or writes a file, calls the bridge or reaches the runtime.

   Two layers, kept apart (spec 3):
   - ROLES (`attack_key`, `hp_potion_key`, `hp_potion_pct`): the only values the bot uses. Backend key names.
   - ITEMS (`items`): what the user's game has on each key, by layout key id (KeyboardEvent.code) -> catalog id. Labels
     only: the bot never presses a key because of an item, and an item never sets a role.
   The fixed keys (arrows, Alt), the reserved F12 and the MP potion are never stored here. The allowed role keys, the HP
   level bounds and what the bot uses now come from PAGE DATA (`keys.state`: KeyRules, RoleStatus), never constants. */
import { KEYS, KEY_BY_ID } from "./keyboardLayout";
import { backendOf, codeOf } from "./backendKeys";
import { type CatalogItem, type ItemCatalog, KIND_WORD, itemsById } from "./itemCatalog";

export const RESERVED_CODE = "F12";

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

/** The stored set as `keys.state` reports it (the file's values, read from disk). */
export interface StoredKeys extends KeyDraft {
  /** 0 = no keys file yet (the keys the run uses today, per map); -1 = the file is unreadable; >= 1 saved */
  rev: number;
  layout: string;
  catalog: string;
  /** rev 0: the map the keys were taken from; rev >= 1: the map the first save took them from */
  first_from: string | null;
  /** the attack key of the open map's session (R-2) */
  session_attack_key: string;
  /** the character was calibrated again after these keys were saved: when (4.3), else null */
  calibration_changed: string | null;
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

export const codeText = (code: string | null): string => (code ? KEY_BY_ID.get(code)?.display ?? code : "");

/** a key's short text ("L Ctrl", "Delete"; "none" for no key) from a backend name */
export function keyText(name: string): string {
  const code = codeOf(name);
  return code ? codeText(code) : name ? name : "none";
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

/** "Attack key: L Ctrl → Z", "1: White Potion", "X: Dark Sight → none" */
export function describeChange(c: Change, catalog: ItemCatalog): string {
  if (c.kind === "role") {
    if (c.field === "hp_potion_pct") return `HP potion level: ${c.from} % → ${c.to} %`;
    return `${ROLE_LABEL[c.field]}: ${keyText(String(c.from))} → ${keyText(String(c.to))}`;
  }
  const names = itemsById(catalog);
  const name = (id: string | null) => (id ? names.get(id)?.name ?? id : "none");
  return c.from ? `${codeText(c.code)}: ${name(c.from)} → ${name(c.to)}` : `${codeText(c.code)}: ${name(c.to)}`;
}

// ------------------------------------------------------------------------------------------------ validation
export interface Problem {
  code: string;
  /** the layout keys it concerns (outlined on the board) */
  keys: string[];
  text: string;
}
export interface DraftCheck { errors: Problem[]; advisories: Problem[] }

/** The draft's errors (Save stays disabled) and advisories (spec 3: text only, never blocking, never fixing anything,
    worded from the game's side). The role rules use the allowed sets and bounds from page data. */
export function checkDraft(d: KeyDraft, r: KeyRules, catalog: ItemCatalog): DraftCheck {
  const errors: Problem[] = [], advisories: Problem[] = [];
  const names = itemsById(catalog);
  const atk = codeOf(d.attack_key), hp = codeOf(d.hp_potion_key);
  for (const [code, id] of Object.entries(d.items)) {
    const x = names.get(id);
    if (code === RESERVED_CODE) errors.push({ code: "reserved", keys: [code], text: "F12 is the bot's emergency stop: it never holds an item." });
    else if (!KEY_BY_ID.has(code)) errors.push({ code: "unknown-key", keys: [], text: `${code} is not a key of the layout.` });
    if (!x) errors.push({ code: "unknown-item", keys: [code], text: `${codeText(code)} holds an item this catalog does not have (${id}). Choose another item.` });
    else if (x.retired) errors.push({ code: "retired-item", keys: [code], text: `${codeText(code)} holds ${x.name}, which the catalog no longer offers. Choose another item.` });
  }
  if (!r.allowedAttack.includes(d.attack_key)) {
    errors.push({ code: "attack-key", keys: atk ? [atk] : [], text: `The bot cannot attack with ${keyText(d.attack_key)}. Choose another attack key.` });
  }
  if (d.hp_potion_key) {
    if (d.hp_potion_key === d.attack_key) {
      errors.push({ code: "role-conflict", keys: atk ? [atk] : [],
        text: `${keyText(d.attack_key)} is both the attack key and the HP potion key. Give one of them another key.` });
    } else if (!r.allowedHp.includes(d.hp_potion_key)) {
      errors.push({ code: "hp-key", keys: hp ? [hp] : [], text: `The bot cannot use ${keyText(d.hp_potion_key)} for HP potions. Choose another key.` });
    }
    if (!Number.isFinite(d.hp_potion_pct) || d.hp_potion_pct <= r.minHpPct || d.hp_potion_pct > r.maxHpPct) {
      errors.push({ code: "hp-level", keys: [],
        text: `The HP potion level must be above the safety stop (${r.minHpPct} %) and at most ${r.maxHpPct} %.` });
    }
  }
  const itemOn = (code: string | null): CatalogItem | undefined => (code ? names.get(d.items[code] ?? "") : undefined);
  const onAttack = itemOn(atk);
  if (atk && onAttack && onAttack.suggests !== "attack") {
    const k = codeText(atk);
    advisories.push({ code: `attack-on-${onAttack.kind}`, keys: [atk], text:
      onAttack.kind === "skill" ? `In your game ${k} holds ${onAttack.name}. The bot presses ${k} in bursts like a basic attack; it does not manage skills, cooldowns or MP.`
        : onAttack.kind === "buff" ? `In your game ${k} holds ${onAttack.name}: each attack press would cast it.`
          : onAttack.kind === "potion" ? `In your game ${k} holds ${onAttack.name}: each attack press would drink one.`
            : `In your game ${k} holds ${onAttack.name}. The bot presses ${k} in bursts to attack.` });
  }
  const onHp = d.hp_potion_key && d.hp_potion_key !== d.attack_key ? itemOn(hp) : undefined;
  if (hp && onHp && onHp.suggests !== "hp_potion") {
    const k = codeText(hp);
    advisories.push({ code: "hp-on-other", keys: [hp],
      text: `In your game ${k} holds ${onHp.name}, not an HP potion. The bot presses ${k} when HP falls below ${d.hp_potion_pct} %.` });
  }
  const jump = codeOf(r.fixedJump);
  const onJump = itemOn(jump);
  if (jump && onJump && onJump.id !== "jump") {
    const k = codeText(jump);
    advisories.push({ code: "jump-key", keys: [jump], text: `In your game ${k} holds ${onJump.name}. The bot jumps with ${k}.` });
  }
  return { errors, advisories };
}

/** The fields in which a stored set differs from a draft (roles and the full item map, both directions). */
export const differingFields = (stored: KeyDraft, draft: KeyDraft): string[] =>
  diffKeys(draft, stored).map((c) => (c.kind === "role" ? c.field : `item ${c.code}`));

// ------------------------------------------------------------------------------------------------ key views
/** One key's state for the board (KeyboardBoard): the category attribute, the icon, the marks and the tooltip. */
/** The colour of an item on a key: one accepted category colour per item kind (presentation only; the kind never
    changes what the bot does). Game functions use the combat colour, buffs the app colour, other items the potion
    colour (the page's stylesheet maps these names onto the design system's category tokens). */
export const ITEM_CAT: Readonly<Record<CatalogItem["kind"], string>> = {
  function: "functions", skill: "skills", buff: "buffs", potion: "potions", other: "other",
};

export interface BoardKeyView {
  /** what the key is: bot | fixed | reserved | item | unassigned (a free key) */
  visual: string;
  /** its colour (data-cat): the item's kind (ITEM_CAT); a role key without an item takes its role's colour; fixed
      keys "movement"; F12 "reserved"; a free key "unassigned" */
  cat: string;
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
export function roleOf(code: string, d: KeyRoles, r: KeyRules): KeyRole {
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

/** WHEN a role is used, from page data (spec 3: "pressed in bursts while Combat is On", "not used now: HP potions are
    Off (Farming)", "not authorized"). */
export function whenUsed(role: "attack" | "hp_potion" | "mp_potion", s: RoleStatus): { used: boolean; text: string } {
  if (role === "attack") {
    return s.attack === "on" ? { used: true, text: "Pressed in bursts while Combat is On" }
      : s.attack === "off" ? { used: false, text: "Not used now: Combat is Off (Farming)" }
        : { used: false, text: "Not used now: combat is not approved" };
  }
  if (role === "hp_potion") {
    return s.hp_potion === "on" ? { used: true, text: "Used while HP potions are On" }
      : { used: false, text: "Not used now: HP potions are Off (Farming)" };
  }
  return { used: false, text: "Not authorized" };
}

/** What the bot does with one key, in words (the Selected key card). Never claims an item or a skill is used. */
export function botUseText(code: string, d: KeyDraft, r: KeyRules, s: RoleStatus, catalog: ItemCatalog, when = true): string {
  const k = codeText(code);
  const x = itemsById(catalog).get(d.items[code] ?? "");
  // `when` false: without the "while ... is On" / "Not used now" part, for a place that shows it beside (the role card)
  const used = (role: "attack" | "hp_potion") => (when ? ` ${whenUsed(role, s).text}.` : "");
  switch (roleOf(code, d, r)) {
    case "reserved": return "Emergency stop; never assignable. F12 never holds an item.";
    case "move": return "Fixed in this version: the bot moves with this key.";
    case "jump": return `Fixed in this version: the bot jumps with ${k}.`;
    case "attack": return `The bot presses ${k} in bursts to attack. What ${k} does is set in your game.${used("attack")}`;
    case "hp_potion": return `The bot presses ${k} once when HP falls below ${d.hp_potion_pct} %.${used("hp_potion")}`;
    default:
      if (!pressable(code, r)) return "The bot never presses this key.";
      if (x && (x.kind === "skill" || x.kind === "buff")) return `Reference only: the bot does not press ${k}. The bot never uses skills or buffs.`;
      return x ? `Reference only: the bot does not press ${k}.` : `The bot does not press ${k}.`;
  }
}

/** "Lucky Seven (skill)" */
export const itemLine = (x: CatalogItem): string => `${x.name} (${KIND_WORD[x.kind]})`;

/** The board state of every layout key. */
export function keyViews(d: KeyDraft, saved: KeyDraft, r: KeyRules, catalog: ItemCatalog, check: DraftCheck): Map<string, BoardKeyView> {
  const names = itemsById(catalog);
  const bad = new Set(check.errors.flatMap((p) => p.keys));
  const advice = new Set(check.advisories.flatMap((p) => p.keys));
  const changed = new Set(diffKeys(saved, d).flatMap((c) => (c.kind === "item" ? [c.code]
    : c.field === "hp_potion_pct" ? [] : [codeOf(String(c.from)), codeOf(String(c.to))])).filter((x): x is string => !!x));
  const out = new Map<string, BoardKeyView>();
  for (const k of KEYS) {
    const x = names.get(d.items[k.id] ?? "");
    const role = roleOf(k.id, d, r);
    const canPress = pressable(k.id, r);
    const itemText = x ? ` · in your game: ${x.name}` : "";
    let view: BoardKeyView;
    if (role === "reserved") {
      view = { visual: "reserved", cat: "reserved", conflict: bad.has(k.id), tip: "F12: the bot's emergency stop. Never assignable.", lock: true, assigned: false };
    } else if (role === "move" || role === "jump") {
      view = { visual: "fixed", cat: "movement", conflict: bad.has(k.id), lock: true, iconId: x?.icon ?? null, assigned: !!x,
        tip: `${k.name}: fixed, the bot ${role === "jump" ? "jumps" : "moves"} with this key${itemText}` };
    } else if (role === "attack" || role === "hp_potion") {
      view = { visual: "bot", cat: x ? ITEM_CAT[x.kind] : role === "attack" ? ITEM_CAT.function : ITEM_CAT.potion,
        conflict: bad.has(k.id), bot: true, iconId: x?.icon ?? null, assigned: true,
        tip: `${k.name}: the bot presses it ${role === "attack" ? "to attack" : "for HP potions"}${itemText}` };
    } else if (x) {
      view = { visual: "item", cat: ITEM_CAT[x.kind], conflict: bad.has(k.id), iconId: x.icon, assigned: true, dim: !canPress,
        tip: `${k.name}: ${x.name} · ${canPress ? "reference only, the bot does not press it" : "the bot never presses this key"}` };
    } else {
      view = { visual: "unassigned", cat: "unassigned", conflict: false, assigned: false, dim: !canPress,
        tip: `${k.name}: free${canPress ? "" : " · the bot never presses this key"}` };
    }
    if (advice.has(k.id)) view.advisory = true;
    if (changed.has(k.id)) view.changed = true;
    out.set(k.id, view);
  }
  return out;
}
