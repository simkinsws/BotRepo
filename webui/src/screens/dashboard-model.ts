/* The Dashboard's view model, built only from the snapshot (no invented values). The display-honesty rules (a silent
   status channel, the map line, the sidebar's game line) are pure and unit-tested: screens/dashboard/honesty.ts. */
import { Crosshair, HeartPulse, Info, MapPin, Monitor, MoveHorizontal, UserRound } from "lucide-react";
import type { Icon } from "@/components/common";
import type { Area, PyTile, ReceivedSnapshot, Tone } from "@/bridge/types";
import { EDGE_MODES } from "@/components/controls";
import { readings, shownArea } from "./dashboard/honesty";

export { gameFooter, mapText } from "./dashboard/honesty";

export type Level = "INFO" | "OK" | "WARN" | "ERROR";
export interface Tile {
  key: string; icon: Icon; title: string; value: string; sub: string; tone: Tone; progress?: number; area?: Area;
  kind?: PyTile["kind"];                   // a reading's state (fresh / stale / unavailable / paused): HP, MP, Monsters
}
export interface Model {
  tone: Tone; title: string; detail: string; tiles: Tile[]; log: [string, Level, string][];
  kind: string;                            // the situation the headline describes (status_view View.kind; "" if absent)
  mp: Tile | null;                         // the MP reading (not one of the six tiles)
}

const ICONS: Record<string, Icon> = { game: Monitor, character: UserRound, monsters: Crosshair, hp: HeartPulse, map: MapPin, area: MoveHorizontal };
const LEVEL: Record<string, Level> = { DEBUG: "INFO", INFO: "INFO", WARNING: "WARN", ERROR: "ERROR", CRITICAL: "ERROR" };
export const LEVEL_TONE = { INFO: "info", OK: "ok", WARN: "warn", ERROR: "bad" } as const;

/** now: the page's clock (Date.now()); a reading shown as fresh becomes "—" once the status channel is silent. */
export function fromSnapshot(x: ReceivedSnapshot, now: number = Date.now()): Model {
  const r = readings(x, now);
  const tile = (t: PyTile): Tile => ({ key: t.key, icon: ICONS[t.key] ?? Info, title: t.title, value: t.value, sub: t.sub,
                                       tone: t.tone, progress: t.progress ?? undefined, kind: t.kind,
                                       // the farming-edge bar only for the FarmLoop modes (F-13: Smart Patrol has no edges);
                                       // its character dot only with a fresh area reading (re-check R1)
                                       area: t.key === "area" && EDGE_MODES.includes(x.mode) ? shownArea(x.area, t) : undefined });
  return {
    tone: x.view.tone, title: x.view.headline, detail: x.view.detail, kind: x.view.kind ?? "",
    tiles: r.tiles.map(tile), mp: r.mp ? tile(r.mp) : null,
    log: x.log.map(([t, lvl, msg]) => [t, LEVEL[lvl] ?? "INFO", msg] as [string, Level, string]),
  };
}
