/* 0.1.6 C1 (M6.1): the Farming page's Combat section - INV-79 (customer builds: the attack range is read-only "Range:
   automatic", the saved value is never sent; development builds keep the number box; the Settings page says the same) and the "Combat skill" control
   (msbot/ui/page_data.py PageData.combat_skill -> msbot/combat_config.page; combat.save). Every range keeps the app's
   source label; a payload that cannot be understood shows no control; nothing claims the skill is pressed.
   Run: npm test. */
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  ATTACK_KEY_TEXT, JUMP_KINDS, LEVEL_UNSET, NO_SKILL, RANGE_AUTOMATIC, automaticRangeText, basicRangeNote, combatSaveArgs, levelOptions, mpLevelText,
  normalizeCombatSkill, rangeFor, saveReplyText, skillLine, skillOptions,
} from "../src/screens/farming-model.ts";

const R = (level: number | null, value: number, note = "") => ({ level, value, source: "estimate", note, text: `about ${value} px (estimate)` });
const LUCKY = {
  id: "skill_4001344", name: "Lucky Seven", label: "Lucky Seven - key A", mapped: true, passive: { id: "skill_4000001", name: "Keen Eyes", max: 8 },
  ranges: [R(null, 90, "Keen Eyes level not set: the base range only."), R(0, 90), R(1, 115), R(4, 90, "Keen Eyes level 4: its range bonus is not in the bot's data yet, so only the base range is shown."), R(8, 290)],
};
const OK = "Lucky Seven on key A is saved. This version does not use the combat skill yet. When the bot attacks, it uses your Attack key.";
/* M1: no text may say that the bot attacks or uses / presses the skill (it may not press keys at all in this copy, or
   combat may be off); the one conditional sentence "When the bot attacks, it uses your Attack key." is removed first */
const CLAIMS = /\bthe bot (attacks|presses|uses (lucky|the skill|it))\b|attacks with|press(es|ed)? lucky|\bthrows\b/i;
/* 0.1.6 settings: C3's jump attack line has its own conditional sentence ("When the bot attacks, it attacks standing."),
   removed the same way */
const claims = (t: string) => CLAIMS.test(t.replaceAll("When the bot attacks, it uses your Attack key.", "")
  .replaceAll("When the bot attacks, it attacks standing.", ""));
const RAW = {
  skill: "skill_4001344", enabled: true, passive_level: 8, note: null, profile_note: null,
  status: { state: "ok", text: OK }, choices: [LUCKY], range: R(8, 290), basic: { value: 70, source: "built-in" },
  mp_potion: { state: "not_mapped", text: "No MP potion is on a key." },
};
const dec = (h: string) => h.replace(/&#x27;/g, "'").replace(/&amp;/g, "&").replace(/&quot;/g, "\"");
const text = (h: string) => dec(h).replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");

test("the payload is read as the app sends it", () => {
  const cs = normalizeCombatSkill(RAW)!;
  assert.equal(cs.skill, "skill_4001344"); assert.equal(cs.enabled, true); assert.equal(cs.passiveLevel, 8);
  assert.deepEqual(cs.basic, { value: 70, source: "built-in" });
  assert.deepEqual(skillOptions(cs), [[NO_SKILL, "None"], ["skill_4001344", "Lucky Seven - key A"]]);
  assert.deepEqual(levelOptions(cs.choices[0]).map(([v]) => v), [LEVEL_UNSET, "0", "1", "2", "3", "4", "5", "6", "7", "8"]);
  assert.deepEqual(skillLine(cs), { text: OK, warn: false });
});

test("fails closed: a payload that cannot be understood shows no control, never a guess", () => {
  for (const bad of [null, undefined, 3, [], { ...RAW, enabled: "yes" }, { ...RAW, skill: 3 }, { ...RAW, passive_level: -1 },
    { ...RAW, passive_level: 1.5 }, { ...RAW, choices: "x" }, { ...RAW, status: null }]) {
    assert.equal(normalizeCombatSkill(bad), null, JSON.stringify(bad));
  }
  const cs = normalizeCombatSkill({ ...RAW, choices: [LUCKY, { ...LUCKY }, { id: "none", label: "x", ranges: [] }, { id: "x", label: "y", ranges: [], passive: { name: 3 } }, 7] })!;
  assert.deepEqual(cs.choices.map((c) => c.id), ["skill_4001344"]);   // duplicates, the reserved value, an unreadable passive
  assert.equal(normalizeCombatSkill({ ...RAW, basic: { value: "70" } })!.basic, null);
});

test("the range is exactly the app's, with its source label; a level the data lacks keeps the app's note", () => {
  const c = normalizeCombatSkill(RAW)!.choices[0];
  assert.equal(rangeFor(c, 8)!.text, "about 290 px (estimate)");
  assert.equal(rangeFor(c, 1)!.text, "about 115 px (estimate)");
  assert.equal(rangeFor(c, null)!.note, "Keen Eyes level not set: the base range only.");
  assert.match(rangeFor(c, 4)!.note, /not in the bot's data yet/);
  assert.equal(rangeFor(c, 6), null);                                    // nothing sent for it: nothing shown
  assert.equal(rangeFor(null, 8), null);
  const plain = { ...c, passive: null, ranges: [R(null, 70)] };
  assert.equal(rangeFor(plain, 8)!.text, "about 70 px (estimate)");      // no passive: the one row
});

test("the line under the control: the app's text, the off and empty states, a warning only for a problem", () => {
  const cs = normalizeCombatSkill(RAW)!;
  assert.deepEqual(skillLine({ ...cs, enabled: false }), { text: "The combat skill is switched off. When the bot attacks, it uses your Attack key.", warn: false });
  assert.deepEqual(skillLine({ ...cs, skill: null, enabled: false }), { text: "No combat skill chosen. When the bot attacks, it uses your Attack key.", warn: false });
  assert.equal(ATTACK_KEY_TEXT, "When the bot attacks, it uses your Attack key.");
  for (const l of [skillLine(cs), skillLine({ ...cs, enabled: false }), skillLine({ ...cs, skill: null }), skillLine({ ...cs, skill: null, choices: [] })]) {
    assert.ok(!claims(l.text), l.text);
  }
  assert.match(skillLine({ ...cs, skill: null, choices: [] }).text, /Put one on a key in Keyboard Mapping/);
  assert.deepEqual(skillLine({ ...cs, state: "several", text: "on several keys" }), { text: "on several keys", warn: true });
  assert.deepEqual(skillLine({ ...cs, note: "could not be read" }), { text: "could not be read", warn: true });
  for (const l of [skillLine(cs), skillLine({ ...cs, enabled: false }), skillLine({ ...cs, skill: null })]) {
    assert.doesNotMatch(l.text, /(presses|uses|throws) (Lucky Seven|the skill)/i);
  }
});

test("INV-79: the basic attack's automatic range text", () => {
  assert.equal(RANGE_AUTOMATIC, "Range: automatic");
  assert.equal(basicRangeNote(normalizeCombatSkill(RAW)), "The basic attack uses 70 px.");
  assert.equal(basicRangeNote(null), "The basic attack uses the bot's built-in range.");
  assert.equal(automaticRangeText(70), "Range: automatic (basic attack 70 px)");
  for (const bad of [null, undefined, "70", 0, Number.NaN]) assert.equal(automaticRangeText(bad), "Range: automatic (the bot's built-in range)");
});

test("render: Settings page - customer builds show the same Range: automatic, never the saved value; development unchanged", async () => {
  const { renderCases } = await import("./design-system/render.mjs");
  const c = (await renderCases(undefined, "../farming-combat-skill/cases.tsx")) as Record<string, string>;
  const t = text(c["settings, customer"]);
  // the Bot settings row and the farm configuration's row: both automatic; the saved 120 px is shown nowhere
  assert.equal((t.match(/Attack range Range: automatic \(basic attack 70 px\)/g) ?? []).length, 2);
  assert.doesNotMatch(t, /120/); assert.doesNotMatch(t, /Attack range \(px\)/);
  assert.match(t, /Platform tolerance is changed on Farming; the attack range is automatic\. The other values are developer settings/);
  assert.doesNotMatch(t, /Attack range, tolerance and edges are changed on Farming/);
  assert.match(t, /Attack dy \(px\) 40/); assert.match(t, /Platform tolerance 8 px/);              // the other rows as before
  assert.match(text(c["settings, customer, no basic range"]), /Attack range Range: automatic \(the bot's built-in range\)/);
  const dev = text(c["settings, development"]);
  assert.match(dev, /Attack range 120 px/); assert.match(dev, /Attack range \(px\) 120/);
  assert.match(dev, /Attack range, tolerance and edges are changed on Farming\. The other values are developer settings/);
  assert.doesNotMatch(dev, /Range: automatic/);
});

test("combat.save's outcome in the page's words: Saved only on the app's verified read-back", () => {
  const j = (o: unknown) => JSON.stringify(o);
  assert.equal(saveReplyText(true, j({ outcome: "verified", format: 1, skill: "skill_4001344", enabled: true, passive_level: 8 })), "Saved");
  assert.equal(saveReplyText(false, j({ outcome: "refused", code: "running", reason: "stop farming first" })), "stop farming first");
  assert.equal(saveReplyText(false, j({ outcome: "not_saved", reason: "the combat skill setting could not be written (OSError)" })),
    "the combat skill setting could not be written (OSError)");
  assert.equal(saveReplyText(false, j({ outcome: "unverified", reason: "x" })), "the save could not be confirmed - x");
  assert.equal(saveReplyText(false, "open a map first"), "open a map first");           // the bridge's own refusals
  assert.equal(saveReplyText(false, "no reply from the app"), "no reply from the app");
});

test("render: customer build - Range: automatic, no range box, the Combat skill control with the labelled range", async () => {
  const { renderCases } = await import("./design-system/render.mjs");
  const c = (await renderCases(undefined, "../farming-combat-skill/cases.tsx")) as Record<string, string>;
  const h = c["customer, Lucky Seven on, Keen Eyes 8"], t = text(h);
  assert.match(t, /Attack range Range: automatic The basic attack uses 70 px\./);
  assert.doesNotMatch(h, /Attack range \(px\)/); assert.doesNotMatch(h, /type="number" min="5" max="600"/);
  assert.match(t, /Platform tolerance \(px\)/); assert.match(t, /Save farm settings/);
  assert.match(t, /Combat skill .*Lucky Seven - key A/);
  assert.match(h, /aria-label="Use the combat skill"/); assert.match(h, /role="switch"[^>]*aria-checked="true"|aria-checked="true"[^>]*role="switch"/);
  assert.match(t, /Keen Eyes level /);
  assert.match(t, /Skill range about 290 px \(estimate\)/);
  assert.match(t, new RegExp(OK.replace(/[.()]/g, "\\$&")));
  assert.match(t, /Save combat settings/);
  assert.doesNotMatch(t, /measured/);
  // INV-79 applies to customer builds only: development keeps today's control
  const dev = c["development, Lucky Seven on"];
  assert.match(text(dev), /Attack range \(px\)/); assert.doesNotMatch(text(dev), /Range: automatic/);
  assert.match(dev, /type="number" min="5" max="600"/);
});

test("render: no payload or an unreadable one - no control; the 0.1.5 Combat section otherwise unchanged", async () => {
  const { renderCases } = await import("./design-system/render.mjs");
  const c = (await renderCases(undefined, "../farming-combat-skill/cases.tsx")) as Record<string, string>;
  for (const k of ["customer, no payload (0.1.5 shape)", "customer, unreadable payload"]) {
    assert.doesNotMatch(c[k], /Combat skill|Save combat settings|Use the combat skill|Jump attack|Use MP potions/, k);
    assert.match(text(c[k]), /Attack range Range: automatic/, k);
    assert.equal((c[k].match(/role="switch"/g) ?? []).length, 1, k);           // Smart Patrol's one switch only
  }
});

test("render: the states of the control", async () => {
  const { renderCases } = await import("./design-system/render.mjs");
  const c = (await renderCases(undefined, "../farming-combat-skill/cases.tsx")) as Record<string, string>;
  const none = text(c["customer, no skill chosen"]);
  assert.match(none, /No combat skill chosen\. When the bot attacks, it uses your Attack key\./);
  for (const [k, h] of Object.entries(c)) if (!k.startsWith("settings")) assert.ok(!claims(text(h)), k);
  assert.doesNotMatch(none, /Keen Eyes level|Skill range/);
  assert.match(c["customer, no skill chosen"], /aria-label="Use the combat skill"[^>]*disabled=""|disabled=""[^>]*aria-label="Use the combat skill"/);
  assert.match(text(c["customer, nothing on a key"]), /No combat skill the bot knows is on a key/);
  const several = c["customer, several keys"];
  assert.match(text(several), /Lucky Seven - keys A, S/);
  assert.match(several, /class="text-\[12\.5px\] text-warning">Lucky Seven is on several keys \(A, S\)/);
  assert.match(text(c["customer, Keen Eyes 4 (a gap)"]), /Skill range about 90 px \(estimate\) Keen Eyes level 4: its range bonus is not in the bot's data yet/);
  assert.match(text(c["customer, switched off"]), /The combat skill is switched off/);
  assert.match(c["customer, unreadable setting"], /text-warning">Your combat skill setting could not be read/);
  const run = c["customer, running"];
  assert.match(run, /disabled=""[^>]*>[^<]*<svg[^>]*>.*?Save combat settings|Save combat settings/);
  assert.ok((run.match(/<button[^>]*disabled=""[^>]*>(?:(?!<\/button>).)*Save combat settings/s) ?? []).length === 1, "Save is disabled while running");
  // m4: no readable run state - fails closed, the control is disabled as during a run
  const unknown = c["customer, no run state"];
  assert.ok((unknown.match(/<button[^>]*disabled=""[^>]*>(?:(?!<\/button>).)*Save combat settings/s) ?? []).length === 1, "fails closed");
  assert.match(unknown, /data-p-value="skill_4001344" data-p-disabled="true"/);
  assert.match(c["customer, Lucky Seven on, Keen Eyes 8"], /data-p-value="skill_4001344" data-p-disabled="false"|data-p-value="skill_4001344"(?! data-p-disabled="true")/);
});

test("m3: the Save answer lives above the form, so the reset to the saved values never hides \"Saved\"", async () => {
  const { readFileSync } = await import("node:fs");
  const src = readFileSync(new URL("../src/screens/farming.tsx", import.meta.url), "utf8");
  const form = src.slice(src.indexOf("function CombatSkillForm("), src.indexOf("function CombatSkillSection("));
  const section = src.slice(src.indexOf("function CombatSkillSection("), src.indexOf("/* F-13 completion: the Smart Patrol session settings"));
  assert.ok(form.length > 0 && section.length > 0);
  assert.doesNotMatch(form, /useLatestMsg\(/);                     // the form keeps no answer of its own
  assert.match(section, /const \[msg, setMsg\] = useLatestMsg\(\);/);
  assert.match(section, /<CombatSkillForm key=\{[^]*?msg=\{msg\} setMsg=\{setMsg\}/);   // the keyed (reset) child gets it
  assert.match(src, /<CombatSkillSection cs=\{cs\} running=\{sp \? sp\.running : true\}[^>]*\/>/);   // m4
});

/* ------------------------------------------------------------------------------------------ 0.1.6 settings
   The Combat section's jump attack kinds and MP potion switch (msbot/combat_config.page "jump_kinds" / "jump_text" /
   "mp_potions" / "mp_use_text"; combat.save's optional "jump_attack" / "mp_potions"). */
const SETTINGS = { ...RAW, jump_kinds: ["retreat", "in_place"], jump_text: "Jump attacks: in place, away from the monster. This version does not use jump attacks yet. When the bot attacks, it attacks standing.",
  jump_use_text: "This version does not use jump attacks yet. When the bot attacks, it attacks standing.", mp_potions: true,
  mp_use_text: "MP potions are not used in this version.", mp_potion: { state: "ok", text: "Blue Potion on key End. MP potions are not used in this version." } };

test("0.1.6 settings: the saved kinds (KINDS order) and switch are read; missing or unreadable ones are null, never off", () => {
  const cs = normalizeCombatSkill(SETTINGS)!;
  assert.deepEqual(cs.jumpKinds, ["in_place", "retreat"]); assert.equal(cs.mpPotions, true);
  assert.equal(cs.jumpText, SETTINGS.jump_text); assert.equal(cs.mpText, SETTINGS.mp_potion.text);
  assert.deepEqual(JUMP_KINDS, [["in_place", "In place"], ["advance", "Toward the monster"], ["retreat", "Away from the monster"]]);
  const old = normalizeCombatSkill(RAW)!;                                       // an app that does not send them
  assert.equal(old.jumpKinds, null); assert.equal(old.mpPotions, null);
  for (const bad of [{ jump_kinds: ["backflip"] }, { jump_kinds: "in_place" }, { jump_kinds: [1] }]) {
    assert.equal(normalizeCombatSkill({ ...SETTINGS, ...bad })!.jumpKinds, null, JSON.stringify(bad));
  }
  assert.equal(normalizeCombatSkill({ ...SETTINGS, mp_potions: "yes" })!.mpPotions, null);
  assert.deepEqual(normalizeCombatSkill({ ...SETTINGS, jump_kinds: [] })!.jumpKinds, []);
  assert.equal(normalizeCombatSkill({ ...SETTINGS, mp_potion: null })!.mpText, SETTINGS.mp_use_text);   // the live text
});

test("0.1.6 settings: ONE save carries all five fields; a field the app did not send is left out (the saved one kept)", () => {
  const cs = normalizeCombatSkill(SETTINGS)!;
  assert.deepEqual(combatSaveArgs(cs, "skill_4001344", true, 8, ["retreat", "advance"], false),
    { skill: "skill_4001344", enabled: true, passive_level: 8, jump_attack: ["advance", "retreat"], mp_potions: false });
  assert.deepEqual(combatSaveArgs(cs, NO_SKILL, true, 8, [], true),
    { skill: null, enabled: false, passive_level: null, jump_attack: [], mp_potions: true });
  assert.deepEqual(combatSaveArgs(normalizeCombatSkill(RAW)!, "skill_4001344", true, 8, ["in_place"], true),
    { skill: "skill_4001344", enabled: true, passive_level: 8 });
});

test("0.1.6 settings: the MP potion level row", () => {
  const p = { key: "delete", pct: 50, attackKey: "ctrl", source: "character keys", map: "100040000", label: "FSoE", mpPct: 20 };
  assert.equal(mpLevelText(p), "below 20 % MP");
  assert.equal(mpLevelText({ ...p, mpPct: null }), "not shown (the map's settings are not available)");
  assert.equal(mpLevelText(null), "not shown (the map's settings are not available)");
});

test("render: 0.1.6 settings - three jump switches, the MP switch, the app's lines and the level, one Save", async () => {
  const { renderCases } = await import("./design-system/render.mjs");
  const c = (await renderCases(undefined, "../farming-combat-skill/cases.tsx")) as Record<string, string>;
  const h = c["customer, jump attacks and MP potions saved"], t = text(h);
  for (const [, label] of JUMP_KINDS) assert.match(h, new RegExp(`aria-label="Jump attack: ${label}"`));
  assert.equal((h.match(/aria-label="Jump attack: [^"]*"[^>]*aria-checked="true"|aria-checked="true"[^>]*aria-label="Jump attack: [^"]*"/g) ?? []).length, 2);
  assert.match(h, /aria-label="Use MP potions"/);
  assert.match(t, /Jump attacks In place Toward the monster Away from the monster/);
  assert.match(t, /Jump attacks: in place, away from the monster\. This version does not use jump attacks yet\./);
  assert.match(t, /MP potions Use MP potions/); assert.match(t, /Blue Potion on key End\. MP potions are not used in this version\./);
  assert.match(t, /MP potion level below 20 % MP For FSoE \(100040000\) \(its map settings\)\./);
  assert.equal((t.match(/Save combat settings/g) ?? []).length, 1); assert.doesNotMatch(t, /Save combat skill/);
  assert.equal((h.match(/role="switch"/g) ?? []).length, 1 + 1 + 3 + 1);   // Smart Patrol's, the skill's, 3 jumps, MP
  assert.ok(!claims(t), t);
  const run = c["customer, jump attacks and MP potions saved, running"];
  for (const l of ["Jump attack: In place", "Jump attack: Toward the monster", "Jump attack: Away from the monster", "Use MP potions"]) {
    assert.match(run, new RegExp(`aria-label="${l}"[^>]*disabled=""|disabled=""[^>]*aria-label="${l}"`), l);
  }
  const old = c["customer, Lucky Seven on, Keen Eyes 8"];                     // an app that does not send them
  assert.doesNotMatch(old, /Jump attack|Use MP potions|MP potion level/);
  const sp = text(c["customer, jump attacks and MP potions saved"]);
  assert.match(sp, /MP potions: not authorized/);                             // the Smart Patrol line: the app's text
});
