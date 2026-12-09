/* Keyboard Mapping review MAJOR-2, option (b): the unsaved draft survives the editor's unmount (draftKeeper). Kept on
   its stored set, restored with its unsaved bar and diff; on a stored set that changed meanwhile it comes back in the
   "changed in another place" state (Save blocked, "Load the saved keys"), never dropped or applied; cleared by a
   verified Save, Discard, "Load the saved keys" and the wizard's "Continue without saving". Re-check: each editor keeps
   or drops only its own draft (N-1); a Save that dropped unavailable items counts as landed (N-4); the stale base is
   sticky until "Load the saved keys" (N-2). Run: npm test. */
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
/** the page's editor (a keeper owner) */
const PAGE = () => D.newOwner();
const fields = (s: { saved: typeof saved; draft: typeof saved }) =>
  K.diffKeys(s.saved, s.draft).map((c) => (c.kind === "role" ? c.field : c.code));

test("nothing kept: the editor opens on the stored set as it is", () => {
  const k = D.createDraftKeeper(), pg = PAGE();
  const s = k.open(page, saved, R);
  assert.deepEqual(s, start());
  k.note(PAGE(), start());                                                           // no change: nothing to keep
  assert.equal(k.kept(), null);
});

test("left with unsaved changes, opened again on the same stored set: the draft comes back with its diff", () => {
  const k = D.createDraftKeeper(), pg = PAGE();
  const e = edited();
  k.note(pg, e);
  assert.equal(k.kept()!.base, saved);
  assert.deepEqual(fields({ saved, draft: k.kept()!.draft }), ["attack_key", "Digit1"]);
  const s = k.open(page, { ...saved }, R);                                   // a fresh read of the same set
  assert.deepEqual(s.draft, e.draft);
  assert.deepEqual(fields(s), ["attack_key", "Digit1"]);                     // the unsaved bar and the diff
  assert.equal(s.save.phase, "idle");
  assert.equal(P.editBlock(s), null);
  // the kept draft is a copy: the next state's edits do not reach back into it
  const t = P.keysReducer(s, { type: "item", target: "draft", code: "Digit2", id: "red_potion" });
  k.note(pg, t);
  assert.equal(k.open(page, saved, R).draft.items.Digit2, "red_potion");
  assert.equal(s.draft.items.Digit2, undefined);
});

test("the stored set changed meanwhile: the draft comes back on its old base, in the 'changed in another place' state", () => {
  const k = D.createDraftKeeper(), pg = PAGE();
  const e = edited();
  k.note(pg, e);
  const now = { ...saved, rev: saved.rev + 1, hp_potion_pct: 60 };
  const s = k.open(page, now, R);
  assert.deepEqual(s.draft, e.draft);                                       // never dropped
  assert.equal(s.saved, saved);                                              // never applied over the new set; its base kept
  assert.deepEqual(s.save, { phase: "done", outcome: { kind: "changed_elsewhere", rev: now.rev, away: true } });
  const t = S.outcomeText((s.save as { outcome: Parameters<typeof S.outcomeText>[0] }).outcome);
  assert.deepEqual([t.action, t.baseline, t.tone], ["load", "keep", "warning"]);
  assert.match(t.text, /changed in another place while this page was closed\. Your unsaved changes are still here.*load the saved keys before you save \(this replaces your unsaved changes\)\./);
  // the same rev with other keys (a set read without a keys file, rev 0) is a change too
  const k0 = D.createDraftKeeper(), pg0 = PAGE();
  const base0 = { ...saved, rev: 0 };
  k0.note(pg0, { ...P.initialKeysState(page, base0, R), draft: e.draft });
  assert.equal(k0.open(page, { ...base0, attack_key: "x" }, R).save.phase, "done");
  // "Load the saved keys" (the existing flow) replaces the draft by the user's choice; then nothing is kept
  const loaded = P.keysReducer(s, { type: "load", saved: now });
  k.note(pg, loaded);
  assert.equal(k.kept(), null);
});

test("the stored set is the draft now (its save landed after the page closed): nothing is unsaved", () => {
  const k = D.createDraftKeeper(), pg = PAGE();
  const e = edited();
  k.note(pg, e);
  const s = k.open(page, { ...saved, ...e.draft, rev: saved.rev + 1 }, R);
  assert.deepEqual(fields(s), []);
  assert.equal(s.save.phase, "idle");
  k.note(pg, s);
  assert.equal(k.kept(), null);
});

test("cleared by a verified Save, by Discard and by the wizard's 'Continue without saving' (drop)", () => {
  const k = D.createDraftKeeper(), pg = PAGE();
  const e = edited();
  // verified: the stored set is the draft (and even if its read-back could not become the baseline, the file holds it)
  k.note(pg, e);
  const written = { ...saved, ...e.draft, rev: saved.rev + 1 };
  k.note(pg, P.keysReducer(P.keysReducer(e, { type: "save/start" }), { type: "save/done", outcome: { kind: "verified", rev: written.rev }, stored: written }));
  assert.equal(k.kept(), null);
  k.note(pg, e);
  k.note(pg, P.keysReducer(P.keysReducer(e, { type: "save/start" }), { type: "save/done", outcome: { kind: "verified", rev: written.rev }, stored: null }));
  assert.equal(k.kept(), null);
  // Discard
  k.note(pg, e);
  k.note(pg, P.keysReducer(e, { type: "discard" }));
  assert.equal(k.kept(), null);
  // the wizard's "Continue without saving": that editor's own draft is dropped, and its unmount keeps nothing
  k.note(pg, e);
  k.drop(pg);
  k.closed(pg, e);
  assert.deepEqual(k.open(page, saved, R), start());
  // not cleared by a Save that was not confirmed: the differences stay unsaved
  k.note(pg, e);
  const unv = P.keysReducer(P.keysReducer(e, { type: "save/start" }), { type: "save/done", outcome: { kind: "unverified", reason: "r", unread: true }, stored: null });
  k.note(pg, unv);
  assert.deepEqual(k.kept()!.draft, e.draft);
  const refused = P.keysReducer(P.keysReducer(e, { type: "save/start" }), { type: "save/done", outcome: { kind: "refused", reason: "r" } });
  k.note(pg, refused);
  assert.deepEqual(k.kept()!.draft, e.draft);
});

test("N-1: each editor keeps or drops only its own draft; the page's draft under the wizard survives the wizard's Continue", () => {
  const k = D.createDraftKeeper(), pg = PAGE(), wiz = D.newOwner();
  const e = edited();
  k.note(pg, e);                                                             // the page shows D1
  // the wizard opens over the page: the same draft, now noted by the wizard's editor
  const w = k.open(page, saved, R);
  assert.deepEqual(w.draft, e.draft);
  k.note(wiz, w);
  assert.equal(k.kept()!.owner, wiz);
  // "Continue without saving" in the wizard: only the wizard's draft goes; the wizard's unmount keeps nothing
  k.drop(wiz);
  k.closed(wiz, w);
  assert.equal(k.kept(), null);
  // the page below still shows D1; leaving the page keeps it (its last state, noted on unmount)
  k.closed(pg, e);
  assert.equal(k.kept()!.owner, pg);
  assert.deepEqual(k.open(page, saved, R).draft, e.draft);
  // an editor whose draft equals its stored set clears only its own entry, never another editor's
  k.note(wiz, start());
  assert.deepEqual(k.kept()!.draft, e.draft);
  k.closed(wiz, start());
  assert.deepEqual(k.kept()!.draft, e.draft);
  k.note(pg, P.keysReducer(e, { type: "discard" }));
  assert.equal(k.kept(), null);
  // a dropped editor that is edited again (it stayed open) keeps its draft again
  k.drop(wiz);
  k.note(wiz, e);
  assert.equal(k.kept()!.owner, wiz);
  k.closed(wiz, e);
  assert.equal(k.kept()!.owner, wiz);
});

test("N-4: a Save that dropped items no longer available counts as landed: the editor opens with nothing unsaved", () => {
  const k = D.createDraftKeeper(), pg = PAGE();
  // a stored label the catalog retired (Double Stab on D), kept in the draft; the Save drops it (spec 4.1)
  const base = { ...saved, items: { ...saved.items, KeyD: "double_stab" } };
  const e = P.keysReducer(P.initialKeysState(page, base, R), { type: "role", role: "attack", name: "c" });
  assert.equal(e.draft.items.KeyD, "double_stab");
  k.note(pg, e);
  const written = { ...base, ...K.keptDraft(e.draft, R.catalog), rev: base.rev + 1 };
  assert.equal(written.items.KeyD, undefined);
  const s = k.open(page, written, R);
  assert.equal(s.save.phase, "idle");                                        // not "changed in another place"
  assert.deepEqual(fields(s), []);
});

test("N-2: 'changed in another place' stays until 'Load the saved keys': edits and Discard keep its warning and Save blocked", () => {
  const k = D.createDraftKeeper(), pg = PAGE();
  k.note(pg, edited());
  const now = { ...saved, rev: saved.rev + 1, hp_potion_pct: 60 };
  let s = k.open(page, now, R);
  assert.ok(P.staleBase(s));
  for (const a of [{ type: "item", target: "draft", code: "KeyQ", id: "haste" }, { type: "role", role: "attack", name: "x" },
    { type: "hp/pct", value: 70 }, { type: "reset" }, { type: "discard" }] as const) {
    s = P.keysReducer(s, a);
    assert.ok(P.staleBase(s), a.type);
    assert.deepEqual(s.save, { phase: "done", outcome: { kind: "changed_elsewhere", rev: now.rev, away: true } }, a.type);
  }
  // after a Save's revision refusal the same (5.5)
  let t = P.keysReducer(P.keysReducer(edited(), { type: "save/start" }), { type: "save/done", outcome: { kind: "changed_elsewhere", rev: 9 } });
  t = P.keysReducer(t, { type: "item", target: "draft", code: "KeyQ", id: "haste" });
  assert.ok(P.staleBase(t));
  // only "Load the saved keys" ends it
  const loaded = P.keysReducer(s, { type: "load", saved: now });
  assert.equal(P.staleBase(loaded), false);
  assert.equal(loaded.save.phase, "idle");
  // any other finished message still ends at the next edit
  const refused = P.keysReducer(P.keysReducer(edited(), { type: "save/start" }), { type: "save/done", outcome: { kind: "refused", reason: "r" } });
  assert.equal(P.keysReducer(refused, { type: "item", target: "draft", code: "KeyQ", id: "haste" }).save.phase, "idle");
});

test("wiring: the host opens through the keeper, notes every change and its last state on unmount; the wizard drops only its own", () => {
  const host = fs.readFileSync(new URL("../src/screens/keyboard.tsx", import.meta.url), "utf8");
  assert.match(host, /draftKeeper\.open\(pageDataOf\(load\.view, load\.received, host\), load\.view\.stored, load\.received\)/);
  assert.match(host, /useEffect\(\(\) => \{ draftKeeper\.note\(owner, state\); \}, \[state\.saved, state\.draft, state\.save\]\)/);
  assert.match(host, /const last = useRef\(state\);\s*last\.current = state;/);
  assert.match(host, /useEffect\(\(\) => \(\) => draftKeeper\.closed\(owner, last\.current\), \[owner\]\);/);
  assert.match(host, /const \[owner\] = useState\(newOwner\);\s*const leave = useCallback\(\(\) => draftKeeper\.drop\(owner\), \[owner\]\);/);
  assert.match(host, /<LeaveCtx\.Provider value=\{leave\}>/);
  assert.doesNotMatch(host, /initialKeysState/);                            // no second way to open the editor
  const steps = fs.readFileSync(new URL("../src/screens/onboarding/steps.tsx", import.meta.url), "utf8");
  assert.match(steps, /const leaveWithoutSaving = useLeaveWithoutSaving\(\);/);
  assert.match(steps, /const reply = \(leave: boolean\) => \{\s*if \(leave\) leaveWithoutSaving\(\);/);
  assert.doesNotMatch(steps, /draftKeeper\./);                              // never the whole keeper
  assert.equal("clear" in D.draftKeeper, false);
});
