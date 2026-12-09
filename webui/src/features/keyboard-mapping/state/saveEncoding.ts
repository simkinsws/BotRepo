/* CANDIDATE complete-keyboard save encoding. PENDING spec revision 3 and the independent review (D-2); NOT wired to the
   bridge or to any Python code.

   Why: one Save must send the COMPLETE keyboard in one command, and a page -> Python command is at most 2000 characters
   (command_bridge.MAX_LEN; bridge/core.ts CMD_MAX_LEN, measured on JSON.stringify({id, cmd, args})). Item ids by key
   name would need about 4,500 characters for a full keyboard. So the items travel as a POSITIONAL string over a
   versioned layout: two base-36 characters per layout key, in the layout's fixed key order, each the catalog position
   + 1 ("00" = no item). The size is fixed (2 x 104 = 208 characters) whatever the keyboard holds, and a catalog of up
   to 1,295 entries fits. The roles travel as backend names, as FarmConfig stores them.

   Both sides must agree on the layout id and the catalog version: a decode refuses either mismatch, an unknown catalog
   position and an item on F12. The catalog is append-only within one version, so positions never move. */
import { KEYS } from "./keyboardLayout";
import { type CharacterKeySet, type CharacterRef, type KeyDraft, KEYS_SCHEMA, RESERVED_CODE } from "./characterKeys";
import { type ItemCatalog, placeable } from "./itemCatalog";

export const LAYOUT_ID = "ansi104-1";
export const SAVE_CMD = "keys.save";
export const CELL = 2;
export const RADIX = 36;
export const MAX_CATALOG = RADIX ** CELL - 1;          // 1,295 entries
export const ITEMS_LEN = KEYS.length * CELL;           // 208 characters

export interface SaveArgs {
  target: "character";
  /** the character the page edits (its calibration fingerprint) */
  character: string;
  /** the revision the draft started from (the backend refuses another: "changed elsewhere") */
  base_rev: number;
  layout: string;
  catalog: string;
  attack_key: string;
  hp_potion_key: string;
  hp_potion_pct: number;
  items: string;
}

export type Decoded<T> = { ok: true; value: T } | { ok: false; error: string };

export function encodeItems(items: Readonly<Record<string, string>>, catalog: ItemCatalog): Decoded<string> {
  if (catalog.items.length > MAX_CATALOG) return { ok: false, error: `the catalog has more than ${MAX_CATALOG} entries` };
  const pos = new Map(catalog.items.map((x, i) => [x.id, i + 1]));
  const known = new Set(KEYS.map((k) => k.id));
  for (const code of Object.keys(items)) if (!known.has(code)) return { ok: false, error: `${code} is not a layout key` };
  let out = "";
  for (const k of KEYS) {
    const id = items[k.id];
    if (!id) { out += "0".repeat(CELL); continue; }
    if (k.id === RESERVED_CODE) return { ok: false, error: "F12 never holds an item" };
    const n = pos.get(id);
    if (!n) return { ok: false, error: `${id} is not in catalog ${catalog.version}` };
    if (!placeable(catalog.items[n - 1])) return { ok: false, error: `${id} cannot be placed on a key` };
    out += n.toString(RADIX).padStart(CELL, "0");
  }
  return { ok: true, value: out };
}

export function decodeItems(s: string, catalog: ItemCatalog): Decoded<Record<string, string>> {
  if (typeof s !== "string" || s.length !== ITEMS_LEN || !/^[0-9a-z]*$/.test(s)) return { ok: false, error: `items must be ${ITEMS_LEN} base-36 characters` };
  const items: Record<string, string> = {};
  for (let i = 0; i < KEYS.length; i++) {
    const n = parseInt(s.slice(i * CELL, i * CELL + CELL), RADIX);
    if (n === 0) continue;
    if (KEYS[i].id === RESERVED_CODE) return { ok: false, error: "F12 never holds an item" };
    const x = catalog.items[n - 1];
    if (!x) return { ok: false, error: `catalog position ${n} is not in catalog ${catalog.version}` };
    if (!placeable(x)) return { ok: false, error: `${x.id} cannot be placed on a key` };
    items[KEYS[i].id] = x.id;
  }
  return { ok: true, value: items };
}

/** The complete keyboard as keys.save arguments. */
export function buildSaveArgs(d: KeyDraft, ctx: { character: CharacterRef; baseRev: number; catalog: ItemCatalog }): Decoded<SaveArgs> {
  const items = encodeItems(d.items, ctx.catalog);
  if (!items.ok) return items;
  return { ok: true, value: { target: "character", character: ctx.character.fp, base_rev: ctx.baseRev, layout: LAYOUT_ID,
    catalog: ctx.catalog.version, attack_key: d.attack_key, hp_potion_key: d.hp_potion_key, hp_potion_pct: d.hp_potion_pct,
    items: items.value } };
}

/** The other direction (what the backend would do, and the reply echo read by the page). */
export function parseSaveArgs(a: SaveArgs, catalog: ItemCatalog): Decoded<KeyDraft> {
  if (a.layout !== LAYOUT_ID) return { ok: false, error: `layout ${a.layout} is not ${LAYOUT_ID}` };
  if (a.catalog !== catalog.version) return { ok: false, error: `catalog ${a.catalog} is not ${catalog.version}` };
  const items = decodeItems(a.items, catalog);
  if (!items.ok) return items;
  return { ok: true, value: { attack_key: a.attack_key, hp_potion_key: a.hp_potion_key, hp_potion_pct: a.hp_potion_pct, items: items.value } };
}

/** The command line body the bridge measures: JSON.stringify({ id, cmd, args }). */
export const commandBody = (id: number, args: SaveArgs): string => JSON.stringify({ id, cmd: SAVE_CMD, args });

/** A reply echo (candidate): the saved values in the same encoding, plus the new revision and the character. */
export interface SaveEcho extends Omit<SaveArgs, "base_rev" | "target"> { rev: number; label: string }

export function echoOf(set: CharacterKeySet, catalog: ItemCatalog): Decoded<SaveEcho> {
  const items = encodeItems(set.items, catalog);
  if (!items.ok) return items;
  return { ok: true, value: { character: set.character.fp, label: set.character.label, rev: set.rev, layout: LAYOUT_ID,
    catalog: catalog.version, attack_key: set.attack_key, hp_potion_key: set.hp_potion_key, hp_potion_pct: set.hp_potion_pct,
    items: items.value } };
}

export function setOfEcho(e: SaveEcho, catalog: ItemCatalog): Decoded<CharacterKeySet> {
  const d = parseSaveArgs({ ...e, target: "character", base_rev: 0 }, catalog);
  if (!d.ok) return d;
  return { ok: true, value: { ...d.value, schema: KEYS_SCHEMA, rev: e.rev, saved_at: null, first_from: null,
    character: { fp: e.character, label: e.label } } };
}
