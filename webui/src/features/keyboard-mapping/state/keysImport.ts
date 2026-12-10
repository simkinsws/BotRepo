/* Import from the game: the review step (spec revision 3, 9.1 and 9.2). Pure functions over the scan results the bot
   sends (keys.scan, C-9; the preview's are mock); no picture is captured, read, written or sent anywhere here, and no
   recognition runs in the page.

   What never happens automatically (9.2): nothing is applied without review; a bot key is never set by a scan ("Use as"
   is never pre-selected and is offered only for items whose `suggests` is a role, never for a skill or a buff); an
   uncertain result is never named (Check: candidates, none ticked); F12 and the fixed keys are never changed (Not
   applied); "Apply to keys" changes the DRAFT only, and Cancel drops everything. */
import { KEY_BY_ID, KEYS } from "./keyboardLayout";
import { backendOf } from "./backendKeys";
import { type KeyDraft, type KeyRules, RESERVED_CODE, codeText, roleOf, withItem } from "./characterKeys";
import { type ItemCatalog, itemsById } from "./itemCatalog";

/** one scanned key cell (Level 2 suggestions: msbot/key_scan.py; identical icons are always "check", never "found") */
export type ScanCell =
  | { code: string; status: "found"; item: string }
  | { code: string; status: "check"; candidates: string[] }      // [] = an icon the catalog does not know
  | { code: string; status: "empty" };

export type RowStatus = "found" | "check" | "empty" | "not_applied";

export interface ImportRow {
  code: string;
  status: RowStatus;
  /** found: the suggested item; check: the user's choice (null until chosen); not applied: what the game shows */
  item: string | null;
  candidates: string[];
  /** apply this row (found: ticked when it changes the key; check: once chosen; empty: "Clear", never by default) */
  ticked: boolean;
  /** the draft's item on that key now */
  current: string | null;
  /** not applied: why */
  note?: string;
}

export interface RoleSuggestion {
  role: "attack" | "hp_potion";
  code: string;
  item: string;
  /** that key already has this role: nothing to use */
  already: boolean;
  use: boolean;
}

export interface ImportReview { rows: ImportRow[]; roles: RoleSuggestion[] }

export interface ImportCounts { found: number; check: number; notApplied: number; empty: number }

const ORDER: ReadonlyMap<string, number> = new Map(KEYS.map((k, i) => [k.id, i]));
const STATUS_ORDER: Record<RowStatus, number> = { found: 0, check: 1, not_applied: 2, empty: 3 };

/** The review for a scan: every cell once, F12 and the fixed keys "not applied", the bot keys found listed and not
    selected. */
export function buildReview(scan: readonly ScanCell[], d: KeyDraft, r: KeyRules, catalog: ItemCatalog): ImportReview {
  const names = itemsById(catalog);
  const rows: ImportRow[] = [];
  const roles: RoleSuggestion[] = [];
  for (const cell of scan) {
    if (!KEY_BY_ID.has(cell.code)) continue;
    const current = d.items[cell.code] ?? null;
    const role = roleOf(cell.code, d, r);
    const game = cell.status === "found" ? cell.item : null;
    if (cell.code === RESERVED_CODE || role === "move" || role === "jump") {
      const k = codeText(cell.code);
      const gameName = game ? names.get(game)?.name ?? game : null;
      const note = cell.code === RESERVED_CODE ? "F12 is the bot's emergency stop."
        : role === "jump" ? (gameName && game !== "jump" ? `The bot jumps with ${k}; the picture shows ${gameName} on it.` : `Fixed: the bot jumps with ${k}.`)
          : "Fixed: the bot moves with this key.";
      rows.push({ code: cell.code, status: "not_applied", item: game, candidates: [], ticked: false, current, note });
      continue;
    }
    if (cell.status === "found") {
      rows.push({ code: cell.code, status: "found", item: cell.item, candidates: [], ticked: cell.item !== current, current });
      const x = names.get(cell.item);
      const name = backendOf(cell.code);
      if (x && name && x.suggests === "attack" && r.allowedAttack.includes(name)) {
        roles.push({ role: "attack", code: cell.code, item: x.id, already: name === d.attack_key, use: false });
      }
      if (x && name && x.suggests === "hp_potion" && r.allowedHp.includes(name) && name !== d.attack_key) {
        roles.push({ role: "hp_potion", code: cell.code, item: x.id, already: name === d.hp_potion_key, use: false });
      }
    } else if (cell.status === "check") {
      rows.push({ code: cell.code, status: "check", item: null, candidates: [...cell.candidates], ticked: false, current });
    } else {
      rows.push({ code: cell.code, status: "empty", item: null, candidates: [], ticked: false, current });
    }
  }
  const at = (code: string) => ORDER.get(code) ?? 0;
  rows.sort((a, b) => STATUS_ORDER[a.status] - STATUS_ORDER[b.status] || at(a.code) - at(b.code));
  roles.sort((a, b) => (a.role === b.role ? 0 : a.role === "attack" ? -1 : 1) || at(a.code) - at(b.code));
  return { rows, roles };
}

export function countReview(v: ImportReview): ImportCounts {
  const n = (s: RowStatus) => v.rows.filter((x) => x.status === s).length;
  return { found: n("found"), check: n("check"), notApplied: n("not_applied"), empty: n("empty") };
}

/** "12 found · 3 to check · 2 not applied · 21 empty" */
export const countLine = (c: ImportCounts): string =>
  `${c.found} found · ${c.check} to check · ${c.notApplied} not applied · ${c.empty} empty`;

/** The rows the user sees: every found / check / not-applied row, and the empty keys that hold an item in the draft
    (the only empty keys "Apply" could change, and only when the user ticks "Clear"). */
export const visibleRows = (v: ImportReview): ImportRow[] => v.rows.filter((x) => x.status !== "empty" || x.current !== null);

export function tickRow(v: ImportReview, code: string, on: boolean): ImportReview {
  return { ...v, rows: v.rows.map((x) => (x.code === code && x.status !== "not_applied" && (x.status !== "check" || x.item) ? { ...x, ticked: on } : x)) };
}

/** choose an item for a row (Check, or correcting a Found row): the row is ticked */
export function chooseRow(v: ImportReview, code: string, item: string | null): ImportReview {
  return { ...v, rows: v.rows.map((x) => (x.code === code && (x.status === "found" || x.status === "check")
    ? { ...x, item, ticked: item !== null } : x)) };
}

export function setRoleUse(v: ImportReview, index: number, on: boolean): ImportReview {
  const target = v.roles[index];
  if (!target || target.already) return v;
  return { ...v, roles: v.roles.map((x, i) => (i === index ? { ...x, use: on }
    // one key per role: choosing one suggestion for a role unticks the others for that role
    : on && x.role === target.role ? { ...x, use: false } : x)) };
}

/** What "Apply to keys" does to the DRAFT: ticked found / chosen rows set their item, ticked empty rows clear theirs,
    a used suggestion sets that role's key. F12 and fixed keys are never touched. */
export function applyReview(d: KeyDraft, v: ImportReview): KeyDraft {
  let out = d;
  for (const x of v.rows) {
    if (!x.ticked || x.status === "not_applied" || x.code === RESERVED_CODE) continue;
    if (x.status === "empty") out = withItem(out, x.code, null);
    else if (x.item) out = withItem(out, x.code, x.item);
  }
  for (const s of v.roles) {
    if (!s.use || s.already) continue;
    const name = backendOf(s.code);
    if (!name) continue;
    out = s.role === "attack" ? { ...out, attack_key: name } : { ...out, hp_potion_key: name };
  }
  return out;
}

/** how many draft values Apply would change */
export const pendingApply = (d: KeyDraft, v: ImportReview): number => {
  const next = applyReview(d, v);
  let n = 0;
  for (const code of new Set([...Object.keys(d.items), ...Object.keys(next.items)])) if (d.items[code] !== next.items[code]) n++;
  if (next.attack_key !== d.attack_key) n++;
  if (next.hp_potion_key !== d.hp_potion_key) n++;
  return n;
};
