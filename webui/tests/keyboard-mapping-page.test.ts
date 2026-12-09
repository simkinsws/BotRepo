/* Keyboard Mapping, one-page PREVIEW states (spec revision 3, 7.7): every named state builds through the page's own
   reducer and save classification and shows what its name says; and the one-page editor has no file input, no drop
   zone and no bridge call (the screenshot file is opened by Python in the design, 9.4). Run: npm test. */
import "./keyboard-mapping.resolve.ts";
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const X = await import("../src/features/keyboard-mapping/preview/fixtures.ts");
const P = await import("../src/features/keyboard-mapping/state/keysPage.ts");
const K = await import("../src/features/keyboard-mapping/state/characterKeys.ts");
const F = await import("../src/features/keyboard-mapping/state/saveKeys.ts");

const fx = (name: string) => X.previewFixture(`?state=${name}`);

test("every state named in spec 7.7 (3.3) exists in the preview, plus the picker, the role-key dialog and the wizard", () => {
  assert.deepEqual([...X.PAGE_STATES], ["loading", "no-character-profile", "per-map-keys", "saved-character", "calibration-changed",
    "keys-unreadable", "items-unreadable", "running", "unsaved", "role-conflict", "advisory-skill-on-attack", "item-no-longer-available",
    "other-client-item", "capability-off", "no-map"]);
  // 7.7's save states, plus save-earlier-landed (5.5's revision refusal whose check finds the page's own earlier save);
  // revision 3's save-step-failed no longer exists
  assert.deepEqual([...X.SAVE_STATES], ["saving", "save-verified", "save-unverified", "save-refused", "save-not-saved", "save-checking",
    "save-no-answer", "changed-elsewhere", "save-earlier-landed"]);
  assert.ok(!(X.PREVIEW_STATES as readonly string[]).includes("save-step-failed"));
  // D-7 decided (c): the skill on the attack key is an advisory, not pending; the refused label shows in the existing
  // error state (role-conflict: Ctrl labelled Red Potion)
  const adv = fx("advisory-skill-on-attack").state;
  const c = K.checkDraft(adv.draft, adv.page.rules, adv.received.catalog);
  assert.deepEqual([c.errors, c.advisories.map((p) => p.code)], [[], ["attack-on-skill"]]);
  const rc = fx("role-conflict").state;
  assert.deepEqual(K.checkDraft(rc.draft, rc.page.rules, rc.received.catalog).errors.map((p) => p.code).sort(), ["attack-label", "role-conflict"]);
  assert.deepEqual([...X.IMPORT_STATES], ["import-source", "import-game-not-connected", "import-file-refused", "import-level1", "import-review",
    "import-suggestions-unavailable"]);
  for (const n of X.PREVIEW_STATES) assert.equal(fx(n).name, n);
  assert.equal(X.previewFixture("?state=nonsense").name, "saved-character");
  assert.equal(X.previewFixture("").name, "saved-character");
});

test("page states: each shows what its name says", () => {
  assert.equal(fx("loading").state.page.loaded, false);
  assert.equal(P.editBlock(fx("loading").state), "Waiting for the bot's data.");
  assert.equal(fx("per-map-keys").state.saved.rev, 0);
  assert.ok(fx("per-map-keys").state.page.differing.length > 0);
  assert.ok(fx("saved-character").state.saved.rev > 0);
  assert.ok(fx("calibration-changed").state.saved.calibration_changed);
  assert.equal(fx("keys-unreadable").state.saved.rev, -1);
  assert.equal(P.editBlock(fx("running").state), "Stop farming to change keys.");
  assert.equal(P.editBlock(fx("no-map").state), "Open your map first.");
  const u = fx("unsaved").state;
  assert.equal(K.diffKeys(u.saved, u.draft).length, 3);
  const c = fx("role-conflict").state;
  const check = K.checkDraft(c.draft, c.page.rules, c.received.catalog);
  assert.ok(check.errors.some((e) => e.code === "role-conflict"));
  const a = fx("advisory-skill-on-attack").state;
  assert.ok(K.checkDraft(a.draft, a.page.rules, a.received.catalog).advisories.some((x) => x.code.startsWith("attack-on-")));
  assert.equal(fx("capability-off").state.page.status.attack, "off");
  // A16: no character profile: the page says so and Save is disabled (P0 refuses it anyway)
  assert.equal(fx("no-character-profile").state.page.profile, false);
  assert.ok(fx("saved-character").state.page.profile);
  // A9: items unreadable: the roles and rev as stored, no items; Save writes them anew
  const iu = fx("items-unreadable").state;
  assert.deepEqual([iu.saved.items_unreadable, iu.saved.rev, Object.keys(iu.saved.items).length], [true, 7, 0]);
  // A15: an item no longer available is a notice, never an error; the next Save drops it
  const g = fx("item-no-longer-available").state;
  assert.deepEqual(K.checkDraft(g.draft, g.page.rules, g.received.catalog).errors, []);
  assert.deepEqual(K.unavailableItems(g.draft.items, g.received.catalog).map((x) => x.code), ["KeyX", "IntlBackslash"]);
  assert.equal(g.selected, "KeyX");
  // A11 / A18: the other client's item on a key, as a label
  const o = fx("other-client-item").state;
  assert.equal(o.draft.items.KeyS, "power_guard");
  assert.equal(o.selected, "KeyS");
});

test("save states: each is the page's own classification of one mock reply", () => {
  assert.equal(fx("saving").state.save.phase, "saving");
  assert.equal(fx("save-checking").state.save.phase, "checking");
  const kinds: Record<string, string> = {
    "save-verified": "verified", "save-unverified": "unverified", "save-refused": "refused", "save-not-saved": "not_saved",
    "save-no-answer": "silent", "changed-elsewhere": "changed_elsewhere", "save-earlier-landed": "verified",
  };
  for (const [n, kind] of Object.entries(kinds)) {
    const s = fx(n).state.save;
    assert.equal(s.phase, "done", n);
    assert.equal(s.phase === "done" && s.outcome.kind, kind, n);
    if (s.phase === "done") assert.ok(F.outcomeText(s.outcome).text.length > 0, n);
  }
  // a verified save: the draft is the saved set, nothing unsaved
  const v = fx("save-verified").state;
  assert.equal(K.diffKeys(v.saved, v.draft).length, 0);
  // refused / not saved: the draft is kept for another Save
  const r = fx("save-refused").state;
  assert.ok(K.diffKeys(r.saved, r.draft).length > 0);
  // a revision refusal whose check finds the page's own earlier save: confirmed, the draft is the baseline (A5)
  const e = fx("save-earlier-landed").state;
  assert.equal(e.save.phase === "done" && F.outcomeText(e.save.outcome).text, "Your earlier save did land (confirmed by reading it back).");
  assert.equal(K.diffKeys(e.saved, e.draft).length, 0);
  // changed in another place: nothing written by this Save, the user's draft kept, a load action
  const c = fx("changed-elsewhere").state;
  assert.ok(c.save.phase === "done" && F.outcomeText(c.save.outcome).action === "load");
  assert.ok(K.diffKeys(c.saved, c.draft).length > 0);
});

test("import states: the source step, its errors, Level 1 and the review", () => {
  assert.equal(fx("import-source").state.importing?.step, "source");
  assert.equal(fx("import-game-not-connected").state.importing?.error?.source, "game");
  assert.equal(fx("import-file-refused").state.importing?.error?.source, "file");
  const l1 = fx("import-level1").state.importing!;
  assert.equal(l1.step, "level1");
  assert.equal(l1.review, null);
  const rv = fx("import-review").state.importing!;
  assert.equal(rv.step, "review");
  assert.ok(rv.review && rv.review.rows.length > 0);
  // a bot key found in the picture is never pre-selected
  assert.ok(rv.review!.roles.every((x) => !x.use));
  const su = fx("import-suggestions-unavailable").state.importing!;
  assert.equal(su.step, "level1");
  assert.ok(su.notice && /normal size/.test(su.notice));
});

test("extras: the picker, the role-key dialog and the wizard Keys step", () => {
  assert.deepEqual(fx("item-picker").state.picker, { target: "draft", code: "KeyA", query: "" });
  assert.deepEqual(fx("role-key-dialog").state.dialog, { kind: "roleKey", role: "attack" });
  assert.equal(fx("wizard-keys").view, "wizard");
  assert.equal(fx("wizard-keys").confirmNext, false);
  assert.equal(fx("wizard-next-unsaved").confirmNext, true);
  assert.ok(K.diffKeys(fx("wizard-next-unsaved").state.saved, fx("wizard-next-unsaved").state.draft).length > 0);
  assert.equal(fx("saved-character").view, "page");
});

test("the one-page editor has no file input, no drop zone and no bridge call", () => {
  const root = "src/features/keyboard-mapping";
  const files = ["KeyboardMappingPage.tsx", ...["components", "dialogs", "state", "preview"].flatMap((d) =>
    fs.readdirSync(path.join(root, d)).map((f) => path.join(d, f)))];
  // what the page imports, transitively, from the module
  const seen = new Set<string>();
  const visit = (rel: string) => {
    if (seen.has(rel)) return;
    seen.add(rel);
    const text = fs.readFileSync(path.join(root, rel), "utf8");
    for (const m of text.matchAll(/from\s+"(\.{1,2}\/[^"]+)"/g)) {
      const base = path.normalize(path.join(path.dirname(rel), m[1]));
      const hit = [".tsx", ".ts", ""].map((x) => base + x).find((f) => files.includes(f) || f === "KeyboardMappingPage.tsx");
      if (hit && /\.tsx?$/.test(hit)) visit(hit);
    }
  };
  visit("KeyboardMappingPage.tsx");
  visit(path.join("preview", "main.tsx"));
  assert.ok(seen.size > 10, `${seen.size} files`);
  for (const f of seen) {
    const text = fs.readFileSync(path.join(root, f), "utf8");
    assert.ok(!/type=["{]?["']?file/.test(text), `${f}: a file input`);
    assert.ok(!/onDrop|onPaste|DataTransfer|FileReader/.test(text), `${f}: drop / paste / file reading`);
    assert.ok(!/from\s+"[^"]*bridge[^"]*"|sendCommand|createCommands|window\.qt|QWebChannel/.test(text), `${f}: a bridge call`);
    assert.ok(!/KeyboardMappingTabs|tabs\/|ProfileDialogs|ImportScanTab|keyboardMappingStore/.test(text), `${f}: an old four-tab part`);
  }
});

test("C-4: the revision-2 four-tab files are gone from the module (spec section 8); only the one page remains", () => {
  const root = "src/features/keyboard-mapping";
  assert.equal(fs.existsSync(path.join(root, "tabs")), false, "no tabs folder");
  for (const f of ["KeyboardMappingTabs.tsx", "ui.tsx", "state/keyboardMappingStore.tsx", "state/keyboardMappingReducer.ts",
    "state/keyboardMappingSelectors.ts", "state/keyboardMappingValidation.ts", "state/keyboardMappingFixtures.ts", "state/actionCatalog.ts",
    "state/imageValidation.ts", "preview/fixtureState.ts", "dialogs/ProfileDialogs.tsx", "dialogs/AssignKeyDialog.tsx",
    "dialogs/EditItemDialog.tsx", "dialogs/RebindDialog.tsx", "dialogs/UnsavedChangesDialog.tsx", "components/ProfileToolbar.tsx",
    "components/HeaderControls.tsx", "components/ActionBindingsPanel.tsx", "components/BindingSummary.tsx", "components/HotbarPreview.tsx",
    "components/KeyboardLegend.tsx", "components/overlays.tsx", "components/primitives.tsx", "components/useLocalImage.ts"]) {
    assert.equal(fs.existsSync(path.join(root, f)), false, `${f} is removed`);
  }
});
