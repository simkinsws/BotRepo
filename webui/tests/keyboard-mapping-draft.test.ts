/* Keyboard Mapping review MAJOR-2, option (b): the unsaved draft survives the editor's unmount (draftKeeper). Kept on
   its stored set, restored with its unsaved bar and diff; on a stored set that changed meanwhile it comes back in the
   "changed in another place" state (Save blocked, "Load the saved keys"), never dropped or applied; cleared by a
   verified Save, Discard, "Load the saved keys" and the wizard's "Continue without saving". Run: npm test. */
import "./keyboard-mapping.resolve.ts";
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";

const D = await import("../src/features/keyboard-mapping/state/draftKeeper.ts");
const P = await import("../src/features/keyboard-mapping/state/keysPage.ts");
const K = await import("../src/features/keyboard-mapping/state/characterKeys.ts");
const S = await import("../src/features/keyboard-mapping/state/saveKeys.ts");
const M = await import("../src/features/keyboard-mapping/preview/mockData.ts");

const R = M.MOCK_RECEIVED, saved = M.MOCK_SAVED, page = M.MOCK_PAGE;
const start = () => P.initialKeysState(page, saved, R);
/** the screen with one unsaved change (attack key C) and a label (White Potion on 1) */
const edited = () => P.keysReducer(P.keysReducer(start(), { type: "role", role: "attack", name: "c" }),
  { type: "item", target: "draft", code: "Digit1", id: "white_potion" });
const fields = (s: { saved: typeof saved; draft: typeof saved }) =>
  K.diffKeys(s.saved, s.draft).map((c) => (c.kind === "role" ? c.field : c.code));

test("nothing kept: the editor opens on the stored set as it is", () => {
  const k = D.createDraftKeeper();
  const s = k.open(page, saved, R);
  assert.deepEqual(s, start());
  k.note(start());                                                           // no change: nothing to keep
  assert.equal(k.kept(), null);
});

test("left with unsaved changes, opened again on the same stored set: the draft comes back with its diff", () => {
  const k = D.createDraftKeeper();
  const e = edited();
  k.note(e);
  assert.equal(k.kept()!.base, saved);
  assert.deepEqual(fields({ saved, draft: k.kept()!.draft }), ["attack_key", "Digit1"]);
  const s = k.open(page, { ...saved }, R);                                   // a fresh read of the same set
  assert.deepEqual(s.draft, e.draft);
  assert.deepEqual(fields(s), ["attack_key", "Digit1"]);                     // the unsaved bar and the diff
  assert.equal(s.save.phase, "idle");
  assert.equal(P.editBlock(s), null);
  // the kept draft is a copy: the next state's edits do not reach back into it
  const t = P.keysReducer(s, { type: "item", target: "draft", code: "Digit2", id: "red_potion" });
  k.note(t);
  assert.equal(k.open(page, saved, R).draft.items.Digit2, "red_potion");
  assert.equal(s.draft.items.Digit2, undefined);
});

test("the stored set changed meanwhile: the draft comes back on its old base, in the 'changed in another place' state", () => {
  const k = D.createDraftKeeper();
  const e = edited();
  k.note(e);
  const now = { ...saved, rev: saved.rev + 1, hp_potion_pct: 60 };
  const s = k.open(page, now, R);
  assert.deepEqual(s.draft, e.draft);                                       // never dropped
  assert.equal(s.saved, saved);                                              // never applied over the new set; its base kept
  assert.deepEqual(s.save, { phase: "done", outcome: { kind: "changed_elsewhere", rev: now.rev, away: true } });
  const t = S.outcomeText((s.save as { outcome: Parameters<typeof S.outcomeText>[0] }).outcome);
  assert.deepEqual([t.action, t.baseline, t.tone], ["load", "keep", "warning"]);
  assert.match(t.text, /changed in another place while this page was closed\. Your unsaved changes are still here.*load the saved keys before you save \(this replaces your unsaved changes\)\./);
  // the same rev with other keys (a set read without a keys file, rev 0) is a change too
  const k0 = D.createDraftKeeper();
  const base0 = { ...saved, rev: 0 };
  k0.note({ ...P.initialKeysState(page, base0, R), draft: e.draft });
  assert.equal(k0.open(page, { ...base0, attack_key: "x" }, R).save.phase, "done");
  // "Load the saved keys" (the existing flow) replaces the draft by the user's choice; then nothing is kept
  const loaded = P.keysReducer(s, { type: "load", saved: now });
  k.note(loaded);
  assert.equal(k.kept(), null);
});

test("the stored set is the draft now (its save landed after the page closed): nothing is unsaved", () => {
  const k = D.createDraftKeeper();
  const e = edited();
  k.note(e);
  const s = k.open(page, { ...saved, ...e.draft, rev: saved.rev + 1 }, R);
  assert.deepEqual(fields(s), []);
  assert.equal(s.save.phase, "idle");
  k.note(s);
  assert.equal(k.kept(), null);
});

test("cleared by a verified Save, by Discard and by the wizard's 'Continue without saving' (clear)", () => {
  const k = D.createDraftKeeper();
  const e = edited();
  // verified: the stored set is the draft (and even if its read-back could not become the baseline, the file holds it)
  k.note(e);
  const written = { ...saved, ...e.draft, rev: saved.rev + 1 };
  k.note(P.keysReducer(P.keysReducer(e, { type: "save/start" }), { type: "save/done", outcome: { kind: "verified", rev: written.rev }, stored: written }));
  assert.equal(k.kept(), null);
  k.note(e);
  k.note(P.keysReducer(P.keysReducer(e, { type: "save/start" }), { type: "save/done", outcome: { kind: "verified", rev: written.rev }, stored: null }));
  assert.equal(k.kept(), null);
  // Discard
  k.note(e);
  k.note(P.keysReducer(e, { type: "discard" }));
  assert.equal(k.kept(), null);
  // the wizard's "Continue without saving"
  k.note(e);
  k.clear();
  assert.deepEqual(k.open(page, saved, R), start());
  // not cleared by a Save that was not confirmed: the differences stay unsaved
  k.note(e);
  const unv = P.keysReducer(P.keysReducer(e, { type: "save/start" }), { type: "save/done", outcome: { kind: "unverified", reason: "r", unread: true }, stored: null });
  k.note(unv);
  assert.deepEqual(k.kept()!.draft, e.draft);
  const refused = P.keysReducer(P.keysReducer(e, { type: "save/start" }), { type: "save/done", outcome: { kind: "refused", reason: "r" } });
  k.note(refused);
  assert.deepEqual(k.kept()!.draft, e.draft);
});

test("wiring: the app's host opens the editor through the keeper and notes every change; the wizard's Continue clears it", () => {
  const host = fs.readFileSync(new URL("../src/screens/keyboard.tsx", import.meta.url), "utf8");
  assert.match(host, /draftKeeper\.open\(pageDataOf\(load\.view, load\.received, host\), load\.view\.stored, load\.received\)/);
  assert.match(host, /useEffect\(\(\) => \{ draftKeeper\.note\(state\); \}, \[state\.saved, state\.draft, state\.save\]\)/);
  assert.doesNotMatch(host, /initialKeysState/);                            // no second way to open the editor
  const steps = fs.readFileSync(new URL("../src/screens/onboarding/steps.tsx", import.meta.url), "utf8");
  assert.match(steps, /const reply = \(leave: boolean\) => \{\s*if \(leave\) draftKeeper\.clear\(\);/);
  // one keeper for the app (the page and the wizard's Keys step share it)
  assert.equal(typeof D.draftKeeper.open, "function");
});
