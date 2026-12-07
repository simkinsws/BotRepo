/* Binding rules, derived counts, profile-name rules, profile JSON import / export and the import-suggestion rules.
   Pure functions over the isolated mock model; every count and status shown in the UI comes from here (never a fixed
   number). */
import type { DetectedItem, KeyboardBindingDraft, KeyboardProfileDraft, Suggestion, SuggestionState } from "../keyboardMapping.types";
import { ACTION_BY_ID, REQUIRED_ACTIONS } from "./actionCatalog";
import { KEY_BY_ID, RESERVED_KEYS, displayKey, isReserved } from "./keyboardLayout";

/* ---------------------------------------------------------------- conflicts and counts */

export interface Conflict { keyCode: string; actionIds: string[] }

/** Keys used by more than one action. Unassigned bindings never conflict. */
export function findConflicts(bindings: readonly KeyboardBindingDraft[]): Conflict[] {
  const byKey = new Map<string, string[]>();
  for (const b of bindings) {
    if (!b.keyCode) continue;
    const list = byKey.get(b.keyCode) ?? [];
    list.push(b.actionId);
    byKey.set(b.keyCode, list);
  }
  return [...byKey].filter(([, ids]) => ids.length > 1).map(([keyCode, actionIds]) => ({ keyCode, actionIds }));
}

export const conflictKeys = (bindings: readonly KeyboardBindingDraft[]): Set<string> =>
  new Set(findConflicts(bindings).map((c) => c.keyCode));

export interface Counts { assigned: number; unassigned: number; conflicts: number; total: number }

/** Derived summary counts: assigned / unassigned over the editable, supported bindings; conflicts = keys shared by
    two or more actions. */
export function countBindings(bindings: readonly KeyboardBindingDraft[]): Counts {
  const editable = bindings.filter((b) => b.supported && b.editable);
  const assigned = editable.filter((b) => b.keyCode).length;
  return { assigned, unassigned: editable.length - assigned, conflicts: findConflicts(bindings).length, total: editable.length };
}

export function bindingStatus(b: KeyboardBindingDraft, conflicts: ReadonlySet<string>): "assigned" | "unassigned" |
  "conflict" | "reserved" | "unsupported" {
  if (!b.supported || !b.editable) return "unsupported";
  if (!b.keyCode) return "unassigned";
  if (isReserved(b.keyCode)) return "reserved";
  return conflicts.has(b.keyCode) ? "conflict" : "assigned";
}

/* ---------------------------------------------------------------- binding edits */

export type AssignResult = { ok: true } | { ok: false; reason: string };

/** Whether `keyCode` may be given to `actionId` in `profile` (null clears). Reserved keys, unknown keys, read-only
    profiles and non-editable or unsupported actions are refused. A conflict is allowed in the draft (it is shown and
    blocks saving), so the user can resolve it in either order. */
export function canAssign(profile: KeyboardProfileDraft, actionId: string, keyCode: string | null): AssignResult {
  if (profile.readOnly) return { ok: false, reason: "This profile is read-only. Duplicate it to make changes." };
  const b = profile.bindings.find((x) => x.actionId === actionId);
  if (!b) return { ok: false, reason: "Unknown action." };
  if (!b.supported || !b.editable) return { ok: false, reason: `${b.label} cannot be edited in this prototype.` };
  if (keyCode === null) return { ok: true };
  if (isReserved(keyCode)) return { ok: false, reason: RESERVED_KEYS[keyCode] };
  if (!KEY_BY_ID.has(keyCode)) return { ok: false, reason: "That key is not part of the standard 104-key layout." };
  return { ok: true };
}

export function withKey(bindings: readonly KeyboardBindingDraft[], actionId: string, keyCode: string | null):
  KeyboardBindingDraft[] {
  return bindings.map((b) => (b.actionId === actionId ? { ...b, keyCode, displayKey: displayKey(keyCode) } : b));
}

/** The other actions that already use `keyCode` (for the rebind dialog's warning). */
export function usersOf(bindings: readonly KeyboardBindingDraft[], keyCode: string, except?: string): KeyboardBindingDraft[] {
  return bindings.filter((b) => b.keyCode === keyCode && b.actionId !== except);
}

/* ---------------------------------------------------------------- unsaved changes */

const keyMap = (p: KeyboardProfileDraft): Map<string, string | null> => new Map(p.bindings.map((b) => [b.actionId, b.keyCode]));

/** True when the draft differs from the saved profile in name, description, tags or any binding. */
export function isDirty(draft: KeyboardProfileDraft | null, saved: KeyboardProfileDraft | null | undefined): boolean {
  if (!draft || !saved) return false;
  if (draft.name !== saved.name || draft.description !== saved.description) return true;
  if (draft.tags.length !== saved.tags.length || draft.tags.some((t, i) => t !== saved.tags[i])) return true;
  const a = keyMap(draft), b = keyMap(saved);
  if (a.size !== b.size) return true;
  for (const [id, key] of a) if (!b.has(id) || b.get(id) !== key) return true;
  return false;
}

/** The action ids whose key differs between two binding lists (for "changed" highlights and apply summaries). */
export function changedActions(before: readonly KeyboardBindingDraft[], after: readonly KeyboardBindingDraft[]): string[] {
  const b = new Map(before.map((x) => [x.actionId, x.keyCode]));
  return after.filter((x) => b.get(x.actionId) !== x.keyCode).map((x) => x.actionId);
}

/* ---------------------------------------------------------------- profile names and validation */

export const NAME_MAX = 60;
export const DESCRIPTION_MAX = 200;
export const TAG_MAX = 24;
export const TAGS_MAX = 8;

/** Profile-name rule: trimmed, required, at most 60 characters, no control characters, unique among the other
    profiles (case-insensitive). Returns an error text or null. */
export function profileNameError(name: string, profiles: readonly { id: string; name: string }[], selfId?: string | null):
  string | null {
  const t = name.trim();
  if (!t) return "A profile name is required.";
  if (t.length > NAME_MAX) return `Use at most ${NAME_MAX} characters.`;
  if (/[\u0000-\u001f\u007f]/.test(t)) return "The name contains control characters.";
  const lower = t.toLocaleLowerCase();
  if (profiles.some((p) => p.id !== selfId && p.name.trim().toLocaleLowerCase() === lower)) {
    return "Another profile already uses this name.";
  }
  return null;
}

export const descriptionError = (d: string): string | null =>
  d.length > DESCRIPTION_MAX ? `Use at most ${DESCRIPTION_MAX} characters.` : null;

/** "<name> — Copy", made unique with a number and kept within the name limit. */
export function copyName(name: string, profiles: readonly { id: string; name: string }[]): string {
  const base = name.trim().slice(0, NAME_MAX - 12);
  for (let i = 1; i < 1000; i++) {
    const n = i === 1 ? `${base} — Copy` : `${base} — Copy ${i}`;
    if (!profileNameError(n, profiles)) return n;
  }
  return `${base} — Copy`;
}

export interface Validation {
  valid: boolean;
  conflicts: Conflict[];
  missingRequired: string[];
  unsupported: string[];
  reserved: string[];
  nameError: string | null;
  descriptionError: string | null;
}

/** The configuration's validity (spec 9.6): calculated, never fixed. */
export function validateProfile(p: KeyboardProfileDraft, profiles: readonly KeyboardProfileDraft[]): Validation {
  const conflicts = findConflicts(p.bindings);
  const byId = new Map(p.bindings.map((b) => [b.actionId, b]));
  const missingRequired = REQUIRED_ACTIONS.filter((id) => !byId.get(id)?.keyCode);
  const unsupported = p.bindings.filter((b) => !b.supported || !ACTION_BY_ID.has(b.actionId)).map((b) => b.actionId);
  const reserved = p.bindings.filter((b) => isReserved(b.keyCode)).map((b) => b.actionId);
  const nameError = profileNameError(p.name, profiles, p.id);
  const dError = descriptionError(p.description);
  return { valid: !conflicts.length && !missingRequired.length && !unsupported.length && !reserved.length && !nameError && !dError,
    conflicts, missingRequired, unsupported, reserved, nameError, descriptionError: dError };
}

export type SaveCheck = { ok: true } | { ok: false; reason: string };

/** Save Changes availability (spec 7.2): changes exist, the profile is writable and the configuration is valid. */
export function saveCheck(draft: KeyboardProfileDraft | null, saved: KeyboardProfileDraft | undefined,
  profiles: readonly KeyboardProfileDraft[]): SaveCheck {
  if (!draft || !saved) return { ok: false, reason: "No profile is selected." };
  if (saved.readOnly) return { ok: false, reason: "This profile is read-only. Duplicate it to save changes." };
  if (!isDirty(draft, saved)) return { ok: false, reason: "There are no changes to save." };
  const v = validateProfile(draft, profiles);
  if (v.conflicts.length) return { ok: false, reason: "Resolve the binding conflicts before saving." };
  if (v.nameError) return { ok: false, reason: `Profile name: ${v.nameError}` };
  if (v.descriptionError) return { ok: false, reason: `Description: ${v.descriptionError}` };
  if (v.missingRequired.length) {
    return { ok: false, reason: `Assign the required actions first: ${v.missingRequired.map(label).join(", ")}.` };
  }
  if (v.unsupported.length || v.reserved.length) return { ok: false, reason: "The draft contains entries that cannot be saved." };
  return { ok: true };
}

const label = (actionId: string): string => ACTION_BY_ID.get(actionId)?.label ?? actionId;

/* ---------------------------------------------------------------- profile JSON */

export const PROFILE_FORMAT = "ms-farm-bot.keyboard-profile";
export const PROFILE_SCHEMA_VERSION = 1;
export const PROFILE_JSON_MAX_BYTES = 64 * 1024;

/** The export text: only the isolated configuration draft (name, description, tags, action -> key). No account data,
    tokens, paths, logs or images exist in this model, and none are added. */
export function exportProfileJson(p: KeyboardProfileDraft): string {
  return JSON.stringify({
    format: PROFILE_FORMAT,
    schemaVersion: PROFILE_SCHEMA_VERSION,
    profile: {
      name: p.name.trim(), description: p.description, tags: [...p.tags],
      bindings: p.bindings.filter((b) => b.supported && b.editable).map((b) => ({ action: b.actionId, key: b.keyCode })),
    },
  }, null, 2);
}

export interface ImportedProfile {
  name: string;
  description: string;
  tags: string[];
  keys: Record<string, string | null>;
  /** keys shared by two or more actions: shown in the review, saving stays blocked until resolved */
  conflicts: Conflict[];
}

export type ImportResult = { ok: true; profile: ImportedProfile } | { ok: false; error: string };

const isObj = (x: unknown): x is Record<string, unknown> => typeof x === "object" && x !== null && !Array.isArray(x);
const byteLength = (s: string): number => new TextEncoder().encode(s).length;

/** Validates a profile JSON text (spec 9.5): size, JSON syntax, format id, schema version, structure, field types,
    supported action ids, duplicate entries, layout key ids and reserved keys. Strings are only ever used as data. */
export function parseProfileJson(text: string): ImportResult {
  if (byteLength(text) > PROFILE_JSON_MAX_BYTES) {
    return { ok: false, error: `The file is larger than ${PROFILE_JSON_MAX_BYTES / 1024} KiB.` };
  }
  let data: unknown;
  try { data = JSON.parse(text); } catch { return { ok: false, error: "The file is not valid JSON." }; }
  if (!isObj(data)) return { ok: false, error: "Expected a JSON object at the top level." };
  if (data.format !== PROFILE_FORMAT) return { ok: false, error: "This is not a keyboard profile file (unknown format)." };
  if (typeof data.schemaVersion !== "number") return { ok: false, error: "The schema version is missing." };
  if (data.schemaVersion !== PROFILE_SCHEMA_VERSION) {
    return { ok: false, error: `Unsupported schema version ${String(data.schemaVersion)} (expected ${PROFILE_SCHEMA_VERSION}).` };
  }
  const p = data.profile;
  if (!isObj(p)) return { ok: false, error: "The profile object is missing." };
  if (typeof p.name !== "string") return { ok: false, error: "The profile name must be text." };
  if (!p.name.trim()) return { ok: false, error: "The profile name is empty." };
  if (p.name.trim().length > NAME_MAX) return { ok: false, error: `The profile name is longer than ${NAME_MAX} characters.` };
  const description = p.description ?? "";
  if (typeof description !== "string") return { ok: false, error: "The description must be text." };
  if (description.length > DESCRIPTION_MAX) return { ok: false, error: `The description is longer than ${DESCRIPTION_MAX} characters.` };
  const tags = p.tags ?? [];
  if (!Array.isArray(tags) || tags.some((t) => typeof t !== "string")) return { ok: false, error: "Tags must be a list of text values." };
  if (tags.length > TAGS_MAX || (tags as string[]).some((t) => !t.trim() || t.length > TAG_MAX)) {
    return { ok: false, error: `Use at most ${TAGS_MAX} tags of 1 to ${TAG_MAX} characters.` };
  }
  if (!Array.isArray(p.bindings)) return { ok: false, error: "The bindings must be a list." };
  const keys: Record<string, string | null> = {};
  for (const [i, entry] of p.bindings.entries()) {
    const at = `Binding ${i + 1}`;
    if (!isObj(entry)) return { ok: false, error: `${at} is not an object.` };
    if (typeof entry.action !== "string") return { ok: false, error: `${at}: the action must be text.` };
    const def = ACTION_BY_ID.get(entry.action);
    if (!def || !def.supported || !def.editable) return { ok: false, error: `${at}: unknown or unsupported action "${entry.action}".` };
    if (entry.action in keys) return { ok: false, error: `${at}: "${def.label}" appears more than once.` };
    if (entry.key !== null && typeof entry.key !== "string") return { ok: false, error: `${at}: the key must be text or null.` };
    if (typeof entry.key === "string") {
      if (isReserved(entry.key)) return { ok: false, error: `${at}: ${RESERVED_KEYS[entry.key]}` };
      if (!KEY_BY_ID.has(entry.key)) return { ok: false, error: `${at}: unknown key "${entry.key}".` };
    }
    keys[entry.action] = entry.key as string | null;
  }
  const pseudo = Object.entries(keys).map(([actionId, keyCode]) => ({ actionId, keyCode })) as KeyboardBindingDraft[];
  return { ok: true, profile: { name: p.name.trim(), description, tags: (tags as string[]).map((t) => t.trim()), keys,
    conflicts: findConflicts(pseudo) } };
}

/* ---------------------------------------------------------------- import suggestions (spec 10.6) */

/** Evaluates every detected item against the draft. A suggestion is applicable ("ok") only when the user confirmed
    it, it names a supported editable action, it has a layout key that is not reserved, it changes the draft, and the
    proposed draft has no other action on that key. Conflicts are resolved to a fixpoint: a suggestion that would leave
    a shared key is never applied, so applying the "ok" set can never create a conflict. */
export function evaluateSuggestions(items: readonly DetectedItem[], bindings: readonly KeyboardBindingDraft[]): Suggestion[] {
  const current = new Map(bindings.map((b) => [b.actionId, b]));
  const pre = items.map((item): { item: DetectedItem; state: SuggestionState | null } => {
    if (item.review === "empty") return { item, state: "empty" };
    if (!item.actionId || item.review === "unknown") return { item, state: "unknown" };
    const def = ACTION_BY_ID.get(item.actionId);
    const b = current.get(item.actionId);
    if (!def || !def.supported || !def.editable || !b) return { item, state: "unsupported" };
    if (!item.keyCode) return { item, state: "no-key" };
    if (isReserved(item.keyCode)) return { item, state: "reserved" };
    if (!KEY_BY_ID.has(item.keyCode)) return { item, state: "invalid-key" };
    if (item.review !== "confirmed") return { item, state: "review" };
    if (b.keyCode === item.keyCode) return { item, state: "unchanged" };
    return { item, state: null };                        // a candidate change, decided below
  });
  // the same action proposed twice is ambiguous: neither is applied
  const perAction = new Map<string, number>();
  for (const x of pre) if (x.state === null && x.item.include) perAction.set(x.item.actionId!, (perAction.get(x.item.actionId!) ?? 0) + 1);
  const twice = new Set([...perAction].filter(([, n]) => n > 1).map(([id]) => id));
  let active = new Set(pre.filter((x) => x.state === null && x.item.include && !twice.has(x.item.actionId!)).map((x) => x.item.slot));
  const conflicted = new Set<number>();
  for (;;) {
    const proposed = applyItems(bindings, pre.filter((x) => active.has(x.item.slot)).map((x) => x.item));
    const bad = [...active].filter((slot) => {
      const it = pre.find((x) => x.item.slot === slot)!.item;
      return usersOf(proposed, it.keyCode!, it.actionId!).length > 0;
    });
    if (!bad.length) break;
    for (const s of bad) { conflicted.add(s); active.delete(s); }
    active = new Set(active);
  }
  const proposedAll = applyItems(bindings, pre.filter((x) => active.has(x.item.slot)).map((x) => x.item));
  return pre.map(({ item, state }) => {
    const b = item.actionId ? current.get(item.actionId) : undefined;
    let s: SuggestionState;
    if (state !== null) s = state;
    else if (twice.has(item.actionId!) || conflicted.has(item.slot)) s = "conflict";
    else s = "ok";                                        // an excluded candidate stays "ok" but is not selected
    const conflictsWith = s === "conflict" && item.keyCode
      ? usersOf(proposedAll, item.keyCode, item.actionId ?? undefined).map((x) => x.label)
        .concat(twice.has(item.actionId ?? "") ? ["another detected item"] : [])
      : [];
    return { item, state: s, currentKey: b?.keyCode ?? null, conflictsWith };
  });
}

function applyItems(bindings: readonly KeyboardBindingDraft[], items: readonly DetectedItem[]): KeyboardBindingDraft[] {
  let out = [...bindings];
  for (const it of items) if (it.actionId && it.keyCode) out = withKey(out, it.actionId, it.keyCode);
  return out;
}

/** The selected suggestions: included and applicable. */
export const selectedSuggestions = (s: readonly Suggestion[]): Suggestion[] => s.filter((x) => x.item.include && x.state === "ok");

/** The draft after applying the selected suggestions; unrelated assignments are preserved. */
export function applySuggestions(bindings: readonly KeyboardBindingDraft[], s: readonly Suggestion[]): KeyboardBindingDraft[] {
  return applyItems(bindings, selectedSuggestions(s).map((x) => x.item));
}

export const SUGGESTION_TEXT: Record<SuggestionState, string> = {
  ok: "Ready to apply",
  unchanged: "Already assigned",
  review: "Review required",
  unknown: "Unknown — classify first",
  unsupported: "Unsupported action",
  "no-key": "No key — choose one",
  "invalid-key": "Not a layout key",
  reserved: "Reserved key",
  conflict: "Conflict — correct first",
  empty: "Empty slot",
};
