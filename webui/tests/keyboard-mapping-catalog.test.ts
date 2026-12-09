/* Keyboard Mapping C-6 (2026-12-09): the real item catalog with the game's original icons. The page validates the art
   it receives (a PNG data URL, else the generic glyph), draws every item icon through ONE resolver (art, then the
   illustration or Lucide glyph of the icon id), tells same-named entries apart by their skill book or catalog number,
   and names no catalog entry of its own (owner requirement: it renders what the push contains). Pure functions and a
   source scan; no bridge, no Python process. The fixture items here are made up. Run: npm test. */
import "./keyboard-mapping.resolve.ts";
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const C = await import("../src/features/keyboard-mapping/state/itemCatalog.ts");
const W = await import("../src/features/keyboard-mapping/state/wire.ts");
const K = await import("../src/features/keyboard-mapping/state/characterKeys.ts");
const B = await import("../src/features/keyboard-mapping/state/backendKeys.ts");
const M = await import("../src/features/keyboard-mapping/preview/mockData.ts");
const MC = await import("../src/features/keyboard-mapping/preview/mockCatalog.ts");

/** a 1x1 PNG, as Python sends a verified icon */
const PNG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==";

test("art: only a PNG data URL of base64 text is art; anything else is no art, never an error", () => {
  assert.equal(C.validArt(PNG), PNG);
  for (const bad of [null, undefined, 3, "", C.ART_PREFIX, "data:image/svg+xml;base64,PHN2Zy8+", "javascript:alert(1)",
    "https://example.invalid/x.png", "data:image/png;base64,iVBOR w0K", "data:image/png;base64,iVBORw0KGgo<",
    "data:image/png;base64,abc", "DATA:IMAGE/PNG;BASE64,iVBORw0KGgo=", C.ART_PREFIX + "A".repeat(C.MAX_ART_CHARS + 4)]) {
    assert.equal(C.validArt(bad), null, String(bad).slice(0, 40));
  }
});

test("one resolver, one order: the original art, else the item's glyph id (illustration, else Lucide)", () => {
  assert.deepEqual(C.iconSource({ art: PNG, icon: "zap" }), { art: PNG });
  assert.deepEqual(C.iconSource({ art: "data:image/gif;base64,R0lGODlh", icon: "zap" }), { iconId: "zap" });
  assert.deepEqual(C.iconSource({ art: null, icon: "potion-red" }), { iconId: "potion-red" });
  assert.deepEqual(C.iconSource({ icon: "hand" }), { iconId: "hand" });
  // every place that draws an ITEM's icon goes through ItemIcon (keycaps, the inspector's item names, the picker, the
  // import review rows and picture): no component draws an item's glyph id directly any more
  const dir = "src/features/keyboard-mapping";
  const files = ["components", "dialogs"].flatMap((d) => fs.readdirSync(path.join(dir, d)).filter((f) => f.endsWith(".tsx"))
    .map((f) => path.join(dir, d, f)));
  const direct = files.filter((f) => /ActionIcon iconId=\{(x|item|it|r\.item|row\.item)\.icon\}/.test(fs.readFileSync(f, "utf8")));
  assert.deepEqual(direct, []);
  const src = (f: string) => fs.readFileSync(path.join(dir, f), "utf8");
  assert.match(src("components/itemParts.tsx"), /<ItemIcon item=\{item\} size=\{20\} \/>/);
  assert.match(src("components/ItemPicker.tsx"), /<ItemIcon item=\{x\} size=\{20\} \/>/);
  assert.match(src("components/KeyboardBoard.tsx"), /<ItemIcon item=\{\{ art, icon: iconId \?\? "", name: artName \}\} size=\{24\} \/>/);
  assert.match(src("components/icons.tsx"), /<img src=\{s\.art\} width=\{size\} height=\{size\} alt=\{item\.name\} draggable=\{false\} \/>/);
  assert.match(src("dialogs/ImportDialog.tsx"), /art: x\?\.art \?\? null, artName: x\?\.name/);
});

/** the catalog push as Python's keys_catalog sends it since C-6 (art / job / source / confirmed on every item) */
function push(items: Record<string, unknown>[]): Record<string, unknown> {
  const base = MC.MOCK_CATALOG.items.map((x) => ({ ...x, retired: !!x.retired, art: null, job: null, source: null, confirmed: true }));
  return JSON.parse(JSON.stringify({
    layout: { version: M.MOCK_LAYOUT.version, codes: [...M.MOCK_LAYOUT.codes] },
    catalog: { version: "items.4", items: [...base, ...items] }, codes: { ...B.BACKEND_TO_CODE }, reserved: ["F12"],
    attack_label: { functions: ["attack"], kinds: ["skill"], skill_advisory: "..." }, provisional: false,
  }));
}
const item = (n: number, id: string, name: string, kind: string, more: Record<string, unknown> = {}) =>
  ({ n, id, name, kind, icon: kind === "potion" ? "potion-red" : "zap", suggests: null, clients: ["cosmic"], retired: false,
    art: PNG, job: null, source: `src/${n}`, confirmed: true, ...more });

test("decode: the C-6 fields pass through; wrong art is dropped (the generic glyph), a wrong confirmed is an error", () => {
  const r = W.decodeReceived(push([item(101, "item_a", "Swift Step", "buff", { job: "Book One", confirmed: false }),
    item(102, "item_b", "Swift Step", "buff", { job: "Book Two", art: "data:text/html;base64,PGI+" }),
    item(103, "item_c", "Plain Tonic", "potion", { job: 7, source: "" })]));
  assert.ok(r.ok, r.ok ? "" : r.error);
  if (!r.ok) return;
  const by = new Map(r.value.catalog.items.map((x) => [x.id, x]));
  assert.deepEqual(by.get("item_a"), { n: 101, id: "item_a", name: "Swift Step", kind: "buff", icon: "zap", suggests: null,
    clients: ["cosmic"], art: PNG, job: "Book One", source: "src/101", confirmed: false });
  assert.equal(by.get("item_b")!.art, undefined);                                 // not a PNG data URL: no art
  assert.deepEqual([by.get("item_c")!.job, by.get("item_c")!.source], [undefined, undefined]);
  assert.equal(by.get("attack")!.art, undefined);                                 // null art: the glyph
  assert.deepEqual(W.receivedProblems(r.value), []);
  const bad = W.decodeReceived(push([item(104, "item_d", "X", "skill", { confirmed: "no" })]));
  assert.equal(bad.ok, false);
});

test("the picker tells same-named entries apart by their skill book, else by their catalog number", () => {
  const cat = { version: "items.4", items: [
    item(1, "a1", "Swift Step", "buff", { job: "Book One" }), item(2, "a2", "Swift Step", "buff", { job: "Book Two" }),
    item(3, "b1", "Tonic", "potion", { source: "consume/7" }), item(4, "b2", "Tonic", "potion", { source: "consume/9" }),
    item(5, "c1", "Echo", "skill", { job: "Book One", source: "s/11" }), item(6, "c2", "Echo", "skill", { job: "Book One", source: "s/12" }),
    item(7, "d1", "Alone", "skill", { job: "Book One" }), item(8, "e1", "Gone", "skill", { retired: true, job: "Old" }),
    item(9, "e2", "Gone", "skill", { job: "New" }),
  ] } as unknown as Parameters<typeof C.itemDistinctions>[0];
  const d = C.itemDistinctions(cat);
  assert.deepEqual(Object.fromEntries(d), { a1: "Book One", a2: "Book Two", b1: "#7", b2: "#9", c1: "Book One #11", c2: "Book One #12" });
  assert.equal(C.itemDistinctions(cat), d);                                       // computed once per catalog
});

test("the board shows an item's art on its key, with the item's name; a key whose item is gone has none", () => {
  const cat = { version: "items.4", items: [...MC.MOCK_CATALOG.items,
    { ...item(101, "item_a", "Swift Step", "skill"), clients: ["cosmic"] }] } as unknown as typeof MC.MOCK_CATALOG;
  const d0 = K.withItem(K.withItem({ ...M.MOCK_RULES.defaults, items: {} } as never, "KeyA", "item_a"), "ControlLeft", "item_a");
  const d = { ...d0, items: { ...d0.items, KeyS: "no_such_item" } };
  const v = K.keyViews(d, d, M.MOCK_RULES, cat, K.checkDraft(d, M.MOCK_RULES, cat));
  assert.deepEqual([v.get("KeyA")!.art, v.get("KeyA")!.artName, v.get("KeyA")!.iconId], [PNG, "Swift Step", "zap"]);
  assert.deepEqual([v.get("ControlLeft")!.art, v.get("ControlLeft")!.visual], [PNG, "bot"]);
  assert.deepEqual([v.get("KeyS")!.art, v.get("KeyS")!.iconId], [undefined, K.UNAVAILABLE_ICON]);
  assert.equal(v.get("KeyD")!.art, undefined);
});

test("no catalog entry is named in the page's sources: no catalog key, catalog id or icon data", () => {
  // the owner's catalog keys are "<source>/<number>" and its ids "<source>_<number>" (skill, consume, function, ...);
  // the page must render what the push contains, so neither form - nor an embedded icon - appears in src/
  const walk = (d: string): string[] => fs.readdirSync(d, { withFileTypes: true })
    .flatMap((e) => (e.isDirectory() ? walk(path.join(d, e.name)) : /\.(ts|tsx)$/.test(e.name) ? [path.join(d, e.name)] : []));
  const files = walk("src");
  assert.ok(files.length > 50);
  const hits = files.flatMap((f) => {
    const t = fs.readFileSync(f, "utf8");
    return [...t.matchAll(/\b(?:skill|consume|function|basic_action|etc|setup|cash)[/_][0-9]{2,}\b/g), ...t.matchAll(/data:image\/png;base64,[A-Za-z0-9+/]/g)]
      .map((m) => `${f}: ${m[0]}`);
  });
  assert.deepEqual(hits, []);
});
