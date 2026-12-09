/* The wire format of the Keyboard Mapping commands (spec revision 3.3, 5.2 / 5.3; D-2 approved, C-1): the tables the page
   RECEIVES (`keys.catalog`, channel "keys_catalog") and the complete key set ONE `keys.save` sends. Pure functions; the
   bridge itself is called only by the screen that hosts the page (realBindings.ts gets it injected).

   Every save sends the COMPLETE key set in one `keys.save` command; a page -> Python command is at most 2000 characters
   (command_bridge.MAX_LEN; bridge/core.ts CMD_MAX_LEN), so the items travel as ONE JSON array over the layout table:
   - layout `ansi104.1`: the 103 key codes in wire order (F12 is not an entry);
   - entry i = an integer 0-9999 (no boolean, no float): 0 = no item, otherwise the catalog entry with that permanent
     index `n`;
   - worst case 733 characters for the whole command (spec 5.3, measured; the test rebuilds it).
   The page encodes with the layout table and the catalog it RECEIVES from Python (`keys.catalog`), never its own
   constants; if a received code is missing from its board (or a board key from the table), or the received backend
   name table differs from backendKeys.ts, Save is disabled ("This page is out of date"). A retired or unknown stored
   item is encoded as 0 (the page lists it in the unsaved diff first, characterKeys.unavailableItems).
   Decoding refuses a wrong length or type, an out-of-range, unknown or retired index, and another layout or catalog
   version. */
import { KEY_BY_ID, KEYS } from "./keyboardLayout";
import { type AttackLabelRule, type KeyDraft, RESERVED_CODE } from "./characterKeys";
import { backendTableProblems } from "./backendKeys";
import {
  type CatalogItem, type GameClient, type ItemCatalog, type ItemKind, type ItemSuggests, KIND_ORDER, MAX_N, catalogProblems, itemsById, itemsByN, validArt,
} from "./itemCatalog";

export const SAVE_CMD = "keys.save";
/** the commands that make Python push the tables and the stored set (5.2), and their channels */
export const CATALOG_CMD = "keys.catalog";
export const CATALOG_CHANNEL = "keys_catalog";
export const STATE_CMD = "keys.state";
export const STATE_CHANNEL = "keys_state";

/** the layout table `keys.catalog` pushes: its version and the key codes in wire order */
export interface WireLayout { version: string; codes: readonly string[] }

/** what the page received from Python once per session (`keys.catalog`) */
export interface Received {
  layout: WireLayout;
  catalog: ItemCatalog;
  /** Python's backend name -> layout code table, when it sent one (checked against backendKeys.ts) */
  codes?: Readonly<Record<string, string>>;
  /** the attack key's label rule (D-7 (c)), the one P0 applies */
  attackLabel: AttackLabelRule;
}

/** `keys.save` arguments, exactly these keys, in this order (5.3) */
export interface SaveArgs {
  target: "character";
  layout: string;
  catalog: string;
  /** the stored revision the draft started from (-1 only to replace an unreadable file) */
  base_rev: number;
  attack_key: string;
  hp_potion_key: string;
  hp_potion_pct: number;
  /** exactly one entry per layout code, in layout order: 0 = no item, else the catalog index `n` */
  items: number[];
}
export const SAVE_ARG_KEYS: readonly (keyof SaveArgs)[] =
  ["target", "layout", "catalog", "base_rev", "attack_key", "hp_potion_key", "hp_potion_pct", "items"];

export type Decoded<T> = { ok: true; value: T } | { ok: false; error: string };

/** The received layout against this page's board: every received code is a board key (not F12, no duplicate) and every
    board key except F12 is in the table. Empty = the page is current. */
export function layoutProblems(layout: WireLayout): string[] {
  const out: string[] = [];
  const seen = new Set<string>();
  for (const c of layout.codes) {
    if (c === RESERVED_CODE) out.push("F12 is in the layout table");
    else if (!KEY_BY_ID.has(c)) out.push(`${c} is not a key of this page's keyboard`);
    if (seen.has(c)) out.push(`${c} appears twice`);
    seen.add(c);
  }
  for (const k of KEYS) if (k.id !== RESERVED_CODE && !seen.has(k.id)) out.push(`${k.id} is missing from the layout table`);
  return out;
}

/** Everything that makes the received tables unusable for this page (empty = current): the layout table against the
    board, the backend name table (when sent) against backendKeys.ts, and the catalog's own consistency. Any entry
    disables Save ("This page is out of date"); nothing is guessed or repaired. */
export function receivedProblems(r: Received): string[] {
  return [...layoutProblems(r.layout), ...(r.codes ? backendTableProblems(r.codes) : []), ...catalogProblems(r.catalog)];
}

const KINDS: readonly string[] = KIND_ORDER;
const SUGGESTS: readonly (string | null)[] = [null, "attack", "hp_potion", "mp_potion"];
const CLIENTS: readonly string[] = ["cosmic", "classic"];
const isObj = (x: unknown): x is Record<string, unknown> => !!x && typeof x === "object" && !Array.isArray(x);
const isStrList = (x: unknown): x is string[] => Array.isArray(x) && x.every((c) => typeof c === "string");

function decodeItem(x: unknown, i: number): Decoded<CatalogItem> {
  const bad = (what: string): Decoded<CatalogItem> => ({ ok: false, error: `catalog entry ${i}: ${what}` });
  if (!isObj(x)) return bad("not an object");
  if (!isInt(x.n)) return bad("n is not a whole number");
  if (typeof x.id !== "string" || typeof x.name !== "string" || typeof x.icon !== "string") return bad("id, name or icon is not text");
  if (typeof x.kind !== "string" || !KINDS.includes(x.kind)) return bad(`unknown kind ${String(x.kind)}`);
  const suggests = x.suggests ?? null;
  if (!SUGGESTS.includes(suggests as string | null)) return bad(`unknown suggests ${String(x.suggests)}`);
  if (!isStrList(x.clients) || !x.clients.every((c) => CLIENTS.includes(c))) return bad("clients is not a list of game clients");
  if (x.retired !== undefined && typeof x.retired !== "boolean") return bad("retired is not true / false");
  if (x.confirmed !== undefined && typeof x.confirmed !== "boolean") return bad("confirmed is not true / false");
  // C-6: art that is not a PNG data URL is no art (the generic glyph); job / source are text or nothing
  const art = validArt(x.art);
  const text = (v: unknown) => (typeof v === "string" && v ? v : null);
  return { ok: true, value: { n: x.n, id: x.id, name: x.name, kind: x.kind as ItemKind, icon: x.icon, suggests: suggests as ItemSuggests,
    clients: x.clients as GameClient[], ...(x.retired ? { retired: true } : {}), ...(art ? { art } : {}),
    ...(text(x.job) ? { job: text(x.job) } : {}), ...(text(x.source) ? { source: text(x.source) } : {}),
    ...(x.confirmed === false ? { confirmed: false } : {}) } };
}

/** The `keys_catalog` push (msbot/ui/keys_commands.py keys_catalog): {layout {version, codes}, catalog {version,
    items}, attack_label {functions, kinds}, codes?, ...}. Fields the page does not use are ignored. A wrong SHAPE is an error (no page can be shown);
    a shape that decodes but does not fit this page is receivedProblems' job. */
export function decodeReceived(p: unknown): Decoded<Received> {
  if (!isObj(p)) return { ok: false, error: "the tables are not an object" };
  const lay = p.layout, cat = p.catalog;
  if (!isObj(lay) || typeof lay.version !== "string" || !isStrList(lay.codes)) return { ok: false, error: "the layout table is not {version, codes}" };
  if (!isObj(cat) || typeof cat.version !== "string" || !Array.isArray(cat.items)) return { ok: false, error: "the catalog is not {version, items}" };
  const items: CatalogItem[] = [];
  for (let i = 0; i < cat.items.length; i++) {
    const x = decodeItem(cat.items[i], i);
    if (!x.ok) return x;
    items.push(x.value);
  }
  const al = p.attack_label;
  if (!isObj(al) || !isStrList(al.functions) || !isStrList(al.kinds)) return { ok: false, error: "the attack-label rule is not {functions, kinds}" };
  let codes: Record<string, string> | undefined;
  if (p.codes !== undefined) {
    if (!isObj(p.codes) || !Object.values(p.codes).every((c) => typeof c === "string")) return { ok: false, error: "the key name table is not {name: code}" };
    codes = { ...(p.codes as Record<string, string>) };
  }
  return { ok: true, value: { layout: { version: lay.version, codes: [...lay.codes] }, catalog: { version: cat.version, items },
    attackLabel: { functions: [...al.functions], kinds: [...al.kinds] }, ...(codes ? { codes } : {}) } };
}

/** a whole number, not a boolean or a float (Python's `type(x) is int`) */
const isInt = (x: unknown): x is number => typeof x === "number" && Number.isInteger(x);

/** The item map as the wire array. Retired or unknown ids and codes not in the layout become 0 / are left out (the page
    shows them first); only an item on F12 is refused. */
export function encodeItems(items: Readonly<Record<string, string>>, r: Received): Decoded<number[]> {
  if (items[RESERVED_CODE]) return { ok: false, error: "F12 never has a label" };
  const ids = itemsById(r.catalog);
  const out: number[] = [];
  for (const code of r.layout.codes) {
    const x = ids.get(items[code] ?? "");
    out.push(x && !x.retired && isInt(x.n) && x.n >= 1 && x.n <= MAX_N ? x.n : 0);
  }
  return { ok: true, value: out };
}

export function decodeItems(a: unknown, r: Received): Decoded<Record<string, string>> {
  const len = r.layout.codes.length;
  if (!Array.isArray(a) || a.length !== len) return { ok: false, error: `items must be a list of exactly ${len} entries` };
  const byN = itemsByN(r.catalog);
  const items: Record<string, string> = {};
  for (let i = 0; i < len; i++) {
    const n: unknown = a[i];
    if (!isInt(n) || n < 0 || n > MAX_N) return { ok: false, error: `entry ${i} is not a whole number 0-${MAX_N}` };
    if (n === 0) continue;
    const x = byN.get(n);
    if (!x) return { ok: false, error: `index ${n} is not in catalog ${r.catalog.version}` };
    if (x.retired) return { ok: false, error: `index ${n} is retired in catalog ${r.catalog.version}` };
    items[r.layout.codes[i]] = x.id;
  }
  return { ok: true, value: items };
}

/** The complete key set as `keys.save` arguments. */
export function buildSaveArgs(d: KeyDraft, baseRev: number, r: Received): Decoded<SaveArgs> {
  const items = encodeItems(d.items, r);
  if (!items.ok) return items;
  return { ok: true, value: { target: "character", layout: r.layout.version, catalog: r.catalog.version, base_rev: baseRev,
    attack_key: d.attack_key, hp_potion_key: d.hp_potion_key, hp_potion_pct: d.hp_potion_pct, items: items.value } };
}

/** The other direction (what Python's P0 check does; also used by the preview's mock bot). */
export function parseSaveArgs(a: unknown, r: Received): Decoded<KeyDraft & { base_rev: number }> {
  if (!a || typeof a !== "object") return { ok: false, error: "the arguments are not an object" };
  const o = a as Record<string, unknown>;
  const keys = Object.keys(o);
  if (keys.length !== SAVE_ARG_KEYS.length || SAVE_ARG_KEYS.some((k) => !(k in o))) return { ok: false, error: "the arguments are not exactly the save fields" };
  if (o.target !== "character") return { ok: false, error: "the target is not the character" };
  if (o.layout !== r.layout.version) return { ok: false, error: `layout ${String(o.layout)} is not ${r.layout.version}` };
  if (o.catalog !== r.catalog.version) return { ok: false, error: `catalog ${String(o.catalog)} is not ${r.catalog.version}` };
  if (!isInt(o.base_rev) || o.base_rev < -1) return { ok: false, error: "base_rev is not a revision" };
  if (typeof o.attack_key !== "string" || typeof o.hp_potion_key !== "string") return { ok: false, error: "a key is not a name" };
  if (typeof o.hp_potion_pct !== "number" || !Number.isFinite(o.hp_potion_pct)) return { ok: false, error: "the HP level is not a number" };
  const items = decodeItems(o.items, r);
  if (!items.ok) return items;
  return { ok: true, value: { base_rev: o.base_rev, attack_key: o.attack_key, hp_potion_key: o.hp_potion_key,
    hp_potion_pct: o.hp_potion_pct, items: items.value } };
}

/** The command body the bridge measures: JSON.stringify({ id, cmd, args }). */
export const commandBody = (id: number, args: SaveArgs): string => JSON.stringify({ id, cmd: SAVE_CMD, args });
