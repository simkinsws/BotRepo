/* Test helper (not a test): the Farming page in its 0.1.6 Farming UI layout (owner specification
   FARMING_UI_SPEC_2026-12-13.md: Combat, Session and Potions panels, the Advanced settings accordion, the footer) rendered
   with react-dom/server and bundled by tests/design-system/render.mjs (entry "../farming-ui/cases.tsx"), on payloads
   shaped as msbot/ui/page_data.py and msbot/combat_config.page send them. Two text sets, both the app's own words: the
   release side (skill_live / jump_live / mp_live false: "not used in this version") and the test build's (all three
   true). Static markup only. */
import "../onboarding/window-stub";
import * as React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { FarmingScreen } from "@/screens/farming";

const CAPS = [
  { name: "sp_combat", label: "combat", on: true, approved: true },
  { name: "sp_hp_potions", label: "HP potions", on: true, approved: true },
  { name: "sp_native", label: "native R-B8 pre-pass", on: false, approved: true },
  { name: "sp_stand_jump_grab", label: "standing jump-grab (J2)", on: false, approved: true },
  { name: "sp_located_walk", label: "located walk (occlusion recovery)", on: false, approved: true },
];
const SP = {
  minutes: 15, min_minutes: 1, max_minutes: 300, presets: [15, 30, 60, 120, 180, 240, 300], running: false, map_refusal: null,
  mp_potions: "not enabled in this build", potion_keys: ["insert", "delete"], capabilities: CAPS,
  potion: { key: "delete", pct: 50.0, attack_key: "ctrl", source: "character keys", map: "100040000", label: "FSoE (100040000)", mp_pct: 20.0 },
};
const R = (level: number | null, value: number) => ({ level, value, source: "estimate", note: "", text: `about ${value} px (estimate)` });
const LUCKY = {
  id: "skill_4001344", name: "Lucky Seven", label: "Lucky Seven - key A", mapped: true,
  passive: { id: "skill_4000001", name: "Keen Eyes", max: 8 }, ranges: [R(null, 90), R(0, 90), R(8, 290)],
};
const MP_KEY = { state: "ok", item: "consume_2000003", name: "Blue Potion", key: "end", codes: ["End"], keys: ["End"], role: null };
/* the release side (msbot/combat_config.py NOT_USED_YET, JUMP_NOT_USED, MP_NOT_USED) */
const SKILL = {
  skill: "skill_4001344", enabled: true, passive_level: 8, note: null, profile_note: null,
  status: { state: "ok", text: "Lucky Seven on key A is saved. This version does not use the combat skill yet. When the bot attacks, it uses your Attack key." },
  choices: [LUCKY], range: R(8, 290), basic: { value: 70, source: "built-in" },
  skill_use_text: "This version does not use the combat skill yet. When the bot attacks, it uses your Attack key.",
  jump_attacks: true, jump_text: "This version does not use jump attacks yet. When the bot attacks, it attacks standing.",
  jump_use_text: "This version does not use jump attacks yet. When the bot attacks, it attacks standing.",
  mp_potions: true, mp_use_text: "MP potions are not used in this version.",
  mp_potion: { ...MP_KEY, text: "Blue Potion on key End. MP potions are not used in this version." },
  mp_potion_pct: null,                          // 0.1.6 key scope P2: none saved for the character (the map's level applies)
};
/* an app before 0.1.6 key scope P2: no "mp_potion_pct" (the former read-only level line) */
const { mp_potion_pct: _p2, ...SKILL_NO_LEVEL } = SKILL;
/* the test build (USED_TEXT, JUMP_USED, MP_USED; app_config.mp_text's live line) */
const JUMP_USED = "When Smart Patrol attacks with combat on, it may jump while attacking (the jump key Alt) where the platform leaves room; otherwise it attacks standing.";
const LIVE = {
  ...SKILL,
  status: { state: "ok", text: "Lucky Seven on key A is saved. When Smart Patrol attacks with combat on, it uses this skill while MP allows; otherwise your Attack key." },
  skill_use_text: "When Smart Patrol attacks with combat on, it uses this skill while MP allows; otherwise your Attack key.",
  jump_text: JUMP_USED, jump_use_text: JUMP_USED, mp_use_text: "Smart Patrol drinks it below your MP potion level while HP potions are on.",
  mp_potion: { ...MP_KEY, text: "Blue Potion on key End. Smart Patrol drinks it below your MP potion level while HP potions are on." },
};
const SP_LIVE = { ...SP, mp_potions: "Keyboard Mapping's MP potion key, while switched on under Potions and HP potions are on" };
/* no skill saved (combat_config.page: status "off" with no text; re-check R2-M1: "skill_use_text" still says the state) */
const NO_SKILL = { skill: null, enabled: false, passive_level: null, status: { state: "off", text: "" }, range: null };
const farming = (over: Record<string, unknown> = {}) => ({
  area: { left: null, right: null, x: null, left_y: null, right_y: null }, inside: null, where: "", saved: true, saved_msg: null,
  combat: { attack_key: "ctrl", keys_note: null, attack_range_px: 120, platform_tol_px: 8 }, keys: ["ctrl", "x"],
  estop: { latched: false, reason: "" }, values_for: null, observed: null, identity: null, identity_values: null,
  smart_patrol: SP, combat_skill: SKILL, ...over,
});
const caps = (name: string, on: boolean) => CAPS.map((c) => (c.name === name ? { ...c, on } : c));
const html = (n: React.ReactElement) => renderToStaticMarkup(n);
const go = () => undefined;

export function cases(): Record<string, string> {
  return {
    "customer": html(<FarmingScreen d={farming()} release />),
    "customer, with the app's page change": html(<FarmingScreen d={farming()} release openKeyboard={go} />),
    "customer, enabled in this build": html(<FarmingScreen d={farming({ smart_patrol: SP_LIVE, combat_skill: LIVE })} release />),
    "customer, enabled in this build, running": html(<FarmingScreen d={farming({ smart_patrol: { ...SP_LIVE, running: true }, combat_skill: LIVE })} release />),
    "customer, no skill saved": html(<FarmingScreen d={farming({ combat_skill: { ...SKILL, ...NO_SKILL } })} release />),
    "customer, no skill saved, enabled in this build": html(<FarmingScreen d={farming({ smart_patrol: SP_LIVE, combat_skill: { ...LIVE, ...NO_SKILL } })} release />),
    "customer, MP potion on several keys": html(<FarmingScreen d={farming({ combat_skill: { ...SKILL, mp_potion: { state: "several", name: "Blue Potion",
      keys: ["End", "1"], text: "MP potions are on several keys (End, 1). The bot does not guess which one is meant: leave it on one key in Keyboard Mapping. MP potions are not used in this version." } } })} release />),
    "customer, emergency stop active": html(<FarmingScreen d={farming({ estop: { latched: true, reason: "F12 pressed" } })} release />),
    "customer, running": html(<FarmingScreen d={farming({ smart_patrol: { ...SP, running: true } })} release />),
    "customer, no Smart Patrol settings": html(<FarmingScreen d={farming({ smart_patrol: null })} release />),
    "customer, no combat skill settings": html(<FarmingScreen d={farming({ combat_skill: null })} release />),
    "customer, MP potions on and HP potions off": html(<FarmingScreen d={farming({ smart_patrol: { ...SP_LIVE, capabilities: caps("sp_hp_potions", false) },
      combat_skill: LIVE })} release />),
    "customer, MP potions off and HP potions off": html(<FarmingScreen d={farming({ smart_patrol: { ...SP_LIVE, capabilities: caps("sp_hp_potions", false) },
      combat_skill: { ...LIVE, mp_potions: false } })} release />),
    "customer, not enabled, MP potions on and HP potions off": html(<FarmingScreen d={farming({ smart_patrol: { ...SP, capabilities: caps("sp_hp_potions", false) } })} release />),
    "customer, custom session length": html(<FarmingScreen d={farming({ smart_patrol: { ...SP, minutes: 255 } })} release />),
    "customer, first run (5 minutes)": html(<FarmingScreen d={farming({ smart_patrol: { ...SP, minutes: 5 } })} release />),
    /* 0.1.6 key scope P2: the character's MP potion level */
    "customer, character MP level saved": html(<FarmingScreen d={farming({ combat_skill: { ...SKILL, mp_potion_pct: 30 } })} release />),
    "customer, enabled in this build, character MP level saved": html(<FarmingScreen d={farming({ smart_patrol: SP_LIVE,
      combat_skill: { ...LIVE, mp_potion_pct: 30 } })} release />),
    "customer, enabled in this build, map settings not available": html(<FarmingScreen d={farming({ smart_patrol: { ...SP_LIVE, potion: null },
      combat_skill: LIVE })} release />),
    "customer, an app that sends no MP level": html(<FarmingScreen d={farming({ combat_skill: SKILL_NO_LEVEL })} release />),
    "development": html(<FarmingScreen d={farming()} release={false} />),
  };
}
