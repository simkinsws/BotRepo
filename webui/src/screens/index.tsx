/* The screens besides the Dashboard. Data: the app's pages channel (<= 1 update/s, on change), never mock values. */
import type { ReactNode } from "react";
import { Activity, Bell, Ghost, LayoutDashboard, Map, ScrollText, Settings, Swords } from "lucide-react";
import { Missing, type Icon } from "@/components/common";
import type { Pages } from "@/bridge/types";
import { AlertsScreen } from "./alerts";
import { DiagnosticsScreen } from "./diagnostics";
import { FarmingScreen } from "./farming";
import { LogsScreen } from "./logs";
import { MapsScreen } from "./maps";
import { MonstersScreen } from "./monsters";
import { SettingsScreen } from "./settings";

export type ScreenKey = "maps" | "settings" | "monsters" | "logs" | "diagnostics" | "farming" | "alerts";
export type PageKey = "dashboard" | ScreenKey;

export const NAV: { key: PageKey; icon: Icon; label: string }[] = [
  { key: "dashboard", icon: LayoutDashboard, label: "Dashboard" }, { key: "farming", icon: Swords, label: "Farming" },
  { key: "monsters", icon: Ghost, label: "Monsters" }, { key: "maps", icon: Map, label: "Maps & Calibration" },
  { key: "alerts", icon: Bell, label: "Alerts" }, { key: "logs", icon: ScrollText, label: "Logs" },
  { key: "diagnostics", icon: Activity, label: "Diagnostics" },
];
export const SETTINGS_NAV = { key: "settings" as const, icon: Settings, label: "Settings" };

export const SCREENS: Record<ScreenKey, { title: string; subtitle: string }> = {
  maps: { title: "Maps & Calibration", subtitle: "The selected map, the local geometry catalog and the title calibration state" },
  settings: { title: "Settings", subtitle: "What the bot is set to - change them on Dashboard, Farming, Alerts and Diagnostics" },
  monsters: { title: "Monsters", subtitle: "The monsters this setup hunts" },
  logs: { title: "Logs", subtitle: "What the bot decided and why (latest lines)" },
  diagnostics: { title: "Diagnostics", subtitle: "Game connection, recognition and checks" },
  farming: { title: "Farming", subtitle: "Where the bot farms and how it fights - Mode and I'm watching are on the Dashboard" },
  alerts: { title: "Alerts", subtitle: "When the bot needs you, it stops, beeps on this PC and - if a channel is set - alerts your phone" },
};
export const isScreen = (k: string): k is ScreenKey => k in SCREENS;

export function Screen({ k, pages, preview, nearby, bridge, lab, changeMap, release }: {
  k: ScreenKey; pages: Pages | null; preview: ReactNode; nearby: string | null; bridge: [string, ReactNode][]; lab: boolean;
  changeMap: boolean; release: boolean;
}) {
  const d = pages?.[k];
  if (!pages) return <Missing what="Waiting for the bot's data (sent about once per second)..." />;
  if (!d || d.error) return <Missing what={`This screen's data is not available${d?.error ? `: ${d.error}` : ""}`} />;
  switch (k) {
    case "maps": return <MapsScreen d={d} preview={preview} changeMap={changeMap} />;
    case "settings": return <SettingsScreen d={d} />;
    case "monsters": return <MonstersScreen d={d} nearby={nearby} />;
    case "logs": return <LogsScreen d={d} />;
    case "farming": return <FarmingScreen d={d} release={release} />;
    case "alerts": return <AlertsScreen d={d} />;
    case "diagnostics": return <DiagnosticsScreen d={d} bridge={bridge} lab={lab} />;
  }
}
