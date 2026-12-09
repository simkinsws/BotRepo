/* CANDIDATE wire format of one complete save (spec revision 3, 5.3). PENDING the independent review of D-2; NOT wired to
   the bridge or to any Python code (preview only).

   Every save sends the COMPLETE key set in one `keys.save` command; a page -> Python command is at most 2000 characters
   (command_bridge.MAX_LEN; bridge/core.ts CMD_MAX_LEN), so the items travel as ONE string over the layout table:
   - layout `ansi104.1`: the 103 key codes in wire order (F12 is not a cell);
   - cell i = two base-36 digits [0-9a-z]; `00` = no item, otherwise the catalog entry with that permanent index `n`;
   - 103 x 2 = 206 characters, whatever the keyboard holds.
   The page encodes with the layout table and the catalog it RECEIVES from Python (`keys.catalog`), never its own
   constants; if a received code is missing from its board (or a board key from the table), Save is disabled. Decoding
   refuses a wrong length or alphabet, an unknown or retired index, and another layout or catalog version. */
import { KEY_BY_ID, KEYS } from "./keyboardLayout";
import { type KeyDraft, RESERVED_CODE } from "./characterKeys";
import { type ItemCatalog, MAX_N, itemsById, itemsByN } from "./itemCatalog";

export const SAVE_CMD = "keys.save";
export const CELL = 2;
export const RADIX = 36;
export const EMPTY_CELL = "00";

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
  items: string;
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

export const itemsLength = (layout: WireLayout): number => layout.codes.length * CELL;

export function encodeItems(items: Readonly<Record<string, string>>, r: Received): Decoded<string> {
  const ids = itemsById(r.catalog);
  const cells = new Set(r.layout.codes);
  for (const code of Object.keys(items)) {
    if (code === RESERVED_CODE) return { ok: false, error: "F12 never holds an item" };
    if (!cells.has(code)) return { ok: false, error: `${code} is not in layout ${r.layout.version}` };
  }
  let out = "";
  for (const code of r.layout.codes) {
    const id = items[code];
    if (!id) { out += EMPTY_CELL; continue; }
    const x = ids.get(id);
    if (!x) return { ok: false, error: `${id} is not in catalog ${r.catalog.version}` };
    if (x.retired) return { ok: false, error: `${id} is retired in catalog ${r.catalog.version}` };
    if (!Number.isInteger(x.n) || x.n < 1 || x.n > MAX_N) return { ok: false, error: `${id} has no valid index` };
    out += x.n.toString(RADIX).padStart(CELL, "0");
  }
  return { ok: true, value: out };
}

export function decodeItems(s: string, r: Received): Decoded<Record<string, string>> {
  const len = itemsLength(r.layout);
  if (typeof s !== "string" || s.length !== len) return { ok: false, error: `items must be exactly ${len} characters` };
  if (!/^[0-9a-z]*$/.test(s)) return { ok: false, error: "items may contain only 0-9 and a-z" };
  const byN = itemsByN(r.catalog);
  const items: Record<string, string> = {};
  for (let i = 0; i < r.layout.codes.length; i++) {
    const cell = s.slice(i * CELL, i * CELL + CELL);
    if (cell === EMPTY_CELL) continue;
    const n = parseInt(cell, RADIX);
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
  if (!Number.isInteger(o.base_rev) || (o.base_rev as number) < -1) return { ok: false, error: "base_rev is not a revision" };
  if (typeof o.attack_key !== "string" || typeof o.hp_potion_key !== "string") return { ok: false, error: "a key is not a name" };
  if (typeof o.hp_potion_pct !== "number" || !Number.isFinite(o.hp_potion_pct)) return { ok: false, error: "the HP level is not a number" };
  const items = decodeItems(o.items as string, r);
  if (!items.ok) return items;
  return { ok: true, value: { base_rev: o.base_rev as number, attack_key: o.attack_key, hp_potion_key: o.hp_potion_key,
    hp_potion_pct: o.hp_potion_pct, items: items.value } };
}

/** The command body the bridge measures: JSON.stringify({ id, cmd, args }). */
export const commandBody = (id: number, args: SaveArgs): string => JSON.stringify({ id, cmd: SAVE_CMD, args });
