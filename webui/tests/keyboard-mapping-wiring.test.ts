/* Keyboard Mapping C-8 (spec revision 3.3, 7.6): the wiring into the app. The Farming and Settings rows show the
   character's keys read-only as K-5 sends them, or K-5's "could not be read" note on null (never a key); the old key
   selects and their Save are gone; the route and its sidebar entry. Run: npm test. */
import "./keyboard-mapping.resolve.ts";
import { test } from "node:test";
import assert from "node:assert/strict";

const KS = await import("../src/features/keyboard-mapping/state/keysSummary.ts");
const NOTE = "Your character's keys could not be read - see Keyboard Mapping";
const dec = (h: string) => h.replace(/&#x27;/g, "'").replace(/&amp;/g, "&");
const text = (h: string) => dec(h).replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");

test("the row texts: the roles in the page's key words; K-5's note (never a key) on null", () => {
  assert.deepEqual(KS.attackRow("ctrl", null), { text: "L Ctrl", warn: false });
  assert.deepEqual(KS.attackRow(null, NOTE), { text: NOTE, warn: true });
  assert.deepEqual(KS.attackRow(undefined, undefined), { text: KS.NOT_SHOWN, warn: true });
  assert.deepEqual(KS.attackRow("", NOTE), { text: NOTE, warn: true });
  assert.deepEqual(KS.potionRow({ key: "delete", pct: 50 }), { text: "Delete below 50 % HP", warn: false });
  assert.deepEqual(KS.potionRow({ key: "", pct: 50 }), { text: "No HP potion", warn: false });
  assert.equal(KS.potionRow(null), null);
});

test("render: Farming shows the attack key and the HP potion read-only, with no select and no per-map Save", async () => {
  const { renderCases } = await import("./design-system/render.mjs");
  const c = (await renderCases(undefined, "../keyboard-mapping-wiring/cases.tsx")) as Record<string, string>;
  const ok = c["farming, character keys"];
  assert.match(text(ok), /Attack key L Ctrl Edit in Keyboard Mapping \(sidebar\)/);
  assert.match(text(ok), /HP potion key Delete below 50 % HP Edit in Keyboard Mapping \(sidebar\)/);
  assert.match(text(ok), /For FSoE \(100040000\) \(character keys\)\./);
  for (const h of [ok, c["farming, keys unreadable"], c["farming, no HP potion"]]) {
    assert.doesNotMatch(h, /<select/);
    assert.doesNotMatch(h, /Save for this map|Attack key saved for this map/);
    assert.match(h, /Save farm settings/);                                  // attack range and tolerance stay editable
  }
  const bad = c["farming, keys unreadable"];
  assert.match(dec(bad), new RegExp(`<span class="text-warning">${NOTE}</span>`));
  assert.doesNotMatch(text(bad), /Attack key (L Ctrl|ctrl|X)\b/);
  assert.match(text(bad), /the HP potion setting is not shown/);
  assert.doesNotMatch(text(bad), /HP potion key/);
  assert.match(text(c["farming, no HP potion"]), /HP potion key No HP potion .*Attack key X /);
});

test("render: Settings shows the keys in the Character card, not in Bot settings; the note on null", async () => {
  const { renderCases } = await import("./design-system/render.mjs");
  const c = (await renderCases(undefined, "../keyboard-mapping-wiring/cases.tsx")) as Record<string, string>;
  assert.match(text(c["settings, character keys"]), /Character .*Keys Attack L Ctrl · Edit in Keyboard Mapping \(sidebar\)/);
  assert.doesNotMatch(text(c["settings, character keys"]), /Attack key/);
  const bad = c["settings, keys unreadable"];
  assert.match(dec(bad), new RegExp(`<span class="text-warning">Attack ${NOTE} · Edit in Keyboard Mapping \\(sidebar\\)</span>`));
});

test("route: its own sidebar entry 'Keyboard Mapping'; the screen reads its own data, not the pages channel", async () => {
  const { renderCases } = await import("./design-system/render.mjs");
  const c = (await renderCases(undefined, "../keyboard-mapping-wiring/cases.tsx")) as Record<string, string>;
  const nav = JSON.parse(c.nav) as { nav: [string, string][]; screen: { title: string; subtitle: string } };
  assert.deepEqual(nav.nav.find(([k]) => k === "keyboard"), ["keyboard", "Keyboard Mapping"]);
  assert.equal(nav.screen.title, "Keyboard Mapping");
  // no pages data needed (pages null): the route renders the Keyboard Mapping screen, which asks the bot itself
  assert.equal(c.route, "true");
  assert.match(c["keyboard screen"], /^<KeysEditorHost\[variant=page\]>/);
});

test("wizard Keys step: the same editor (wizard variant) with its unsaved-keys question; no old selects, no old Save", async () => {
  const { renderCases } = await import("./design-system/render.mjs");
  const c = (await renderCases(undefined, "../keyboard-mapping-wiring/cases.tsx")) as Record<string, string>;
  const k = c["wizard keys step"];
  assert.match(k, /<KeysEditorHost\[variant=wizard\]> <KeysLeaveQuestion> {2}<\/KeysLeaveQuestion> <\/KeysEditorHost>/);
  assert.match(k, /Keys are your character's and are used on every map/);
  assert.match(k, /F12 is the emergency stop: it is reserved and never used for anything else\./);
  assert.match(k, /<ItemList>/);
  assert.doesNotMatch(k, /SelectInput|Save attack key|Save HP potion|Keys are saved for/);
});
