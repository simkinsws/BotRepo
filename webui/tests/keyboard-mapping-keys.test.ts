/* Keyboard Mapping, one-page model (revision 2 with the owner's corrections, 2026-12-09): the item catalog, the
   character key set (diff, validation, full-value echo comparison, board states), the CANDIDATE complete-keyboard save
   encoding (round trip, worst-case size under the bridge limit), the save outcomes, the import review and the page
   reducer. PREVIEW model only: nothing here calls the bridge. Run: npm test. */
import "./keyboard-mapping.resolve.ts";
import { test } from "node:test";
import assert from "node:assert/strict";

const B = await import("../src/features/keyboard-mapping/state/backendKeys.ts");
const C = await import("../src/features/keyboard-mapping/state/itemCatalog.ts");
const K = await import("../src/features/keyboard-mapping/state/characterKeys.ts");
const E = await import("../src/features/keyboard-mapping/state/saveEncoding.ts");
const F = await import("../src/features/keyboard-mapping/state/saveFlow.ts");
const I = await import("../src/features/keyboard-mapping/state/keysImport.ts");
const P = await import("../src/features/keyboard-mapping/state/keysPage.ts");
const M = await import("../src/features/keyboard-mapping/preview/mockData.ts");
const L = await import("../src/features/keyboard-mapping/state/keyboardLayout.ts");
const { CMD_MAX_LEN, createCommands } = await import("../src/bridge/core.ts");

const cat = C.MOCK_CATALOG;
const rules = M.MOCK_RULES;
const saved = M.MOCK_SAVED;
const draft0 = () => K.draftOf(saved);

// ------------------------------------------------------------------------------------------------ backend names
test("backend key names: the 38 pressable names map one to one onto layout keys", () => {
  assert.equal(B.PRESSABLE_NAMES.length, 38);
  for (const n of B.PRESSABLE_NAMES) {
    const code = B.codeOf(n)!;
    assert.ok(L.KEY_BY_ID.has(code), `${n} -> ${code}`);
    assert.equal(B.backendOf(code), n);
  }
  assert.equal(B.codeOf("ctrl"), "ControlLeft");                             // the LEFT modifiers
  assert.equal(B.backendOf("ControlRight"), null);
  assert.equal(B.backendOf("F12"), null);                                    // never pressable
  for (const n of [...rules.allowedAttack, ...rules.allowedHp]) assert.ok(B.PRESSABLE_NAMES.includes(n), n);
});

// ------------------------------------------------------------------------------------------------ catalog
test("catalog: the mock catalog is consistent, with the generic entries and one app entry", () => {
  assert.deepEqual(C.catalogProblems(cat), []);
  for (const id of ["other_skill", "other_buff", "other_potion"]) assert.ok(C.itemsById(cat).has(id), id);
  assert.equal(cat.items.filter((x) => x.kind === "app").length, 1);
  for (const x of cat.items) assert.match(x.id, /^[a-z][a-z0-9_]{0,23}$/);
});

test("catalog: problems are found (duplicate id, long id, potion role on a skill, no generic entry)", () => {
  const bad = { version: "t", items: [...cat.items, { ...cat.items[0] },
    { id: "a_very_long_identifier_over_24", name: "Long", kind: "skill", icon: "zap", role: "none", clients: ["cosmic"] },
    { id: "odd", name: "Odd", kind: "skill", icon: "zap", role: "hp_potion", clients: ["cosmic"] }] } as const;
  const p = C.catalogProblems(bad as never).join(" | ");
  assert.match(p, /duplicate/i);
  assert.match(p, /a_very_long_identifier_over_24/);
  assert.match(p, /odd/);
  const noGeneric = { version: "t", items: cat.items.filter((x) => x.id !== "other_buff") };
  assert.match(C.catalogProblems(noGeneric).join(" "), /other_buff/);
});

test("catalog search: by name, grouped by kind, the app entry never offered", () => {
  const all = C.searchItems(cat, "");
  assert.deepEqual(all.map((g) => g.kind), C.KIND_ORDER.filter((k) => k !== "app" && all.some((g) => g.kind === k)));
  assert.ok(!all.some((g) => g.items.some((x) => x.kind === "app")));
  const pot = C.searchItems(cat, "potion");
  assert.ok(pot.every((g) => g.kind === "potion"), JSON.stringify(pot.map((g) => g.kind)));
  assert.ok(pot[0].items.some((x) => x.id === "red_potion"));
  const lucky = C.searchItems(cat, "LUCKY");
  assert.deepEqual(lucky.flatMap((g) => g.items.map((x) => x.id)), ["lucky_seven"]);
  assert.deepEqual(C.searchItems(cat, "no such item"), []);
});

// ------------------------------------------------------------------------------------------------ diff
test("diff: roles first, then items in layout order; describeChange words", () => {
  let d = draft0();
  d = { ...d, attack_key: "ctrl" };
  d = K.withItem(d, "Digit1", "orange_potion");
  d = K.withItem(d, "KeyX", null);
  const ch = K.diffKeys(saved, d);
  assert.deepEqual(ch.map((c) => (c.kind === "role" ? c.field : c.code)), ["attack_key", "Digit1", "KeyX"]);
  assert.deepEqual(ch.map((c) => K.describeChange(c, cat)),
    ["Attack key: Z → L Ctrl", "1: Orange Potion", "X: Dark Sight → none"]);
  assert.ok(K.sameKeys(saved, draft0()));
  assert.ok(!K.sameKeys(saved, d));
});

// ------------------------------------------------------------------------------------------------ validation
test("validation: the saved mock is valid; F12, unknown items and role keys outside page data are errors", () => {
  assert.deepEqual(K.checkDraft(draft0(), rules, cat).errors, []);
  const codes = (d: ReturnType<typeof draft0>) => K.checkDraft(d, rules, cat).errors.map((p) => p.code);
  assert.deepEqual(codes(K.withItem(draft0(), "F12", "haste")), ["reserved"]);
  assert.deepEqual(codes(K.withItem(draft0(), "KeyQ", "no_such_item")), ["unknown-item"]);
  assert.deepEqual(codes(K.withItem(draft0(), "KeyQ", "emergency_stop")), ["not-placeable"]);
  assert.deepEqual(codes({ ...draft0(), attack_key: "alt" }), ["attack-key"]);          // alt is refused for combat
  assert.deepEqual(codes({ ...draft0(), attack_key: "q" }), ["attack-key"]);
  assert.deepEqual(codes({ ...draft0(), hp_potion_key: "ctrl" }), ["hp-key"]);
  assert.deepEqual(codes({ ...draft0(), hp_potion_key: "z" }), ["role-conflict"]);
  assert.deepEqual(codes({ ...draft0(), hp_potion_pct: 30 }), ["hp-level"]);            // must be ABOVE the 30 % stop
  assert.deepEqual(codes({ ...draft0(), hp_potion_pct: 96 }), ["hp-level"]);
  assert.deepEqual(codes({ ...draft0(), hp_potion_key: "", hp_potion_pct: 10 }), []);  // no HP key: the level is unused
});

test("validation: the allowed role keys come from page data, not from constants", () => {
  const narrow = { ...rules, allowedAttack: ["ctrl"] };
  assert.deepEqual(K.checkDraft(draft0(), narrow, cat).errors.map((p) => p.code), ["attack-key"]);
  const wide = { ...rules, allowedAttack: [...rules.allowedAttack, "q"] };
  assert.deepEqual(K.checkDraft({ ...draft0(), attack_key: "q" }, wide, cat).errors, []);
});

test("validation: advisories never block (HP key on a skill, attack key on a potion, the jump key)", () => {
  const r1 = K.checkDraft({ ...draft0(), hp_potion_key: "x" }, rules, cat);
  assert.deepEqual(r1.errors, []);
  assert.deepEqual(r1.advisories.map((p) => p.code), ["hp-on-other"]);
  const r2 = K.checkDraft({ ...K.withItem(draft0(), "KeyZ", "red_potion") }, rules, cat);
  assert.deepEqual(r2.advisories.map((p) => p.code), ["attack-on-potion"]);
  const r3 = K.checkDraft(K.withItem(draft0(), "AltLeft", "haste"), rules, cat);
  assert.deepEqual(r3.advisories.map((p) => p.code), ["jump-key"]);
  assert.deepEqual(r3.errors, []);
});

// ------------------------------------------------------------------------------------------------ echo comparison
test("echo comparison: every value counts, in both directions; a count is never enough", () => {
  const d = K.withItem(draft0(), "Digit1", "orange_potion");
  const ok: typeof saved = { ...saved, ...d, rev: 8 };
  assert.deepEqual(K.echoMismatches(ok, d, { character: M.MOCK_CHARACTER, rev: 8 }), []);
  // the same number of items, one of them different
  const swapped = { ...ok, items: { ...ok.items, Digit1: "white_potion" } };
  assert.equal(Object.keys(swapped.items).length, Object.keys(d.items).length);
  assert.deepEqual(K.echoMismatches(swapped, d, { character: M.MOCK_CHARACTER, rev: 8 }), ["item Digit1"]);
  // an extra item on disk, a missing one, a role, the level, the revision, the character
  assert.deepEqual(K.echoMismatches({ ...ok, items: { ...ok.items, KeyQ: "haste" } }, d, { character: M.MOCK_CHARACTER, rev: 8 }), ["item KeyQ"]);
  const less = { ...ok.items }; delete (less as Record<string, string>).KeyA;
  assert.deepEqual(K.echoMismatches({ ...ok, items: less }, d, { character: M.MOCK_CHARACTER, rev: 8 }), ["item KeyA"]);
  assert.deepEqual(K.echoMismatches({ ...ok, attack_key: "x", hp_potion_pct: 60 }, d, { character: M.MOCK_CHARACTER, rev: 8 }),
    ["attack_key", "hp_potion_pct"]);
  assert.deepEqual(K.echoMismatches(ok, d, { character: M.MOCK_CHARACTER, rev: 9 }), ["revision"]);
  assert.deepEqual(K.echoMismatches({ ...ok, character: M.OTHER_CHARACTER }, d, { character: M.MOCK_CHARACTER, rev: 8 }), ["character"]);
});

// ------------------------------------------------------------------------------------------------ board states
test("board states: roles, fixed keys, F12, items, free keys and keys the bot cannot press", () => {
  const d = draft0();
  const v = K.keyViews(d, saved, rules, cat, K.checkDraft(d, rules, cat));
  assert.equal(v.size, L.KEYS.length);
  assert.deepEqual([v.get("KeyZ")!.visual, v.get("KeyZ")!.bot, v.get("KeyZ")!.iconId], ["bot", true, "skill-burst"]);
  assert.equal(v.get("Delete")!.visual, "bot");
  for (const c of ["ArrowLeft", "ArrowUp", "AltLeft"]) assert.deepEqual([v.get(c)!.visual, v.get(c)!.lock], ["fixed", true], c);
  assert.deepEqual([v.get("F12")!.visual, v.get("F12")!.lock, v.get("F12")!.assigned], ["reserved", true, false]);
  assert.deepEqual([v.get("KeyX")!.visual, v.get("KeyX")!.dim], ["item", false]);
  assert.match(v.get("KeyX")!.tip, /not used by the bot/);
  assert.deepEqual([v.get("KeyI")!.visual, v.get("KeyI")!.dim], ["item", true]);          // the bot never presses I
  assert.deepEqual([v.get("KeyQ")!.visual, v.get("KeyQ")!.dim], ["unassigned", false]);
  assert.deepEqual([v.get("F5")!.visual, v.get("F5")!.dim], ["unassigned", true]);
  assert.ok(![...v.values()].some((x) => x.changed));
});

test("board states: changes, conflicts and advisories are marked on their keys", () => {
  let d = { ...draft0(), attack_key: "ctrl" };
  d = K.withItem(d, "Digit1", "orange_potion");
  const v = K.keyViews(d, saved, rules, cat, K.checkDraft(d, rules, cat));
  for (const c of ["KeyZ", "ControlLeft", "Digit1"]) assert.equal(v.get(c)!.changed, true, c);
  assert.equal(v.get("KeyZ")!.visual, "item");
  assert.equal(v.get("ControlLeft")!.visual, "bot");
  const bad = { ...draft0(), hp_potion_key: "z" };
  const w = K.keyViews(bad, saved, rules, cat, K.checkDraft(bad, rules, cat));
  assert.equal(w.get("KeyZ")!.conflict, true);
  assert.equal(w.get("KeyZ")!.advisory, true);
});

test("bot use words: the attack key never claims a skill, items on other keys are not used by the bot", () => {
  const d = draft0();
  const s = M.MOCK_PAGE.status;
  const z = K.botUseText("KeyZ", d, rules, s);
  assert.match(z, /presses Z to attack/);
  assert.doesNotMatch(z, /Lucky Seven|skill/i);
  assert.equal(K.botUseText("KeyX", d, rules, s), "Not used by the bot.");
  assert.match(K.botUseText("Delete", d, rules, s), /Not used now: HP potions are Off/);
  assert.match(K.botUseText("F12", d, rules, s), /Emergency stop/);
  assert.match(K.botUseText("AltLeft", d, rules, s), /Fixed: the bot jumps/);
  assert.equal(K.botUseText("KeyI", d, rules, s), "The bot never presses this key.");
  assert.deepEqual(K.whenUsed("mp_potion", s), { used: false, text: "Not authorized" });
  assert.equal(K.whenUsed("attack", { ...s, attack: "off" }).used, false);
});

// ------------------------------------------------------------------------------------------------ candidate encoding
test("candidate encoding: the complete keyboard round-trips through the positional string", () => {
  const d = K.withItem(draft0(), "Numpad9", "other_potion");
  const args = E.buildSaveArgs(d, { character: M.MOCK_CHARACTER, baseRev: 7, catalog: cat });
  assert.ok(args.ok);
  if (!args.ok) return;
  assert.equal(args.value.items.length, E.ITEMS_LEN);
  assert.equal(E.ITEMS_LEN, 208);
  const back = E.parseSaveArgs(args.value, cat);
  assert.ok(back.ok);
  if (back.ok) assert.ok(K.sameKeys(back.value, d));
  // an empty keyboard is all zeros
  const none = E.encodeItems({}, cat);
  assert.ok(none.ok && /^0+$/.test(none.value));
});

test("candidate encoding: refuses F12, unknown items, a foreign layout or catalog version and bad strings", () => {
  assert.deepEqual(E.encodeItems({ F12: "haste" }, cat), { ok: false, error: "F12 never holds an item" });
  assert.equal(E.encodeItems({ KeyQ: "nope" }, cat).ok, false);
  assert.equal(E.encodeItems({ KeyQ: "emergency_stop" }, cat).ok, false);
  assert.equal(E.encodeItems({ NotAKey: "haste" }, cat).ok, false);
  const args = E.buildSaveArgs(draft0(), { character: M.MOCK_CHARACTER, baseRev: 7, catalog: cat });
  assert.ok(args.ok);
  if (!args.ok) return;
  assert.equal(E.parseSaveArgs({ ...args.value, layout: "iso105-1" }, cat).ok, false);
  assert.equal(E.parseSaveArgs({ ...args.value, catalog: "mock-0" }, cat).ok, false);
  assert.equal(E.decodeItems("00", cat).ok, false);
  assert.equal(E.decodeItems("Z".repeat(E.ITEMS_LEN), cat).ok, false);
  const f12 = L.KEYS.findIndex((k) => k.id === "F12");
  const withF12 = "0".repeat(f12 * 2) + "01" + "0".repeat(E.ITEMS_LEN - f12 * 2 - 2);
  assert.deepEqual(E.decodeItems(withF12, cat), { ok: false, error: "F12 never holds an item" });
  const unknown = "zz" + "0".repeat(E.ITEMS_LEN - 2);
  assert.equal(E.decodeItems(unknown, cat).ok, false);
});

test("candidate encoding: the worst-case complete keyboard command stays under the bridge's 2000 characters", () => {
  // a full catalog (1,295 entries, the encoding's maximum), every key except F12 holding the LAST entry, the longest
  // backend names, a 64-character fingerprint, a 24-character catalog version, large id and revision
  const big = { version: "v".repeat(24), items: Array.from({ length: E.MAX_CATALOG }, (_, i) =>
    ({ id: `item_${i}`, name: `Item ${i}`, kind: "skill" as const, icon: "zap", role: "none" as const, clients: ["cosmic" as const] })) };
  const last = big.items[big.items.length - 1].id;
  const items = Object.fromEntries(L.KEYS.filter((k) => k.id !== "F12").map((k) => [k.id, last]));
  const d = { attack_key: "pagedown", hp_potion_key: "pagedown", hp_potion_pct: 95, items };
  const args = E.buildSaveArgs(d, { character: { fp: "f".repeat(64), label: "x" }, baseRev: 2 ** 31 - 1, catalog: big });
  assert.ok(args.ok);
  if (!args.ok) return;
  assert.equal(args.value.items.length, E.ITEMS_LEN);
  const body = E.commandBody(Number.MAX_SAFE_INTEGER, args.value);
  assert.equal(CMD_MAX_LEN, 2000);
  assert.ok(body.length < CMD_MAX_LEN, `${body.length} characters`);
  assert.ok(body.length <= 600, `${body.length} characters (expected about 520)`);
  // the bridge's own sender accepts it (a recording writer: nothing leaves the test)
  const lines: string[] = [];
  const cmds = createCommands((l) => lines.push(l), { set: () => 0, clear: () => {} });
  void cmds.send(E.SAVE_CMD, args.value as unknown as Record<string, unknown>);
  assert.equal(lines.length, 1);
  // for comparison: the same keyboard as an item map by key name would not fit
  assert.ok(JSON.stringify(Object.fromEntries(Object.keys(items).map((k) => [k, "x".repeat(24)]))).length > CMD_MAX_LEN);
});

// ------------------------------------------------------------------------------------------------ save outcomes
const ctxFor = (d: ReturnType<typeof draft0>) => ({ draft: d, baseRev: saved.rev, character: M.MOCK_CHARACTER, catalog: cat });
const argsFor = (d: ReturnType<typeof draft0>) => {
  const a = E.buildSaveArgs(d, { character: M.MOCK_CHARACTER, baseRev: saved.rev, catalog: cat });
  if (!a.ok) throw new Error(a.error);
  return a.value;
};

test("save outcomes: every mock reply is classified as its kind, with the documented words", () => {
  const d = K.withItem({ ...draft0(), attack_key: "ctrl" }, "Digit1", "orange_potion");
  const kinds = M.MOCK_OUTCOMES.map((o) => {
    const r = M.mockReply(argsFor(d), o.value, saved);
    let out = F.classifyReply(r.reply, ctxFor(d));
    if (out.kind === "no_answer") out = F.classifyRecheck(r.after, ctxFor(d));
    return [o.value, out.kind];
  });
  assert.deepEqual(kinds, [["saved", "saved"], ["refused", "refused"], ["warning", "warning"], ["noanswer", "not_saved"],
    ["noanswer-saved", "saved"], ["stale", "stale"], ["character", "character"]]);
  const words = (o: Parameters<typeof F.outcomeText>[0]) => F.outcomeText(o);
  assert.match(words({ kind: "refused", reason: "x" }).text, /^Nothing was saved: x/);
  const w = words({ kind: "warning", rev: 8, step: "the open map was not updated", todo: "Reopen it." });
  assert.equal(w.commit, true);
  assert.doesNotMatch(w.text, /nothing (was )?(saved|written)/i);
  assert.match(w.text, /saved and checked \(revision 8\).*the open map was not updated.*Reopen it\./);
  assert.equal(words({ kind: "stale", rev: 9 }).action, "load");
  assert.equal(words({ kind: "character", label: "c", written: true }).commit, false);
  assert.match(words({ kind: "no_answer" }).text, /Checking what is saved/);
  for (const o of [{ kind: "saved", rev: 8 }, { kind: "refused", reason: "r" }, { kind: "stale", rev: 9 }] as const) {
    assert.doesNotMatch(words(o).text, /part of them|first/i);                // never "save part of them first"
  }
});

test("save outcomes: an ok reply that differs from the draft in one value is NOT saved", () => {
  const d = K.withItem(draft0(), "Digit1", "orange_potion");
  const r = M.mockReply(argsFor(d), "saved", saved);
  assert.ok(r.reply && r.reply.ok);
  if (!r.reply || !r.reply.ok) return;
  const other = K.withItem(draft0(), "Digit1", "white_potion");                // same count, another item
  const got = F.classifyReply(r.reply, ctxFor(other));
  assert.deepEqual(got, { kind: "mismatch", fields: ["item Digit1"] });
  assert.equal(F.outcomeText(got).commit, false);
  // a reply at the wrong revision is not saved either
  const at9 = { ...r.reply, echo: { ...r.reply.echo, rev: 9 } };
  assert.deepEqual(F.classifyReply(at9, ctxFor(d)), { kind: "mismatch", fields: ["revision"] });
});

test("save outcomes: after no answer, the re-read decides", () => {
  const d = K.withItem(draft0(), "Digit1", "orange_potion");
  const written = { ...saved, ...d, rev: 8 };
  assert.deepEqual(F.classifyRecheck(written, ctxFor(d)), { kind: "saved", rev: 8, afterCheck: true });
  assert.equal(F.classifyRecheck(saved, ctxFor(d)).kind, "not_saved");
  assert.equal(F.classifyRecheck(null, ctxFor(d)).kind, "not_saved");
  assert.deepEqual(F.classifyRecheck({ ...written, items: {} }, ctxFor(d)), { kind: "stale", rev: 8 });
  assert.deepEqual(F.classifyRecheck(M.MOCK_ELSEWHERE, ctxFor(d)), { kind: "stale", rev: 9 });
  assert.equal(F.classifyRecheck(M.MOCK_OTHER_SET, ctxFor(d)).kind, "character");
});

// ------------------------------------------------------------------------------------------------ import review
test("import review: found ticked, check none ticked, F12 and fixed keys not applied, roles never pre-selected", () => {
  const v = I.buildReview(M.MOCK_SCAN, draft0(), rules, cat);
  const row = (c: string) => v.rows.find((x) => x.code === c)!;
  assert.deepEqual([row("ShiftLeft").status, row("ShiftLeft").ticked], ["found", false]);  // already Haste: nothing to do
  assert.deepEqual([row("PageDown").status, row("PageDown").ticked], ["found", true]);
  assert.deepEqual([row("KeyX").status, row("KeyX").ticked, row("KeyX").item], ["check", false, null]);
  assert.deepEqual(row("KeyC").candidates, []);
  assert.deepEqual([row("F12").status, row("F12").ticked], ["not_applied", false]);
  assert.deepEqual([row("AltLeft").status, row("AltLeft").ticked], ["not_applied", false]);
  assert.match(row("AltLeft").note!, /bot jumps with L Alt/);
  assert.ok(v.roles.length > 0);
  assert.ok(v.roles.every((r) => r.use === false));
  assert.deepEqual(v.roles.map((r) => [r.role, r.code]),
    [["attack", "ControlLeft"], ["hp_potion", "Digit1"], ["hp_potion", "End"], ["hp_potion", "PageDown"]]);
  const n = I.countReview(v);
  assert.equal(I.countLine(n), `${n.found} found · ${n.check} to check · ${n.notApplied} not applied · ${n.empty} empty`);
  assert.deepEqual([n.found, n.check, n.notApplied], [9, 3, 2]);
  assert.equal(n.found + n.check + n.notApplied + n.empty, M.MOCK_SCAN.length);
  // empty keys are shown only where the draft holds an item (the only ones Apply could clear)
  assert.deepEqual(I.visibleRows(v).filter((x) => x.status === "empty").map((x) => x.code), ["KeyI", "KeyK"]);
});

test("import apply: only ticked or chosen rows and used roles change the DRAFT; F12 and fixed keys never", () => {
  const d = draft0();
  let v = I.buildReview(M.MOCK_SCAN, d, rules, cat);
  assert.deepEqual(I.applyReview(d, I.tickRow(v, "F12", true)).items.F12, undefined);
  v = I.tickRow(v, "KeyX", true);                                            // a Check row cannot be ticked unchosen
  assert.equal(v.rows.find((x) => x.code === "KeyX")!.ticked, false);
  v = I.chooseRow(v, "KeyX", "other_skill");
  v = I.tickRow(v, "Digit1", false);
  v = I.tickRow(v, "KeyI", true);                                            // clear I
  const pgdn = v.roles.findIndex((r) => r.code === "PageDown");
  v = I.setRoleUse(v, pgdn, true);
  const next = I.applyReview(d, v);
  assert.equal(next.items.KeyX, "other_skill");
  assert.equal(next.items.PageDown, "white_potion");
  assert.equal(next.items.Digit1, undefined);
  assert.equal(next.items.KeyI, undefined);
  assert.equal(next.items.AltLeft, "jump");                                  // fixed key unchanged
  assert.equal(next.hp_potion_key, "pagedown");
  assert.equal(next.attack_key, d.attack_key);                               // a role suggestion not used
  assert.equal(I.pendingApply(d, v), K.diffKeys(d, next).length);
  // one suggestion per role
  const both = I.setRoleUse(I.setRoleUse(v, 1, true), 2, true);
  assert.deepEqual(both.roles.map((r) => r.use), [false, false, true, false]);
});

// ------------------------------------------------------------------------------------------------ page reducer
const start = () => P.initialKeysState(M.MOCK_PAGE, saved, cat);

test("page: edits change the draft only; Discard restores the saved keys; Reset gives the defaults (draft only)", () => {
  let s = start();
  s = P.keysReducer(s, { type: "item", target: "draft", code: "Digit1", id: "orange_potion" });
  s = P.keysReducer(s, { type: "role", role: "attack", name: "ctrl" });
  assert.equal(K.diffKeys(s.saved, s.draft).length, 2);
  assert.equal(s.saved, saved);
  s = P.keysReducer(s, { type: "discard" });
  assert.ok(K.sameKeys(s.saved, s.draft));
  s = P.keysReducer(s, { type: "reset" });
  assert.deepEqual(s.draft, { ...rules.defaults, items: {} });
  assert.equal(s.saved, saved);
  assert.equal(P.keysReducer(s, { type: "item", target: "draft", code: "F12", id: "haste" }), s);
  assert.equal(P.keysReducer(s, { type: "picker/open", target: "draft", code: "F12" }).picker, null);
});

test("page: a running bot disables every edit", () => {
  let s = P.keysReducer(start(), { type: "page", page: { running: true } });
  const before = s.draft;
  for (const a of [{ type: "item", target: "draft", code: "KeyQ", id: "haste" }, { type: "role", role: "attack", name: "x" },
    { type: "hp/pct", value: 60 }, { type: "reset" }, { type: "save/start" }, { type: "import/open" }] as const) {
    s = P.keysReducer(s, a);
  }
  assert.equal(s.draft, before);
  assert.equal(s.save.phase, "idle");
  assert.equal(s.importing, null);
});

test("page: a committed save becomes the baseline; a refused one keeps the draft", () => {
  let s = P.keysReducer(start(), { type: "item", target: "draft", code: "Digit1", id: "orange_potion" });
  const d = s.draft;
  s = P.keysReducer(s, { type: "save/start" });
  assert.equal(s.save.phase, "saving");
  const refused = P.keysReducer(s, { type: "save/done", outcome: { kind: "refused", reason: "r" } });
  assert.equal(refused.draft, d);
  assert.equal(refused.saved, saved);
  const written = { ...saved, ...d, rev: 8 };
  const ok = P.keysReducer(s, { type: "save/done", outcome: { kind: "saved", rev: 8 }, saved: written });
  assert.equal(ok.saved.rev, 8);
  assert.ok(K.sameKeys(ok.saved, ok.draft));
  assert.equal(ok.toasts.length, 1);
  const warned = P.keysReducer(s, { type: "save/done", outcome: { kind: "warning", rev: 8, step: "s", todo: "t" }, saved: written });
  assert.equal(warned.saved.rev, 8);
  const other = P.keysReducer(s, { type: "save/done", outcome: { kind: "character", label: "c", written: true }, saved: written });
  assert.equal(other.saved, saved);                                          // never adopted as this character's keys
  // editing after a finished save clears its message
  const again = P.keysReducer(refused, { type: "item", target: "draft", code: "KeyQ", id: "haste" });
  assert.equal(again.save.phase, "idle");
});

test("page: import from the game: scan, review, apply to the draft; Cancel drops everything", () => {
  let s = P.keysReducer(start(), { type: "import/open" });
  assert.deepEqual([s.importing!.step, s.importing!.source], ["source", "game"]);
  s = P.keysReducer(s, { type: "import/scanned", level: 2, cells: M.MOCK_SCAN, picture: "p" });
  assert.equal(s.importing!.step, "review");
  s = P.keysReducer(s, { type: "item", target: "import", code: "KeyX", id: "dark_sight" });
  const cancelled = P.keysReducer(s, { type: "import/cancel" });
  assert.equal(cancelled.importing, null);
  assert.ok(K.sameKeys(cancelled.draft, saved));
  const applied = P.keysReducer(s, { type: "import/apply" });
  assert.equal(applied.importing, null);
  assert.equal(applied.draft.items.KeyX, "dark_sight");
  assert.equal(applied.draft.items.PageDown, "white_potion");
  assert.equal(applied.saved, saved);                                        // never saved by the import
  assert.equal(applied.draft.attack_key, saved.attack_key);
});

test("page: import level 1 (no suggestions): the user's own picks, applied together", () => {
  let s = P.keysReducer(start(), { type: "import/open" });
  s = P.keysReducer(s, { type: "import/source", source: "file" });
  s = P.keysReducer(s, { type: "import/file", name: "keys.png" });
  s = P.keysReducer(s, { type: "import/scanned", level: 1, cells: [], picture: "p" });
  assert.equal(s.importing!.step, "level1");
  s = P.keysReducer(s, { type: "item", target: "import", code: "KeyQ", id: "haste" });
  s = P.keysReducer(s, { type: "item", target: "import", code: "KeyX", id: null });
  s = P.keysReducer(s, { type: "item", target: "import", code: "F12", id: "haste" });
  assert.ok(K.sameKeys(s.draft, saved));
  s = P.keysReducer(s, { type: "import/apply" });
  assert.equal(s.draft.items.KeyQ, "haste");
  assert.equal(s.draft.items.KeyX, undefined);
  assert.equal(s.draft.items.F12, undefined);
});
