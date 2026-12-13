/* Test helper (not a test): Keyboard Mapping's wiring into the app (C-8) rendered with react-dom/server and bundled by
   tests/design-system/render.mjs (entry "../keyboard-mapping-wiring/cases.tsx"): the Farming and Settings read-only key
   rows on K-5's page fields (msbot/ui/page_data.py), the route and its sidebar entry; the editor over the app's real
   backend (Import enabled since C-7; a backend without Import keeps MAJOR-1's disabled button) and opened by the draft
   keeper (MAJOR-2); the import dialog's states over the real backend (C-7), and with the preview's picture stand-in.
   Static markup only. */
import "../onboarding/window-stub";
import * as React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { FarmingScreen } from "@/screens/farming";
import { SettingsScreen } from "@/screens/settings";
import { NAV, SCREENS, Screen, devOnly, navFor } from "@/screens";
import { KeyboardScreen, KeysEditorHost } from "@/screens/keyboard";
import { KeysStep } from "@/screens/onboarding/steps";
import { normalize } from "@/screens/onboarding/model";
import { state } from "../onboarding/fixtures";
import { KeyboardMappingEditor, KeyboardMappingPage } from "@/features/keyboard-mapping/KeyboardMappingPage";
import { KeysPageProvider } from "@/features/keyboard-mapping/state/keysPageStore";
import { type KeysBackend, type KeysPageState, initialKeysState, keysReducer } from "@/features/keyboard-mapping/state/keysPage";
import { realBackend } from "@/features/keyboard-mapping/state/realBindings";
import { createDraftKeeper, newOwner } from "@/features/keyboard-mapping/state/draftKeeper";
import { MP_ROLE_STATUS } from "@/features/keyboard-mapping/state/characterKeys";
import { MOCK_PAGE, MOCK_RECEIVED, MOCK_SAVED, createMockBackend } from "@/features/keyboard-mapping/preview/mockData";
import { PictureStandInContext } from "@/features/keyboard-mapping/dialogs/ImportDialog";
import { MOCK_PICTURE } from "@/features/keyboard-mapping/preview/MockPicture";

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

/** the app's real backend over a bridge that answers nothing (no command is sent by a static render) */
const real = realBackend({ send: async () => ({ ok: false, detail: "no reply from the app" }), subscribe: () => () => undefined });
const preview = createMockBackend({ save: () => "verified", picture: () => "ok", page: () => MOCK_PAGE }, MOCK_SAVED);
const editor = (initial: KeysPageState, backend: KeysBackend, wizard = false) => html(
  <KeysPageProvider initial={initial} backend={backend}>
    {wizard ? <KeyboardMappingEditor variant="wizard" tooltips={false} fill /> : <KeyboardMappingPage />}
  </KeysPageProvider>);
const start = initialKeysState(MOCK_PAGE, MOCK_SAVED, MOCK_RECEIVED);
/** W1 fix round item 10 (M-1): nothing saved for the character yet (rev 0); the keys in use are the defaults, unchanged */
const neverSaved = initialKeysState(MOCK_PAGE, { ...MOCK_SAVED, rev: 0, first_from: "defaults", items: {}, attack_key: "ctrl",
  hp_potion_key: "", hp_potion_pct: 50 }, MOCK_RECEIVED);
/** 0.1.6 key scope P1: nothing saved for the character; the keys come from a map's settings, named as keys.state does */
const fromMap = initialKeysState(MOCK_PAGE, { ...MOCK_SAVED, rev: 0, first_from: "map settings 100040101", items: {},
  first_from_text: "the settings of Monkey Forest I (100040101)" }, MOCK_RECEIVED);

/** the screen left with one unsaved change (attack key C), then opened again on `now` (and edited: `then`) */
function reopened(now: typeof MOCK_SAVED, then?: Parameters<typeof keysReducer>[1]): string {
  const keeper = createDraftKeeper(), owner = newOwner();
  keeper.closed(owner, { ...start, draft: { ...start.draft, attack_key: "c" } });
  const s = keeper.open(MOCK_PAGE, now, MOCK_RECEIVED);
  return editor(then ? keysReducer(s, then) : s, real);
}

/** the import dialog over the real backend after `actions` (C-7) */
type Act = Parameters<typeof keysReducer>[1];
const importing = (...actions: Act[]) => editor([{ type: "import/open" } as Act, ...actions].reduce(keysReducer, start), real);
/** a picture as the real backend gives it: a (tiny) PNG data URL, the held size, Python's label and Level 1 notice */
export const PICTURE: Act = { type: "import/picture", source: "game", label: "Game window, 14:05:09", image: "data:image/png;base64,iVBORw0KGgo=",
  width: 800, height: 600, cells: null,
  notice: "Automatic suggestions are not available yet. Choose each key's item yourself while you look at the picture." };
const NO_IMAGE: Act = { type: "import/picture", source: "game", label: "Game window, 14:05:10", image: null, width: 800, height: 600, cells: null, notice: null };

export function cases(): Record<string, string> {
  return {
    "farming, character keys": html(<FarmingScreen d={farming({ attack_key: "ctrl", keys_note: null })} release />),
    "farming, keys unreadable": html(<FarmingScreen d={farming({ attack_key: null, keys_note: NOTE },
      { ...SP, potion: null, map_refusal: "Your character's keys could not be read (CharacterKeysError); the HP potion setting is not shown. Smart Patrol refuses to start until they can be read." })} release />),
    "farming, no HP potion": html(<FarmingScreen d={farming({ attack_key: "x", keys_note: null }, { ...SP, potion: { ...SP.potion, key: "" } })} release />),
    // W1 fix round, owner item 2: the five switches as the app sends them (page_data: app_config.CAPABILITIES's names)
    "farming, five switches": html(<FarmingScreen d={farming({ attack_key: "ctrl", keys_note: null }, { ...SP, capabilities: [
      { name: "sp_combat", label: "combat", on: true, approved: true }, { name: "sp_hp_potions", label: "HP potions", on: true, approved: true },
      { name: "sp_native", label: "native R-B8 pre-pass", on: true, approved: true },
      { name: "sp_stand_jump_grab", label: "standing jump-grab (J2)", on: false, approved: true },
      { name: "sp_located_walk", label: "located walk (occlusion recovery)", on: true, approved: true }] })} release />),
    "settings, character keys": html(<SettingsScreen d={settings({ attack_key: "ctrl", keys_note: null })} />),
    "settings, keys unreadable": html(<SettingsScreen d={settings({ attack_key: null, keys_note: NOTE })} />),
    "settings, HP potion": html(<SettingsScreen d={settings({ attack_key: "ctrl", keys_note: null })} potion={SP.potion} />),
    "settings, no HP potion key": html(<SettingsScreen d={settings({ attack_key: "ctrl", keys_note: null })} potion={{ ...SP.potion, key: "" }} />),
    "km real backend": editor(start, real),
    "km real backend, wizard": editor(start, real, true),
    "km never saved, unchanged": editor(neverSaved, real),
    "km never saved, unchanged, wizard": editor(neverSaved, real, true),
    "km never saved, keys from a map": editor(fromMap, real),
    // round 4 R3-m1: the MP potion role in each status keys.state can send (a test build sends more than "not_enabled")
    ...Object.fromEntries(MP_ROLE_STATUS.map((st) => [`km MP potion ${st}`,
      editor(initialKeysState({ ...MOCK_PAGE, status: { ...MOCK_PAGE.status, mp_potion: st } }, MOCK_SAVED, MOCK_RECEIVED), real)])),
    "km preview backend": editor(start, preview),
    "km backend without import": editor(start, { ...real, importAvailable: false }),
    "km import, source": importing(),
    "km import, level 1": importing(PICTURE),
    "km import, level 1, a key picked": importing(PICTURE, { type: "item", target: "import", code: "KeyQ", id: "haste" }, { type: "import/select", code: "KeyQ" }),
    "km import, cleared": importing(PICTURE, { type: "import/cleared", reason: "timeout" }),
    "km import, game refused": importing({ type: "import/busy", source: "game" }, { type: "import/error", source: "game", error: "stop farming first" }),
    "km import, busy game": importing({ type: "import/busy", source: "game" }),
    "km import, scanning": importing({ type: "import/busy", source: "game" }, { type: "import/scanning" }),
    "km import, no image": importing(NO_IMAGE),
    "km import, no image, preview stand-in": html(
      <PictureStandInContext.Provider value={MOCK_PICTURE}>
        <KeysPageProvider initial={[{ type: "import/open" } as Act, NO_IMAGE].reduce(keysReducer, start)} backend={preview}><KeyboardMappingPage /></KeysPageProvider>
      </PictureStandInContext.Provider>),
    "km reopened, unchanged": reopened(MOCK_SAVED),
    "km reopened, changed elsewhere": reopened({ ...MOCK_SAVED, rev: MOCK_SAVED.rev + 1, hp_potion_pct: 60 }),
    "km reopened, changed elsewhere, then edited": reopened({ ...MOCK_SAVED, rev: MOCK_SAVED.rev + 1, hp_potion_pct: 60 },
      { type: "item", target: "draft", code: "KeyQ", id: "haste" }),
    "km reopened, saved meanwhile": reopened({ ...MOCK_SAVED, rev: MOCK_SAVED.rev + 1, attack_key: "c" }),
    // Screen itself has no hooks: called directly it returns the element it would render
    "route": String((Screen({ k: "keyboard", pages: null, preview: null, nearby: null, bridge: [], lab: false, changeMap: false, release: true }) as
      React.ReactElement).type === KeyboardScreen),
    "keyboard screen": tree(KeyboardScreen()),
    "wizard keys step": tree(KeysStep({ s: normalize(state()), compact: false, go: () => undefined })),
    "host": String(typeof KeysEditorHost === "function"),
    "nav": JSON.stringify({ nav: NAV.map((n) => [n.key, n.label]), screen: SCREENS.keyboard }),
    "nav by build": JSON.stringify({ release: navFor(true).map((n) => n.key), development: navFor(false).map((n) => n.key),
      devOnly: NAV.filter((n) => devOnly(n.key)).map((n) => n.key) }),
  };
}
