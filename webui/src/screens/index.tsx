/* The screens besides the Dashboard. Data: the app's pages channel (<= 1 update/s, on change), never mock values. */
import type { ReactElement, ReactNode } from "react";
import { Activity, Bell, Ghost, History, Keyboard, LayoutDashboard, Map, ScrollText, Settings, Swords } from "lucide-react";
import { Missing, type Icon } from "@/components/common";
import type { Pages } from "@/bridge/types";
import { AlertsScreen } from "./alerts";
import { DiagnosticsScreen } from "./diagnostics";
import { FarmingFrame, FarmingScreen } from "./farming";
import { HISTORY_SUBTITLE, HISTORY_TITLE, HistoryScreen } from "./history/HistoryScreen";
import { KeyboardScreen } from "./keyboard";
import { LogsScreen } from "./logs";
import { MapsScreen } from "./maps";
import { MonstersScreen } from "./monsters";
import { SettingsScreen } from "./settings";

export type ScreenKey = "maps" | "settings" | "monsters" | "logs" | "diagnostics" | "farming" | "alerts" | "keyboard" | "history";
export type PageKey = "dashboard" | ScreenKey;

export const NAV: { key: PageKey; icon: Icon; label: string }[] = [
  { key: "dashboard", icon: LayoutDashboard, label: "Dashboard" }, { key: "farming", icon: Swords, label: "Farming" },
  { key: "monsters", icon: Ghost, label: "Monsters" }, { key: "maps", icon: Map, label: "Maps & Calibration" },
  { key: "keyboard", icon: Keyboard, label: "Keyboard Mapping" },
  { key: "alerts", icon: Bell, label: "Alerts" }, { key: "logs", icon: ScrollText, label: "Logs" },
  { key: "diagnostics", icon: Activity, label: "Diagnostics" },
  // 0.1.7 Session History (owner, 2026-12-14): after Diagnostics, in customer builds too
  { key: "history", icon: History, label: "Session History" },
];
export const SETTINGS_NAV = { key: "settings" as const, icon: Settings, label: "Settings" };
// Developer-only pages (owner, 2026-12-10): Smart Patrol recognises monsters from the shipped monster catalog, so the
// Monsters page and its Monster Wizard are for development builds only. A customer build has no entry to them: not in
// the navigation, and a page request for one shows the Dashboard. The components and commands stay as they are.
export const DEV_ONLY_PAGES: readonly PageKey[] = ["monsters"];
export const devOnly = (k: PageKey) => DEV_ONLY_PAGES.includes(k);
export const navFor = (release: boolean) => (release ? NAV.filter((n) => !devOnly(n.key)) : NAV);

export const SCREENS: Record<ScreenKey, { title: string; subtitle: string }> = {
  maps: { title: "Maps & Calibration", subtitle: "The selected map, the local geometry catalog and the title calibration state" },
  settings: { title: "Settings", subtitle: "What the bot is set to - change them on Dashboard, Farming, Alerts and Diagnostics" },
  monsters: { title: "Monsters", subtitle: "The monsters this setup hunts" },
  logs: { title: "Logs", subtitle: "What the bot decided and why (latest lines)" },
  diagnostics: { title: "Diagnostics", subtitle: "Game connection, recognition and checks" },
  farming: { title: "Farming", subtitle: "Where the bot farms and how it fights - Mode and I'm watching are on the Dashboard" },
  alerts: { title: "Alerts", subtitle: "When the bot needs you, it stops, beeps on this PC and - if a channel is set - alerts your phone" },
  keyboard: { title: "Keyboard Mapping", subtitle: "Your character's keys, used on every map: label them and set the keys the bot presses" },
  history: { title: HISTORY_TITLE, subtitle: HISTORY_SUBTITLE },
};
export const isScreen = (k: string): k is ScreenKey => k in SCREENS;

/* `go`: the app's own page change (App.tsx), for a screen's link to another page (Farming's "Open Keyboard Mapping") */
export function Screen({ k, pages, preview, nearby, bridge, lab, changeMap, release, go, compact = false }: {
  k: ScreenKey; pages: Pages | null; preview: ReactNode; nearby: string | null; bridge: [string, ReactNode][]; lab: boolean;
  changeMap: boolean; release: boolean; go?: (k: PageKey) => void; compact?: boolean;
}) {
  // Keyboard Mapping reads its own data (keys.catalog / keys.state), not the pages channel
  if (k === "keyboard") return <KeyboardScreen />;
  // Session History reads its own data (dash.history), not the pages channel; App.tsx renders it full width like the
  // Dashboard (its own content padding), so this route is for any other caller
  if (k === "history") return <HistoryScreen compact={compact} />;
  const d = pages?.[k];
  // Farming draws its own title (App.tsx), so its frame stays around the waiting / not-available note
  const frame = (n: ReactElement) => (k === "farming" ? <FarmingFrame>{n}</FarmingFrame> : n);
  if (!pages) return frame(<Missing what="Waiting for the bot's data (sent about once per second)..." />);
  if (!d || d.error) return frame(<Missing what={`This screen's data is not available${d?.error ? `: ${d.error}` : ""}`} />);
  switch (k) {
    case "maps": return <MapsScreen d={d} preview={preview} changeMap={changeMap} />;
    // the character's HP potion comes with the Farming screen's data (K-5); Settings shows it in its Keys row
    case "settings": return <SettingsScreen d={d} potion={pages.farming?.smart_patrol?.potion ?? null} release={release} />;
    case "monsters": return <MonstersScreen d={d} nearby={nearby} release={release} />;
    case "logs": return <LogsScreen d={d} />;
    case "farming": return <FarmingScreen d={d} release={release} openKeyboard={go && (() => go("keyboard"))} />;
    case "alerts": return <AlertsScreen d={d} />;
    case "diagnostics": return <DiagnosticsScreen d={d} bridge={bridge} lab={lab} />;
  }
}
