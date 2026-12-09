/* Keyboard Mapping, one-page model (spec revision 3): the item catalog, the character key set (diff, validation,
   advisories, board states, the bot-use wording), the CANDIDATE wire format (round trip, refusals, worst case under the
   bridge limit), the save outcomes and their value-by-value verification, the import review and the page reducer.
   PREVIEW model only: nothing here calls the bridge. Run: npm test. */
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

type Draft = ReturnType<typeof K.draftOf>;
const cat = C.MOCK_CATALOG;
const rules = M.MOCK_RULES;
const saved = M.MOCK_SAVED;
const R = M.MOCK_RECEIVED;
const draft0 = (): Draft => K.draftOf(saved);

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
test("catalog: consistent, with permanent indices, the generic entries, kind function apart from skill", () => {
  assert.deepEqual(C.catalogProblems(cat), []);
  assert.equal(cat.version, "cosmic.3");
  for (const id of ["other_skill", "other_buff", "other_potion"]) assert.ok(C.itemsById(cat).has(id), id);
  const byId = C.itemsById(cat);
  assert.deepEqual(["attack", "jump", "pick_up"].map((id) => byId.get(id)!.kind), ["function", "function", "function"]);
  assert.equal(byId.get("lucky_seven")!.kind, "skill");
  assert.deepEqual(cat.items.filter((x) => x.suggests === "attack").map((x) => x.id), ["attack"]);
  assert.ok(cat.items.every((x) => x.suggests !== "hp_potion" || x.kind === "potion"));
});

test("catalog: problems are found (duplicate id or n, long id, suggests on the wrong kind, no generic entry)", () => {
  const bad = { version: "t", items: [...cat.items, { ...cat.items[0], n: 99 }, { ...cat.items[1], id: "jump_two" },
    { n: 100, id: "a_very_long_identifier_over_24", name: "Long", kind: "skill", icon: "zap", suggests: null, clients: ["cosmic"] },
    { n: 101, id: "odd", name: "Odd", kind: "skill", icon: "zap", suggests: "hp_potion", clients: ["cosmic"] },
    { n: 102, id: "fake_attack", name: "Fake", kind: "skill", icon: "zap", suggests: "attack", clients: ["cosmic"] }] } as const;
  const p = C.catalogProblems(bad as never).join(" | ");
  assert.match(p, /attack: duplicate id/);
  assert.match(p, /jump_two: duplicate n 2/);
  assert.match(p, /a_very_long_identifier_over_24/);
  assert.match(p, /odd: only a potion/);
  assert.match(p, /fake_attack: only the function Attack/);
  const noGeneric = { version: "t", items: cat.items.filter((x) => x.id !== "other_buff") };
  assert.match(C.catalogProblems(noGeneric).join(" "), /other_buff/);
});

test("catalog search: by name, in the picker's groups, retired entries never offered", () => {
  const all = C.searchItems(cat, "");
  assert.deepEqual(all.map((g) => g.key), ["function", "potion", "skill", "buff", "other"]);
  assert.deepEqual(all.find((g) => g.key === "other")!.items.map((x) => x.id), ["other_skill", "other_buff", "other_potion", "elixir"]);
  assert.ok(!all.some((g) => g.items.some((x) => x.retired)));
  assert.deepEqual(C.searchItems(cat, "LUCKY").flatMap((g) => g.items.map((x) => x.id)), ["lucky_seven"]);
  assert.deepEqual(C.searchItems(cat, "double").length, 0);                    // retired
  assert.ok(C.searchItems(cat, "potions").every((g) => g.key === "potion"));   // a group title
  assert.deepEqual(C.searchItems(cat, "no such item"), []);
  assert.equal(C.itemNote(C.itemsById(cat).get("haste")!), "reference only");
  assert.equal(C.itemNote(C.itemsById(cat).get("blue_potion")!), "MP: not used");
  assert.equal(C.itemNote(C.itemsById(cat).get("red_potion")!), null);
});

// ------------------------------------------------------------------------------------------------ diff
test("diff: roles first, then items in layout order; describeChange words", () => {
  const ch = K.diffKeys(saved, M.unsavedDraft());
  assert.deepEqual(ch.map((c) => (c.kind === "role" ? c.field : c.code)), ["hp_potion_pct", "Digit1", "KeyX"]);
  assert.deepEqual(ch.map((c) => K.describeChange(c, cat)), ["HP potion level: 50 % → 40 %", "1: White Potion", "X: Dark Sight → none"]);
  assert.equal(K.describeChange({ kind: "role", field: "attack_key", from: "ctrl", to: "z" }, cat), "Attack key: L Ctrl → Z");
  assert.ok(K.sameKeys(saved, draft0()));
});

// ------------------------------------------------------------------------------------------------ validation
test("validation: the stored mock is valid; F12, unknown or retired items and role keys outside page data are errors", () => {
  assert.deepEqual(K.checkDraft(draft0(), rules, cat), { errors: [], advisories: [] });
  const codes = (d: Draft) => K.checkDraft(d, rules, cat).errors.map((p) => p.code);
  assert.deepEqual(codes(K.withItem(draft0(), "F12", "haste")), ["reserved"]);
  assert.deepEqual(codes(K.withItem(draft0(), "KeyQ", "no_such_item")), ["unknown-item"]);
  assert.deepEqual(codes(K.withItem(draft0(), "KeyQ", "double_stab")), ["retired-item"]);
  assert.deepEqual(codes({ ...draft0(), attack_key: "alt" }), ["attack-key"]);          // alt is refused for combat
  assert.deepEqual(codes({ ...draft0(), hp_potion_key: "ctrl" }), ["role-conflict"]);   // one reason naming both roles
  assert.deepEqual(codes({ ...draft0(), hp_potion_key: "alt" }), ["hp-key"]);
  assert.deepEqual(codes({ ...draft0(), hp_potion_pct: 30 }), ["hp-level"]);            // must be ABOVE the 30 % stop
  assert.deepEqual(codes({ ...draft0(), hp_potion_pct: 96 }), ["hp-level"]);
  assert.deepEqual(codes({ ...draft0(), hp_potion_key: "", hp_potion_pct: 10 }), []);  // no HP key: the level is unused
  const narrow = { ...rules, allowedAttack: ["z"] };                                    // the allowed sets are page data
  assert.deepEqual(K.checkDraft(draft0(), narrow, cat).errors.map((p) => p.code), ["attack-key"]);
});

test("advisories (spec 3): worded from the game's side, never blocking", () => {
  const on = (d: Draft) => K.checkDraft(d, rules, cat);
  const skill = on(K.withItem(draft0(), "ControlLeft", "lucky_seven"));
  assert.deepEqual(skill.errors, []);
  assert.deepEqual(skill.advisories.map((p) => p.text),
    ["In your game L Ctrl holds Lucky Seven. The bot presses L Ctrl in bursts like a basic attack; it does not manage skills, cooldowns or MP."]);
  assert.match(on(K.withItem(draft0(), "ControlLeft", "haste")).advisories[0].text, /holds Haste: each attack press would cast it\./);
  assert.match(on({ ...draft0(), hp_potion_key: "insert" }).advisories[0].text, /Insert holds Blue Potion, not an HP potion/);
  assert.match(on(K.withItem(draft0(), "AltLeft", "pick_up")).advisories[0].text, /L Alt holds Pick up\. The bot jumps with L Alt\./);
  assert.deepEqual(on(K.withItem(draft0(), "ControlLeft", null)).advisories, []);       // no item: nothing to compare
});

// ------------------------------------------------------------------------------------------------ board and words
test("board states: roles, fixed keys, F12, reference items, free keys and keys the bot cannot press", () => {
  const d = draft0();
  const v = K.keyViews(d, saved, rules, cat, K.checkDraft(d, rules, cat));
  assert.equal(v.size, L.KEYS.length);
  assert.deepEqual([v.get("ControlLeft")!.visual, v.get("ControlLeft")!.bot, v.get("ControlLeft")!.iconId], ["bot", true, "sword"]);
  assert.equal(v.get("Delete")!.visual, "bot");
  for (const c of ["ArrowLeft", "ArrowUp", "AltLeft"]) assert.deepEqual([v.get(c)!.visual, v.get(c)!.lock], ["fixed", true], c);
  assert.deepEqual([v.get("F12")!.visual, v.get("F12")!.lock, v.get("F12")!.assigned], ["reserved", true, false]);
  assert.deepEqual([v.get("KeyA")!.visual, v.get("KeyA")!.bot, v.get("KeyA")!.dim], ["item", undefined, false]);
  assert.deepEqual([v.get("KeyI")!.visual, v.get("KeyI")!.dim], ["item", true]);          // the bot never presses I
  assert.deepEqual([v.get("KeyQ")!.visual, v.get("KeyQ")!.dim], ["unassigned", false]);
  assert.deepEqual([v.get("F5")!.visual, v.get("F5")!.dim], ["unassigned", true]);
  // colours: an item is lit in its kind's colour (never the free keys' grey); a role key without an item takes its role's
  assert.deepEqual(["ControlLeft", "Delete", "KeyA", "KeyI", "ArrowUp", "F12", "KeyQ"].map((c) => v.get(c)!.cat),
    ["functions", "potions", "skills", "functions", "movement", "reserved", "unassigned"]);
  for (const x of v.values()) if (x.visual === "item") assert.notEqual(x.cat, "unassigned");
  const bare = K.keyViews({ ...K.withItem(d, "ControlLeft", null), items: {} }, saved, rules, cat, K.checkDraft(d, rules, cat));
  assert.deepEqual([bare.get("ControlLeft")!.cat, bare.get("Delete")!.cat], ["functions", "potions"]);
  assert.deepEqual(Object.keys(K.ITEM_CAT).sort(), ["buff", "function", "other", "potion", "skill"]);
  assert.ok(![...v.values()].some((x) => x.changed));
  const u = M.unsavedDraft();
  const w = K.keyViews(u, saved, rules, cat, K.checkDraft(u, rules, cat));
  assert.deepEqual(["Digit1", "KeyX"].map((c) => w.get(c)!.changed), [true, true]);
  const bad = { ...draft0(), hp_potion_key: "ctrl" };
  assert.equal(K.keyViews(bad, saved, rules, cat, K.checkDraft(bad, rules, cat)).get("ControlLeft")!.conflict, true);
});

test("bot-use words: the attack key is a KEY, items never claim a use, WHEN comes from page data", () => {
  const d = draft0();
  const s = M.MOCK_PAGE.status;
  const t = (c: string, st = s) => K.botUseText(c, d, rules, st, cat);
  assert.equal(t("ControlLeft"), "The bot presses L Ctrl in bursts to attack. What L Ctrl does is set in your game. Pressed in bursts while Combat is On.");
  assert.match(t("ControlLeft", { ...s, attack: "off" }), /Not used now: Combat is Off \(Farming\)\.$/);
  assert.match(t("Delete", { ...s, hp_potion: "off" }), /Not used now: HP potions are Off \(Farming\)\.$/);
  // without the when-part (the role card beside it shows it): never a second copy of the same status
  assert.equal(K.botUseText("ControlLeft", d, rules, { ...s, attack: "off" }, cat, false),
    "The bot presses L Ctrl in bursts to attack. What L Ctrl does is set in your game.");
  assert.equal(K.botUseText("Delete", d, rules, s, cat, false), `The bot presses Delete once when HP falls below ${d.hp_potion_pct} %.`);
  assert.equal(t("KeyA"), "Reference only: the bot does not press A. The bot never uses skills or buffs.");
  assert.equal(t("KeyZ"), "Reference only: the bot does not press Z.");
  assert.equal(t("KeyI"), "The bot never presses this key.");
  assert.match(t("F12"), /Emergency stop; never assignable/);
  assert.equal(t("AltLeft"), "Fixed in this version: the bot jumps with L Alt.");
  assert.deepEqual(K.whenUsed("mp_potion", s), { used: false, text: "Not authorized" });
});

// ------------------------------------------------------------------------------------------------ candidate wire format
test("wire format: 206 characters over ansi104.1, catalog index n, round trip with the RECEIVED table", () => {
  assert.equal(R.layout.version, "ansi104.1");
  assert.equal(R.layout.codes.length, 103);
  assert.ok(!R.layout.codes.includes("F12"));
  assert.deepEqual(E.layoutProblems(R.layout), []);
  const d = K.withItem(draft0(), "Numpad9", "other_potion");
  const args = E.buildSaveArgs(d, 7, R);
  assert.ok(args.ok);
  if (!args.ok) return;
  assert.deepEqual(Object.keys(args.value), E.SAVE_ARG_KEYS);
  assert.equal(args.value.items.length, 206);
  const ctrl = R.layout.codes.indexOf("ControlLeft");
  assert.equal(args.value.items.slice(ctrl * 2, ctrl * 2 + 2), "01");          // Attack is n 1
  const n9 = R.layout.codes.indexOf("Numpad9");
  assert.equal(args.value.items.slice(n9 * 2, n9 * 2 + 2), (19).toString(36).padStart(2, "0"));
  const back = E.parseSaveArgs(args.value, R);
  assert.ok(back.ok);
  if (back.ok) { assert.ok(K.sameKeys(back.value, d)); assert.equal(back.value.base_rev, 7); }
  const none = E.encodeItems({}, R);
  assert.ok(none.ok && none.value === "0".repeat(206));
  // another received order gives another string for the same keys, and decodes back to the same keys
  const rev = { ...R, layout: { ...R.layout, codes: [...R.layout.codes].reverse() } };
  const other = E.encodeItems(d.items, rev);
  assert.ok(other.ok && args.value.items !== other.value);
  const again = other.ok ? E.decodeItems(other.value, rev) : null;
  assert.ok(again?.ok && K.sameKeys({ ...d, items: again.value }, d));
});

test("wire format refusals: length, alphabet, unknown or retired index, versions, F12, exact fields", () => {
  assert.equal(E.encodeItems({ F12: "haste" }, R).ok, false);
  assert.equal(E.encodeItems({ KeyQ: "nope" }, R).ok, false);
  assert.equal(E.encodeItems({ KeyQ: "double_stab" }, R).ok, false);             // retired
  assert.equal(E.encodeItems({ NotAKey: "haste" }, R).ok, false);
  assert.match((E.decodeItems("00", R) as { error: string }).error, /exactly 206/);
  assert.match((E.decodeItems("Z".repeat(206), R) as { error: string }).error, /0-9 and a-z/);
  assert.match((E.decodeItems("zz" + "0".repeat(204), R) as { error: string }).error, /index 1295 is not in catalog/);
  assert.match((E.decodeItems("0d" + "0".repeat(204), R) as { error: string }).error, /index 13 is retired/);
  const args = E.buildSaveArgs(draft0(), 7, R);
  assert.ok(args.ok);
  if (!args.ok) return;
  assert.equal(E.parseSaveArgs({ ...args.value, layout: "iso105.1" }, R).ok, false);
  assert.equal(E.parseSaveArgs({ ...args.value, catalog: "cosmic.2" }, R).ok, false);
  assert.equal(E.parseSaveArgs({ ...args.value, extra: 1 }, R).ok, false);
  assert.equal(E.parseSaveArgs({ ...args.value, target: "map" }, R).ok, false);
  // a received table the board does not match: Save is disabled (the page is out of date)
  assert.match(E.layoutProblems({ version: "ansi104.2", codes: [...R.layout.codes, "IntlBackslash"] }).join(" "), /IntlBackslash is not a key/);
  assert.match(E.layoutProblems({ version: "ansi104.2", codes: R.layout.codes.slice(1) }).join(" "), /missing from the layout table/);
});

test("wire format: the spec's worst case stays within its 427 characters, far under the bridge's 2000", () => {
  // spec 5.3: id 9007199254740991, base_rev 999999999, both keys pagedown, catalog cosmic.9999, every cell at the
  // highest index (zz = 1295)
  const big = { version: "cosmic.9999", items: Array.from({ length: C.MAX_N }, (_, i) =>
    ({ n: i + 1, id: `item_${i + 1}`, name: `Item ${i + 1}`, kind: "skill" as const, icon: "zap", suggests: null, clients: ["cosmic" as const] })) };
  const r = { layout: R.layout, catalog: big };
  const items = Object.fromEntries(R.layout.codes.map((c) => [c, `item_${C.MAX_N}`]));
  const args = E.buildSaveArgs({ attack_key: "pagedown", hp_potion_key: "pagedown", hp_potion_pct: 50, items }, 999999999, r);
  assert.ok(args.ok);
  if (!args.ok) return;
  assert.equal(args.value.items, "zz".repeat(103));
  const body = E.commandBody(Number.MAX_SAFE_INTEGER, args.value);
  // 424 as the page's JSON.stringify sends it with a whole-number level; the spec's 427 (wc -c) presumably adds a
  // newline and a decimal level ("50.0"); a level like 94.5 adds 2: still within 427
  assert.equal(body.length, 424);
  const decimal = E.commandBody(Number.MAX_SAFE_INTEGER, { ...args.value, hp_potion_pct: 94.5 });
  assert.ok(decimal.length <= 427, `${decimal.length}`);
  assert.equal(CMD_MAX_LEN, 2000);
  // the bridge's own sender accepts it (a recording writer: nothing leaves the test)
  const lines: string[] = [];
  const cmds = createCommands((l) => lines.push(l), { set: () => 0, clear: () => {} });
  void cmds.send(E.SAVE_CMD, args.value as unknown as Record<string, unknown>);
  assert.equal(lines.length, 1);
  // revision 2's {code: id} map for all 103 keys would not fit
  assert.ok(JSON.stringify(Object.fromEntries(R.layout.codes.map((c) => [c, "x".repeat(24)]))).length > CMD_MAX_LEN);
});

// ------------------------------------------------------------------------------------------------ save outcomes
const ctxFor = (d: Draft, base = saved) => ({ draft: d, baseRev: base.rev, received: R, baseline: K.draftOf(base) });
const argsFor = (d: Draft, base = saved) => {
  const a = E.buildSaveArgs(d, base.rev, R);
  if (!a.ok) throw new Error(a.error);
  return a.value;
};
const run = (mode: Parameters<typeof M.mockReply>[1], d = M.unsavedDraft()) => {
  const r = M.mockReply(argsFor(d), mode, saved);
  let out = F.classifyReply(r.reply, ctxFor(d));
  if (out.kind === "no_answer") out = F.classifyRecheck(r.after, ctxFor(d));
  return out;
};

test("save outcomes: every mock reply is classified, with the words of spec 5.4 / 5.5", () => {
  const kinds = M.MOCK_SAVES.map((o) => [o.value, run(o.value).kind]);
  assert.deepEqual(kinds, [["verified", "verified"], ["step-failed", "step_failed"], ["unverified", "unverified"],
    ["refused", "refused"], ["not-saved", "not_saved"], ["no-answer", "unchanged"], ["no-answer-saved", "verified"],
    ["no-answer-silent", "silent"], ["changed-elsewhere", "changed_elsewhere"]]);
  const w = (o: Parameters<typeof F.outcomeText>[0]) => F.outcomeText(o);
  assert.equal(w({ kind: "verified", rev: 8 }).text, "Saved and confirmed for your character - used on every map.");
  assert.equal(w({ kind: "verified", rev: 8, afterCheck: true }).text, "Saved (confirmed by reading it back).");
  assert.equal(w({ kind: "refused", reason: "x" }).text, "Not saved: x. Nothing was written.");
  assert.equal(w({ kind: "not_saved", reason: "the disk is full" }).text,
    "Not saved: the file could not be written (the disk is full). Your saved keys are unchanged.");
  assert.equal(w({ kind: "unverified", reason: "r" }).text,
    "The keys file was changed but could not be confirmed (r). Showing what is saved now - check it before you start farming.");
  assert.equal(w({ kind: "step_failed", rev: 8, sessionKey: "z" }).text,
    "Saved and confirmed. The bot's current attack key is still Z, so Start will refuse until it matches: reopen the map or restart MS Farm Bot.");
  assert.equal(w({ kind: "no_answer" }).text, "No answer - checking what is saved...");
  assert.equal(w({ kind: "unchanged" }).text, "Not saved. Your saved keys are unchanged.");
  assert.equal(w({ kind: "silent" }).text, "The bot does not answer. Nothing is confirmed; your changes are kept on this page.");
  assert.match(w({ kind: "changed_elsewhere", rev: 9 }).text, /^The keys were changed in another place\./);
  assert.equal(w({ kind: "changed_elsewhere", rev: 9 }).action, "load");
  // "nothing written" only before the commit; never "save part of them first"
  for (const o of [{ kind: "step_failed", rev: 8, sessionKey: "z" }, { kind: "unverified", reason: "r" }, { kind: "verified", rev: 8 }] as const) {
    assert.doesNotMatch(w(o).text, /nothing (was )?written/i);
  }
  for (const m of M.MOCK_SAVES) assert.doesNotMatch(F.outcomeText(run(m.value)).text, /part of them|first/i);
  assert.deepEqual(["verified", "step_failed", "unverified", "refused", "changed"].map((k) => w({ kind: k, rev: 1, reason: "r", sessionKey: "z" } as never).baseline),
    ["draft", "draft", "stored", "keep", "stored"]);
});

test("save verification: one differing value in a verified reply is NOT saved (never a count)", () => {
  const d = M.unsavedDraft();
  const r = M.mockReply(argsFor(d), "verified", saved);
  assert.ok(r.reply?.ok);
  const v = JSON.parse(r.reply!.detail);
  const send = (patch: Record<string, unknown>) => F.classifyReply({ ok: true, detail: JSON.stringify({ ...v, ...patch }) }, ctxFor(d));
  assert.deepEqual(send({}), { kind: "verified", rev: 8 });
  // the same number of items, one of them another item (Digit1: White -> Orange Potion, n 9 -> 8)
  const i = R.layout.codes.indexOf("Digit1");
  const swapped = v.items.slice(0, i * 2) + "08" + v.items.slice(i * 2 + 2);
  assert.equal(swapped.replace(/00/g, "").length, v.items.replace(/00/g, "").length);
  assert.deepEqual(send({ items: swapped }), { kind: "unverified", reason: "the saved items differ from your keys" });
  assert.equal(send({ rev: 9 }).kind, "unverified");
  assert.equal(send({ hp_potion_pct: 50 }).kind, "unverified");
  assert.equal(send({ catalog: "cosmic.2" }).kind, "unverified");
  assert.equal(send({ layout: "ansi104.0" }).kind, "unverified");
  assert.equal(send({ session_attack_key: "z" }).kind, "unverified");          // verified needs the session key in step
  assert.equal(F.classifyReply({ ok: true, detail: JSON.stringify({ ...v, outcome: "saved_step_failed", session_attack_key: "z" }) }, ctxFor(d)).kind, "step_failed");
  // a plain-text bridge refusal: before the handler, nothing written
  assert.deepEqual(F.classifyReply({ ok: false, detail: "too long" }, ctxFor(d)), { kind: "refused", reason: "too long" });
  // the new baseline is the re-read set
  const stored = F.storedOf(v, R, saved.first_from)!;
  assert.ok(K.sameKeys(stored, d));
  assert.equal(stored.rev, 8);
});

test("save after no answer: the stored set decides", () => {
  const d = M.unsavedDraft();
  const written = { ...saved, ...d, rev: 8 };
  assert.deepEqual(F.classifyRecheck(written, ctxFor(d)), { kind: "verified", rev: 8, afterCheck: true });
  assert.deepEqual(F.classifyRecheck({ ...written, session_attack_key: "z" }, ctxFor(d)),
    { kind: "step_failed", rev: 8, sessionKey: "z", afterCheck: true });
  assert.equal(F.classifyRecheck(saved, ctxFor(d)).kind, "unchanged");
  assert.equal(F.classifyRecheck(null, ctxFor(d)).kind, "silent");
  assert.equal(F.classifyRecheck({ ...written, items: {} }, ctxFor(d)).kind, "changed");
  assert.equal(F.classifyRecheck(M.MOCK_ELSEWHERE, ctxFor(d)).kind, "changed");
  // replacing an unreadable file (base_rev -1) writes revision 1 [I, open point]
  assert.equal(F.nextRev(-1), 1);
  assert.equal(F.nextRev(0), 1);
  assert.equal(F.nextRev(7), 8);
});

// ------------------------------------------------------------------------------------------------ import review
test("import review: found ticked, check none ticked, F12 and fixed keys not applied, bot keys never pre-selected", () => {
  const v = I.buildReview(M.MOCK_SCAN, draft0(), rules, cat);
  const row = (c: string) => v.rows.find((x) => x.code === c)!;
  assert.deepEqual([row("ShiftLeft").status, row("ShiftLeft").ticked], ["found", false]);  // already Haste: nothing to do
  assert.deepEqual([row("Digit1").status, row("Digit1").ticked], ["found", true]);
  assert.deepEqual([row("KeyX").status, row("KeyX").ticked, row("KeyX").item], ["check", false, null]);
  assert.deepEqual(row("KeyC").candidates, []);
  assert.deepEqual([row("F12").status, row("F12").ticked, row("F12").note], ["not_applied", false, "F12 is the bot's emergency stop."]);
  assert.deepEqual([row("AltLeft").status, row("AltLeft").note], ["not_applied", "Fixed: the bot jumps with L Alt."]);
  // bot keys found: only from items whose `suggests` is a role (never the skill on A or the buff on S), none selected
  assert.deepEqual(v.roles.map((r) => [r.role, r.code, r.already, r.use]),
    [["attack", "ControlLeft", true, false], ["hp_potion", "Digit1", false, false], ["hp_potion", "Delete", true, false],
      ["hp_potion", "End", false, false]]);
  const n = I.countReview(v);
  assert.equal(I.countLine(n), "9 found · 3 to check · 2 not applied · 21 empty");
  assert.equal(n.found + n.check + n.notApplied + n.empty, M.MOCK_SCAN.length);
  assert.deepEqual(I.visibleRows(v).filter((x) => x.status === "empty").map((x) => x.code), ["KeyI"]);
});

test("import apply: only ticked or chosen rows and used suggestions change the DRAFT; F12 and fixed keys never", () => {
  const d = draft0();
  let v = I.buildReview(M.MOCK_SCAN, d, rules, cat);
  assert.equal(I.applyReview(d, I.tickRow(v, "F12", true)).items.F12, undefined);
  v = I.tickRow(v, "KeyX", true);                                            // a Check row cannot be ticked unchosen
  assert.equal(v.rows.find((x) => x.code === "KeyX")!.ticked, false);
  v = I.chooseRow(v, "KeyX", "other_skill");
  v = I.tickRow(v, "Digit1", false);
  v = I.tickRow(v, "KeyI", true);                                            // clear I
  const end = v.roles.findIndex((r) => r.code === "End");
  v = I.setRoleUse(v, end, true);
  assert.equal(I.setRoleUse(v, 0, true), v);                                 // "already the attack key": nothing to use
  const next = I.applyReview(d, v);
  assert.equal(next.items.KeyX, "other_skill");
  assert.equal(next.items.End, "orange_potion");
  assert.equal(next.items.Digit1, undefined);
  assert.equal(next.items.KeyI, undefined);
  assert.equal(next.items.AltLeft, "jump");
  assert.equal(next.hp_potion_key, "end");
  assert.equal(next.attack_key, "ctrl");
  assert.equal(I.pendingApply(d, v), K.diffKeys(d, next).length);
  const both = I.setRoleUse(I.setRoleUse(v, 1, true), 3, true);              // one suggestion per role
  assert.deepEqual(both.roles.map((r) => r.use), [false, false, false, true]);
});

// ------------------------------------------------------------------------------------------------ page reducer
const start = (page = M.MOCK_PAGE, stored = saved) => P.initialKeysState(page, stored, R);

test("page: edits change the draft only; Discard restores the stored keys; Reset gives the defaults (draft only)", () => {
  let s = start();
  s = P.keysReducer(s, { type: "item", target: "draft", code: "Digit1", id: "white_potion" });
  s = P.keysReducer(s, { type: "role", role: "attack", name: "z" });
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

test("page: running, no map or no data disable every edit, with the reason", () => {
  for (const [page, why] of [[{ running: true }, "Stop farming to change keys."], [{ mapOpen: false }, "Open your map first."],
    [{ loaded: false }, "Waiting for the bot's data."]] as const) {
    let s = start({ ...M.MOCK_PAGE, ...page });
    assert.equal(P.editBlock(s), why);
    const before = s.draft;
    for (const a of [{ type: "item", target: "draft", code: "KeyQ", id: "haste" }, { type: "role", role: "attack", name: "x" },
      { type: "hp/pct", value: 60 }, { type: "reset" }, { type: "save/start" }, { type: "import/open" }] as const) {
      s = P.keysReducer(s, a);
    }
    assert.equal(s.draft, before);
    assert.equal(s.save.phase, "idle");
    assert.equal(s.importing, null);
  }
});

test("page: a confirmed save becomes the baseline; not confirmed shows the stored set and keeps the differences", () => {
  let s = P.keysReducer(start(), { type: "item", target: "draft", code: "Digit1", id: "white_potion" });
  const d = s.draft;
  s = P.keysReducer(s, { type: "save/start" });
  assert.equal(s.save.phase, "saving");
  const refused = P.keysReducer(s, { type: "save/done", outcome: { kind: "refused", reason: "r" } });
  assert.deepEqual([refused.draft, refused.saved], [d, saved]);
  const written = { ...saved, ...d, rev: 8 };
  const ok = P.keysReducer(s, { type: "save/done", outcome: { kind: "verified", rev: 8 }, stored: written });
  assert.equal(ok.saved.rev, 8);
  assert.ok(K.sameKeys(ok.saved, ok.draft));
  const step = P.keysReducer(s, { type: "save/done", outcome: { kind: "step_failed", rev: 8, sessionKey: "z" }, stored: written });
  assert.equal(step.saved.rev, 8);
  const odd = { ...written, hp_potion_pct: 45 };
  const unv = P.keysReducer(s, { type: "save/done", outcome: { kind: "unverified", reason: "r" }, stored: odd });
  assert.equal(unv.saved, odd);
  assert.equal(unv.draft, d);                                                // the user's values stay as unsaved changes
  assert.deepEqual(K.diffKeys(unv.saved, unv.draft).map((c) => (c.kind === "role" ? c.field : c.code)), ["hp_potion_pct"]);
  assert.equal(P.keysReducer(refused, { type: "item", target: "draft", code: "KeyQ", id: "haste" }).save.phase, "idle");
});

test("page: import from the game: picture, review, apply to the draft; Cancel drops everything", () => {
  let s = P.keysReducer(start(), { type: "import/open" });
  assert.equal(s.importing!.step, "source");
  s = P.keysReducer(s, { type: "import/error", source: "game", error: M.GAME_NOT_CONNECTED });
  assert.deepEqual(s.importing!.error, { source: "game", text: M.GAME_NOT_CONNECTED });
  s = P.keysReducer(s, { type: "import/picture", source: "game", label: "p", cells: M.MOCK_SCAN, notice: null });
  assert.equal(s.importing!.step, "review");
  s = P.keysReducer(s, { type: "item", target: "import", code: "KeyX", id: "dark_sight" });
  const cancelled = P.keysReducer(s, { type: "import/cancel" });
  assert.equal(cancelled.importing, null);
  assert.ok(K.sameKeys(cancelled.draft, saved));
  const applied = P.keysReducer(s, { type: "import/apply" });
  assert.equal(applied.importing, null);
  assert.equal(applied.draft.items.Digit1, "white_potion");
  assert.equal(applied.draft.items.KeyS, "claw_booster");
  assert.equal(applied.saved, saved);                                        // never saved by the import
  assert.deepEqual([applied.draft.attack_key, applied.draft.hp_potion_key], ["ctrl", "delete"]);
});

test("page: import Level 1 (no suggestions): the user's own picks, applied together", () => {
  let s = P.keysReducer(start(), { type: "import/open" });
  s = P.keysReducer(s, { type: "import/picture", source: "file", label: "p", cells: null, notice: M.OTHER_SCALE });
  assert.deepEqual([s.importing!.step, s.importing!.notice], ["level1", M.OTHER_SCALE]);
  s = P.keysReducer(s, { type: "item", target: "import", code: "KeyQ", id: "haste" });
  s = P.keysReducer(s, { type: "item", target: "import", code: "KeyX", id: null });
  s = P.keysReducer(s, { type: "item", target: "import", code: "F12", id: "haste" });
  assert.ok(K.sameKeys(s.draft, saved));
  s = P.keysReducer(s, { type: "import/apply" });
  assert.deepEqual([s.draft.items.KeyQ, s.draft.items.KeyX, s.draft.items.F12], ["haste", undefined, undefined]);
});
