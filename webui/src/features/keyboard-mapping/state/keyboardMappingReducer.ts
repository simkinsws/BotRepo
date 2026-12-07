/* The module's single source of truth (spec 12): one pure reducer over the isolated mock state. Every tab reads the
   same draft. Nothing here touches the engine, the input executor, production settings or the disk. */
import type { DetectedItem, KeyboardModuleState, KeyboardProfileDraft, TabId, Toast } from "../keyboardMapping.types";
import { ACTION_BY_ID } from "./actionCatalog";
import { DEMO_DETECTED, FIXTURE_ACTIVE_PROFILE_ID, FIXTURE_PROFILES, SYSTEM_PROFILE_ID, makeBindings } from "./keyboardMappingFixtures";
import { displayKey } from "./keyboardLayout";
import {
  type ImportedProfile, applySuggestions, canAssign, changedActions, descriptionError, evaluateSuggestions,
  isDirty, profileNameError, saveCheck, withKey,
} from "./keyboardMappingValidation";

export type ModuleAction =
  | { type: "tab"; tab: TabId }
  | { type: "selectKey"; keyCode: string | null }
  | { type: "selectAction"; actionId: string | null }
  | { type: "editMode"; on: boolean }
  | { type: "sidebar"; collapsed: boolean }
  | { type: "assign"; actionId: string; keyCode: string | null }
  | { type: "resetToDefault" }
  | { type: "save" }
  | { type: "discard" }
  | { type: "switchProfile"; id: string }
  | { type: "resolveSwitch"; choice: "save" | "discard" | "cancel" }
  | { type: "meta"; name?: string; description?: string; tags?: string[] }
  | { type: "create"; name: string; description: string; from: string | null }
  | { type: "duplicate"; id: string; name: string }
  | { type: "delete"; id: string }
  | { type: "setActive"; id: string }
  | { type: "importProfile"; profile: ImportedProfile; name: string }
  | { type: "detected/load"; items?: DetectedItem[] }
  | { type: "detected/clear" }
  | { type: "detected/update"; slot: number; patch: Partial<Omit<DetectedItem, "slot" | "demo">> }
  | { type: "detected/reset" }
  | { type: "suggestions/apply" }
  | { type: "suggestions/saveAsNew"; name: string }
  | { type: "toast"; kind: Toast["kind"]; text: string }
  | { type: "toast/dismiss"; id: number };

const clone = (p: KeyboardProfileDraft): KeyboardProfileDraft => ({ ...p, tags: [...p.tags], bindings: p.bindings.map((b) => ({ ...b })) });

export function initialState(over: Partial<KeyboardModuleState> = {}): KeyboardModuleState {
  const saved = FIXTURE_PROFILES.map(clone);
  const sel = saved.find((p) => p.id === FIXTURE_ACTIVE_PROFILE_ID) ?? saved[0];
  return {
    activeTab: "keyboard", selectedProfileId: sel.id, activeProfileId: FIXTURE_ACTIVE_PROFILE_ID, selectedKeyCode: null,
    selectedActionId: null, isEditMode: true, isSidebarCollapsed: false, savedProfiles: saved, draftProfile: clone(sel),
    detected: [], pendingProfileId: null, toasts: [], seq: 1, ...over,
  };
}

export const savedOf = (s: KeyboardModuleState, id = s.selectedProfileId): KeyboardProfileDraft | undefined =>
  s.savedProfiles.find((p) => p.id === id);

export const dirty = (s: KeyboardModuleState): boolean => isDirty(s.draftProfile, savedOf(s));

function toast(s: KeyboardModuleState, kind: Toast["kind"], text: string): KeyboardModuleState {
  return { ...s, toasts: [...s.toasts, { id: s.seq, kind, text }].slice(-4), seq: s.seq + 1 };
}

function select(s: KeyboardModuleState, id: string): KeyboardModuleState {
  const p = savedOf(s, id);
  if (!p) return s;
  return { ...s, selectedProfileId: id, draftProfile: clone(p), selectedKeyCode: null, selectedActionId: null, pendingProfileId: null };
}

function addProfile(s: KeyboardModuleState, p: Omit<KeyboardProfileDraft, "id">): [KeyboardModuleState, string] {
  const id = `user-${s.seq}`;
  return [{ ...s, seq: s.seq + 1, savedProfiles: [...s.savedProfiles, { ...p, id, name: p.name.trim() }] }, id];
}

function save(s: KeyboardModuleState): KeyboardModuleState {
  const d = s.draftProfile; const check = saveCheck(d, savedOf(s), s.savedProfiles);
  if (!d || !check.ok) return toast(s, "error", check.ok ? "Nothing to save." : check.reason);
  const stored = { ...clone(d), name: d.name.trim() };
  return toast({ ...s, savedProfiles: s.savedProfiles.map((p) => (p.id === d.id ? stored : p)), draftProfile: clone(stored) },
    "success", `Draft saved to "${stored.name}" (prototype state only).`);
}

/** Switching profiles never drops unsaved changes silently: it asks first (spec 9.7). */
function requestSwitch(s: KeyboardModuleState, id: string): KeyboardModuleState {
  if (id === s.selectedProfileId) return s;
  return dirty(s) ? { ...s, pendingProfileId: id } : select(s, id);
}

export function reducer(s: KeyboardModuleState, a: ModuleAction): KeyboardModuleState {
  const d = s.draftProfile;
  switch (a.type) {
    case "tab": return { ...s, activeTab: a.tab };           // the draft is kept across tabs without prompting
    case "selectKey": return { ...s, selectedKeyCode: a.keyCode,
      selectedActionId: a.keyCode ? d?.bindings.find((b) => b.keyCode === a.keyCode)?.actionId ?? null : null };
    case "selectAction": return { ...s, selectedActionId: a.actionId,
      selectedKeyCode: a.actionId ? d?.bindings.find((b) => b.actionId === a.actionId)?.keyCode ?? s.selectedKeyCode : s.selectedKeyCode };
    case "editMode": return { ...s, isEditMode: a.on };
    case "sidebar": return { ...s, isSidebarCollapsed: a.collapsed };
    case "assign": {
      if (!d) return s;
      const ok = canAssign(d, a.actionId, a.keyCode);
      if (!ok.ok) return toast(s, "error", ok.reason);
      const bindings = withKey(d.bindings, a.actionId, a.keyCode);
      const next = { ...s, draftProfile: { ...d, bindings }, selectedActionId: a.actionId,
        selectedKeyCode: a.keyCode ?? s.selectedKeyCode };
      const others = a.keyCode ? bindings.filter((b) => b.keyCode === a.keyCode && b.actionId !== a.actionId) : [];
      return others.length
        ? toast(next, "warning", `Binding conflict detected: ${displayKey(a.keyCode)} is also used by ${others.map((b) => b.label).join(", ")}.`)
        : next;
    }
    case "resetToDefault": {
      if (!d) return s;
      if (d.readOnly) return toast(s, "error", "This profile is read-only.");
      const factory = savedOf(s, SYSTEM_PROFILE_ID);
      const bindings = factory ? factory.bindings.map((b) => ({ ...b })) : makeBindings({});
      return toast({ ...s, draftProfile: { ...d, bindings } }, "info", "Draft reset to the factory defaults. Save to keep it.");
    }
    case "save": return save(s);
    case "discard": {
      const p = savedOf(s);
      if (!p || !dirty(s)) return s;
      return toast({ ...s, draftProfile: clone(p) }, "info", "Changes discarded.");
    }
    case "switchProfile": return requestSwitch(s, a.id);
    case "resolveSwitch": {
      const id = s.pendingProfileId;
      if (!id || a.choice === "cancel") return { ...s, pendingProfileId: null };
      if (a.choice === "discard") return toast(select(s, id), "info", "Changes discarded.");
      const saved = save(s);
      if (dirty(saved)) return { ...saved, pendingProfileId: null };   // the save was refused (its toast explains)
      return select(saved, id);
    }
    case "meta": {
      if (!d || d.readOnly) return s;
      return { ...s, draftProfile: { ...d, ...(a.name !== undefined && { name: a.name }),
        ...(a.description !== undefined && { description: a.description }), ...(a.tags !== undefined && { tags: a.tags }) } };
    }
    case "create": {
      const err = profileNameError(a.name, s.savedProfiles) ?? descriptionError(a.description);
      if (err) return toast(s, "error", err);
      const src = a.from ? savedOf(s, a.from) : undefined;
      const [next, id] = addProfile(s, { name: a.name, description: a.description, tags: src ? [...src.tags] : [],
        readOnly: false, bindings: src ? src.bindings.map((b) => ({ ...b })) : makeBindings({}) });
      return requestSwitch(toast(next, "success", `Profile "${a.name.trim()}" created.`), id);
    }
    case "duplicate": {
      const src = a.id === s.selectedProfileId && d ? d : savedOf(s, a.id);
      if (!src) return s;
      const err = profileNameError(a.name, s.savedProfiles);
      if (err) return toast(s, "error", err);
      const [next, id] = addProfile(s, { name: a.name, description: src.description, tags: [...src.tags], readOnly: false,
        bindings: src.bindings.map((b) => ({ ...b })) });
      return requestSwitch(toast(next, "success", `Profile duplicated as "${a.name.trim()}".`), id);
    }
    case "delete": {
      const p = savedOf(s, a.id);
      if (!p) return s;
      if (p.readOnly) return toast(s, "error", "A system profile cannot be deleted.");
      if (a.id === s.activeProfileId) return toast(s, "error", "Set another profile as default before deleting this one.");
      const rest = { ...s, savedProfiles: s.savedProfiles.filter((x) => x.id !== a.id) };
      const next = a.id === s.selectedProfileId ? select(rest, s.activeProfileId ?? rest.savedProfiles[0].id) : rest;
      return toast(next, "success", `Profile "${p.name}" deleted (prototype state only).`);
    }
    case "setActive": {
      const p = savedOf(s, a.id);
      if (!p) return s;
      return toast({ ...s, activeProfileId: a.id }, "success", `"${p.name}" is now the default profile (prototype state only).`);
    }
    case "importProfile": {
      const err = profileNameError(a.name, s.savedProfiles);
      if (err) return toast(s, "error", err);
      const [next, id] = addProfile(s, { name: a.name, description: a.profile.description, tags: [...a.profile.tags],
        readOnly: false, bindings: makeBindings(a.profile.keys) });
      return requestSwitch(toast(next, "success", `Profile "${a.name.trim()}" imported for review.`), id);
    }
    case "detected/load": return { ...s, detected: (a.items ?? DEMO_DETECTED).map((x) => ({ ...x })) };
    case "detected/clear": return { ...s, detected: [] };
    case "detected/update": return { ...s, detected: s.detected.map((x) => {
      if (x.slot !== a.slot) return x;
      const next = { ...x, ...a.patch, demo: false };
      // a classification never confirms itself: a changed classification needs a new, explicit confirmation, and an
      // item without one stays unknown
      if (a.patch.actionId !== undefined && a.patch.actionId !== x.actionId) {
        const def = a.patch.actionId ? ACTION_BY_ID.get(a.patch.actionId) : undefined;
        next.label = a.patch.label ?? def?.label ?? "Unknown item";
        next.iconId = def?.iconId ?? null;
        if (a.patch.review === undefined && next.review !== "empty") next.review = a.patch.actionId ? "unreviewed" : "unknown";
      }
      if (!next.actionId && next.review !== "empty") next.review = "unknown";
      return next;
    }) };
    case "detected/reset": return s.detected.length ? { ...s, detected: DEMO_DETECTED.map((x) => ({ ...x })) } : s;
    case "suggestions/apply": {
      if (!d) return s;
      if (d.readOnly) return toast(s, "error", "This profile is read-only. Duplicate it first.");
      const sug = evaluateSuggestions(s.detected, d.bindings);
      const bindings = applySuggestions(d.bindings, sug);
      const changed = changedActions(d.bindings, bindings);
      if (!changed.length) return toast(s, "warning", "No selected, valid suggestion to apply.");
      const summary = changed.map((id) => `${ACTION_BY_ID.get(id)?.label} → ${bindings.find((b) => b.actionId === id)?.displayKey}`).join(", ");
      return toast({ ...s, draftProfile: { ...d, bindings } }, "success", `Applied to the draft: ${summary}. Save to keep it.`);
    }
    case "suggestions/saveAsNew": {
      if (!d) return s;
      const err = profileNameError(a.name, s.savedProfiles);
      if (err) return toast(s, "error", err);
      const bindings = applySuggestions(d.bindings, evaluateSuggestions(s.detected, d.bindings));
      const [next] = addProfile(s, { name: a.name, description: "Created from a reviewed screenshot import.", tags: [],
        readOnly: false, bindings });
      return toast(next, "success", `Profile "${a.name.trim()}" created. The current draft was not changed.`);
    }
    case "toast": return toast(s, a.kind, a.text);
    case "toast/dismiss": return { ...s, toasts: s.toasts.filter((t) => t.id !== a.id) };
  }
}
