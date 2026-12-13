/* Keyboard Mapping, one-page model (spec revision 3.3): the item catalog, the character key set (diff, validation,
   advisories, items no longer available, board states, the bot-use wording), the CANDIDATE wire format (round trip,
   refusals, worst case under the bridge limit), the save outcomes, the "nothing written" list, the keys.state check and
   the value-by-value verification, the import review and the page reducer.
   PREVIEW model only: nothing here calls the bridge. Run: npm test. */
import "./keyboard-mapping.resolve.ts";
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";

const B = await import("../src/features/keyboard-mapping/state/backendKeys.ts");
const C = await import("../src/features/keyboard-mapping/state/itemCatalog.ts");
const MC = await import("../src/features/keyboard-mapping/preview/mockCatalog.ts");
const K = await import("../src/features/keyboard-mapping/state/characterKeys.ts");
const E = await import("../src/features/keyboard-mapping/state/wire.ts");
const F = await import("../src/features/keyboard-mapping/state/saveKeys.ts");
const I = await import("../src/features/keyboard-mapping/state/keysImport.ts");
const P = await import("../src/features/keyboard-mapping/state/keysPage.ts");
const M = await import("../src/features/keyboard-mapping/preview/mockData.ts");
const L = await import("../src/features/keyboard-mapping/state/keyboardLayout.ts");
const { CMD_MAX_LEN, createCommands } = await import("../src/bridge/core.ts");

type Draft = ReturnType<typeof K.draftOf>;
const cat = MC.MOCK_CATALOG;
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
  assert.equal(cat.version, "items.3");                                      // client-neutral (4.1)
  assert.equal(C.MAX_N, 9999);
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

test("catalog search: by name, in the picker's groups, the other client's items last, retired entries never offered", () => {
  const all = C.searchItems(cat, "");
  assert.deepEqual(all.map((g) => g.key), ["function", "potion", "skill", "buff", "other", "other-client"]);
  assert.deepEqual(all.find((g) => g.key === "other")!.items.map((x) => x.id), ["other_skill", "other_buff", "other_potion", "elixir"]);
  assert.deepEqual(all.find((g) => g.key === "other-client")!.items.map((x) => x.id), ["power_guard"]);
  assert.equal(all.find((g) => g.key === "other-client")!.title, "Other client");
  assert.ok(!all.some((g) => g.items.some((x) => x.retired)));
  assert.deepEqual(C.searchItems(cat, "LUCKY").flatMap((g) => g.items.map((x) => x.id)), ["lucky_seven"]);
  assert.deepEqual(C.searchItems(cat, "double").length, 0);                    // retired
  assert.ok(C.searchItems(cat, "potions").every((g) => g.key === "potion"));   // a group title
  assert.deepEqual(C.searchItems(cat, "no such item"), []);
  const x = (id: string) => C.itemsById(cat).get(id)!;
  assert.equal(C.itemNote(x("haste")), "reference only");
  assert.equal(C.itemNote(x("blue_potion")), "MP: not used");
  assert.equal(C.itemNote(x("red_potion")), null);
  // an item of the other client is a label like any other, shown with its client (4.1, 7.3, 7.4)
  assert.equal(C.itemNote(x("power_guard"), "cosmic"), "(Classic)");
  assert.equal(C.clientLabel(x("power_guard"), "classic"), null);
  assert.equal(C.clientLabel(x("haste"), "classic"), "(Cosmic)");
  const classic = C.searchItems(cat, "", "classic");
  assert.deepEqual(classic.find((g) => g.key === "buff")!.items.map((i) => i.id), ["power_guard"]);
  assert.ok(classic.find((g) => g.key === "other-client")!.items.some((i) => i.id === "haste"));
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
test("validation: the stored mock is valid; F12 and role keys outside page data are errors; unavailable items are not", () => {
  assert.deepEqual(K.checkDraft(draft0(), rules, cat), { errors: [], advisories: [] });
  const codes = (d: Draft) => K.checkDraft(d, rules, cat).errors.map((p) => p.code);
  assert.deepEqual(codes(K.withItem(draft0(), "F12", "haste")), ["reserved"]);
  // an unknown or retired item, or a code not on this keyboard, never blocks Save (A15): the next Save drops it
  assert.deepEqual(codes(K.withItem(draft0(), "KeyQ", "no_such_item")), []);
  assert.deepEqual(codes(K.withItem(draft0(), "KeyQ", "double_stab")), []);
  assert.deepEqual(codes(K.withItem(draft0(), "IntlBackslash", "haste")), []);
  // alt is refused for combat; L Alt is also labelled Jump, which is not an attack label (D-7 (c))
  assert.deepEqual(codes({ ...draft0(), attack_key: "alt" }), ["attack-key", "attack-label"]);
  assert.deepEqual(codes({ ...draft0(), hp_potion_key: "ctrl" }), ["role-conflict"]);   // one reason naming both roles
  assert.deepEqual(codes({ ...draft0(), hp_potion_key: "alt" }), ["hp-key"]);
  assert.deepEqual(codes({ ...draft0(), hp_potion_pct: 30 }), ["hp-level"]);            // must be ABOVE the 30 % stop
  assert.deepEqual(codes({ ...draft0(), hp_potion_pct: 96 }), ["hp-level"]);
  assert.deepEqual(codes({ ...draft0(), hp_potion_key: "", hp_potion_pct: 10 }), []);  // no HP key: the level is unused
  const narrow = { ...rules, allowedAttack: ["z"] };                                    // the allowed sets are page data
  assert.deepEqual(K.checkDraft(draft0(), narrow, cat).errors.map((p) => p.code), ["attack-key"]);
});

test("the attack key's label (D-7 (c), the same rule as P0): none, Attack or a skill; anything else blocks Save", () => {
  const on = (d: Draft) => K.checkDraft(d, rules, cat);
  // allowed: no label, the function Attack, a skill (with the advisory), Other skill; a retired skill is dropped by the
  // next Save (A15), so it is neither an advisory nor an error
  assert.deepEqual(on(K.withItem(draft0(), "ControlLeft", null)), { errors: [], advisories: [] });
  assert.deepEqual(on(K.withItem(draft0(), "ControlLeft", "attack")), { errors: [], advisories: [] });
  const skill = on(K.withItem(draft0(), "ControlLeft", "lucky_seven"));
  assert.deepEqual(skill.errors, []);
  assert.deepEqual(skill.advisories.map((p) => [p.code, p.text]), [["attack-on-skill",
    "You labelled L Ctrl as Lucky Seven (skill). The bot presses L Ctrl in bursts as its basic attack. It does not manage skill cooldowns, MP or other skill behaviour."]]);
  assert.deepEqual(on(K.withItem(draft0(), "ControlLeft", "other_skill")).errors, []);
  assert.deepEqual(on(K.withItem(draft0(), "ControlLeft", "double_stab")), { errors: [], advisories: [] });
  // refused: a potion, a buff, another function, kind "other"; each names the label, its kind and what a press would do
  const err = (id: string) => on(K.withItem(draft0(), "ControlLeft", id)).errors;
  assert.deepEqual(err("red_potion").map((p) => [p.code, p.keys, p.text]), [["attack-label", ["ControlLeft"],
    "The attack key is labelled Red Potion (potion): each attack press would drink one instead of attacking. Label it Attack or a skill, or clear the label."]]);
  assert.match(err("haste")[0].text, /^The attack key is labelled Haste \(buff\): each attack press would cast it instead of attacking\./);
  assert.match(err("other_buff")[0].text, /labelled Other buff \(buff\)/);
  assert.match(err("pick_up")[0].text, /^The attack key is labelled Pick up \(game function\): each attack press would use it instead/);
  assert.match(err("elixir")[0].text, /labelled Elixir \(item\): each attack press would use it/);
  assert.match(err("power_guard")[0].text, /labelled Power Guard \(buff\)/);                // the other client's item too
  assert.ok(!K.checkDraft(K.withItem(draft0(), "ControlLeft", "red_potion"), rules, cat).advisories.length);
});

test("advisories (spec 3, owner wording rule): worded as the user's label, never blocking", () => {
  const on = (d: Draft) => K.checkDraft(d, rules, cat);
  const hp = on({ ...draft0(), hp_potion_key: "insert" });
  assert.deepEqual(hp.errors, []);
  assert.match(hp.advisories[0].text, /^You labelled Insert as Blue Potion, not an HP potion\./);
  assert.equal(on(K.withItem(draft0(), "AltLeft", "pick_up")).advisories[0].text, "You labelled L Alt as Pick up. The bot jumps with L Alt.");
});

test("items no longer available (A15): shown, listed in the diff first, dropped by the next Save, never blocking", () => {
  const gone = M.MOCK_GONE;                                                  // X: retired Double Stab; a key not on this keyboard
  assert.deepEqual(K.unavailableItems(gone.items, cat), [
    { code: "KeyX", id: "double_stab", why: "item" }, { code: "IntlBackslash", id: "haste", why: "key" }]);
  assert.deepEqual(K.unavailableItems({ KeyQ: "no_such_item", F12: "haste" }, cat), [{ code: "KeyQ", id: "no_such_item", why: "item" }]);
  const d = K.draftOf(gone);
  const kept = K.keptDraft(d, cat);
  assert.equal(kept.items.KeyX, undefined);
  assert.equal(kept.items.IntlBackslash, undefined);
  assert.equal(kept.items.KeyA, "lucky_seven");
  const clean = draft0();
  assert.equal(K.keptDraft(clean, cat), clean);                              // nothing to drop: the same object
  // the next Save's changes, against the stored set: both drops, in the unsaved diff, with their reason
  const ch = K.diffKeys(gone, kept);
  assert.deepEqual(ch.map((c) => K.describeChange(c, cat)),
    ["X: Double Stab (no longer available) → none", "IntlBackslash (not on this keyboard): Haste → none"]);
  assert.equal(K.describeChange({ kind: "item", code: "KeyQ", from: "no_such_item", to: null }, cat), "Q: no_such_item (no longer available) → none");
  // the board: a neutral icon and the item's name, marked as changed (the next Save drops it)
  const v = K.keyViews(d, gone, rules, cat, K.checkDraft(d, rules, cat));
  assert.deepEqual([v.get("KeyX")!.cat, v.get("KeyX")!.iconId, v.get("KeyX")!.changed], ["unavailable", K.UNAVAILABLE_ICON, true]);
  assert.match(v.get("KeyX")!.tip, /your label Double Stab is no longer available · the next Save drops it/);
  // the wire: what is sent has no unavailable item; a retired item alone would be encoded as 0
  const a = E.buildSaveArgs(kept, gone.rev, R);
  assert.ok(a.ok && a.value.items[R.layout.codes.indexOf("KeyX")] === 0);
  const raw = E.encodeItems(d.items, R);
  assert.ok(raw.ok && raw.value[R.layout.codes.indexOf("KeyX")] === 0);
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
  // an item of the other client: its icon and colour, and its client in the words
  const o = K.draftOf(M.MOCK_OTHER_CLIENT);
  const ov = K.keyViews(o, M.MOCK_OTHER_CLIENT, rules, cat, K.checkDraft(o, rules, cat), "cosmic");
  assert.deepEqual([ov.get("KeyS")!.visual, ov.get("KeyS")!.cat, ov.get("KeyS")!.iconId], ["item", "buffs", "skill-shield"]);
  assert.match(ov.get("KeyS")!.tip, /Power Guard \(Classic\) · reference only/);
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
  assert.equal(t("KeyA"), "Reference only: the bot does not press A.");          // "never uses skills" is withdrawn (owner)
  assert.equal(t("KeyZ"), "Reference only: the bot does not press Z.");
  assert.equal(t("KeyI"), "The bot never presses this key.");
  assert.match(t("F12"), /Emergency stop; never assignable/);
  assert.equal(t("AltLeft"), "Fixed in this version: the bot jumps with L Alt.");
  // 0.1.6 key scope P1: the MP potion follows its own status (the Farming page's capability state), never a fixed text
  assert.deepEqual(K.whenUsed("mp_potion", { ...s, mp_potion: "not_enabled" }), { used: false, text: "Not enabled in this build" });
  assert.deepEqual(K.whenUsed("mp_potion", { ...s, mp_potion: "on" }), { used: true, text: "Used while MP potions and HP potions are On" });
  assert.deepEqual(K.whenUsed("mp_potion", { ...s, mp_potion: "off" }), { used: false, text: "Not used now: MP potions are Off (Farming)" });
  assert.deepEqual(K.whenUsed("mp_potion", { ...s, mp_potion: "hp_off" }), { used: false, text: "Not used now: HP potions are Off (Farming)" });
  assert.deepEqual(K.whenUsed("mp_potion", { ...s, mp_potion: "not_approved" }), { used: false, text: "Not used now: HP potions are not approved" });
  assert.deepEqual(K.whenUsed("mp_potion", { ...s, mp_potion: "no_input" }), { used: false, text: K.NO_INPUT_TEXT });
  // round 4 MINOR-2: "on" only as a run uses it; an HP potion key and ONE MP potion key are needed too
  assert.deepEqual(K.whenUsed("mp_potion", { ...s, mp_potion: "no_hp_key" }), { used: false, text: "Not used now: no HP potion key" });
  assert.deepEqual(K.whenUsed("mp_potion", { ...s, mp_potion: "no_mp_key" }), { used: false, text: "Not used now: put your MP potion on one key" });
  assert.equal(K.MP_NOT_ENABLED_TEXT, "Not enabled in this build");
});

// ------------------------------------------------------------------------------------------------ candidate wire format
test("wire format: a JSON list of 103 whole numbers over ansi104.1, catalog index n, round trip with the RECEIVED table", () => {
  assert.equal(R.layout.version, "ansi104.1");
  assert.equal(R.layout.codes.length, 103);
  assert.ok(!R.layout.codes.includes("F12"));
  assert.deepEqual(E.layoutProblems(R.layout), []);
  const d = K.withItem(draft0(), "Numpad9", "other_potion");
  const args = E.buildSaveArgs(d, 7, R);
  assert.ok(args.ok);
  if (!args.ok) return;
  assert.deepEqual(Object.keys(args.value), E.SAVE_ARG_KEYS);
  assert.ok(Array.isArray(args.value.items));
  assert.equal(args.value.items.length, 103);
  assert.ok(args.value.items.every((n) => Number.isInteger(n) && n >= 0 && n <= C.MAX_N));
  assert.equal(args.value.items[R.layout.codes.indexOf("ControlLeft")], 1);    // Attack is n 1
  assert.equal(args.value.items[R.layout.codes.indexOf("Numpad9")], 19);
  const back = E.parseSaveArgs(args.value, R);
  assert.ok(back.ok);
  if (back.ok) { assert.ok(K.sameKeys(back.value, d)); assert.equal(back.value.base_rev, 7); }
  // it survives the bridge's JSON text unchanged
  const parsed = E.parseSaveArgs(JSON.parse(JSON.stringify(args.value)), R);
  assert.ok(parsed.ok && K.sameKeys(parsed.value, d));
  const none = E.encodeItems({}, R);
  assert.ok(none.ok && none.value.length === 103 && none.value.every((n) => n === 0));
  // another received order gives another list for the same keys, and decodes back to the same keys
  const rev = { ...R, layout: { ...R.layout, codes: [...R.layout.codes].reverse() } };
  const other = E.encodeItems(d.items, rev);
  assert.ok(other.ok && JSON.stringify(args.value.items) !== JSON.stringify(other.value));
  const again = other.ok ? E.decodeItems(other.value, rev) : null;
  assert.ok(again?.ok && K.sameKeys({ ...d, items: again.value }, d));
});

test("wire format refusals: length, types, range, unknown or retired index, versions, F12, exact fields", () => {
  assert.equal(E.encodeItems({ F12: "haste" }, R).ok, false);
  // a retired or unknown item and a code not in the layout are not refused: they become 0 / are left out (5.3)
  for (const items of [{ KeyQ: "nope" }, { KeyQ: "double_stab" }, { NotAKey: "haste" }]) {
    const e = E.encodeItems(items, R);
    assert.ok(e.ok && e.value.every((n) => n === 0), JSON.stringify(items));
  }
  const zeros = (): unknown[] => Array(103).fill(0);
  const err = (a: unknown) => (E.decodeItems(a, R) as { error: string }).error;
  const at0 = (x: unknown) => { const a = zeros(); a[0] = x; return a; };
  assert.match(err([0, 0]), /exactly 103 entries/);
  assert.match(err("0".repeat(206)), /exactly 103 entries/);                   // revision 3's string is refused
  assert.match(err(at0(true)), /entry 0 is not a whole number/);              // no boolean
  assert.match(err(at0(1.5)), /entry 0 is not a whole number/);               // no float
  assert.match(err(at0("1")), /entry 0 is not a whole number/);
  assert.match(err(at0(-1)), /entry 0 is not a whole number/);
  assert.match(err(at0(10000)), /entry 0 is not a whole number 0-9999/);
  assert.match(err(at0(9999)), /index 9999 is not in catalog/);
  assert.match(err(at0(13)), /index 13 is retired/);
  assert.ok(E.decodeItems(at0(21), R).ok);                                   // the other client's item is a label like any other
  const args = E.buildSaveArgs(draft0(), 7, R);
  assert.ok(args.ok);
  if (!args.ok) return;
  assert.equal(E.parseSaveArgs({ ...args.value, layout: "iso105.1" }, R).ok, false);
  assert.equal(E.parseSaveArgs({ ...args.value, catalog: "items.2" }, R).ok, false);
  assert.equal(E.parseSaveArgs({ ...args.value, base_rev: true }, R).ok, false);
  assert.equal(E.parseSaveArgs({ ...args.value, extra: 1 }, R).ok, false);
  assert.equal(E.parseSaveArgs({ ...args.value, target: "map" }, R).ok, false);
  // a received table the board does not match: Save is disabled (the page is out of date)
  assert.match(E.layoutProblems({ version: "ansi104.2", codes: [...R.layout.codes, "IntlBackslash"] }).join(" "), /IntlBackslash is not a key/);
  assert.match(E.layoutProblems({ version: "ansi104.2", codes: R.layout.codes.slice(1) }).join(" "), /missing from the layout table/);
});

test("wire format: the spec's worst case is 733 characters, far under the bridge's 2000", () => {
  // spec 5.3 [M]: id 9007199254740991, base_rev 999999999, every entry 9999, both keys pagedown, catalog items.9999
  const big = { version: "items.9999", items: Array.from({ length: C.MAX_N }, (_, i) =>
    ({ n: i + 1, id: `item_${i + 1}`, name: `Item ${i + 1}`, kind: "skill" as const, icon: "zap", suggests: null, clients: ["cosmic" as const] })) };
  const r = { layout: R.layout, catalog: big };
  const items = Object.fromEntries(R.layout.codes.map((c) => [c, `item_${C.MAX_N}`]));
  const args = E.buildSaveArgs({ attack_key: "pagedown", hp_potion_key: "pagedown", hp_potion_pct: 50, items }, 999999999, r);
  assert.ok(args.ok);
  if (!args.ok) return;
  assert.deepEqual(args.value.items, Array(103).fill(9999));
  const body = E.commandBody(Number.MAX_SAFE_INTEGER, args.value);
  // 731 as the page's JSON.stringify sends it with a whole-number level ("50"); a level like 94.5 gives the spec's 733
  assert.equal(body.length, 731);
  const decimal = E.commandBody(Number.MAX_SAFE_INTEGER, { ...args.value, hp_potion_pct: 94.5 });
  assert.equal(decimal.length, 733);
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
  const out = F.classifyReply(r.reply, ctxFor(d));
  return out.kind === "check" ? F.classifyRecheck(r.after, ctxFor(d), out) : out;
};

test("save outcomes: every mock reply is classified, with the words of spec 5.4 / 5.5", () => {
  const kinds = M.MOCK_SAVES.map((o) => [o.value, run(o.value).kind]);
  assert.deepEqual(kinds, [["verified", "verified"], ["unverified", "unverified"], ["refused", "refused"], ["not-saved", "not_saved"],
    ["unknown", "unchanged"], ["no-answer", "unchanged"], ["no-answer-saved", "verified"], ["no-answer-silent", "silent"],
    ["changed-elsewhere", "changed_elsewhere"], ["earlier-landed", "verified"]]);
  assert.deepEqual(run("earlier-landed"), { kind: "verified", rev: 8, afterCheck: true, earlier: true });
  const w = (o: Parameters<typeof F.outcomeText>[0]) => F.outcomeText(o);
  assert.equal(w({ kind: "verified", rev: 8 }).text, "Saved and confirmed for your character - used on every map.");
  assert.equal(w({ kind: "verified", rev: 8, afterCheck: true }).text, "Saved (confirmed by reading it back).");
  assert.equal(w({ kind: "verified", rev: 8, afterCheck: true, earlier: true }).text, "Your earlier save did land (confirmed by reading it back).");
  assert.equal(w({ kind: "refused", reason: "x" }).text, "Not saved: x. Nothing was written.");
  assert.equal(w({ kind: "not_saved", reason: "the disk is full" }).text, "Not saved: the disk is full. Your saved keys are unchanged.");
  assert.equal(w({ kind: "unverified", reason: "r" }).text,
    "The keys file was changed but could not be confirmed (r). Showing what is saved now - check it before you start farming.");
  assert.equal(w({ kind: "check", why: "unknown" }).text, "Checking what is saved...");
  assert.equal(w({ kind: "unchanged" }).text, "Not saved. Your saved keys are unchanged.");
  assert.equal(w({ kind: "silent" }).text, "The bot does not answer. Nothing is confirmed; your changes are kept on this page.");
  assert.equal(w({ kind: "changed_elsewhere", rev: 9 }).text, "The keys were changed in another place. Nothing was written by this Save.");
  assert.equal(w({ kind: "changed_elsewhere", rev: 9 }).action, "load");
  // "nothing written" only for a refusal before the commit; never "save part of them first"
  for (const o of [{ kind: "unverified", reason: "r" }, { kind: "verified", rev: 8 }, { kind: "check", why: "unknown" }, { kind: "changed" }] as const) {
    assert.doesNotMatch(w(o).text, /nothing (was )?written/i);
  }
  for (const m of M.MOCK_SAVES) assert.doesNotMatch(F.outcomeText(run(m.value)).text, /part of them|first/i);
  assert.deepEqual(["verified", "unverified", "refused", "changed", "check"].map((k) => w({ kind: k, rev: 1, reason: "r", why: "unknown" } as never).baseline),
    ["draft", "stored", "keep", "stored", "keep"]);
});

test("save replies: 'nothing written' only for the pinned refusals; everything else is checked (5.5, A3 / A17)", () => {
  const d = M.unsavedDraft();
  const c = (reply: F.SaveReply) => F.classifyReply(reply, ctxFor(d));
  // the bridge's id-carrying pre-handler refusals and the page's own: refused, nothing written
  for (const t of ["command not allowed: keys.save", "open a map first", "a question is open - answer it first", "too long", "could not send"]) {
    assert.deepEqual(c({ ok: false, detail: t }), { kind: "refused", reason: t }, t);
  }
  // anything else is unknown: "Checking what is saved..." and the stored set decides
  for (const reply of [{ ok: false, detail: "failed: OSError" }, { ok: false, detail: "no reply from the app" }, { ok: false, detail: "something new" },
    { ok: true, detail: "not JSON" }, { ok: true, detail: JSON.stringify({ outcome: "saved_step_failed" }) },
    { ok: false, detail: JSON.stringify({ outcome: "verified" }) }, { ok: true, detail: JSON.stringify({ outcome: "refused", reason: "r" }) }]) {
    assert.deepEqual(c(reply), { kind: "check", why: "unknown" }, JSON.stringify(reply));
  }
  assert.deepEqual(c(null), { kind: "check", why: "no_answer" });
  // a revision refusal is checked first too (A5): the page's own earlier save may have landed
  assert.deepEqual(c({ ok: false, detail: JSON.stringify({ outcome: "refused", reason: "r", stored_rev: 9 }) }), { kind: "check", why: "revision", storedRev: 9 });
  assert.deepEqual(c({ ok: false, detail: JSON.stringify({ outcome: "refused", reason: "r", stored_rev: 7 }) }), { kind: "refused", reason: "r" });
  assert.equal(F.PRE_HANDLER_REFUSALS.length, 4);
  assert.equal(F.SAVE_TIMEOUT_MS, 10000);
  // the list against the texts as they are written today (read only): the bridge's id-carrying refusals and the page's own
  const bridge = fs.readFileSync("../msbot/ui/command_bridge.py", "utf8");
  for (const t of ["open a map first", "a question is open - answer it first"]) assert.ok(bridge.includes(`Rejected("${t}")`), t);
  assert.ok(bridge.includes(`Rejected(f"${F.PRE_HANDLER_PREFIX}`));
  const core = fs.readFileSync("src/bridge/core.ts", "utf8");
  for (const t of ["too long", "could not send"]) assert.ok(core.includes(`detail: "${t}"`), t);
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
  const swapped = [...v.items];
  swapped[i] = 8;
  assert.equal(swapped.filter((n: number) => n).length, v.items.filter((n: number) => n).length);
  assert.deepEqual(send({ items: swapped }), { kind: "unverified", reason: "the saved items differ from your keys" });
  assert.equal(send({ items: v.items.slice(1) }).kind, "unverified");
  assert.equal(send({ rev: 9 }).kind, "unverified");
  assert.equal(send({ hp_potion_pct: 50 }).kind, "unverified");
  assert.equal(send({ catalog: "items.2" }).kind, "unverified");
  assert.equal(send({ layout: "ansi104.0" }).kind, "unverified");
  // the new baseline is the re-read set
  const stored = F.storedOf(v, R, saved.first_from)!;
  assert.ok(K.sameKeys(stored, d));
  assert.equal(stored.rev, 8);
});

test("the keys.state check: the stored set decides an unknown reply, no reply and a revision refusal (5.5, A5)", () => {
  const d = M.unsavedDraft();
  const written = { ...saved, ...d, rev: 8 };
  const why = { why: "no_answer" } as const;
  assert.deepEqual(F.classifyRecheck(written, ctxFor(d), why), { kind: "verified", rev: 8, afterCheck: true });
  assert.equal(F.classifyRecheck(saved, ctxFor(d), why).kind, "unchanged");
  assert.equal(F.classifyRecheck(null, ctxFor(d), why).kind, "silent");
  assert.equal(F.classifyRecheck({ ...written, items: {} }, ctxFor(d), why).kind, "changed");
  assert.equal(F.classifyRecheck(M.MOCK_ELSEWHERE, ctxFor(d), why).kind, "changed");
  // a revision refusal: the page's own earlier save landed only if the stored set is the draft at next_rev(base)
  const rv = (state: typeof saved | null, storedRev: number) => F.classifyRecheck(state, ctxFor(d), { why: "revision", storedRev });
  assert.deepEqual(rv(written, 8), { kind: "verified", rev: 8, afterCheck: true, earlier: true });
  assert.deepEqual(rv(M.MOCK_ELSEWHERE, 9), { kind: "changed_elsewhere", rev: 9 });
  assert.equal(rv({ ...written, rev: 9 }, 9).kind, "changed_elsewhere");          // the draft, but written twice: not this one
  assert.equal(rv({ ...written, hp_potion_pct: 45 }, 8).kind, "changed_elsewhere");
  assert.equal(rv(null, 9).kind, "silent");
  // next_rev(base) = max(base, 0) + 1: after an unreadable file (-1) the new file is rev 1, never 0 (5.3)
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

test("page: HP potion Off puts the hidden level back to the stored one (or the default if that is not valid): it never blocks Save (MINOR-2)", () => {
  const off = (s: ReturnType<typeof start>) => P.keysReducer(s, { type: "role", role: "hp_potion", name: "" });
  // an invalid level typed, then Off: the level is hidden and goes back to the stored 50 %; no error, no change of it
  let s = P.keysReducer(start(), { type: "hp/pct", value: 10 });
  assert.deepEqual(K.checkDraft(s.draft, s.page.rules, R.catalog).errors.map((e) => e.code), ["hp-level"]);
  s = off(s);
  assert.deepEqual([s.draft.hp_potion_key, s.draft.hp_potion_pct], ["", saved.hp_potion_pct]);
  assert.deepEqual(K.checkDraft(s.draft, s.page.rules, R.catalog).errors, []);
  assert.deepEqual(K.diffKeys(s.saved, s.draft).map((c) => (c.kind === "role" ? c.field : c.code)), ["hp_potion_key"]);
  // a valid level changed, then Off: back to the stored level too (the level is not used while Off)
  assert.equal(off(P.keysReducer(start(), { type: "hp/pct", value: 70 })).draft.hp_potion_pct, saved.hp_potion_pct);
  // a stored level that today's rules do not allow: the default
  const odd = start(M.MOCK_PAGE, { ...saved, hp_potion_pct: 20 });
  assert.equal(off(odd).draft.hp_potion_pct, rules.defaults.hp_potion_pct);
  assert.deepEqual(K.checkDraft(off(odd).draft, rules, R.catalog).errors, []);
  // choosing a key keeps the level as it is
  assert.equal(P.keysReducer(P.keysReducer(start(), { type: "hp/pct", value: 70 }), { type: "role", role: "hp_potion", name: "end" }).draft.hp_potion_pct, 70);
});

test("page: Import opens only where the backend offers it (MAJOR-1; the app's real backend offers it since C-7)", () => {
  assert.equal(start().importAvailable, true);                               // the preview's default; the provider sets it from its backend
  assert.equal(P.keysReducer({ ...start(), importAvailable: false }, { type: "import/open" }).importing, null);
  assert.equal(P.keysReducer(start(), { type: "import/open" }).importing!.step, "source");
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
  const earlier = P.keysReducer(s, { type: "save/done", outcome: { kind: "verified", rev: 8, afterCheck: true, earlier: true }, stored: written });
  assert.ok(K.sameKeys(earlier.saved, earlier.draft));                       // the earlier save becomes the baseline (A5)
  const elsewhere = P.keysReducer(s, { type: "save/done", outcome: { kind: "changed_elsewhere", rev: 9 } });
  assert.deepEqual([elsewhere.draft, elsewhere.saved], [d, saved]);           // nothing loaded until the user asks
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
  s = P.keysReducer(s, { type: "import/picture", source: "game", label: "p", cells: null, notice: M.NOT_FOUND_NOTICE });
  assert.deepEqual([s.importing!.step, s.importing!.notice], ["level1", M.NOT_FOUND_NOTICE]);
  s = P.keysReducer(s, { type: "item", target: "import", code: "KeyQ", id: "haste" });
  s = P.keysReducer(s, { type: "item", target: "import", code: "KeyX", id: null });
  s = P.keysReducer(s, { type: "item", target: "import", code: "F12", id: "haste" });
  assert.ok(K.sameKeys(s.draft, saved));
  s = P.keysReducer(s, { type: "import/apply" });
  assert.deepEqual([s.draft.items.KeyQ, s.draft.items.KeyX, s.draft.items.F12], ["haste", undefined, undefined]);
});
