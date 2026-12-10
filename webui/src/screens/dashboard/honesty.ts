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
     silent for longer than READING_SILENT_MS while the window still paints (a status build that fails, a delivery
     backlog), a reading shown as fresh becomes "—" (stale) here (WP2 review M3). The page's bound is therefore 0.8 s
     at build plus READING_SILENT_MS plus one render tick; an exact 0.8 s would need a publish-policy change. This rule
     does NOT cover a block of the Qt main thread itself (the :00 / :30 class): StatusService runs on that thread, and
     Qt WebEngine most likely cannot put a new frame on screen until it runs again, whatever the page decides (not
     measured). The area bar's character dot follows the area tile's reading (shownArea, re-check R1).
   - The session statistics (the "dash" channel) are cumulative: a silent channel marks them stale with their age and
     keeps every value (G9).
   - The Mini shows every BAD / WARN message in full, FIRST in its scrolling part (G4, WP2 review M2); the sidebar's
     game line is the Game tile (G19); the readiness line comes from dash.readiness, asked when the situation changes
     (G10, WP2 review M1 / m3) and the profile name from the pages channel (G13). */
import type { Area, PyTile, ReceivedSnapshot, Tone } from "../../bridge/types";

export const SILENT_MS = 3000;                // no status snapshot for longer: the page says so (heartbeat 1 s)
/* No status snapshot for longer: a reading sent as fresh is no longer shown as current (M3). The heartbeat is 1.0 s,
   checked on a 100 ms timer (a sent snapshot is at most about 1.1 s apart while the UI thread runs); 1.5 s leaves
   0.4 s for the page's delivery, so a working status never blanks a reading, and a longer silence of the status
   while the window still paints does. (During a block of the Qt main thread the window most likely shows its last
   frame whatever the page decides; not measured.) */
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

/** The farm loop's area bar beside its tile (re-check R1): the edges always, the character's x (the dot, green inside
    / amber outside) only when the tile as shown is a fresh reading. A "— Paused / Stale" tile never has a dot. */
export function shownArea(a: Area, t: Pick<PyTile, "kind">): Area {
  return t.kind === "fresh" ? a : { ...a, x: null };
}

/* ------------------------------------------------------------------------------------------ the map line (G15) */
/* The ONE displayed map (live title check, or the start-up identity while not connected) and the selected setup.
   profile: an optional name added to the setup note when given. No production caller passes one (INV-70): the old
   pages.settings.profile is NOT the character profile but the legacy per-map setup profile (active_profile), which
   reads "unknown_map" for a recognised map without a legacy pack link. Session information shows mapSettingsText. */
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

/* ------------------------------------------------------------------------------------------ the map settings row (INV-70) */
const UNKNOWN_MAP_ID = "unknown_map";     // msbot/config.py UNKNOWN_MAP_ID: the legacy setup of a map without a pack
/** Session information's "Map settings" row: whose farm settings the bot holds, by NAME. In Smart Patrol the snapshot's
    setup is the map whose settings the window holds (msbot/ui/status_service.py _setup_for: the confirmed map; the
    legacy setup is never shown there). In the other modes it is the selected legacy setup, and its unknown-map setup
    reads "No farming setup". Never the raw id "unknown_map"; nothing known reads "—". */
export function mapSettingsText(snap: Pick<ReceivedSnapshot, "setup">): string {
  const s = snap.setup;
  if (!s) return UNKNOWN;
  if (s.unknown || s.id === UNKNOWN_MAP_ID) return "No farming setup";
  const name = typeof s.name === "string" ? s.name.trim() : "";
  return name && name !== UNKNOWN_MAP_ID ? name : UNKNOWN;
}

/** Settings' "Setup (profile)" row (INV-70, owner 2026-12-10): the legacy setup profile the window holds (the settings
    page's "profile", msbot/ui/page_data.py: the classic profile's name, its map pack id), named by mapSettingsText's
    rule: "unknown_map" reads "No farming setup", nothing reads "—", never the raw id "unknown_map". Display only. */
export function setupProfileText(profile: unknown): string {
  const name = typeof profile === "string" ? profile.trim() : "";
  return mapSettingsText({ setup: name ? { id: name, name, unknown: false } : null });
}

/* ------------------------------------------------------------------------------------------ the sidebar line (G19) */
/** The sidebar's game line: the Game tile's own value and tone (not "Connected" whenever the capture runs). */
export function gameFooter(snap: ReceivedSnapshot): { tone: Tone; text: string } {
  const g = snap.view.tiles.find((t) => t.key === "game");
  if (!g) return { tone: "idle", text: snap.view.capturing ? "Game: Connecting" : "Game: Not connected" };
  return { tone: g.tone, text: `Game: ${g.value}` };
}

/* ------------------------------------------------------------------------------------------ the Mini's messages (G4) */
/* The tiles the Mini shows itself with their state (production Mini, owner specification 2026-12-09: the game connection
   in its top row, HP as its bar). A problem of any OTHER tile (the map check, monsters, the character, the area) is one
   of the Mini's messages, in full: the Mini no longer has a grid that shows those. */
export const MINI_GRID = ["game", "hp"];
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
  return [...notes, ...tileNotes(s.tiles, MINI_GRID)];
}

/* The tiles the Desktop / Compact Dashboard shows itself (review m3, 2026-12-09): the game connection (Session
   information), the character (its badge), HP (its bar) and the map check (Current map). The problems of the OTHER
   tiles (the Smart Patrol area: "Cosmic client only", "No map geometry", the farm loop's edges; Monsters) are listed in
   Session information, chosen and worded by the same rule as the Mini's (tileNotes). The status detail is not repeated
   there: the Desktop shows it in the Activity row. */
export const DESKTOP_TILES = ["game", "character", "hp", "map"];

/** The problems (WARN / BAD) of the tiles a view does not show itself, as ONE message in the tiles' order, in full.
    Python's tone decides: a reading that is only paused, stale or unavailable is IDLE (status_view._not_shown), so it
    is not a problem here; its state is the headline's ("Paused — MapleStory is not in focus"). */
export function tileNotes(tiles: NoteTile[], shown: string[]): Note[] {
  const warnings = tiles.filter((t) => (t.tone === "warn" || t.tone === "bad") && !shown.includes(t.key));
  return warnings.length ? [{ tone: "warn", text: warnings.map((t) => `${t.title}: ${t.value}`).join(" · ") }] : [];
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
   change the old line is hidden until the new reply arrives, so it never contradicts the live status.
   It answers the Smart Patrol Start only (FarmPanel._start_smart_patrol is its one user), so it is asked and shown only
   in that mode, never while farming (re-check N5). A refused or unanswered request is asked again ONCE after
   READINESS_GAP_MS (re-check R2). The request logic is ReadinessAsker below; the hook (use-readiness.ts) only wires
   it to React, the bridge and the timers. */
export const READINESS_CMD = "dash.readiness";
export const READINESS_GAP_MS = 1000;
export const READINESS_MODES = ["smart_patrol"];          // the mode whose Start is refused by readiness
interface KeySnap { mode: string; view: { capturing: boolean; kind?: string; farming: boolean }; map_identity?: { id?: string | null } | null }
/** Whether the line is asked and shown now: the Smart Patrol (input) mode, not farming. */
export function readinessAllowed(snap: KeySnap): boolean {
  return !snap.view.farming && READINESS_MODES.includes(snap.mode);
}
/** The setup wizard's own latest verdict (its state while it is open, Settings' Open setup), when it is a full one:
    a change there (a calibration done in the wizard) also asks again. Read only: the Dashboard never asks for it. */
export interface WizardVerdict { phase: string; reportScope: string | null; error: string | null; startOk: boolean; blocking: string[] }
export function wizardVerdict(ob: WizardVerdict | null): string | null {
  if (!ob || ob.phase !== "main" || ob.reportScope !== "full" || ob.error) return null;
  return JSON.stringify([ob.startOk, ob.blocking]);
}
/** Review R-m4: the account part of the situation - the app phase ("app" channel) and the signed-in account's state,
    role and entitlement ("account" channel; the game input check reads the signed-in account), so a sign-in, a
    sign-out or a role change asks again. The trial clock and the other per-second fields are not part of it. A payload
    that is missing or not understood reads as nulls (never as a known account). */
export function accountSituation(phase: unknown, account: unknown): string {
  const a = account && typeof account === "object" && !Array.isArray(account)
    ? account as { state?: unknown; role?: unknown; entitled?: unknown } : null;
  const text = (x: unknown) => (typeof x === "string" ? x : null);
  return JSON.stringify([text(phase), a ? text(a.state) : null, a ? text(a.role) : null, a ? a.entitled === true : null]);
}
/** The situation a readiness line belongs to: the capture, the status kind, the map shown, farming, the mode, the
    wizard's verdict, the Farming switches (extra) and the account (accountSituation). Any change asks again and hides
    the old line. */
export function readinessKey(snap: KeySnap, wizard: string | null = null, extra: string | null = null,
                             account: string | null = null): string {
  return JSON.stringify([snap.view.capturing, snap.view.kind ?? "", snap.map_identity?.id ?? null, snap.view.farming,
    snap.mode, wizard, extra, account]);
}
/** W1 C.4: one Smart Patrol capability's readiness row, as the app's report has it (readiness._caps). */
export interface CapReadiness { status: string; reason: string }
/** A reply's line for the situation `key`; W1: with the Setup step of the first Start blocker that has one (fix;
    review R-m2) and the capability rows (caps), only when the app sent them. */
export interface ReadinessLine { key: string; line: string; fix?: string; caps?: Record<string, CapReadiness> }
/** W1 R-8 / C.4: dash.readiness replies JSON {line, fix, caps} (msbot/ui/dashboard_commands.py readiness_reply); a
    plain string (the app's "Readiness could not be checked", an older app) is the line alone. Fails closed: a field of
    the wrong type is dropped, never guessed. */
export function readinessReply(detail: string): Omit<ReadinessLine, "key"> {
  let v: unknown = null;
  if (detail.trimStart().startsWith("{")) { try { v = JSON.parse(detail); } catch { v = null; } }
  if (!v || typeof v !== "object" || typeof (v as { line?: unknown }).line !== "string") return { line: detail };
  const o = v as { line: string; fix?: unknown; caps?: unknown };
  const out: Omit<ReadinessLine, "key"> = { line: o.line };
  if (typeof o.fix === "string" && o.fix) out.fix = o.fix;
  if (o.caps && typeof o.caps === "object" && !Array.isArray(o.caps)) {
    const caps: Record<string, CapReadiness> = {};
    for (const [k, c] of Object.entries(o.caps as Record<string, unknown>)) {
      const r = c as { status?: unknown; reason?: unknown } | null;
      if (r && typeof r.status === "string" && typeof r.reason === "string") caps[k] = { status: r.status, reason: r.reason };
    }
    if (Object.keys(caps).length) out.caps = caps;
  }
  return out;
}
/** The line to show now: only for the current situation, only when allowed (readinessAllowed), never empty. */
export function readinessShown(r: ReadinessLine | null, key: string, allowed: boolean): string | null {
  return !r || !allowed || r.key !== key || !r.line.trim() ? null : r.line;
}
/** How long to wait before asking: at once, unless the last request was less than READINESS_GAP_MS ago. */
export function readinessDelay(last: number | null, now: number): number {
  return last === null ? 0 : Math.max(0, Math.min(READINESS_GAP_MS, last + READINESS_GAP_MS - now));
}

/** What the asker needs from outside: the request, the timers, the clock and where a reply's line goes. */
export interface AskerIO {
  send: () => Promise<{ ok: boolean; detail: string }>;
  set: (f: () => void, ms: number) => unknown;
  clear: (t: unknown) => void;
  now: () => number;
  show: (r: ReadinessLine) => void;
  /** optional: whether the latest request for `key` was answered (ok) or refused / unanswered; with show, it tells
      "ready" ("" answered) apart from "not checked" ("" refused) for the Session Information card */
  verdict?: (v: ReadinessVerdict) => void;
}
export interface ReadinessVerdict { key: string; ok: boolean }

/** The readiness requests of one mounted Dashboard (pure: everything outside comes through AskerIO; re-check R4).
    - update(key, allowed): the situation is new (or the Dashboard mounted). A pending request is dropped; when
      allowed, one request for `key` is sent after readinessDelay (at most one per READINESS_GAP_MS).
    - A reply is kept only for the latest request AND the current situation, with the key it was asked for.
    - A refused or unanswered reply ("" shown) is asked again ONCE after READINESS_GAP_MS, still for the same situation
      and only while allowed; the retry's own failure is final until the situation changes (R2).
    - stop(): the Dashboard unmounted, or the situation is about to change: nothing pending, late replies dropped. */
export class ReadinessAsker {
  private key: string | null = null;
  private allowed = false;
  private last: number | null = null;          // when the latest request was sent
  private seq = 0;                              // its number
  private timer: unknown = null;
  private readonly io: AskerIO;
  constructor(io: AskerIO) { this.io = io; }       // (no parameter property: the node tests strip types only)

  update(key: string, allowed: boolean) {
    this.cancel();
    this.key = key; this.allowed = allowed;
    if (allowed) this.schedule(key, readinessDelay(this.last, this.io.now()), true);
  }

  stop() { this.cancel(); this.key = null; this.allowed = false; }

  private cancel() {
    if (this.timer !== null) { this.io.clear(this.timer); this.timer = null; }
  }

  private schedule(key: string, delay: number, retry: boolean) {
    this.timer = this.io.set(() => { this.timer = null; this.ask(key, retry); }, delay);
  }

  private ask(key: string, retry: boolean) {
    this.last = this.io.now();
    const id = ++this.seq;
    void this.io.send().then((r) => {
      if (id !== this.seq || key !== this.key || !this.allowed) return;     // an older request or another situation
      this.io.show({ key, ...(r.ok ? readinessReply(r.detail) : { line: "" }) });   // refused / no reply: nothing shown
      this.io.verdict?.({ key, ok: r.ok });
      if (!r.ok && retry && this.timer === null) this.schedule(key, READINESS_GAP_MS, false);
    });
  }
}

/* The Session Information card's readiness row (production Dashboard): one state, from the same request and the same
   line rule as above. Nothing is shown as ready unless the app answered "" for the current situation.
   - running: a run is active (readiness answers a Start; never asked while farming);
   - other_mode: not the Smart Patrol mode (readiness answers that mode's Start only);
   - checking: no answer yet for the current situation;
   - not_checked: refused, unanswered, or the app's own "Readiness could not be checked";
   - ready / not_ready (the app's "Not ready to start: ..." line, in full). */
export const READINESS_NOT_CHECKED = "Readiness could not be checked";
export type ReadinessState = "running" | "other_mode" | "checking" | "not_checked" | "ready" | "not_ready";
export function readinessStatus(farming: boolean, allowed: boolean, key: string, got: ReadinessLine | null,
                                verdict: ReadinessVerdict | null): { state: ReadinessState; line: string | null } {
  if (farming) return { state: "running", line: null };
  if (!allowed) return { state: "other_mode", line: null };
  if (!verdict || verdict.key !== key) return { state: "checking", line: null };
  if (!verdict.ok || !got || got.key !== key) return { state: "not_checked", line: null };
  const line = got.line.trim();
  if (!line) return { state: "ready", line: null };
  if (line === READINESS_NOT_CHECKED) return { state: "not_checked", line: null };
  return { state: "not_ready", line };
}
/** W1: what goes with the row's state - the Setup step of the first blocker that has one (R-8, R-m2; only for
    not_ready) and the capability rows (C.4; only for an answered verdict of the current situation, ready or
    not_ready). */
export function readinessExtras(state: ReadinessState, key: string, got: ReadinessLine | null):
  { fix: string | null; caps: Record<string, CapReadiness> | null } {
  if (!got || got.key !== key || (state !== "ready" && state !== "not_ready")) return { fix: null, caps: null };
  return { fix: state === "not_ready" ? got.fix ?? null : null, caps: got.caps ?? null };
}
/* The status headline beside readiness (INV-55 m-1 / R-m3; owner decision 2026-12-10). Connected and idle, the app's
   headline is "Ready" (status_view kind "ready"). When the readiness answer for the CURRENT situation has a blocker
   (state not_ready: the app's own "Not ready to start: ..." line), the Desktop and the Mini say NOT_READY_HEADLINE
   instead. The sub-line "Connected to the game. Press Start to farm." (tone info) would contradict it, so it is dropped:
   the Desktop's readiness row and banner name the blockers. The not-in-front advice (tone warn) is kept. Nothing else
   changes: no tone, no other kind (not connected, the app's own Start connects first and checks again on the live
   picture, so "Connected" would be false), no other readiness state (checking / not checked are never shown as a
   verdict). Presentation only: the readiness logic, Start and every permission are unchanged. */
export const NOT_READY_HEADLINE = "Connected – Not ready to start";
export function readinessHeadline<T extends { kind: string; tone: Tone; title: string; detail: string }>(
  s: T, state: ReadinessState): T {
  if (s.kind !== "ready" || state !== "not_ready") return s;
  return { ...s, title: NOT_READY_HEADLINE, detail: s.tone === "warn" ? s.detail : "" };
}

/* ------------------------------------------------------------------------------------------ session statistics (G9) */
/** The "dash" channel is silent: no push for more than SILENT_MS (it pushes every second while a map is open). */
export function dashSilence(recv: number | null, now: number): { silent: boolean; ageMs: number | null } {
  if (recv === null) return { silent: false, ageMs: null };
  const ageMs = Math.max(0, now - recv);
  return { silent: ageMs > SILENT_MS, ageMs };
}
