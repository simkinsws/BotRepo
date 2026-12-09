/* Dashboard display honesty (WP2, owner-approved 2026-12-09; C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/
   DASHBOARD_REDESIGN_PREP.md section 3): the page-side rules of what the Dashboard and the Mini Dashboard may show as
   current. Presentation only: nothing here reaches a decision, a key or a safety stop.

   Pure (no React, no bridge, type-only imports): unit-tested in webui/tests/dashboard-honesty.test.ts.

   - Freshness of the status channel (G20): "Updated <age>" in place of a green "Live". The age is the engine result's
     age when the snapshot was built plus the time since it was received. Stale and silent are unchanged.
   - The instantaneous readings (HP, MP, Monsters, Character, the farm loop's area) carry their state from Python
     (PyTile.kind: fresh / stale / unavailable / paused, the Overlay's 0.8 s rule; msbot/ui/shell/status_view.py). The
     status is rebuilt every 100 ms and sent on a change or at least every second (msbot/ui/status_service.py,
     HEARTBEAT_S 1.0), so a fresh-to-stale change normally arrives within about 0.1 s. When the status channel is
     silent for longer than READING_SILENT_MS (a stalled UI thread sends nothing), a reading shown as fresh becomes "—"
     (stale) here (WP2 review M3). The bound at display is therefore 0.8 s at build plus at most READING_SILENT_MS of
     silence; an exact 0.8 s at display would need the status to be sent on a publish-policy change.
   - The session statistics (the "dash" channel) are cumulative: a silent channel marks them stale with their age and
     keeps every value (G9).
   - The Mini shows every BAD / WARN message in full, FIRST in its scrolling part (G4, WP2 review M2); the sidebar's
     game line is the Game tile (G19); the readiness line comes from dash.readiness, asked when the situation changes
     (G10, WP2 review M1 / m3) and the profile name from the pages channel (G13). */
import type { PyTile, ReceivedSnapshot, Tone } from "../../bridge/types";

export const SILENT_MS = 3000;                // no status snapshot for longer: the page says so (heartbeat 1 s)
/* No status snapshot for longer: a reading sent as fresh is no longer shown as current (M3). The heartbeat is 1.0 s,
   checked on a 100 ms timer (a sent snapshot is at most about 1.1 s apart while the UI thread runs); 1.5 s leaves
   0.4 s for the page's delivery, so a working status never blanks a reading, and a stall longer than that does. */
export const READING_SILENT_MS = 1500;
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
/* the instantaneous readings (status_view: Tile.kind); "area" only carries a kind for the farm loop's Inside / Outside */
export const INSTANT = ["hp", "monsters", "mp", "character", "area"];

/** A tile as the page shows it: a reading Python sent as fresh becomes "—" (stale) when the status channel is silent.
    Anything else is unchanged. */
export function shownTile<T extends PyTile>(t: T, silent: boolean): T {
  if (!silent || t.kind !== "fresh" || !INSTANT.includes(t.key)) return t;
  return { ...t, value: UNKNOWN, tone: "idle", sub: SILENT_SUB, progress: null, kind: "stale" };
}

/** The readings' own silence limit (READING_SILENT_MS), shorter than the channel's (SILENT_MS, the pill and banner). */
export const isSilent = (x: ReceivedSnapshot, now: number) => now - x.recv > READING_SILENT_MS;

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

/* The order of the Mini's scrolling part (WP2 review M2): the stale banner and every message FIRST, then the 2x2 grid
   and the session strip. At the documented 460 x 300 size the scrolling part is about 158 px high, so a message placed
   after the grid and the strip (about 150 px) would start at its bottom edge: an emergency stop's reason or a held
   key's remedy would need scrolling. Same elements and classes, reordered; the owner's design may revisit the order. */
export type MiniSection = { kind: "stale" } | { kind: "note"; note: Note } | { kind: "grid" } | { kind: "session" };
export function miniSections(stale: boolean, notes: Note[]): MiniSection[] {
  return [...(stale ? [{ kind: "stale" as const }] : []), ...notes.map((note) => ({ kind: "note" as const, note })),
    { kind: "grid" }, { kind: "session" }];
}

/* ------------------------------------------------------------------------------------------ readiness (G10) */
/* The readiness line is the reply of dash.readiness (msbot/ui/dashboard_commands.py: "" when Smart Patrol may start,
   "Not ready to start: ...", or "Readiness could not be checked"), from the same report as the Start refusal. It is
   NOT asked through onboarding.state: that push feeds the setup wizard, whose first-run opening must stay as it was
   (WP2 review m3). It is asked again whenever the situation the line talks about changes (M1; event-driven, at most
   once per READINESS_GAP_MS, never polled), and a line is shown only for the situation it was asked in: after a
   change the old line is hidden until the new reply arrives, so it never contradicts the live status. */
export const READINESS_CMD = "dash.readiness";
export const READINESS_GAP_MS = 1000;
interface KeySnap { view: { capturing: boolean; kind?: string; farming: boolean }; map_identity?: { id?: string | null } | null }
/** The setup wizard's own latest verdict (its state while it is open, Settings' Open setup), when it is a full one:
    a change there (a calibration done in the wizard) also asks again. Read only: the Dashboard never asks for it. */
export interface WizardVerdict { phase: string; reportScope: string | null; error: string | null; startOk: boolean; blocking: string[] }
export function wizardVerdict(ob: WizardVerdict | null): string | null {
  if (!ob || ob.phase !== "main" || ob.reportScope !== "full" || ob.error) return null;
  return JSON.stringify([ob.startOk, ob.blocking]);
}
/** The situation a readiness line belongs to: the capture, the status kind, the map shown, farming, the wizard's
    verdict. Any change asks again and hides the old line. */
export function readinessKey(snap: KeySnap, wizard: string | null = null): string {
  return JSON.stringify([snap.view.capturing, snap.view.kind ?? "", snap.map_identity?.id ?? null, snap.view.farming, wizard]);
}
export interface ReadinessLine { key: string; line: string }
/** The line to show now: only for the current situation, never while farming (the run speaks), never empty. */
export function readinessShown(r: ReadinessLine | null, key: string, farming: boolean): string | null {
  return !r || farming || r.key !== key || !r.line.trim() ? null : r.line;
}
/** How long to wait before asking: at once, unless the last request was less than READINESS_GAP_MS ago. */
export function readinessDelay(last: number | null, now: number): number {
  return last === null ? 0 : Math.max(0, Math.min(READINESS_GAP_MS, last + READINESS_GAP_MS - now));
}

/* ------------------------------------------------------------------------------------------ session statistics (G9) */
/** The "dash" channel is silent: no push for more than SILENT_MS (it pushes every second while a map is open). */
export function dashSilence(recv: number | null, now: number): { silent: boolean; ageMs: number | null } {
  if (recv === null) return { silent: false, ageMs: null };
  const ageMs = Math.max(0, now - recv);
  return { silent: ageMs > SILENT_MS, ageMs };
}
