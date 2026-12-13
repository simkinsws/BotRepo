/* The character key set (spec revision 3, 4.1; <data>/character/profiles/character/keys.json) and the page's pure
   rules over it. PREVIEW: nothing here reads or writes a file, calls the bridge or reaches the runtime.

   Two layers, kept apart (spec 3):
   - ROLES (`attack_key`, `hp_potion_key`, `hp_potion_pct`): the only values the bot uses. Backend key names.
   - ITEMS (`items`): the user's LABEL for each key (what they use it for in their game; never a verification of the
     game's binding), by layout key id (KeyboardEvent.code) -> catalog id. Labels
     only: the bot never presses a key because of an item, and an item never sets a role.
   The fixed keys (arrows, Alt), the reserved F12 and the MP potion are never stored here. The allowed role keys, the HP
   level bounds and what the bot uses now come from PAGE DATA (`keys.state`: KeyRules, RoleStatus), never constants. */
import { KEYS, KEY_BY_ID } from "./keyboardLayout";
import { backendOf, codeOf } from "./backendKeys";
import { type CatalogItem, type GameClient, type ItemCatalog, KIND_WORD, clientLabel, itemsById } from "./itemCatalog";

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
  /** 0.1.6 key scope P1 (display only): rev 0, how the page names where the keys come from (keys.state's
      first_from_text: "the settings of <map name> (<id>)"); absent or null: first_from is shown */
  first_from_text?: string | null;
  /** D-6 (a): the character was calibrated again after these keys were saved (4.3; keys.state sends true / false) */
  calibration_changed: boolean;
  /** when the current calibration was made (keys.state `calibrated_at`, seconds since 1970), or null when not known */
  calibrated_at: number | null;
  /** a page-only field of the file is malformed (4.1): `items` is empty here; the roles and `rev` are as stored and the
      next Save writes the items anew. Farming is unaffected. */
  items_unreadable?: boolean;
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
  /** the attack key's label rule (D-7 (c)) as received with `keys.catalog` */
  attackLabel: AttackLabelRule;
}

/** The attack key's label rule (owner decision D-7 (c)) as Python pushes it with `keys.catalog` ("attack_label";
    msbot/character_keys.py ATTACK_LABEL_FUNCTIONS / ATTACK_LABEL_KINDS, the rule P0 applies): a label is allowed on the
    attack key when it is none, a "function" entry whose id is listed, or an entry of a listed kind (an advisory). The
    page keeps no list of its own. */
export interface AttackLabelRule { functions: readonly string[]; kinds: readonly string[] }

/** page data: what the bot uses NOW (Farming switches, approvals; "no_input": switched on and approved, but this
    version sends no game input - review INV-55 m-2, the Dashboard's "On - not available in this version").
    0.1.6 key scope P1: the MP potion follows the Farming page's capability state (keys_commands._mp_status:
    "not_enabled" without the live MP capability, else the saved MP switch, then the HP potion's own state) */
export type MpRoleStatus = "on" | "off" | "hp_off" | "not_approved" | "no_input" | "not_enabled" | "no_hp_key" | "no_mp_key";
export const MP_ROLE_STATUS: readonly MpRoleStatus[] = ["on", "off", "hp_off", "not_approved", "no_input", "not_enabled", "no_hp_key", "no_mp_key"];
export interface RoleStatus {
  attack: "on" | "off" | "not_approved" | "no_input";
  hp_potion: "on" | "off" | "not_approved" | "no_input";
  mp_potion: MpRoleStatus;
}

/** A calibration time as Python's readiness text writes it (local "YYYY-MM-DD HH:MM", msbot/readiness.keys_advisory);
    null when it is not known. */
export function calibrationTime(t: number | null | undefined): string | null {
  if (typeof t !== "number" || !Number.isFinite(t)) return null;
  const d = new Date(t * 1000);
  if (Number.isNaN(d.getTime())) return null;
  const two = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())} ${two(d.getHours())}:${two(d.getMinutes())}`;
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

// ------------------------------------------------------------------------------------------------ unavailable items
/** A stored item the page cannot keep (spec 4.1, 7.4): an id the catalog marks retired or does not know ("item"), or a
    code that is not a key of this keyboard ("key"). Shown, listed in the unsaved diff, dropped by the next Save; never a
    reason to block it. (An item on F12 is not one of these: it stays an error.) */
export interface Unavailable { code: string; id: string; why: "item" | "key" }

export function unavailableItems(items: ItemMap, catalog: ItemCatalog): Unavailable[] {
  const names = itemsById(catalog);
  const out: Unavailable[] = [];
  for (const [code, id] of Object.entries(items)) {
    if (code === RESERVED_CODE) continue;
    if (!KEY_BY_ID.has(code)) out.push({ code, id, why: "key" });
    else if (!names.get(id) || names.get(id)!.retired) out.push({ code, id, why: "item" });
  }
  return out;
}

/** The draft as the next Save writes it: without its unavailable items (the same object when it has none). */
export function keptDraft(d: KeyDraft, catalog: ItemCatalog): KeyDraft {
  const gone = unavailableItems(d.items, catalog);
  if (!gone.length) return d;
  const items = { ...d.items };
  for (const g of gone) delete items[g.code];
  return { ...d, items };
}

/** "Double Stab" or the bare id when the catalog does not know it */
export const itemName = (id: string, catalog: ItemCatalog): string => itemsById(catalog).get(id)?.name ?? id;

/** "Attack key: L Ctrl → Z", "1: White Potion", "X: Dark Sight → none", "X: Double Stab (no longer available) → none" */
export function describeChange(c: Change, catalog: ItemCatalog): string {
  if (c.kind === "role") {
    if (c.field === "hp_potion_pct") return `HP potion level: ${c.from} % → ${c.to} %`;
    return `${ROLE_LABEL[c.field]}: ${keyText(String(c.from))} → ${keyText(String(c.to))}`;
  }
  const names = itemsById(catalog);
  const gone = (id: string) => !names.get(id) || !!names.get(id)!.retired;
  const name = (id: string | null) => (id ? `${names.get(id)?.name ?? id}${gone(id) ? " (no longer available)" : ""}` : "none");
  const where = KEY_BY_ID.has(c.code) ? codeText(c.code) : `${c.code} (not on this keyboard)`;
  return c.from ? `${where}: ${name(c.from)} → ${name(c.to)}` : `${where}: ${name(c.to)}`;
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
    worded from the game's side). The role rules use the allowed sets and bounds from page data. Items the catalog no
    longer offers or does not know, and codes not on this keyboard, are NOT errors (unavailableItems: the next Save
    drops them). */
export function checkDraft(d: KeyDraft, r: KeyRules, catalog: ItemCatalog): DraftCheck {
  const errors: Problem[] = [], advisories: Problem[] = [];
  const names = itemsById(catalog);
  const atk = codeOf(d.attack_key), hp = codeOf(d.hp_potion_key);
  if (d.items[RESERVED_CODE]) errors.push({ code: "reserved", keys: [RESERVED_CODE], text: "F12 is the bot's emergency stop: it never has a label." });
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
  // the user's LABEL on a key (what they say the key does in their game; never a verification of the game's binding).
  // Items that are no longer available are left out: the next Save drops them.
  const itemOn = (code: string | null): CatalogItem | undefined => {
    const x = code ? names.get(d.items[code] ?? "") : undefined;
    return x && !x.retired ? x : undefined;
  };
  // the attack key's label (owner decision D-7 (c)): Python's own rule as received (r.attackLabel, the rule P0 applies):
  // none, a listed function (Attack) or an item of a listed kind (a skill: an advisory); any other label blocks Save
  const onAttack = itemOn(atk);
  if (atk && onAttack) {
    const k = codeText(atk);
    const fn = onAttack.kind === "function" && r.attackLabel.functions.includes(onAttack.id);
    if (!fn && r.attackLabel.kinds.includes(onAttack.kind)) {
      advisories.push({ code: `attack-on-${onAttack.kind}`, keys: [atk], text: `You labelled ${k} as ${onAttack.name} (${KIND_WORD[onAttack.kind]}). `
        + `The bot presses ${k} in bursts as its basic attack. It does not manage skill cooldowns, MP or other skill behaviour.` });
    } else if (!fn) {
      const would = onAttack.kind === "potion" ? "drink one" : onAttack.kind === "buff" ? "cast it" : "use it";
      errors.push({ code: "attack-label", keys: [atk], text: `The attack key is labelled ${onAttack.name} (${KIND_WORD[onAttack.kind]}): each `
        + `attack press would ${would} instead of attacking. Label it Attack or a skill, or clear the label.` });
    }
  }
  const onHp = d.hp_potion_key && d.hp_potion_key !== d.attack_key ? itemOn(hp) : undefined;
  if (hp && onHp && onHp.suggests !== "hp_potion") {
    const k = codeText(hp);
    advisories.push({ code: "hp-on-other", keys: [hp],
      text: `You labelled ${k} as ${onHp.name}, not an HP potion. The bot presses ${k} when HP falls below ${d.hp_potion_pct} %.` });
  }
  const jump = codeOf(r.fixedJump);
  const onJump = itemOn(jump);
  if (jump && onJump && onJump.id !== "jump") {
    const k = codeText(jump);
    advisories.push({ code: "jump-key", keys: [jump], text: `You labelled ${k} as ${onJump.name}. The bot jumps with ${k}.` });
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
  /** C-6: the item's original game art (CatalogItem.art) and its name, for the key's icon */
  art?: string | null;
  artName?: string;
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

/** Review INV-55 m-2: the role is switched on and approved, but this version sends no game input. */
export const NO_INPUT_TEXT = "Not used now: not available in this version";

/** the MP potion's words where this build cannot use it - the Farming page's switch says the same (farming.tsx
    NOT_ENABLED, app_config.mp_text) */
export const MP_NOT_ENABLED_TEXT = "Not enabled in this build";

/** WHEN a role is used, from page data (spec 3: "pressed in bursts while Combat is On", "not used now: HP potions are
    Off (Farming)"; 0.1.6 key scope P1: the MP potion from its own status, "Not enabled in this build" by default). */
export function whenUsed(role: "attack" | "hp_potion" | "mp_potion", s: RoleStatus): { used: boolean; text: string } {
  if (role === "attack") {
    return s.attack === "on" ? { used: true, text: "Pressed in bursts while Combat is On" }
      : s.attack === "off" ? { used: false, text: "Not used now: Combat is Off (Farming)" }
        : s.attack === "no_input" ? { used: false, text: NO_INPUT_TEXT }
          : { used: false, text: "Not used now: combat is not approved" };
  }
  if (role === "hp_potion") {
    return s.hp_potion === "on" ? { used: true, text: "Used while HP potions are On" }
      : s.hp_potion === "off" ? { used: false, text: "Not used now: HP potions are Off (Farming)" }
        : s.hp_potion === "no_input" ? { used: false, text: NO_INPUT_TEXT }
          : { used: false, text: "Not used now: HP potions are not approved" };
  }
  switch (s.mp_potion) {
    case "on": return { used: true, text: "Used while MP potions and HP potions are On" };
    case "off": return { used: false, text: "Not used now: MP potions are Off (Farming)" };
    case "hp_off": return { used: false, text: "Not used now: HP potions are Off (Farming)" };
    case "not_approved": return { used: false, text: "Not used now: HP potions are not approved" };
    case "no_input": return { used: false, text: NO_INPUT_TEXT };
    // round 4 MINOR-2: the run's own conditions (keys_commands._mp_status): an HP potion key, ONE MP potion key
    case "no_hp_key": return { used: false, text: "Not used now: no HP potion key" };
    case "no_mp_key": return { used: false, text: "Not used now: put your MP potion on one key" };
    default: return { used: false, text: MP_NOT_ENABLED_TEXT };
  }
}

/** What the bot does with one key, in words (the Selected key card). Never claims an item or a skill is used. */
export function botUseText(code: string, d: KeyDraft, r: KeyRules, s: RoleStatus, catalog: ItemCatalog, when = true): string {
  const k = codeText(code);
  const x = itemsById(catalog).get(d.items[code] ?? "");
  // `when` false: without the "while ... is On" / "Not used now" part, for a place that shows it beside (the role card)
  const used = (role: "attack" | "hp_potion") => (when ? ` ${whenUsed(role, s).text}.` : "");
  switch (roleOf(code, d, r)) {
    case "reserved": return "Emergency stop; never assignable. F12 never has a label.";
    case "move": return "Fixed in this version: the bot moves with this key.";
    case "jump": return `Fixed in this version: the bot jumps with ${k}.`;
    case "attack": return `The bot presses ${k} in bursts to attack. What ${k} does is set in your game.${used("attack")}`;
    case "hp_potion": return `The bot presses ${k} once when HP falls below ${d.hp_potion_pct} %.${used("hp_potion")}`;
    default:
      if (!pressable(code, r)) return "The bot never presses this key.";
      return x ? `Reference only: the bot does not press ${k}.` : `The bot does not press ${k}.`;
  }
}

/** "Lucky Seven (skill)" */
export const itemLine = (x: CatalogItem): string => `${x.name} (${KIND_WORD[x.kind]})`;

/** The icon id of an item that is no longer available (a neutral glyph, components/icons.tsx). */
export const UNAVAILABLE_ICON = "no-longer-available";

/** The board state of every layout key. A key whose item is no longer available shows a neutral icon and is marked
    changed (the next Save drops it); an item of the other client carries its "(Classic)" / "(Cosmic)" label. */
export function keyViews(d: KeyDraft, saved: KeyDraft, r: KeyRules, catalog: ItemCatalog, check: DraftCheck,
  client: GameClient = "cosmic"): Map<string, BoardKeyView> {
  const names = itemsById(catalog);
  const bad = new Set(check.errors.flatMap((p) => p.keys));
  const advice = new Set(check.advisories.flatMap((p) => p.keys));
  const gone = new Set(unavailableItems(d.items, catalog).map((g) => g.code));
  const changed = new Set(diffKeys(saved, keptDraft(d, catalog)).flatMap((c) => (c.kind === "item" ? [c.code]
    : c.field === "hp_potion_pct" ? [] : [codeOf(String(c.from)), codeOf(String(c.to))])).filter((x): x is string => !!x));
  const out = new Map<string, BoardKeyView>();
  for (const k of KEYS) {
    const id = d.items[k.id];
    const x = id && !gone.has(k.id) ? names.get(id) : undefined;
    const role = roleOf(k.id, d, r);
    const canPress = pressable(k.id, r);
    const label = x ? clientLabel(x, client) : null;
    const itemText = x ? ` · your label: ${x.name}${label ? ` ${label}` : ""}` : "";
    let view: BoardKeyView;
    if (id && gone.has(k.id) && role !== "reserved") {
      // the stored item is no longer available: a neutral icon, whatever the key's role (the role marks stay)
      const isRole = role === "attack" || role === "hp_potion";
      view = { visual: isRole ? "bot" : "item", cat: "unavailable", conflict: bad.has(k.id), iconId: UNAVAILABLE_ICON, assigned: true,
        bot: isRole, lock: role === "move" || role === "jump", dim: !canPress && !isRole,
        tip: `${k.name}: your label ${itemName(id, catalog)} is no longer available · the next Save drops it` };
    } else if (role === "reserved") {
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
        tip: `${k.name}: your label ${x.name}${label ? ` ${label}` : ""} · ${canPress ? "reference only, the bot does not press it" : "the bot never presses this key"}` };
    } else {
      view = { visual: "unassigned", cat: "unassigned", conflict: false, assigned: false, dim: !canPress,
        tip: `${k.name}: free${canPress ? "" : " · the bot never presses this key"}` };
    }
    if (x?.art && view.iconId === x.icon) { view.art = x.art; view.artName = x.name; }      // C-6: the item's own icon
    if (advice.has(k.id)) view.advisory = true;
    if (changed.has(k.id)) view.changed = true;
    out.set(k.id, view);
  }
  return out;
}
