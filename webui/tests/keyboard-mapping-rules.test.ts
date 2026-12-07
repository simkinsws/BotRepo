/* Keyboard Mapping prototype: conflict and reserved rules, derived counts, unsaved changes, profile names and the
   module reducer (one draft shared by every tab). Run: npm test. */
import "./keyboard-mapping.resolve.ts";
import { test } from "node:test";
import assert from "node:assert/strict";

const V = await import("../src/features/keyboard-mapping/state/keyboardMappingValidation.ts");
const F = await import("../src/features/keyboard-mapping/state/keyboardMappingFixtures.ts");
const S = await import("../src/features/keyboard-mapping/state/keyboardMappingSelectors.ts");
const R = await import("../src/features/keyboard-mapping/state/keyboardMappingReducer.ts");
const { ACTIONS } = await import("../src/features/keyboard-mapping/state/actionCatalog.ts");

const base = () => F.FIXTURE_PROFILES.find((p) => p.id === "default")!;
const keyOf = (bs: { actionId: string; keyCode: string | null }[], id: string) => bs.find((b) => b.actionId === id)!.keyCode;

test("the demo profiles are conflict-free; a shared key is a conflict computed from the data", () => {
  for (const p of F.FIXTURE_PROFILES) assert.deepEqual(V.findConflicts(p.bindings), [], p.id);
  const b = V.withKey(base().bindings, "app.overlay", "Digit7");            // Skill Slot 3 is on 7
  assert.deepEqual(V.findConflicts(b), [{ keyCode: "Digit7", actionIds: ["skill.3", "app.overlay"] }]);
  assert.deepEqual([...V.conflictKeys(b)], ["Digit7"]);
  assert.equal(V.countBindings(b).conflicts, 1);
  // two unassigned actions never conflict
  const cleared = V.withKey(V.withKey(base().bindings, "skill.1", null), "skill.2", null);
  assert.equal(V.countBindings(cleared).conflicts, 0);
});

test("derived counts: assigned + unassigned = editable actions", () => {
  const c = V.countBindings(base().bindings);
  assert.equal(c.total, ACTIONS.length);
  assert.equal(c.assigned, 20);
  assert.equal(c.unassigned, 0);
  const minimal = F.FIXTURE_PROFILES.find((p) => p.id === "minimal")!;
  const m = V.countBindings(minimal.bindings);
  assert.equal(m.assigned, 8);
  assert.equal(m.assigned + m.unassigned, ACTIONS.length);
  const per = S.assignedPerCategory(base().bindings);
  assert.deepEqual(per, { movement: 5, combat: 3, potions: 4, skills: 4, "app-control": 4 });
});

test("F12 is reserved: never assignable, never imported, shown as reserved on the keyboard", () => {
  const r = V.canAssign(base(), "app.settings", "F12");
  assert.equal(r.ok, false);
  assert.match((r as { reason: string }).reason, /emergency stop/);
  assert.equal(V.canAssign(base(), "app.settings", "F11").ok, true);
  assert.equal(V.canAssign(base(), "app.settings", null).ok, true);
  assert.equal(V.canAssign(base(), "app.settings", "IntlBackslash").ok, false);     // not a layout key
  assert.equal(V.canAssign(base(), "no.such.action", "KeyQ").ok, false);
  const ro = F.FIXTURE_PROFILES.find((p) => p.readOnly)!;
  assert.equal(V.canAssign(ro, "app.settings", "KeyQ").ok, false);                  // read-only profile
  const ks = S.keyStates(base().bindings);
  assert.equal(ks.get("F12")!.visual, "reserved");
  assert.equal(ks.get("KeyW")!.visual, "movement");
  assert.equal(ks.get("KeyQ")!.visual, "unassigned");
  const conflict = S.keyStates(V.withKey(base().bindings, "app.overlay", "Digit7")).get("Digit7")!;
  assert.equal(conflict.conflict, true);
  assert.match(conflict.tip, /Skill Slot 3 and Show \/ Hide Overlay/);
});

test("hotbar preview shows the bindings of keys 1..0; an empty key is an empty slot", () => {
  const slots = S.hotbarSlots(base().bindings);
  assert.equal(slots.length, 10);
  assert.deepEqual(slots.map((s) => s.bindings[0]?.actionId ?? null),
    ["potion.hp", "potion.mp", "potion.buff", "potion.elixir", "skill.1", "skill.2", "skill.3", "skill.4", null, null]);
  assert.equal(S.hotbarSlots(V.withKey(base().bindings, "app.overlay", "Digit7"))[6].conflict, true);
});

test("unsaved changes: any name, description, tag or binding difference; order of bindings does not matter", () => {
  const p = base();
  assert.equal(V.isDirty(p, p), false);
  assert.equal(V.isDirty({ ...p, bindings: [...p.bindings].reverse() }, p), false);
  assert.equal(V.isDirty({ ...p, name: "X" }, p), true);
  assert.equal(V.isDirty({ ...p, description: "x" }, p), true);
  assert.equal(V.isDirty({ ...p, tags: ["General"] }, p), true);
  assert.equal(V.isDirty({ ...p, bindings: V.withKey(p.bindings, "skill.1", "KeyQ") }, p), true);
  assert.equal(V.isDirty(null, p), false);
  assert.deepEqual(V.changedActions(p.bindings, V.withKey(p.bindings, "skill.1", "KeyQ")), ["skill.1"]);
});

test("profile names: required, trimmed, at most 60 characters, unique (case-insensitive), no control characters", () => {
  const ps = F.FIXTURE_PROFILES;
  assert.match(V.profileNameError("   ", ps)!, /required/);
  assert.match(V.profileNameError("x".repeat(61), ps)!, /60/);
  assert.equal(V.profileNameError(` ${"x".repeat(60)} `, ps), null);
  assert.match(V.profileNameError("default profile", ps)!, /already/);
  assert.equal(V.profileNameError("Default Profile", ps, "default"), null);          // its own name
  assert.match(V.profileNameError("a\u0007b", ps)!, /control/);
  assert.equal(V.profileNameError("Night farming", ps), null);
  assert.equal(V.copyName("Default Profile", ps), "Default Profile — Copy");
  assert.equal(V.copyName("Default Profile", [...ps, { id: "c", name: "Default Profile — Copy" }]), "Default Profile — Copy 2");
  assert.ok(V.copyName("y".repeat(60), ps).length <= 60);
  assert.match(V.descriptionError("d".repeat(201))!, /200/);
  assert.equal(V.descriptionError("d".repeat(200)), null);
});

test("validation and Save availability are calculated", () => {
  const ps = F.FIXTURE_PROFILES; const p = base();
  assert.equal(V.validateProfile(p, ps).valid, true);
  const conflicted = { ...p, bindings: V.withKey(p.bindings, "app.overlay", "Digit7") };
  assert.equal(V.validateProfile(conflicted, ps).valid, false);
  assert.match((V.saveCheck(conflicted, p, ps) as { reason: string }).reason, /conflict/);
  const noJump = { ...p, bindings: V.withKey(p.bindings, "move.jump", null) };
  assert.deepEqual(V.validateProfile(noJump, ps).missingRequired, ["move.jump"]);
  assert.equal(V.saveCheck(noJump, p, ps).ok, false);
  assert.match((V.saveCheck(p, p, ps) as { reason: string }).reason, /no changes/);
  const moved = { ...p, bindings: V.withKey(p.bindings, "skill.1", "KeyQ") };
  assert.equal(V.saveCheck(moved, p, ps).ok, true);
  assert.equal(V.saveCheck({ ...moved, name: " " }, p, ps).ok, false);
  const ro = ps.find((x) => x.readOnly)!;
  assert.match((V.saveCheck({ ...ro, name: "z" }, ro, ps) as { reason: string }).reason, /read-only/);
  const foreign = { ...p, bindings: [...p.bindings, F.foreignBinding("future.action", "KeyP")] };
  assert.deepEqual(V.validateProfile(foreign, ps).unsupported, ["future.action"]);
});

test("reducer: one draft for every tab; reserved refused; conflicts warned; switching asks before dropping changes", () => {
  let s = R.initialState();
  const run = (a: Parameters<typeof R.reducer>[1]) => { s = R.reducer(s, a); return s; };
  run({ type: "assign", actionId: "skill.1", keyCode: "KeyQ" });
  assert.equal(keyOf(s.draftProfile!.bindings, "skill.1"), "KeyQ");
  for (const tab of ["bindings", "profiles", "import", "keyboard"] as const) run({ type: "tab", tab });
  assert.equal(keyOf(s.draftProfile!.bindings, "skill.1"), "KeyQ");              // preserved without a prompt
  assert.equal(R.dirty(s), true);
  run({ type: "assign", actionId: "app.settings", keyCode: "F12" });
  assert.equal(keyOf(s.draftProfile!.bindings, "app.settings"), "F11");          // refused
  assert.equal(s.toasts.at(-1)!.kind, "error");
  run({ type: "assign", actionId: "app.overlay", keyCode: "Digit7" });
  assert.equal(s.toasts.at(-1)!.kind, "warning");
  run({ type: "save" });
  assert.equal(R.dirty(s), true);                                                 // conflict blocks saving
  run({ type: "switchProfile", id: "boss" });
  assert.equal(s.pendingProfileId, "boss");
  assert.equal(s.selectedProfileId, "default");
  run({ type: "resolveSwitch", choice: "cancel" });
  assert.equal(s.pendingProfileId, null);
  assert.equal(s.selectedProfileId, "default");
  run({ type: "assign", actionId: "app.overlay", keyCode: "Insert" });
  run({ type: "switchProfile", id: "boss" });
  run({ type: "resolveSwitch", choice: "save" });
  assert.equal(s.selectedProfileId, "boss");
  assert.equal(keyOf(R.savedOf(s, "default")!.bindings, "skill.1"), "KeyQ");     // saved to the mock state only
  run({ type: "assign", actionId: "skill.2", keyCode: "KeyE" });
  run({ type: "switchProfile", id: "default" });
  run({ type: "resolveSwitch", choice: "discard" });
  assert.equal(keyOf(R.savedOf(s, "boss")!.bindings, "skill.2"), "Digit6");
  assert.equal(s.selectedProfileId, "default");
});

test("reducer: selected and active profiles are separate; read-only and active profiles are protected", () => {
  let s = R.initialState();
  const run = (a: Parameters<typeof R.reducer>[1]) => { s = R.reducer(s, a); return s; };
  run({ type: "switchProfile", id: "ranged" });
  assert.equal(s.selectedProfileId, "ranged");
  assert.equal(s.activeProfileId, "default");
  run({ type: "delete", id: F.SYSTEM_PROFILE_ID });
  assert.ok(R.savedOf(s, F.SYSTEM_PROFILE_ID));
  run({ type: "delete", id: "default" });
  assert.ok(R.savedOf(s, "default"));
  run({ type: "duplicate", id: "ranged", name: "Ranged Farming — Copy" });
  assert.equal(s.savedProfiles.at(-1)!.name, "Ranged Farming — Copy");
  assert.equal(s.selectedProfileId, s.savedProfiles.at(-1)!.id);
  run({ type: "duplicate", id: "ranged", name: "ranged farming" });              // duplicate name refused
  assert.equal(s.toasts.at(-1)!.kind, "error");
  run({ type: "create", name: "Blank", description: "", from: null });
  assert.equal(V.countBindings(s.draftProfile!.bindings).assigned, 0);
  const blank = s.selectedProfileId!;
  run({ type: "setActive", id: blank });
  assert.equal(s.activeProfileId, blank);
  run({ type: "delete", id: "ranged" });
  assert.equal(R.savedOf(s, "ranged"), undefined);
  run({ type: "switchProfile", id: F.SYSTEM_PROFILE_ID });
  run({ type: "meta", name: "Renamed" });
  assert.equal(s.draftProfile!.name, "Factory Defaults");                        // read-only: no edits
  run({ type: "resetToDefault" });
  assert.equal(s.toasts.at(-1)!.kind, "error");
});
