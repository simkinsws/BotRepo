/* CANDIDATE wire format of one complete save (spec revision 3.3, 5.3). PENDING the independent review of D-2; NOT wired
   to the bridge or to any Python code (preview only).

   Every save sends the COMPLETE key set in one `keys.save` command; a page -> Python command is at most 2000 characters
   (command_bridge.MAX_LEN; bridge/core.ts CMD_MAX_LEN), so the items travel as ONE JSON array over the layout table:
   - layout `ansi104.1`: the 103 key codes in wire order (F12 is not an entry);
   - entry i = an integer 0-9999 (no boolean, no float): 0 = no item, otherwise the catalog entry with that permanent
     index `n`;
   - worst case 733 characters for the whole command (spec 5.3, measured; the test rebuilds it).
   The page encodes with the layout table and the catalog it RECEIVES from Python (`keys.catalog`), never its own
   constants; if a received code is missing from its board (or a board key from the table), Save is disabled. A retired
   or unknown stored item is encoded as 0 (the page lists it in the unsaved diff first, characterKeys.unavailableItems).
   Decoding refuses a wrong length or type, an out-of-range, unknown or retired index, and another layout or catalog
   version. */
import { KEY_BY_ID, KEYS } from "./keyboardLayout";
import { type KeyDraft, RESERVED_CODE } from "./characterKeys";
import { type ItemCatalog, MAX_N, itemsById, itemsByN } from "./itemCatalog";

export const SAVE_CMD = "keys.save";

/** the layout table `keys.catalog` pushes: its version and the key codes in wire order */
export interface WireLayout { version: string; codes: readonly string[] }

/** what the page received from Python once per session (`keys.catalog`) */
export interface Received { layout: WireLayout; catalog: ItemCatalog }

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
