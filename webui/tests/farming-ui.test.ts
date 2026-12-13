/* 0.1.6 Farming UI (owner specification FARMING_UI_SPEC_2026-12-13.md, reference owner_reference_2026-12-13.png): the
   Farming page's layout, presentation only. The panels (Combat; Session and Potions; the development-only Farming area
   first), the Advanced settings accordion (collapsed by default), the footer with the page's main Save and the real
   persistence model, the state word beside every switch, the MP / HP note only where the code has that dependency, the
   design-system scope and the owner's values, and nothing the page has no data or function for. The texts, commands and
   controls themselves are pinned by farming-combat-skill.test.ts and keyboard-mapping-wiring.test.ts. Run: npm test. */
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const dec = (h: string) => h.replace(/&#x27;/g, "'").replace(/&amp;/g, "&").replace(/&quot;/g, "\"");
const text = (h: string) => dec(h).replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");
const headings = (h: string, tag: "h2" | "h3") =>
  [...dec(h).matchAll(new RegExp(`<${tag} class="farming-panel-heading[^"]*"[^>]*>(?:<svg[\\s\\S]*?</svg>)?([^<]*)<`, "g"))].map((m) => m[1]);
const between = (h: string, a: string, b?: string) => { const i = h.indexOf(a); assert.ok(i >= 0, a); const j = b ? h.indexOf(b, i) : -1; return h.slice(i, j >= 0 ? j : undefined); };
const count = (h: string, re: RegExp) => (h.match(re) ?? []).length;
const FOOTER = "<footer class=\"farming-footer\"";
const ADVANCED = "<section class=\"farming-advanced\"";

async function render(): Promise<Record<string, string>> {
  const { renderCases } = await import("./design-system/render.mjs");
  return (await renderCases(undefined, "../farming-ui/cases.tsx")) as Record<string, string>;
}

test("the page is a design-system screen in its own scope, with the Keyboard Mapping V2 surfaces and one panel colour", async () => {
  for (const [k, h] of Object.entries(await render())) {
    assert.match(h, /^<div class="ds-root farming-scope km-editor"/, k);
    assert.match(h, /<div class="farming-page" data-cat="farm-panel">/, k);
  }
});

test("the panels: Session and Potions, Combat (the grid shows Combat on the left); Advanced settings and the footer after them", async () => {
  const c = await render();
  assert.deepEqual(headings(c["customer"], "h2"), ["Session", "Potions", "Combat"]);
  assert.deepEqual(headings(c["development"], "h2"), ["Farming area", "Session", "Potions", "Combat"]);
  const h = c["customer"];
  const at = ["farming-right-column", "farming-combat-panel", ADVANCED, FOOTER].map((k) => h.indexOf(k));
  assert.ok(at.every((i, n) => i > 0 && (n === 0 || i > at[n - 1])), `DOM order ${at}`);
  // the desktop grid: Combat in the first column, Session and Potions in the second (owner: about 46 / 54 %)
  const css = readFileSync(new URL("../src/screens/farming/farming.css", import.meta.url), "utf8");
  assert.match(css, /\.farming-grid \{\s*display: grid;\s*grid-template-columns: minmax\(0, 0\.92fr\) minmax\(0, 1\.08fr\);/);
  assert.match(css, /\.farming-grid > \.farming-combat-panel \{\s*grid-column: 1;\s*grid-row: 1;/);
  assert.match(css, /\.farming-grid > \.farming-right-column \{\s*grid-column: 2;\s*grid-row: 1;/);
  assert.match(css, /@container farming \(max-width: 900px\) \{\s*\.farming-grid \{\s*grid-template-columns: minmax\(0, 1fr\);/);
  // without Smart Patrol's settings and without the combat skill's: no Session panel; no Potions panel when nothing is shown in it
  const noSp = c["customer, no Smart Patrol settings"];
  assert.deepEqual(headings(noSp, "h2"), ["Potions", "Combat"]);
  const neither = c["customer, no combat skill settings"];
  assert.deepEqual(headings(neither, "h2"), ["Session", "Potions", "Combat"]);
});

test("Advanced settings: collapsed by default, one button that controls its region; only the settings that exist", async () => {
  for (const [k, h] of Object.entries(await render())) {
    const m = /<button type="button" class="farming-advanced-trigger" aria-expanded="false" aria-controls="([^"]+)"/.exec(h);
    assert.ok(m, `${k}: the trigger, collapsed`);
    const region = between(h, `id="${m![1]}"`, FOOTER);
    assert.match(region, new RegExp(`^id="${m![1].replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}" class="farming-advanced-body" hidden=""`), k);
    assert.match(text(between(h, ADVANCED, `id="${m![1]}"`)), /Advanced settings Platform tolerance, recognition, ropes & ladders, and other advanced options\./, k);
  }
  const h = (await render())["customer"];
  const region = between(h, "class=\"farming-advanced-body\"", FOOTER);
  assert.deepEqual(headings(region, "h3"), ["Smart Patrol", "Basic attack"]);
  // the three advanced switches (the reference's "recognition, ropes & ladders") and the basic attack's values with their Save
  assert.equal(count(region, /role="switch"/g), 3);
  assert.match(text(region), /Attack range Range: automatic The basic attack uses 70 px\. Platform tolerance \(px\) Save farm settings/);
});

test("every switch shows its state word from its actual state (the reference's Enabled / Disabled)", async () => {
  for (const [k, h] of Object.entries(await render())) {
    const on = count(h, /role="switch"[^>]*aria-checked="true"|aria-checked="true"[^>]*role="switch"/g);
    const all = count(h, /role="switch"/g);
    assert.equal(count(h, /class="farming-state">Enabled</g), on, k);
    assert.equal(count(h, /class="farming-state">Disabled</g), all - on, k);
  }
  const h = (await render())["customer"];
  assert.equal(count(h, /role="switch"/g), 8);       // five capabilities, the skill, jump attacks, MP potions (as before)
  assert.match(text(between(h, "farming-combat-panel")), /^[^]*?Combat Enabled /);
});

test("the Combat panel: its switch in the header, the skill rows, jump attacks and the saved attack key on a keycap", async () => {
  const h = (await render())["customer"];
  const combat = between(h, "farming-combat-panel", ADVANCED);
  assert.match(combat, /<div class="farming-panel-header">[^]*?aria-label="Combat"[^]*?<\/div><div class="farming-panel-body">/);
  // the skill (with the app's line across the panel), its on / off switch on its own row, then the level, range and jumps
  assert.match(text(combat), /Combat skill None Lucky Seven - key A Lucky Seven on key A is saved\. .*Use the combat skill Enabled Keen Eyes level .*Skill range about 290 px \(estimate\) Jump attacks Use jump attacks /);
  assert.match(combat, /<span class="farming-keycap">L Ctrl<\/span>/);
  assert.match(text(combat), /Attack key L Ctrl Edit in Keyboard Mapping \(sidebar\)/);
  // the attack key is the character's saved key, never a fixed one
  const x = (await render())["development"];
  assert.match(x, /<span class="farming-keycap">L Ctrl<\/span>/);
  // no link that cannot navigate (the rows are not links: Keyboard Mapping is in the sidebar)
  assert.doesNotMatch(h, /<a\b/);
});

test("Potions: the HP row with its switch, the saved key on a keycap and its level; the MP row with its switch and level", async () => {
  const h = (await render())["customer"];
  const hp = between(h, "farming-potion-row farming-potion-row--hp", "farming-potion-row farming-potion-row--mp");
  assert.match(hp, /class="lucide[^"]* farming-hp-icon"/);
  assert.match(hp, /aria-label="HP potions"/);
  assert.match(hp, /<span class="farming-keycap">Delete<\/span><span class="farming-value">below 50 % HP<\/span>/);
  assert.match(text(hp), /HP potion key Delete below 50 % HP Edit in Keyboard Mapping \(sidebar\) For FSoE \(100040000\) \(character keys\)\./);
  const mp = between(h, "farming-potion-row farming-potion-row--mp", "farming-combat-panel");
  assert.match(mp, /class="lucide[^"]* farming-mp-icon"/);
  assert.match(text(mp), /MP potions Use MP potions Enabled MP potion level below 20 % MP For FSoE \(100040000\) \(its map settings\)\./);
  assert.match(text(mp), /MP potions: not authorized \(outstanding V1 requirement\)/);
});

test("the MP / HP note only when MP potions are on and HP potions are off (the code's dependency: combat_config MP_USED)", async () => {
  const c = await render();
  const NOTE = /MP potions currently require HP potions to be enabled\./;
  const py = readFileSync(new URL("../../msbot/combat_config.py", import.meta.url), "utf8");
  assert.match(py, /while HP potions are on/, "the dependency still exists in the app");
  assert.match(text(c["customer, MP potions on and HP potions off"]), NOTE);
  assert.match(c["customer, MP potions on and HP potions off"], /<div class="farming-warning" role="status">/);
  for (const k of ["customer", "customer, MP potions off and HP potions off", "customer, no Smart Patrol settings", "customer, no combat skill settings"]) {
    assert.doesNotMatch(text(c[k]), NOTE, k);
  }
});

test("Session: the approved duration choice; Custom shows the minutes box and Set", async () => {
  const c = await render();
  const s = between(c["customer"], "farming-session-panel", "farming-potions-panel");
  assert.match(s, /aria-label="Session duration"/);
  assert.doesNotMatch(s, /Session duration in minutes/);
  const custom = between(c["customer, custom session length"], "farming-session-panel", "farming-potions-panel");
  assert.match(custom, /type="number" min="1" max="300" step="1" aria-label="Session duration in minutes"[^>]*value="255"/);
  assert.match(text(custom), /minutes Set/);
});

test("the footer: the real persistence model in words, one main Save (Save combat settings), no unsaved mark when nothing is edited", async () => {
  const c = await render();
  const f = between(c["customer"], FOOTER);
  assert.match(text(f), /The Combat, HP potion and advanced switches and the preset session lengths are saved at once\. The combat skill, jump attack and MP potion settings are kept only after you save them\./);
  assert.match(f, /<button[^>]*class="[^"]*ds-btn--primary[^"]*farming-save-button[^"]*"[^>]*>[^]*?Save combat settings<\/button>/);
  assert.doesNotMatch(f, /Unsaved changes/);
  assert.equal(count(c["customer"], /farming-save-button/g), 1);
  // without the combat skill's settings: no main Save, only the immediate saves' sentence
  const noCs = between(c["customer, no combat skill settings"], FOOTER);
  assert.doesNotMatch(noCs, /farming-save-button|kept only after/);
  assert.match(text(noCs), /are saved at once\./);
  // without Smart Patrol's settings: only the combat sentence
  assert.doesNotMatch(text(between(c["customer, no Smart Patrol settings"], FOOTER)), /saved at once/);
});

test("a run in progress: the page's refusal note as a warning banner; the controls and the main Save disabled as before", async () => {
  const h = (await render())["customer, running"];
  assert.match(h, /class="ds-alert ds-alert--warning" role="status"><svg[^>]*>.*?<\/svg>Smart Patrol is running - stop it to change these settings\./s);
  for (const l of ["Combat", "HP potions", "Use jump attacks", "Use MP potions", "Use the combat skill"]) {
    assert.match(h, new RegExp(`aria-label="${l}"[^>]*disabled=""|disabled=""[^>]*aria-label="${l}"`), l);
  }
  assert.match(h, /<button[^>]*disabled=""[^>]*farming-save-button|<button[^>]*farming-save-button[^>]*disabled=""/);
});

test("the emergency stop: the header's (shell); on the page only while it is ACTIVE, with Reset and the F12 sentence", async () => {
  const c = await render();
  assert.doesNotMatch(text(c["customer"]), /Emergency stop/);
  const on = c["customer, emergency stop active"];
  assert.match(on, /class="ds-alert farming-estop" role="status"/);          // the danger tone is the banner's default
  assert.match(text(on), /Emergency stop ACTIVE - F12 pressed\. Stops farming and sends a release for every held key at once\. .*The F12 key does the same during a run\./);
  assert.match(text(on), /Reset emergency stop/);
});

test("nothing the page has no data or function for: no summary, timestamp, Start, statistics, bars, art or link", async () => {
  for (const [k, h] of Object.entries(await render())) {
    const t = text(h);
    assert.doesNotMatch(t, /Farming Summary|Current Setup|UPDATED|ago\b|Last saved|EXP|CPU|Engine:|Recognition:|System Status|Profile:|Open Keyboard Mapping/, k);
    assert.doesNotMatch(h, />\s*(?:<svg[^]*?<\/svg>)?\s*(?:Start|Pause|Stop)\s*</, k);
    assert.doesNotMatch(h, /<img\b|<picture\b|url\(|<a\b|role="progressbar"/, k);
  }
});

test("the owner's values: declared once on .farming-page, used through var(--farm-*)", () => {
  const css = readFileSync(new URL("../src/screens/farming/farming.css", import.meta.url), "utf8");
  for (const v of ["--farm-bg-dark: #08091f;", "--farm-panel-bg: #15132f;", "--farm-purple: #a855f7;", "--farm-text: #f5f2ff;",
    "--farm-divider: rgba(157, 126, 207, 0.19);", "--farm-hp: #ff518d;", "--farm-mp: #32bdff;", "--farm-warning: #edbc48;", "--farm-radius: 15px;"]) {
    assert.equal(css.split(v).length - 1, 1, v);
  }
  assert.match(css, /\.farming-panel \{[^}]*border-radius: var\(--farm-radius\);[^}]*background: var\(--farm-panel-fill\);[^}]*box-shadow: var\(--farm-panel-shadow\);/);
  assert.match(css, /@container farming \(max-width: 540px\)/);
  assert.match(css, /@media \(prefers-reduced-motion: reduce\)/);
  assert.doesNotMatch(css, /backdrop-filter|blur\(|@keyframes|animation:/);
});
