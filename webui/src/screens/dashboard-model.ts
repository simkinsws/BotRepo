/* The Dashboard's view model, built only from the snapshot (no invented values). */
import { Crosshair, HeartPulse, Info, MapPin, Monitor, MoveHorizontal, UserRound } from "lucide-react";
import type { Icon } from "@/components/common";
import type { Area, ReceivedSnapshot, Tone } from "@/bridge/types";
import { EDGE_MODES } from "@/components/controls";

export type Level = "INFO" | "OK" | "WARN" | "ERROR";
export interface Tile { key: string; icon: Icon; title: string; value: string; sub: string; tone: Tone; progress?: number; area?: Area }
export interface Model { tone: Tone; title: string; detail: string; tiles: Tile[]; log: [string, Level, string][] }

const ICONS: Record<string, Icon> = { game: Monitor, character: UserRound, monsters: Crosshair, hp: HeartPulse, map: MapPin, area: MoveHorizontal };
const LEVEL: Record<string, Level> = { DEBUG: "INFO", INFO: "INFO", WARNING: "WARN", ERROR: "ERROR", CRITICAL: "ERROR" };
export const LEVEL_TONE = { INFO: "info", OK: "ok", WARN: "warn", ERROR: "bad" } as const;

export function fromSnapshot(x: ReceivedSnapshot): Model {
  return {
    tone: x.view.tone, title: x.view.headline, detail: x.view.detail,
    tiles: x.view.tiles.map((t) => ({ key: t.key, icon: ICONS[t.key] ?? Info, title: t.title, value: t.value, sub: t.sub,
                                     tone: t.tone, progress: t.progress ?? undefined,
                                     // the farming-edge bar only for the FarmLoop modes (F-13: Smart Patrol has no edges)
                                     area: t.key === "area" && EDGE_MODES.includes(x.mode) ? x.area : undefined })),
    log: x.log.map(([t, lvl, msg]) => [t, LEVEL[lvl] ?? "INFO", msg] as [string, Level, string]),
  };
}

/* The ONE displayed map (live title check, or the start-up identity while not connected) and the selected setup. */
export function mapText(snap: ReceivedSnapshot) {
  const ident = snap.map_identity ?? null;
  const observed = ident?.id ? ident : null;
  const mapName = observed ? observed.label ?? observed.id!
    : ident ? (ident.live ? "Map not recognised right now" : "Not connected - map not checked yet")
    : snap.map.replace(/^Map: /, "");
  const opened = snap.settings_map ?? null;                               // the map the bot was opened for
  const setupText = !observed || !snap.setup ? null                        // the selected setup, when it differs
    : opened && opened.id !== observed.id ? `Bot set up for ${opened.label} - Change map to use this map`
    : snap.setup.unknown ? "No farming setup for this map - Practice only"
    : !mapName.startsWith(snap.setup.name) ? `Setup: ${snap.setup.name}` : null;
  const startNote = observed?.basis === "startup" ? "recognised at start (not live)" : null;
  const setupNote = [startNote, setupText].filter(Boolean).join(" · ") || null;
  return { mapName, setupNote, mapShort: mapName.replace(/ \(.*$/, "") };
}
