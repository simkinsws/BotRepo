/* F-13 completion: the Farming page's Smart Patrol settings payload (msbot/ui/page_data.py PageData.smart_patrol).
   Run: npm test. */
import { test } from "node:test";
import assert from "node:assert/strict";
import { CUSTOM_MINUTES, HP_FROM_CHARACTER, MP_LEVEL_REFUSED, MP_TEXT, capabilityLine, capabilityText, durationChoice, durationOptions,
  durationText, hpSourceText, minutesValue, mpLevelArg, mpLevelBox, mpLevelSourceText, normalizeCombatSkill, normalizeSmartPatrol,
  potionPct } from "../src/screens/farming-model.ts";

/* the provider's shape (tests/test_f13_app_wiring.py builds the same) */
const RAW = {
  minutes: 5, min_minutes: 1, max_minutes: 300, presets: [15, 30, 60, 120, 180, 240, 300], running: false, map_refusal: null,
  mp_potions: "not enabled in this build", potion_keys: ["insert", "delete"],
  capabilities: [
    { name: "sp_combat", label: "combat", on: true, approved: true },
    { name: "sp_hp_potions", label: "HP potions", on: true, approved: true },
    { name: "sp_native", label: "native R-B8 pre-pass", on: false, approved: true },
    { name: "sp_stand_jump_grab", label: "standing jump-grab (J2)", on: true, approved: false },
    { name: "sp_located_walk", label: "located walk (occlusion recovery)", on: true, approved: true },
  ],
  potion: { key: "delete", pct: 50, attack_key: "ctrl", source: "map settings", map: "100040000", label: "FSoE (100040000)" },
};

test("the payload is read as the app sends it", () => {
  const s = normalizeSmartPatrol(RAW)!;
  assert.equal(s.minutes, 5); assert.equal(s.maxMinutes, 300); assert.equal(s.running, false);
  assert.deepEqual(s.presets, [15, 30, 60, 120, 180, 240, 300]);
  assert.deepEqual(s.capabilities.map((c) => c.name), ["sp_combat", "sp_hp_potions", "sp_native", "sp_stand_jump_grab", "sp_located_walk"]);
  assert.deepEqual(s.potion, { key: "delete", pct: 50, attackKey: "ctrl", source: "map settings", map: "100040000", label: "FSoE (100040000)",
    mpPct: null });                                                   // 0.1.6: no MP level sent
  assert.equal(normalizeSmartPatrol({ ...RAW, potion: { ...RAW.potion, mp_pct: 20 } })!.potion!.mpPct, 20);
  assert.equal(normalizeSmartPatrol({ ...RAW, potion: { ...RAW.potion, mp_pct: "20" } })!.potion!.mpPct, null);
  assert.equal(s.mapRefusal, null);
});

test("0.1.6 key scope P1: the HP potion line names no map while the character's keys file is in force", () => {
  const p = normalizeSmartPatrol({ ...RAW, potion: { ...RAW.potion, source: "character keys" } })!.potion!;
  assert.equal(hpSourceText(p), HP_FROM_CHARACTER);
  assert.equal(HP_FROM_CHARACTER, "Your character's key and level, used on every map. Set in Keyboard Mapping.");
  assert.doesNotMatch(hpSourceText(p), /FSoE|100040000|map settings|For /);
  // no keys file yet: the map's own saved keys until they are saved in Keyboard Mapping (accurate, kept)
  assert.equal(hpSourceText(normalizeSmartPatrol(RAW)!.potion!),
    "From the settings of FSoE (100040000) until you save your keys in Keyboard Mapping.");
  // an earlier version's set-up (read only): the former line
  assert.equal(hpSourceText({ ...p, source: "linked set-up (read only)" }), "For FSoE (100040000) (linked set-up (read only)).");
});

/* 0.1.6 key scope P2: the character's MP potion level (combat_config.page "mp_potion_pct"; none saved = the map's level) */
const CS = { skill: null, enabled: false, passive_level: null, status: { state: "off", text: "" }, choices: [], mp_potions: false };
test("P2: the MP potion level - read as sent, the box's value checked on the page, which level applies said", () => {
  const none = normalizeCombatSkill({ ...CS, mp_potion_pct: null })!, own = normalizeCombatSkill({ ...CS, mp_potion_pct: 30 })!;
  assert.deepEqual([none.mpLevel, none.mpLevelSent, own.mpLevel, own.mpLevelSent], [null, true, 30, true]);
  const old = normalizeCombatSkill(CS)!;                                    // an app that does not send it
  assert.deepEqual([old.mpLevel, old.mpLevelSent], [null, false]);
  // round 4 N-i: whole numbers only, like Keyboard Mapping's HP level (combat_config.mp_pct_ok refuses any other)
  for (const bad of [0, 96, 12.5, "30", true, [30]]) assert.equal(normalizeCombatSkill({ ...CS, mp_potion_pct: bad })!.mpLevel, null, String(bad));
  // the box: its saved text; a typed level 1..95 sent; none saved and left empty: nothing sent; a saved one never cleared
  assert.deepEqual([mpLevelBox(none), mpLevelBox(own)], ["", "30"]);
  assert.deepEqual(mpLevelArg(none, ""), { ok: true, value: null });
  assert.deepEqual(mpLevelArg(none, " 25 "), { ok: true, value: 25 });
  assert.deepEqual(mpLevelArg(own, "30"), { ok: true, value: 30 });
  assert.deepEqual([mpLevelArg(own, "1"), mpLevelArg(own, "95")], [{ ok: true, value: 1 }, { ok: true, value: 95 }]);
  for (const t of ["", "0", "96", "-1", "x", "1e2", "12.5", "30.0", "25."]) assert.deepEqual(mpLevelArg(own, t), { ok: false }, t);
  for (const t of ["0", "96", "abc", "12.5"]) assert.deepEqual(mpLevelArg(none, t), { ok: false }, t);
  assert.deepEqual(mpLevelArg(old, "40"), { ok: true, value: null });         // the app sent none: never sent
  assert.equal(MP_LEVEL_REFUSED, "Enter an MP potion level from 1 to 95 %, a whole number.");
  // which level applies (the run's note says the same: assembly.MP_LEVEL_OWN / MP_LEVEL_MAP)
  const p = { key: "delete", pct: 50, attackKey: "ctrl", source: "character keys", map: "100040000", label: "FSoE (100040000)", mpPct: 20 };
  assert.equal(mpLevelSourceText(own, p), "Your character's level, the same on every map.");
  assert.equal(mpLevelSourceText(none, p), "This map's level (20 %): none saved for your character.");
  assert.equal(mpLevelSourceText(none, { ...p, mpPct: null }), "This map's level: none saved for your character. The map's settings are not available.");
  assert.equal(mpLevelSourceText(none, null), "This map's level: none saved for your character. The map's settings are not available.");
  for (const x of [mpLevelSourceText(own, p), mpLevelSourceText(none, p)]) assert.doesNotMatch(x, /FSoE|100040000|used|drinks/i);
});

test("MP potions are never settable here: the app's own line; anything else reads as not enabled", () => {
  // 0.1.6 settings: the line is the app's text (app_config.mp_text: "not enabled in this build" unless an app run may use
  // them); their switch is the combat settings' (shown in Potions). Missing, empty or non-text payloads read as not
  // enabled, never as in use.
  assert.equal(normalizeSmartPatrol(RAW)!.mp, MP_TEXT);
  assert.equal(normalizeSmartPatrol({ ...RAW, mp_potions: "Keyboard Mapping's MP potion key, while switched on under Potions and HP potions are on" })!.mp,
    "MP potions: Keyboard Mapping's MP potion key, while switched on under Potions and HP potions are on");
  for (const bad of [undefined, null, "", "  ", true, 1, ["on"]]) {
    assert.equal(normalizeSmartPatrol({ ...RAW, mp_potions: bad })!.mp, MP_TEXT, String(bad));
  }
  assert.ok(!normalizeSmartPatrol({ ...RAW, capabilities: [...RAW.capabilities, { name: "sp_mp_potions", label: "MP", on: true, approved: true }] })!
    .capabilities.some((c) => c.name === "sp_mp_potions"));
});

test("fails closed: unreadable payload -> no section; running unless an explicit false", () => {
  assert.equal(normalizeSmartPatrol(null), null);
  assert.equal(normalizeSmartPatrol({ ...RAW, minutes: "5" }), null);
  assert.equal(normalizeSmartPatrol({ ...RAW, capabilities: "x" }), null);
  const { running: _r, ...noRunning } = RAW; void _r;
  assert.equal(normalizeSmartPatrol(noRunning)!.running, true);
  assert.equal(normalizeSmartPatrol({ ...RAW, potion: { key: "delete" } })!.potion, null);
});

test("capability lines: on, off by choice, not approved", () => {
  const s = normalizeSmartPatrol(RAW)!;
  assert.deepEqual(s.capabilities.map(capabilityText), ["on", "on", "off (your setting)", "off - not approved for this app", "on"]);
});

test("minutes and potion level are accepted only inside their ranges", () => {
  const s = normalizeSmartPatrol(RAW)!;
  assert.equal(minutesValue("5", s), 5); assert.equal(minutesValue("40", s), 40); assert.equal(minutesValue("300", s), 300);
  for (const v of ["0", "301", "2.5", "", "x", "-3"]) assert.equal(minutesValue(v, s), null, v);
  assert.equal(potionPct("50"), 50); assert.equal(potionPct("12.5"), 12.5);
  for (const v of ["0", "96", "", "x", "-1"]) assert.equal(potionPct(v), null, v);
});

test("0.1.6 D-1: the session length - the app's presets, then Custom; long lengths read in hours", () => {
  const s = normalizeSmartPatrol(RAW)!;
  assert.deepEqual(durationOptions(s), [["15", "15 minutes"], ["30", "30 minutes"], ["60", "1 h"], ["120", "2 h"], ["180", "3 h"],
    ["240", "4 h"], ["300", "5 h"], [CUSTOM_MINUTES, "Custom"]]);
  assert.equal(durationChoice(5, s), CUSTOM_MINUTES);                 // the default 5 minutes is a custom value
  assert.equal(durationChoice(120, s), "120"); assert.equal(durationChoice(121, s), CUSTOM_MINUTES);
  assert.equal(durationText(1), "1 minute"); assert.equal(durationText(5), "5 minutes"); assert.equal(durationText(255), "4 h 15 min");
  // presets: only whole numbers inside the app's range, each once; none sent -> Custom only (never invented)
  assert.deepEqual(normalizeSmartPatrol({ ...RAW, presets: [15, 15, 0, 301, 2.5, "30", 60] })!.presets, [15, 60]);
  const { presets: _p, ...noPresets } = RAW; void _p;
  assert.deepEqual(durationOptions(normalizeSmartPatrol(noPresets)!), [[CUSTOM_MINUTES, "Custom"]]);
  assert.equal(normalizeSmartPatrol({ ...RAW, max_minutes: undefined })!.maxMinutes, 300);
});

test("a refusal of the map is shown as the app wrote it", () => {
  const s = normalizeSmartPatrol({ ...RAW, potion: null, map_refusal: "Smart Patrol has no map data for this map yet. No input is sent." })!;
  assert.equal(s.potion, null); assert.match(s.mapRefusal!, /no map data/);
});

test("W1 C.4: a switched-on capability shows the app's REAL readiness; off, not approved or no answer: the plain line", () => {
  const s = normalizeSmartPatrol(RAW)!;
  const ready = { combat: { status: "action_required", reason: "On - NOT READY: Character feet not calibrated" },
    hp_potions: { status: "ready", reason: "On - ready" }, native: { status: "unavailable", reason: "Off (your setting)" },
    stand_jump_grab: { status: "unavailable", reason: "Off (not approved for the app)" },
    located_walk: { status: "not_verified", reason: "On - not verified yet" } };
  assert.deepEqual(s.capabilities.map((c) => capabilityLine(c, ready)), [
    { text: "on - NOT READY: Character feet not calibrated", warn: true }, { text: "on - ready", warn: false },
    { text: "off (your setting)", warn: false }, { text: "off - not approved for this app", warn: false },
    { text: "on - not verified yet", warn: false }]);
  assert.deepEqual(s.capabilities.map((c) => capabilityLine(c, null).text), s.capabilities.map(capabilityText));
  assert.deepEqual(capabilityLine(s.capabilities[0], {}), { text: "on", warn: false });       // no row: nothing composed
  assert.deepEqual(capabilityLine(s.capabilities[0], { combat: { status: "unavailable", reason: "Off (your setting)" } }),
    { text: "on", warn: false });                                                            // the switch and the row disagree
});

test("M-3: the rows of a build without game input and the native row before / after its self-test, as the app writes them", () => {
  const s = normalizeSmartPatrol(RAW)!;
  const none = { status: "unavailable", reason: "On - not available in this version" };
  const ready = { combat: none, hp_potions: none, native: none, stand_jump_grab: none, located_walk: none };
  for (const c of s.capabilities.filter((x) => x.on && x.approved))
    assert.deepEqual(capabilityLine(c, ready), { text: "on - not available in this version", warn: false }, c.name);
  assert.ok(s.capabilities.some((c) => c.on && c.approved), "the fixture has a switched-on capability");
  const native = { ...s.capabilities.find((c) => c.name === "sp_native")!, on: true };        // switched on
  assert.deepEqual(capabilityLine(native, { native: { status: "not_verified", reason: "On - checked at Start" } }), { text: "on - checked at Start", warn: false });
  assert.deepEqual(capabilityLine(native, { native: { status: "unavailable", reason: "On - not available on this computer: the standard recognition is used" } }),
    { text: "on - not available on this computer: the standard recognition is used", warn: false });
});
