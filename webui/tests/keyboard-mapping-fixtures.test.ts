/* Keyboard Mapping prototype: the preview fixtures behind the eight screenshots are built through the same reducer
   the UI uses, and give the documented states (one computed conflict; the reviewed demonstration import). Run: npm test. */
import "./keyboard-mapping.resolve.ts";
import { test } from "node:test";
import assert from "node:assert/strict";

const { fixtureState } = await import("../src/features/keyboard-mapping/preview/fixtureState.ts");
const V = await import("../src/features/keyboard-mapping/state/keyboardMappingValidation.ts");
const R = await import("../src/features/keyboard-mapping/state/keyboardMappingReducer.ts");

const keyOf = (bs: { actionId: string; keyCode: string | null }[], id: string) => bs.find((b) => b.actionId === id)!.keyCode;

test("plain fixture: the default profile, nothing detected, no notifications", () => {
  const s = fixtureState("?tab=keyboard");
  assert.equal(s.activeTab, "keyboard");
  assert.equal(s.selectedProfileId, "default");
  assert.equal(s.activeProfileId, "default");
  assert.equal(s.detected.length, 0);
  assert.deepEqual(s.toasts, []);
  assert.equal(V.findConflicts(s.draftProfile!.bindings).length, 0);
});

test("conflict fixture: exactly one computed conflict, the draft is dirty and cannot be saved", () => {
  const s = fixtureState("?tab=bindings&state=conflict");
  assert.equal(s.activeTab, "bindings");
  assert.deepEqual(V.findConflicts(s.draftProfile!.bindings), [{ keyCode: "Digit7", actionIds: ["skill.3", "app.overlay"] }]);
  assert.ok(R.dirty(s));
  const check = V.saveCheck(s.draftProfile, R.savedOf(s), s.savedProfiles);
  assert.equal(check.ok, false);
  assert.deepEqual(s.toasts, []);                                           // the fixture raises no notification
});

test("review fixture: confirmed slots only; one applicable change; unknown and empty stay as they are", () => {
  const s = fixtureState("?tab=import&state=review");
  assert.equal(s.activeTab, "import");
  assert.equal(s.detected.length, 10);
  assert.equal(s.detected.filter((x) => x.review === "confirmed").length, 5);
  const sug = V.evaluateSuggestions(s.detected, s.draftProfile!.bindings);
  const by = new Map(sug.map((x) => [x.item.slot, x.state]));
  assert.equal(by.get(1), "unchanged");
  assert.equal(by.get(5), "review");
  assert.equal(by.get(8), "unknown");
  assert.equal(by.get(9), "ok");
  assert.equal(by.get(0), "empty");
  assert.deepEqual(V.selectedSuggestions(sug).map((x) => x.item.slot), [9]);
  const after = V.applySuggestions(s.draftProfile!.bindings, sug);
  assert.equal(keyOf(after, "skill.4"), "Digit9");
  assert.deepEqual(V.changedActions(s.draftProfile!.bindings, after), ["skill.4"]);
  assert.equal(V.findConflicts(after).length, 0);
  // the saved profile is untouched until the user applies and saves
  assert.equal(keyOf(R.savedOf(s)!.bindings, "skill.4"), "Digit8");
});

test("fixture parameters are applied through the reducer and unknown values are ignored", () => {
  const s = fixtureState("?tab=nope&profile=missing&key=KeyW&collapsed=1");
  assert.equal(s.activeTab, "keyboard");
  assert.equal(s.selectedProfileId, "default");
  assert.equal(s.selectedKeyCode, "KeyW");
  assert.equal(s.selectedActionId, "move.up");
  assert.equal(s.isSidebarCollapsed, true);
  const p = fixtureState("?tab=profiles&profile=ranged");
  assert.equal(p.selectedProfileId, "ranged");
  assert.equal(p.activeProfileId, "default");                               // selecting never changes the active profile
});
