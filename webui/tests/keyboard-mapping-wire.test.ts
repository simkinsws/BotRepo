/* Keyboard Mapping C-1 (spec revision 3.3, 5.2 / 5.3): the backend key names against the input layer's SCAN table, the
   tables the page RECEIVES with `keys.catalog` (decoded and checked against this page), and the encode / decode round
   trip over the received table. Pure functions; no bridge, no Python process. Run: npm test. */
import "./keyboard-mapping.resolve.ts";
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";

const B = await import("../src/features/keyboard-mapping/state/backendKeys.ts");
const C = await import("../src/features/keyboard-mapping/state/itemCatalog.ts");
const MC = await import("../src/features/keyboard-mapping/preview/mockCatalog.ts");
const K = await import("../src/features/keyboard-mapping/state/characterKeys.ts");
const L = await import("../src/features/keyboard-mapping/state/keyboardLayout.ts");
const W = await import("../src/features/keyboard-mapping/state/wire.ts");
const M = await import("../src/features/keyboard-mapping/preview/mockData.ts");

/** the names of msbot/farm/input.py's SCAN table, as written today (read only) */
function scanNames(): string[] {
  const src = fs.readFileSync("../msbot/farm/input.py", "utf8");
  const block = src.slice(src.indexOf("SCAN = {"), src.indexOf("}", src.indexOf("SCAN = {")) + 1);
  return [...block.matchAll(/"([a-z0-9]+)":\s*\(0x[0-9A-Fa-f]+,\s*(?:True|False)\)/g)].map((m) => m[1]);
}

/** a `keys_catalog` push shaped exactly as msbot/ui/keys_commands.py keys_catalog sends it (bbe348e), over the page's mock
    tables, through JSON text as the bridge carries it */
function push(): Record<string, unknown> {
  return JSON.parse(JSON.stringify({
    layout: { version: M.MOCK_LAYOUT.version, codes: [...M.MOCK_LAYOUT.codes] },
    catalog: { version: MC.MOCK_CATALOG.version, items: MC.MOCK_CATALOG.items.map((x) => ({ ...x, retired: !!x.retired })) },
    codes: { ...B.BACKEND_TO_CODE }, reserved: ["F12"],
    attack_label: { functions: ["attack"], kinds: ["skill"], skill_advisory: "You labelled the attack key {name}. ..." },
    provisional: true,
  }));
}

test("every SCAN name of the input layer round-trips name -> layout key -> name, one to one", () => {
  const names = scanNames();
  assert.equal(names.length, 38);
  assert.deepEqual([...names].sort(), [...B.PRESSABLE_NAMES].sort());
  const codes = new Set<string>();
  for (const n of names) {
    const code = B.codeOf(n);
    assert.ok(code && L.KEY_BY_ID.has(code), `${n} -> ${code}`);
    assert.notEqual(code, K.RESERVED_CODE);
    assert.equal(B.backendOf(code), n);
    codes.add(code!);
  }
  assert.equal(codes.size, names.length);
  assert.equal(B.codeOf(""), null);
  assert.equal(B.codeOf("numpad1"), null);
  assert.equal(B.backendOf(null), null);
  assert.deepEqual(B.backendTableProblems(B.BACKEND_TO_CODE), []);
});

test("the received tables: Python's keys_catalog push decodes and fits this page", () => {
  const r = W.decodeReceived(push());
  assert.ok(r.ok, r.ok ? "" : r.error);
  if (!r.ok) return;
  assert.equal(r.value.layout.version, "ansi104.1");
  assert.equal(r.value.layout.codes.length, 103);
  assert.equal(r.value.catalog.version, "items.3");
  assert.deepEqual(r.value.attackLabel, { functions: ["attack"], kinds: ["skill"] });
  assert.deepEqual(W.receivedProblems(r.value), []);
  // retired: false arrives as no flag, true stays
  const ids = C.itemsById(r.value.catalog);
  assert.equal(ids.get("attack")!.retired, undefined);
  assert.equal(ids.get("double_stab")!.retired, true);
  // fields the page does not use are ignored; codes is optional (5.2 does not list it)
  const { codes: _c, ...noCodes } = push(); void _c;
  const nc = W.decodeReceived(noCodes);
  assert.ok(nc.ok && nc.value.codes === undefined && W.receivedProblems(nc.value).length === 0);
  // the page encodes with what it received: the same args as with the mock tables
  const d = K.draftOf(M.MOCK_SAVED);
  assert.deepEqual(W.buildSaveArgs(d, 7, r.value), W.buildSaveArgs(d, 7, M.MOCK_RECEIVED));
});

test("the received tables: a wrong shape is refused, a table that does not fit makes the page out of date", () => {
  const bad = (patch: (p: Record<string, any>) => void) => { const p = push(); patch(p); return W.decodeReceived(p); };
  const err = (patch: (p: Record<string, any>) => void) => { const r = bad(patch); assert.ok(!r.ok, "refused"); return r.ok ? "" : r.error; };
  assert.equal(W.decodeReceived(null).ok, false);
  assert.equal(W.decodeReceived("tables").ok, false);
  assert.match(err((p) => { delete p.layout; }), /layout table/);
  assert.match(err((p) => { p.layout.codes = [1, 2]; }), /layout table/);
  assert.match(err((p) => { p.catalog.items = "x"; }), /catalog/);
  assert.match(err((p) => { p.catalog.items[0].kind = "spell"; }), /entry 0: unknown kind/);
  assert.match(err((p) => { p.catalog.items[0].n = "1"; }), /entry 0: n is not a whole number/);
  assert.match(err((p) => { p.catalog.items[0].n = 1.5; }), /entry 0: n is not a whole number/);
  assert.match(err((p) => { p.catalog.items[2].suggests = "mana"; }), /entry 2: unknown suggests/);
  assert.match(err((p) => { p.catalog.items[2].clients = ["pc"]; }), /entry 2: clients/);
  assert.match(err((p) => { p.catalog.items[2].retired = "no"; }), /entry 2: retired/);
  assert.match(err((p) => { p.codes = { ctrl: 17 }; }), /key name table/);
  assert.match(err((p) => { delete p.attack_label; }), /attack-label rule/);
  assert.match(err((p) => { p.attack_label = { functions: "attack", kinds: [] }; }), /attack-label rule/);
  // decodes, but does not fit this page: Save is disabled (receivedProblems is the store's outOfDate)
  const problems = (patch: (p: Record<string, any>) => void) => { const r = bad(patch); assert.ok(r.ok); return r.ok ? W.receivedProblems(r.value).join(" | ") : ""; };
  assert.match(problems((p) => { p.codes.ctrl = "ControlRight"; }), /ctrl is ControlRight for the bot but ControlLeft on this page/);
  assert.match(problems((p) => { delete p.codes.pagedown; }), /pagedown is missing from the bot's table/);
  assert.match(problems((p) => { p.codes.numpad1 = "Numpad1"; }), /numpad1 is not known to this page/);
  assert.match(problems((p) => { p.codes.toString = "Tab"; }), /toString is not known to this page/);
  assert.match(problems((p) => { p.layout.codes.push("F12"); }), /F12 is in the layout table/);
  assert.match(problems((p) => { p.layout.codes.pop(); }), /missing from the layout table/);
  assert.match(problems((p) => { p.catalog.items[1].n = 1; }), /duplicate n 1/);
});

test("encode / decode round trip over the received table: every offered item on its own key, and a full board", () => {
  const r = W.decodeReceived(push());
  assert.ok(r.ok);
  if (!r.ok) return;
  const offered = r.value.catalog.items.filter((x) => !x.retired);
  const codes = r.value.layout.codes;
  // every offered item, each on another key
  const one = Object.fromEntries(offered.map((x, i) => [codes[i], x.id]));
  const e1 = W.encodeItems(one, r.value);
  assert.ok(e1.ok);
  if (!e1.ok) return;
  assert.deepEqual(e1.value.filter((n) => n).sort((a, b) => a - b), offered.map((x) => x.n).sort((a, b) => a - b));
  const d1 = W.decodeItems(e1.value, r.value);
  assert.ok(d1.ok && JSON.stringify(Object.entries(d1.value).sort()) === JSON.stringify(Object.entries(one).sort()));
  // all 103 keys labelled (cycling the offered items), through the bridge's JSON text, and back
  const full = Object.fromEntries(codes.map((c, i) => [c, offered[i % offered.length].id]));
  const args = W.buildSaveArgs({ attack_key: "ctrl", hp_potion_key: "delete", hp_potion_pct: 50, items: full }, 3, r.value);
  assert.ok(args.ok);
  if (!args.ok) return;
  assert.ok(args.value.items.every((n) => n > 0));
  assert.ok(W.commandBody(1, args.value).length < 2000);
  const back = W.parseSaveArgs(JSON.parse(JSON.stringify(args.value)), r.value);
  assert.ok(back.ok && K.sameKeys(back.value, { attack_key: "ctrl", hp_potion_key: "delete", hp_potion_pct: 50, items: full }));
  // refusals of a whole save (5.3): another layout / catalog version, a retired index, an item on F12
  assert.equal(W.parseSaveArgs({ ...args.value, layout: "ansi104.2" }, r.value).ok, false);
  assert.equal(W.parseSaveArgs({ ...args.value, catalog: "items.4" }, r.value).ok, false);
  const retired = r.value.catalog.items.find((x) => x.retired)!;
  assert.equal(W.parseSaveArgs({ ...args.value, items: args.value.items.map((n, i) => (i === 0 ? retired.n : n)) }, r.value).ok, false);
  assert.equal(W.buildSaveArgs({ attack_key: "ctrl", hp_potion_key: "", hp_potion_pct: 50, items: { F12: "attack" } }, 3, r.value).ok, false);
});
