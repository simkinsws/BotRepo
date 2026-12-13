/* Test helper (not a test): the Farming page's Combat section (0.1.6 C1: INV-79's "Range: automatic" and the "Combat
   skill" control) and the Settings page's attack range rows (INV-79) rendered with react-dom/server and bundled by tests/design-system/render.mjs (entry
   "../farming-combat-skill/cases.tsx"), on payloads shaped as msbot/combat_config.page sends them. Static markup only. */
import "../onboarding/window-stub";
import * as React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { FarmingScreen } from "@/screens/farming";
import { SettingsScreen } from "@/screens/settings";

const SP = {
  minutes: 5, min_minutes: 1, max_minutes: 40, running: false, map_refusal: null, mp_potions: "not enabled in this build", potion_keys: ["insert", "delete"],
  capabilities: [{ name: "sp_combat", label: "combat", on: true, approved: true }],
  potion: { key: "delete", pct: 50.0, attack_key: "ctrl", source: "character keys", map: "100040000", label: "FSoE (100040000)", mp_pct: 20.0 },
};
/* 0.1.6 settings: the fields combat_config.page adds (release texts: nothing is used in this version) */
const SETTINGS = {
  jump_attacks: true,
  jump_text: "This version does not use jump attacks yet. When the bot attacks, it attacks standing.",
  jump_use_text: "This version does not use jump attacks yet. When the bot attacks, it attacks standing.", mp_potions: true,
  mp_use_text: "MP potions are not used in this version.",
  mp_potion: { state: "ok", text: "Blue Potion on key End. MP potions are not used in this version." },
  mp_potion_pct: null,                          // 0.1.6 key scope P2: none saved for the character
};
const R = (level: number | null, value: number, note = "") =>
  ({ level, value, source: "estimate", note, text: `about ${value} px (estimate)` });
const GAP = (n: number) => `Keen Eyes level ${n}: its range bonus is not in the bot's data yet, so only the base range is shown.`;
export const LUCKY = {
  id: "skill_4001344", name: "Lucky Seven", label: "Lucky Seven - key A", mapped: true,
  passive: { id: "skill_4000001", name: "Keen Eyes", max: 8 },
  ranges: [R(null, 90, "Keen Eyes level not set: the base range only."), R(0, 90), R(1, 115),
    ...[2, 3, 4, 5, 6, 7].map((n) => R(n, 90, GAP(n))), R(8, 290)],
};
const OK = "Lucky Seven on key A is saved. This version does not use the combat skill yet. When the bot attacks, it uses your Attack key.";
export const skill = (over: Record<string, unknown> = {}) => ({
  skill: "skill_4001344", enabled: true, passive_level: 8, note: null, profile_note: null,
  status: { state: "ok", item: "skill_4001344", name: "Lucky Seven", key: "a", codes: ["KeyA"], keys: ["A"], role: null, text: OK },
  choices: [LUCKY], range: R(8, 290), basic: { value: 70, source: "built-in" },
  skill_use_text: "This version does not use the combat skill yet. When the bot attacks, it uses your Attack key.",
  mp_potion: { state: "not_mapped", text: "No MP potion is on a key." }, ...over,
});
const farming = (cs: unknown, sp: Record<string, unknown> | null = SP) => ({
  area: { left: null, right: null, x: null, left_y: null, right_y: null }, inside: null, where: "", saved: true, saved_msg: null,
  combat: { attack_key: "ctrl", keys_note: null, attack_range_px: 120, platform_tol_px: 8 }, keys: ["ctrl", "x"],
  estop: { latched: false, reason: "" }, values_for: null, observed: null, identity: null, identity_values: null,
  smart_patrol: sp, ...(cs === undefined ? {} : { combat_skill: cs }),
});
const html = (n: React.ReactElement) => renderToStaticMarkup(n);
/* as msbot/ui/page_data.py PageData.settings sends it: the saved attack_range_px (120) and the basic attack's built-in range */
const settings = (bot: Record<string, unknown> = {}) => ({
  bot: { mode: "smart_patrol", watching: true, overlay: true, geometry: false, attack_range_px: 120, platform_tol_px: 8, alert_channel: "not set",
    game_client: "auto", attack_key: "ctrl", keys_note: null, basic_range_px: 70, ...bot },
  character: null, client: { client: "cosmic", source: "automatic", choice: "auto", size: [800, 600], variant: "cosmic", label: "Cosmic" },
  capture: { source: "Window", window_title: "MapleStory", file: false }, profile: "default",
  farm: { attack_range_px: 120, attack_dy_px: 40, platform_tol_px: 8 }, rb8: null,
});

export function cases(): Record<string, string> {
  return {
    "customer, Lucky Seven on, Keen Eyes 8": html(<FarmingScreen d={farming(skill())} release />),
    "development, Lucky Seven on": html(<FarmingScreen d={farming(skill())} release={false} />),
    "customer, no payload (0.1.5 shape)": html(<FarmingScreen d={farming(undefined)} release />),
    "customer, unreadable payload": html(<FarmingScreen d={farming({ skill: 3 })} release />),
    "customer, no skill chosen": html(<FarmingScreen d={farming(skill({ skill: null, enabled: false, passive_level: null,
      status: { state: "off", text: "" }, range: null }))} release />),
    "customer, nothing on a key": html(<FarmingScreen d={farming(skill({ skill: null, enabled: false, passive_level: null,
      status: { state: "off", text: "" }, choices: [], range: null }))} release />),
    "customer, several keys": html(<FarmingScreen d={farming(skill({ choices: [{ ...LUCKY, label: "Lucky Seven - keys A, S" }],
      status: { state: "several", text: "Lucky Seven is on several keys (A, S). The bot does not guess which one is meant: leave it on one key in Keyboard Mapping. This version does not use the combat skill yet. When the bot attacks, it uses your Attack key." } }))} release />),
    "customer, Keen Eyes 4 (a gap)": html(<FarmingScreen d={farming(skill({ passive_level: 4 }))} release />),
    "customer, switched off": html(<FarmingScreen d={farming(skill({ enabled: false }))} release />),
    "customer, unreadable setting": html(<FarmingScreen d={farming(skill({ skill: null, enabled: false, passive_level: null,
      note: "Your combat skill setting could not be read (the file is damaged), so it is off. Choose it again on the Farming page.",
      status: { state: "off", text: "" } }))} release />),
    "customer, running": html(<FarmingScreen d={farming(skill(), { ...SP, running: true })} release />),
    "customer, no run state": html(<FarmingScreen d={farming(skill(), null)} release />),
    "customer, jump attacks and MP potions saved": html(<FarmingScreen d={farming(skill(SETTINGS))} release />),
    "customer, jump attacks and MP potions saved, running": html(<FarmingScreen d={farming(skill(SETTINGS), { ...SP, running: true })} release />),
    "settings, customer": html(<SettingsScreen d={settings()} release />),
    "settings, customer, no basic range": html(<SettingsScreen d={settings({ basic_range_px: null })} release />),
    "settings, development": html(<SettingsScreen d={settings()} release={false} />),
  };
}
