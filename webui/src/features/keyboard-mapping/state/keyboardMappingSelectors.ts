/* Values derived from the single draft (spec 12): key colours, hotbar contents, per-category lists. Nothing derived is
   stored in state. */
import type { KeyboardBindingDraft, KeyboardCategory } from "../keyboardMapping.types";
import { CATEGORIES } from "./actionCatalog";
import { HOTBAR_KEYS, KEYS, RESERVED_KEYS, displayKey } from "./keyboardLayout";
import { conflictKeys } from "./keyboardMappingValidation";

export type KeyVisual = KeyboardCategory | "unassigned" | "reserved";

export interface KeyState {
  visual: KeyVisual;
  conflict: boolean;
  /** the bindings on this key (two or more = conflict) */
  bindings: KeyboardBindingDraft[];
  /** tooltip text: the full action name(s) or the reserved reason */
  tip: string;
}

/** The visual state of every layout key for one binding list. */
export function keyStates(bindings: readonly KeyboardBindingDraft[]): Map<string, KeyState> {
  const shared = conflictKeys(bindings);
  const on = new Map<string, KeyboardBindingDraft[]>();
  for (const b of bindings) if (b.keyCode) on.set(b.keyCode, [...(on.get(b.keyCode) ?? []), b]);
  const out = new Map<string, KeyState>();
  for (const k of KEYS) {
    const list = on.get(k.id) ?? [];
    const reserved = RESERVED_KEYS[k.id];
    if (reserved) { out.set(k.id, { visual: "reserved", conflict: list.length > 0, bindings: list, tip: reserved }); continue; }
    if (!list.length) { out.set(k.id, { visual: "unassigned", conflict: false, bindings: [], tip: `${k.name}: unassigned` }); continue; }
    const conflict = shared.has(k.id);
    out.set(k.id, { visual: list[0].category, conflict, bindings: list,
      tip: conflict ? `${k.name}: conflict — ${list.map((b) => b.label).join(" and ")}` : `${k.name}: ${list[0].label}` });
  }
  return out;
}

export interface HotbarSlot { keyCode: string; label: string; bindings: KeyboardBindingDraft[]; conflict: boolean }

/** The hotbar preview: what the draft assigns to keys 1..9, 0. A slot never proves a key; it shows the key's binding. */
export function hotbarSlots(bindings: readonly KeyboardBindingDraft[]): HotbarSlot[] {
  const shared = conflictKeys(bindings);
  return HOTBAR_KEYS.map((keyCode) => ({ keyCode, label: displayKey(keyCode) ?? keyCode,
    bindings: bindings.filter((b) => b.keyCode === keyCode), conflict: shared.has(keyCode) }));
}

export function byCategory(bindings: readonly KeyboardBindingDraft[]): { id: KeyboardCategory; bindings: KeyboardBindingDraft[] }[] {
  return CATEGORIES.map((c) => ({ id: c.id, bindings: bindings.filter((b) => b.category === c.id) }));
}

/** Per-category assigned counts (the Profiles summary cards). */
export function assignedPerCategory(bindings: readonly KeyboardBindingDraft[]): Record<KeyboardCategory, number> {
  const out = { movement: 0, combat: 0, potions: 0, skills: 0, "app-control": 0 } as Record<KeyboardCategory, number>;
  for (const b of bindings) if (b.keyCode && b.supported && b.editable) out[b.category]++;
  return out;
}

/** Search for the Actions & Bindings list: action name, key label, category and action id. */
export function matchesSearch(b: KeyboardBindingDraft, q: string): boolean {
  const s = q.trim().toLocaleLowerCase();
  if (!s) return true;
  const cat = CATEGORIES.find((c) => c.id === b.category)?.title ?? "";
  return [b.label, b.displayKey ?? "", b.keyCode ?? "", cat, b.actionId].some((t) => t.toLocaleLowerCase().includes(s));
}
