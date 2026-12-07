/* Demonstration fixtures (mock data only). No timestamps, revision numbers, licence tiers or recognition scores are
   invented: the history entries and the detected items say they are fixtures. */
import type { DetectedItem, KeyboardBindingDraft, KeyboardProfileDraft } from "../keyboardMapping.types";
import { ACTIONS, ACTION_BY_ID } from "./actionCatalog";
import { displayKey } from "./keyboardLayout";

/** One binding per catalog action; actions missing from `keys` are unassigned. */
export function makeBindings(keys: Record<string, string | null>): KeyboardBindingDraft[] {
  return ACTIONS.map((x) => {
    const keyCode = keys[x.id] ?? null;
    return { actionId: x.id, label: x.label, category: x.category, keyCode, displayKey: displayKey(keyCode),
      iconId: x.iconId, supported: x.supported, editable: x.editable };
  });
}

/** A binding for an action id outside the catalog (only imports and tests create these). */
export function foreignBinding(actionId: string, keyCode: string | null): KeyboardBindingDraft {
  const known = ACTION_BY_ID.get(actionId);
  return { actionId, label: known?.label ?? actionId, category: known?.category ?? "app-control", keyCode,
    displayKey: displayKey(keyCode), iconId: known?.iconId ?? null, supported: false, editable: false };
}

const DEFAULT_KEYS: Record<string, string | null> = {
  "move.up": "KeyW", "move.down": "KeyS", "move.left": "KeyA", "move.right": "KeyD", "move.jump": "Space",
  "combat.attack": "KeyF", "combat.secondary": "KeyG", "combat.loot": "KeyZ",
  "potion.hp": "Digit1", "potion.mp": "Digit2", "potion.buff": "Digit3", "potion.elixir": "Digit4",
  "skill.1": "Digit5", "skill.2": "Digit6", "skill.3": "Digit7", "skill.4": "Digit8",
  "app.startStop": "F9", "app.pause": "F10", "app.settings": "F11", "app.overlay": "Insert",
};

export const SYSTEM_PROFILE_ID = "factory";

export const FIXTURE_PROFILES: readonly KeyboardProfileDraft[] = [
  { id: "default", name: "Default Profile", description: "General-purpose farming setup (demonstration profile).",
    tags: ["General", "Farming"], readOnly: false, bindings: makeBindings(DEFAULT_KEYS) },
  { id: "ranged", name: "Ranged Farming", description: "Keeps its distance; skills on Q, E, R and T.",
    tags: ["Farming", "Ranged"], readOnly: false,
    bindings: makeBindings({ ...DEFAULT_KEYS, "skill.1": "KeyQ", "skill.2": "KeyE", "skill.3": "KeyR", "skill.4": "KeyT" }) },
  { id: "boss", name: "Boss Mode", description: "Single-target setup without loot pickup.",
    tags: ["Boss"], readOnly: false, bindings: makeBindings({ ...DEFAULT_KEYS, "combat.loot": null, "app.overlay": null }) },
  { id: "minimal", name: "Minimal Keys", description: "Lean setup with the essential actions only.",
    tags: ["Minimal"], readOnly: false,
    bindings: makeBindings({ "move.up": "KeyW", "move.down": "KeyS", "move.left": "KeyA", "move.right": "KeyD",
      "move.jump": "Space", "combat.attack": "KeyF", "potion.hp": "Digit1", "app.startStop": "F9" }) },
  { id: SYSTEM_PROFILE_ID, name: "Factory Defaults", description: "Read-only system profile. Reset to Default copies its bindings.",
    tags: ["System"], readOnly: true, bindings: makeBindings(DEFAULT_KEYS) },
];

export const FIXTURE_ACTIVE_PROFILE_ID = "default";

/** Version history is NOT a production feature (spec 9.6): a labelled fixture with no timestamps or revision numbers. */
export const FIXTURE_HISTORY: readonly { id: string; label: string; note: string }[] = [
  { id: "fx-3", label: "Fixture entry 3", note: "Skill slots moved to keys 5–8" },
  { id: "fx-2", label: "Fixture entry 2", note: "Potion keys set to 1–4" },
  { id: "fx-1", label: "Fixture entry 1", note: "Initial demonstration layout" },
];

const item = (slot: number, actionId: string | null, keyCode: string | null, review: DetectedItem["review"] = "unreviewed"):
  DetectedItem => {
  const x = actionId ? ACTION_BY_ID.get(actionId) : undefined;
  return { slot, actionId, keyCode, review, include: review !== "empty", demo: true,
    label: review === "empty" ? "Empty slot" : x?.label ?? "Unknown item", iconId: x?.iconId ?? null };
};

/** The demonstration "detected" hotbar (spec 10.4). Not derived from any image: no recognition engine exists here.
    Proposed keys stand for key labels a user could read on the slots, never for slot positions. */
export const DEMO_DETECTED: readonly DetectedItem[] = [
  item(1, "potion.hp", "Digit1"), item(2, "potion.mp", "Digit2"), item(3, "potion.buff", "Digit3"),
  item(4, "potion.elixir", "Digit4"), item(5, "skill.1", "Digit5"), item(6, "skill.2", "Digit6"),
  item(7, "skill.3", "Digit7"), item(8, null, "Digit8", "unknown"), item(9, "skill.4", "Digit9"),
  item(0, null, null, "empty"),
];

export const DEMO_RESULT_TEXT = "Demo result — manual review required.";
