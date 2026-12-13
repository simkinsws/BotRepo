/* Test helper (not a test): the Farming page in its 0.1.6 Farming UI layout (owner specification
   FARMING_UI_SPEC_2026-12-13.md: Combat, Session and Potions panels, the Advanced settings accordion, the footer) rendered
   with react-dom/server and bundled by tests/design-system/render.mjs (entry "../farming-ui/cases.tsx"), on payloads
   shaped as msbot/ui/page_data.py and msbot/combat_config.page send them (release texts). Static markup only. */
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
  mp_potions: "not authorized (outstanding V1 requirement)", potion_keys: ["insert", "delete"], capabilities: CAPS,
  potion: { key: "delete", pct: 50.0, attack_key: "ctrl", source: "character keys", map: "100040000", label: "FSoE (100040000)", mp_pct: 20.0 },
};
const R = (level: number | null, value: number) => ({ level, value, source: "estimate", note: "", text: `about ${value} px (estimate)` });
const LUCKY = {
  id: "skill_4001344", name: "Lucky Seven", label: "Lucky Seven - key A", mapped: true,
  passive: { id: "skill_4000001", name: "Keen Eyes", max: 8 }, ranges: [R(null, 90), R(0, 90), R(8, 290)],
};
const SKILL = {
  skill: "skill_4001344", enabled: true, passive_level: 8, note: null, profile_note: null,
  status: { state: "ok", text: "Lucky Seven on key A is saved. This version does not use the combat skill yet. When the bot attacks, it uses your Attack key." },
  choices: [LUCKY], range: R(8, 290), basic: { value: 70, source: "built-in" },
  jump_attacks: true, jump_text: "This version does not use jump attacks yet. When the bot attacks, it attacks standing.",
  mp_potions: true, mp_use_text: "MP potions are not used in this version.",
  mp_potion: { state: "ok", text: "Blue Potion on key End. MP potions are not used in this version." },
};
const farming = (over: Record<string, unknown> = {}) => ({
  area: { left: null, right: null, x: null, left_y: null, right_y: null }, inside: null, where: "", saved: true, saved_msg: null,
  combat: { attack_key: "ctrl", keys_note: null, attack_range_px: 120, platform_tol_px: 8 }, keys: ["ctrl", "x"],
  estop: { latched: false, reason: "" }, values_for: null, observed: null, identity: null, identity_values: null,
  smart_patrol: SP, combat_skill: SKILL, ...over,
});
const caps = (name: string, on: boolean) => CAPS.map((c) => (c.name === name ? { ...c, on } : c));
const html = (n: React.ReactElement) => renderToStaticMarkup(n);

export function cases(): Record<string, string> {
  return {
    "customer": html(<FarmingScreen d={farming()} release />),
    "customer, emergency stop active": html(<FarmingScreen d={farming({ estop: { latched: true, reason: "F12 pressed" } })} release />),
    "customer, running": html(<FarmingScreen d={farming({ smart_patrol: { ...SP, running: true } })} release />),
    "customer, no Smart Patrol settings": html(<FarmingScreen d={farming({ smart_patrol: null })} release />),
    "customer, no combat skill settings": html(<FarmingScreen d={farming({ combat_skill: null })} release />),
    "customer, MP potions on and HP potions off": html(<FarmingScreen d={farming({ smart_patrol: { ...SP, capabilities: caps("sp_hp_potions", false) } })} release />),
    "customer, MP potions off and HP potions off": html(<FarmingScreen d={farming({ smart_patrol: { ...SP, capabilities: caps("sp_hp_potions", false) },
      combat_skill: { ...SKILL, mp_potions: false } })} release />),
    "customer, custom session length": html(<FarmingScreen d={farming({ smart_patrol: { ...SP, minutes: 255 } })} release />),
    "development": html(<FarmingScreen d={farming()} release={false} />),
  };
}
