/* Dashboard display honesty (WP2, owner-approved 2026-12-09; C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/
   DASHBOARD_REDESIGN_PREP.md section 3): the page-side rules of what the Dashboard and the Mini Dashboard may show as
   current. Presentation only: nothing here reaches a decision, a key or a safety stop.

   Pure (no React, no bridge, type-only imports): unit-tested in webui/tests/dashboard-honesty.test.ts.

   - Freshness of the status channel (G20): "Updated <age>" in place of a green "Live". The age is the engine result's
     age when the snapshot was built plus the time since it was received. Stale and silent are unchanged.
   - The instantaneous readings (HP, MP, Monsters) carry their state from Python (PyTile.kind: fresh / stale /
     unavailable / paused, the Overlay's 0.8 s rule; msbot/ui/shell/status_view.py). When the status channel itself is
     silent (no snapshot for more than SILENT_MS) a reading shown as fresh is at least that old, so it becomes "—"
     (stale) here.
   - The session statistics (the "dash" channel) are cumulative: a silent channel marks them stale with their age and
     keeps every value (G9).
   - The Mini shows every BAD / WARN message in full (G4); the sidebar's game line is the Game tile (G19); the readiness
     verdict and the profile name come from existing channels (G10, G13). */
import type { PyTile, ReceivedSnapshot, Tone } from "../../bridge/types";

export const SILENT_MS = 3000;                // no status snapshot for longer: the page says so (heartbeat 1 s)
export const UNKNOWN = "—";
export const STALE_SUB = "Stale — no new reading for over 0.8 s";
export const SILENT_SUB = "Stale — no update from the bot";

/* ------------------------------------------------------------------------------------------ status freshness (G20) */
/* Four clearly different situations:
   live           - neutral "Updated <age>" pill (the status is updating; it is not a claim that a reading is current)
   stale / silent - VIOLET "Stale" / "No update" pill + banner, status dimmed and greyed (old data)
   not connected  - grey "Not connected" pill (no game picture; tiles say so)
   warnings       - amber, from the bot's own status (hero, tiles) - unchanged by freshness */
export type FreshKind = "live" | "stale" | "silent" | "not_connected" | "no_data";
export interface Fresh { kind: FreshKind; text: string | null; label?: string }

/** "Updated <1 s ago", "Updated 4 s ago", "Updated ≥10 s ago" (whole seconds, rounded down). */
export function updatedText(ageMs: number): string {
  const a = Number.isFinite(ageMs) ? Math.max(0, ageMs) : 0;
  if (a < 1000) return "Updated <1 s ago";
  if (a < 10000) return `Updated ${Math.floor(a / 1000)} s ago`;
  return "Updated ≥10 s ago";
}

export function freshness(x: ReceivedSnapshot | null, now: number): Fresh | null {
  if (!x) return null;
  const silentMs = Math.max(0, now - x.recv);
  if (silentMs > SILENT_MS) return { kind: "silent", text: `No update from the bot for ${Math.round(silentMs / 1000)} s - the status shown is out of date` };
  if (x.freshness === "stale") return { kind: "stale", text: `Game picture not updating for ${Math.round((x.age_ms ?? 0) / 1000)} s - the status shown may be out of date` };
  if (x.freshness === "live") return { kind: "live", text: null, label: updatedText((x.age_ms ?? 0) + silentMs) };
  return { kind: x.freshness, text: null };
}

/* ------------------------------------------------------------------------------------------ the readings (G1, G2) */
export type ReadingKind = "fresh" | "stale" | "unavailable" | "paused";
export const INSTANT = ["hp", "monsters", "mp"];          // the instantaneous readings (status_view: Tile.kind)

/** A tile as the page shows it: a reading Python sent as fresh becomes "—" (stale) when the status channel is silent.
    Anything else is unchanged. */
export function shownTile<T extends PyTile>(t: T, silent: boolean): T {
  if (!silent || t.kind !== "fresh" || !INSTANT.includes(t.key)) return t;
  return { ...t, value: UNKNOWN, tone: "idle", sub: SILENT_SUB, progress: null, kind: "stale" };
}

export const isSilent = (x: ReceivedSnapshot, now: number) => now - x.recv > SILENT_MS;

/** The six tiles (unchanged in number and order) and the MP reading of one snapshot, judged at `now`. */
export function readings(x: ReceivedSnapshot, now: number): { tiles: PyTile[]; mp: PyTile | null } {
  const silent = isSilent(x, now);
  const mp = x.view.mp ? shownTile(x.view.mp, silent) : null;
  return { tiles: x.view.tiles.map((t) => shownTile(t, silent)), mp };
}

/* ------------------------------------------------------------------------------------------ the map line (G15) */
/* The ONE displayed map (live title check, or the start-up identity while not connected) and the selected setup.
   profile: the character profile's name (pages.settings.profile; G13), added to the setup note when known. */
export function mapText(snap: ReceivedSnapshot, profile?: string | null) {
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
  const profileNote = typeof profile === "string" && profile.trim() ? `Profile: ${profile.trim()}` : null;
  const setupNote = [startNote, setupText, profileNote].filter(Boolean).join(" · ") || null;
  return { mapName, setupNote, mapShort: mapName.replace(/ \(.*$/, "") };
}

/* ------------------------------------------------------------------------------------------ the sidebar line (G19) */
/** The sidebar's game line: the Game tile's own value and tone (not "Connected" whenever the capture runs). */
export function gameFooter(snap: ReceivedSnapshot): { tone: Tone; text: string } {
  const g = snap.view.tiles.find((t) => t.key === "game");
  if (!g) return { tone: "idle", text: snap.view.capturing ? "Game: Connecting" : "Game: Not connected" };
  return { tone: g.tone, text: `Game: ${g.value}` };
}

/* ------------------------------------------------------------------------------------------ the Mini's messages (G4) */
export const MINI_GRID = ["game", "hp", "monsters", "map"];
export interface Note { tone: "bad" | "warn"; text: string }
interface NoteTile { key: string; title: string; value: string; tone: Tone }

/** Every message the Mini must show IN FULL, in the existing order: the status detail when the status is BAD or WARN
    (an emergency stop is always BAD), then the problems of the tiles the Mini's grid does not show. Shown while the
    status is stale too (the stale banner comes first, then these). Nothing is shortened. */
export function miniNotes(s: { tone: Tone; detail: string; tiles: NoteTile[] }, latched: boolean): Note[] {
  const notes: Note[] = [];
  if ((latched || s.tone === "bad" || s.tone === "warn") && s.detail.trim()) {
    notes.push({ tone: latched || s.tone === "bad" ? "bad" : "warn", text: s.detail });
  }
  const warnings = s.tiles.filter((t) => (t.tone === "warn" || t.tone === "bad") && !MINI_GRID.includes(t.key));
  if (warnings.length) notes.push({ tone: "warn", text: warnings.map((t) => `${t.title}: ${t.value}`).join(" · ") });
  return notes;
}

/* ------------------------------------------------------------------------------------------ readiness (G10) */
interface ObItem { id: string; label: string; reason: string }
export interface ObReadiness { phase: string; startOk: boolean; blocking: string[]; items: ObItem[] }

/** "Not ready to start: <label> — <reason>; ..." from the readiness report (onboarding.state: evaluate's start_ok and its
    Start blockers), or null when ready, while farming, before a map is open or before a report arrived. The report is
    the app's own verdict: the page adds nothing. */
export function readinessNote(ob: ObReadiness | null, farming: boolean): string | null {
  if (!ob || farming || ob.phase !== "main" || ob.startOk) return null;
  const parts = ob.blocking.map((id) => {
    const it = ob.items.find((i) => i.id === id);
    return it ? (it.reason ? `${it.label} — ${it.reason}` : it.label) : id;
  });
  return `Not ready to start: ${parts.length ? parts.join("; ") : "see Setup"}`;
}

/* ------------------------------------------------------------------------------------------ session statistics (G9) */
/** The "dash" channel is silent: no push for more than SILENT_MS (it pushes every second while a map is open). */
export function dashSilence(recv: number | null, now: number): { silent: boolean; ageMs: number | null } {
  if (recv === null) return { silent: false, ageMs: null };
  const ageMs = Math.max(0, now - recv);
  return { silent: ageMs > SILENT_MS, ageMs };
}
