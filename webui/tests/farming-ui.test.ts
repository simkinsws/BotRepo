/* 0.1.6 Farming UI (owner direction 2026-12-13): the Farming page in the approved visual reference's layout, presentation
   only. The cards and their order (Smart Patrol, Potions & recovery, Combat with Basic attack and Combat skill, Emergency
   stop; the development-only Farming area first), the rows each card carries, the design-system scope, and nothing the
   page has no data for (the reference's summary card, status pills, badge and art). The texts, commands and controls
   themselves are pinned by farming-combat-skill.test.ts and keyboard-mapping-wiring.test.ts. Run: npm test. */
import { test } from "node:test";
import assert from "node:assert/strict";

const dec = (h: string) => h.replace(/&#x27;/g, "'").replace(/&amp;/g, "&").replace(/&quot;/g, "\"");
const text = (h: string) => dec(h).replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");
const titles = (h: string, tag: "h2" | "h3") => [...dec(h).matchAll(new RegExp(`<${tag} class="ds-card-title"[^>]*>([^<]*)<`, "g"))].map((m) => m[1]);
const between = (h: string, a: string, b?: string) => { const i = h.indexOf(a); assert.ok(i >= 0, a); return h.slice(i, b ? h.indexOf(b, i) : undefined); };
const count = (h: string, re: RegExp) => (h.match(re) ?? []).length;

async function render(): Promise<Record<string, string>> {
  const { renderCases } = await import("./design-system/render.mjs");
  return (await renderCases(undefined, "../farming-ui/cases.tsx")) as Record<string, string>;
}

test("the page is a design-system screen in its own scope, with the Keyboard Mapping V2 surfaces and one panel colour", async () => {
  const c = await render();
  for (const [k, h] of Object.entries(c)) {
    assert.match(h, /^<div class="ds-root farming-scope km-editor"/, k);
    assert.match(h, /<div class="farming-page" data-cat="farm-panel">/, k);
  }
});

test("the cards in the reference's order; the Combat card holds Basic attack and Combat skill", async () => {
  const c = await render();
  assert.deepEqual(titles(c["customer"], "h2"), ["Smart Patrol", "Potions & recovery", "Combat", "Emergency stop"]);
  assert.deepEqual(titles(c["customer"], "h3"), ["Basic attack", "Combat skill"]);
  assert.deepEqual(titles(c["development"], "h2"), ["Farming area", "Smart Patrol", "Potions & recovery", "Combat", "Emergency stop"]);
  const h = c["customer"];
  const at = ["patrol", "potions", "combat", "estop"].map((k) => h.indexOf(`farming-card--${k}`));
  assert.ok(at.every((i, n) => i > 0 && (n === 0 || i > at[n - 1])), `DOM order ${at}`);
  // without Smart Patrol's settings: no Smart Patrol or Potions card, Combat and the Emergency stop full width
  const none = c["customer, no Smart Patrol settings"];
  assert.deepEqual(titles(none, "h2"), ["Combat", "Emergency stop"]);
  assert.match(none, /class="farming-grid" data-patrol="none"/);
});

test("Potions & recovery carries the HP potion row and the app's MP potion line; Smart Patrol keeps its switches", async () => {
  const h = (await render())["customer"];
  const patrol = text(between(h, "farming-card--patrol", "farming-card--potions"));
  const potions = text(between(h, "farming-card--potions", "farming-card--combat"));
  assert.match(potions, /HP potion key Delete below 50 % HP Edit in Keyboard Mapping \(sidebar\) For FSoE \(100040000\) \(character keys\)\./);
  assert.match(potions, /MP potions: not authorized \(outstanding V1 requirement\)/);
  assert.doesNotMatch(patrol, /HP potion key|MP potions:/);
  assert.match(patrol, /Session length/);
  assert.equal(count(between(h, "farming-card--patrol", "farming-card--potions"), /role="switch"/g), 5);
  // one icon per known capability (presentation only), the switch's name unchanged
  assert.equal(count(h, /class="lucide[^"]* farming-cap__icon"/g), 5);
  // every switch of the page, as before: five capabilities, the skill, jump attacks, MP potions
  assert.equal(count(h, /role="switch"/g), 8);
});

test("the Emergency stop card: the real state, one button (Emergency stop, or Reset when active), the F12 sentence", async () => {
  const c = await render();
  const off = between(c["customer"], "farming-card--estop");
  assert.match(text(off), /Emergency stop Not active Stops farming and sends a release for every held key at once\. .*The F12 key does the same during a run\./);
  assert.equal(count(off, /<button/g), 1); assert.match(off, /Emergency stop<\/span><\/button>/);
  const on = between(c["customer, emergency stop active"], "farming-card--estop");
  assert.match(on, /data-latched="true">ACTIVE - F12 pressed</);
  assert.equal(count(on, /<button/g), 1); assert.match(text(on), /Reset emergency stop/);
  assert.doesNotMatch(on, /Emergency stop<\/span><\/button>/);
});

test("a run in progress: the page's refusal note as a warning banner; the controls disabled as before", async () => {
  const h = (await render())["customer, running"];
  assert.match(h, /class="ds-alert ds-alert--warning" role="status"><svg[^>]*>.*?<\/svg>Smart Patrol is running - stop it to change these settings\./s);
  for (const l of ["Combat", "HP potions", "Use jump attacks", "Use MP potions", "Use the combat skill"]) {
    assert.match(h, new RegExp(`aria-label="${l}"[^>]*disabled=""|disabled=""[^>]*aria-label="${l}"`), l);
  }
});

test("nothing the page has no data or function for: no summary card, status pills, version badge or art", async () => {
  for (const [k, h] of Object.entries(await render())) {
    assert.doesNotMatch(text(h), /Farming Summary|Current Setup|Skill Settings|no gameplay yet|Engine:|Recognition:|System Status|Authorization|Profile:|Use one key only/, k);
    assert.doesNotMatch(h, /<img\b|<picture\b|url\(/, k);
  }
});
