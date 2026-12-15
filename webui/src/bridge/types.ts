/* Bridge contract v1, page side. The Python side implements the same names (msbot/ui). Never rename a field here
   without the Python side. */

export type Tone = "ok" | "info" | "warn" | "bad" | "idle";

/* ---------------------------------------------------------------- status snapshot (window.__msbotSnapshot) */
export interface Area { left: number | null; right: number | null; x: number | null }
export interface PyTile { key: string; title: string; value: string; tone: Tone; sub: string; progress: number | null;
  kind?: "fresh" | "stale" | "unavailable" | "paused" | "" }     // display honesty G1: a reading's state (HP, MP, Monsters)
export interface MapIdentity {
  client: string; id: string | null; label: string | null; status: string; reason: string; geometry: string | null;
}
export interface Snapshot {
  schema: number; seq: number; wall_ms: number; changed: boolean; age_ms: number | null;
  freshness: "not_connected" | "no_data" | "live" | "stale"; map: string; mode: string; watching: boolean; overlay: boolean;
  geometry: boolean; lab: boolean; change_map: boolean; area: Area;
  map_preview: { id: string | null; label: string | null; basis: string | null; reason: string };
  map_observed?: MapIdentity | null;                                         // the map the title check sees (lab)
  map_identity?: (MapIdentity & { basis: "live" | "startup" | null; live: boolean }) | null;   // the ONE displayed map
  setup?: { id: string; name: string; unknown: boolean } | null;              // the selected setup
  settings_map?: { id: string; label: string } | null;                       // whose farm values the bot holds
  log: [string, string, string][];
  view: { headline: string; tone: Tone; detail: string; farming: boolean; capturing: boolean; tiles: PyTile[];
          stats: [string, string][]; advanced: [string, string][]; estop: string;
          kind?: string;            // display honesty G5: idle / connecting / ready / running / paused_focus / checking /
                                    // stopped / stopped_safety / key_pending / estop
          mp?: PyTile | null };     // display honesty G1 / G2: the MP reading (same rules as the HP tile)
}
/* the page adds the receive time (wall clock ms) */
export type ReceivedSnapshot = Snapshot & { recv: number };

/* the static map picture (window.__msbotMap), once per map; also catalog previews (window.__msbotCatalogMap) */
export interface MapPayload {
  id: string; label: string; w: number; h: number; img_w: number; img_h: number; png: string; floors: number[][]; ropes: number[][];
}

/* the other screens' data (window.__msbotPages), on change, at most once per second */
/* eslint-disable-next-line @typescript-eslint/no-explicit-any */
export type Pages = Record<string, any>;

/* the reply to one command (window.__msbotReply) */
export interface Reply { id: number | null; cmd: string | null; ok: boolean; detail: string }

/* ---------------------------------------------------------------- generic channels (window.__msbotPush) */
/* 0.1.3: one fact of a catalog map, in words (msbot/map_facts.py: geometry, recognition, monsters, validated) */
export interface MapFact { key: string; ok: boolean; text: string }
/* kind: "pack" (a map-library setup: Classic, the lab), "catalog" (a geometry catalog map, Cosmic) or "unknown"
   ("My map is not listed" in the catalog chooser) */
export type AppMapKind = "pack" | "catalog" | "unknown";
export interface AppMap {
  id: string; name: string; region: string; draft: boolean; picture: string | null; detected: boolean;
  kind: AppMapKind; facts: MapFact[]; note: string | null;
}
/* channel "app". phase "account": the account screens (sign in, trial) before the map chooser. */
export type AppPhase = "account" | "choose_map" | "main";
export interface AppInfo {
  phase: AppPhase; title: string; version: string; lab: boolean; release: boolean; customerPresentation: boolean; maps: AppMap[];
  current_map: string | null;                       // a map id (an object with an id is accepted too, see appCurrentMap)
  note: string | null;                              // why the chooser opened (the start-up check), or null
  summary: string | null;                           // 0.1.3: the catalog chooser's summary line, or null
  no_game: boolean;                                 // 0.1.7: the chooser opened without a game picture (note = why)
}

export type PromptKind = "info" | "warning" | "error" | "confirm" | "choice" | "text";
export type ButtonRole = "primary" | "secondary" | "destructive" | "cancel";
export interface PromptButton { key: string; label: string; role: ButtonRole }
export type PromptId = string | number;
/* channel "prompt" */
export interface Prompt {
  id: PromptId; kind: PromptKind; title: string; text: string; buttons: PromptButton[]; default_key: string | null;
  input: null | { label: string; value: string; max_len: number }; timeout_s: number | null;
}
/* channel "prompt_closed" */
export interface PromptClosed { id: PromptId; state: string }
/* channel "notify" */
export type NotifyLevel = "info" | "success" | "warning" | "error";
export interface Notify { level: NotifyLevel; title: string; text: string }
