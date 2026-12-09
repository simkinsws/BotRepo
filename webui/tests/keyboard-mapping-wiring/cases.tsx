/* Test helper (not a test): Keyboard Mapping's wiring into the app (C-8) rendered with react-dom/server and bundled by
   tests/design-system/render.mjs (entry "../keyboard-mapping-wiring/cases.tsx"): the Farming and Settings read-only key
   rows on K-5's page fields (msbot/ui/page_data.py), the route and its sidebar entry. Static markup only. */
import "../onboarding/window-stub";
import * as React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { FarmingScreen } from "@/screens/farming";
import { SettingsScreen } from "@/screens/settings";
import { NAV, SCREENS, Screen } from "@/screens";
import { KeyboardScreen, KeysEditorHost } from "@/screens/keyboard";
import { KeysStep } from "@/screens/onboarding/steps";
import { normalize } from "@/screens/onboarding/model";
import { state } from "../onboarding/fixtures";

const SP = {
  minutes: 5, min_minutes: 1, max_minutes: 40, running: false, map_refusal: null, mp_potions: "not authorized", potion_keys: ["insert", "delete"],
  capabilities: [{ name: "sp_combat", label: "combat", on: true, approved: true }],
  potion: { key: "delete", pct: 50.0, attack_key: "ctrl", source: "character keys", map: "100040000", label: "FSoE (100040000)" },
};
const NOTE = "Your character's keys could not be read - see Keyboard Mapping";
const farming = (combat: Record<string, unknown>, sp: Record<string, unknown> = SP) => ({
  area: { left: null, right: null, x: null, left_y: null, right_y: null }, inside: null, where: "", saved: true, saved_msg: null,
  combat: { attack_range_px: 120, platform_tol_px: 8, ...combat }, keys: ["ctrl", "x"], estop: { latched: false, reason: "" },
  values_for: null, observed: null, identity: null, identity_values: null, smart_patrol: sp,
});
const settings = (bot: Record<string, unknown>) => ({
  bot: { mode: "smart_patrol", watching: true, overlay: true, geometry: false, attack_range_px: 120, platform_tol_px: 8, alert_channel: "not set",
    game_client: "auto", ...bot },
  character: null, client: { client: "cosmic", source: "automatic", choice: "auto", size: [800, 600], variant: "cosmic", label: "Cosmic" },
  capture: { source: "Window", window_title: "MapleStory", file: false }, profile: "default", farm: { left_bound: null }, rb8: null,
});
const html = (n: React.ReactElement) => renderToStaticMarkup(n);

/** an element tree as text, without rendering it (the host reads the bridge's live stores, which a static render has
    not): each element's component name and props of interest, and the text children */
function tree(n: React.ReactNode): string {
  if (n == null || typeof n === "boolean") return "";
  if (typeof n === "string" || typeof n === "number") return String(n);
  if (Array.isArray(n)) return n.map(tree).join(" ");
  const e = n as React.ReactElement<Record<string, unknown>>;
  const type = typeof e.type === "string" ? e.type : (e.type as { name?: string }).name ?? "?";
  const props = Object.entries(e.props).filter(([k, v]) => k !== "children" && (typeof v === "string" || typeof v === "number"))
    .map(([k, v]) => `${k}=${v}`).join(",");
  return `<${type}${props ? `[${props}]` : ""}> ${tree(e.props.children as React.ReactNode)} </${type}>`;
}

export function cases(): Record<string, string> {
  return {
    "farming, character keys": html(<FarmingScreen d={farming({ attack_key: "ctrl", keys_note: null })} release />),
    "farming, keys unreadable": html(<FarmingScreen d={farming({ attack_key: null, keys_note: NOTE },
      { ...SP, potion: null, map_refusal: "Your character's keys could not be read (CharacterKeysError); the HP potion setting is not shown. Smart Patrol refuses to start until they can be read." })} release />),
    "farming, no HP potion": html(<FarmingScreen d={farming({ attack_key: "x", keys_note: null }, { ...SP, potion: { ...SP.potion, key: "" } })} release />),
    "settings, character keys": html(<SettingsScreen d={settings({ attack_key: "ctrl", keys_note: null })} />),
    "settings, keys unreadable": html(<SettingsScreen d={settings({ attack_key: null, keys_note: NOTE })} />),
    // Screen itself has no hooks: called directly it returns the element it would render
    "route": String((Screen({ k: "keyboard", pages: null, preview: null, nearby: null, bridge: [], lab: false, changeMap: false, release: true }) as
      React.ReactElement).type === KeyboardScreen),
    "keyboard screen": tree(KeyboardScreen()),
    "wizard keys step": tree(KeysStep({ s: normalize(state()), compact: false, go: () => undefined })),
    "host": String(typeof KeysEditorHost === "function"),
    "nav": JSON.stringify({ nav: NAV.map((n) => [n.key, n.label]), screen: SCREENS.keyboard }),
  };
}
