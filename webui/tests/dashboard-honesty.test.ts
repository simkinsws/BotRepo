/* Dashboard display honesty (WP2, owner-approved 2026-12-09; G15): the page-side rules of what the Dashboard and the
   Mini Dashboard may show as current (webui/src/screens/dashboard/honesty.ts). Pure: no React, no bridge.
   Run: npm test. */
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { INSTANT, MINI_GRID, READINESS_CMD, READINESS_GAP_MS, READINESS_MODES, READING_SILENT_MS, ReadinessAsker,
  SILENT_MS, SILENT_SUB, UNKNOWN, accountSituation, dashSilence, freshness, gameFooter, mapSettingsText, mapText, setupProfileText, miniNotes, miniSections, readinessAllowed,
  NOT_READY_HEADLINE, readinessDelay, readinessExtras, readinessHeadline, readinessKey, readinessReply, readinessShown,
  readinessStatus, readings, shownArea,
  shownTile, updatedText, wizardVerdict, type ReadinessLine } from "../src/screens/dashboard/honesty.ts";
import { miniCells, normalizeDash, statsView, withState, type DashState } from "../src/screens/dashboard/stats.ts";
import type { PyTile, ReceivedSnapshot } from "../src/bridge/types.ts";

const NOW = 1_000_000;
const tile = (key: string, value: string, o: Partial<PyTile> = {}): PyTile =>
  ({ key, title: key[0].toUpperCase() + key.slice(1), value, tone: "ok", sub: "", progress: null, ...o });
const TILES: PyTile[] = [
  tile("game", "Connected", { sub: "800 x 600" }), tile("character", "Found"),
  tile("monsters", "3 nearby", { tone: "info", kind: "fresh" }), tile("hp", "80%", { progress: 0.8, kind: "fresh", sub: "Stops below 30%" }),
  tile("map", "Not checked", { tone: "idle" }), tile("area", "Edges not set", { tone: "warn" }),
];
function snap(o: Partial<ReceivedSnapshot> = {}, view: Partial<ReceivedSnapshot["view"]> = {}): ReceivedSnapshot {
  return {
    schema: 1, seq: 7, wall_ms: NOW - 50, changed: true, age_ms: 120, freshness: "live", map: "Map: The Forest",
    mode: "smart_patrol", watching: false, overlay: false, geometry: false, lab: false, change_map: true,
    area: { left: null, right: null, x: null }, map_preview: { id: null, label: null, basis: null, reason: "" }, log: [],
    recv: NOW - 200, ...o,
    view: { headline: "Ready", tone: "info", detail: "Connected to the game. Press Start to farm.", farming: false,
            capturing: true, tiles: TILES, stats: [], advanced: [], estop: "", kind: "ready",
            mp: tile("mp", "60%", { tone: "info", progress: 0.6, kind: "fresh" }), ...view },
  };
}

/* ---------------------------------------------------------------- G20: "Updated <age>" in place of a green "Live" */
test("freshness: live reads 'Updated <age>' (engine result age + time since received); stale / silent unchanged", () => {
  assert.deepEqual(freshness(snap(), NOW), { kind: "live", text: null, label: "Updated <1 s ago" });   // 120 + 200 ms
  assert.equal(freshness(snap({ age_ms: 1500, recv: NOW - 900 }), NOW)!.label, "Updated 2 s ago");
  assert.equal(freshness(snap({ age_ms: null }), NOW)!.label, "Updated <1 s ago");
  const stale = freshness(snap({ freshness: "stale", age_ms: 2400 }), NOW)!;
  assert.equal(stale.kind, "stale"); assert.equal(stale.label, undefined);
  assert.match(stale.text!, /not updating for 2 s/);
  const silent = freshness(snap({ recv: NOW - SILENT_MS - 1 }), NOW)!;
  assert.equal(silent.kind, "silent"); assert.match(silent.text!, /No update from the bot for 3 s/);
  assert.equal(freshness(snap({ recv: NOW - SILENT_MS }), NOW)!.kind, "live");                // exactly 3 s: not yet
  assert.deepEqual(freshness(snap({ freshness: "not_connected", age_ms: null }), NOW), { kind: "not_connected", text: null });
  assert.equal(freshness(null, NOW), null);
  for (const f of [freshness(snap(), NOW)!, freshness(snap({ age_ms: 9000 }), NOW)!]) {
    assert.doesNotMatch(f.label ?? "", /live/i);                                             // the word "Live" is gone
  }
});

test("updatedText: whole seconds rounded down, never negative", () => {
  assert.equal(updatedText(0), "Updated <1 s ago"); assert.equal(updatedText(999), "Updated <1 s ago");
  assert.equal(updatedText(1000), "Updated 1 s ago"); assert.equal(updatedText(9999), "Updated 9 s ago");
  assert.equal(updatedText(10000), "Updated ≥10 s ago"); assert.equal(updatedText(-5), "Updated <1 s ago");
  assert.equal(updatedText(NaN), "Updated <1 s ago");
});

/* ---------------------------------------------------------------- G1 / G2: the readings when the status is silent */
test("readings: Python's per-reading state is kept; a silent status channel makes a fresh reading '—' (stale)", () => {
  const r = readings(snap(), NOW);
  assert.equal(r.tiles.length, 6);                                                          // the six tiles stay six
  assert.deepEqual(r.tiles.map((t) => t.key), ["game", "character", "monsters", "hp", "map", "area"]);
  assert.equal(r.tiles.find((t) => t.key === "hp")!.value, "80%");
  assert.equal(r.mp!.value, "60%");
  const s = readings(snap({ recv: NOW - READING_SILENT_MS - 1 }), NOW);
  for (const t of [s.tiles.find((t) => t.key === "hp")!, s.tiles.find((t) => t.key === "monsters")!, s.mp!]) {
    assert.deepEqual([t.value, t.kind, t.progress, t.sub, t.tone], [UNKNOWN, "stale", null, SILENT_SUB, "idle"], t.key);
  }
  assert.equal(s.tiles.find((t) => t.key === "game")!.value, "Connected");                  // not a reading: unchanged
  assert.equal(s.tiles.find((t) => t.key === "area")!.value, "Edges not set");
  assert.equal(readings(snap({}, { mp: undefined }), NOW).mp, null);                       // an older app: no MP reading
  // DELIBERATE CHANGE (WP2 review m4): Character and the farm loop's area are readings too (was hp / monsters / mp)
  assert.deepEqual(INSTANT, ["hp", "monsters", "mp", "character", "area"]);
});

/* WP2 review M3: the readings' own silence limit, tied to the status heartbeat (1 s), shorter than the channel's 3 s */
test("readings: a reading sent as fresh is not shown as current through a status stall longer than 1.5 s", () => {
  assert.equal(READING_SILENT_MS, 1500); assert.ok(READING_SILENT_MS < SILENT_MS); assert.ok(READING_SILENT_MS > 1100);
  const hp = (recvAgo: number) => readings(snap({ recv: NOW - recvAgo }), NOW).tiles.find((t) => t.key === "hp")!;
  assert.equal(hp(1000).value, "80%");                                     // one heartbeat: current
  assert.equal(hp(READING_SILENT_MS).value, "80%");                        // exactly 1.5 s: not yet
  assert.equal(hp(READING_SILENT_MS + 1).value, UNKNOWN);                  // a 1.5 s stall: no longer current
  // a 2.4 s silence of the status while the window still paints (a failing build, a delivery backlog). Not the :00 / :30
  // block of the Qt main thread itself: then the window most likely shows its last frame whatever the page decides
  // (unmeasured; re-check R3)
  assert.equal(hp(2400).kind, "stale");
  assert.equal(freshness(snap({ recv: NOW - 2400 }), NOW)!.kind, "live");  // the pill keeps its own 3 s rule
});

test("shownTile: only a FRESH reading is silenced; paused / stale / unavailable keep their own reason", () => {
  const paused = tile("hp", UNKNOWN, { kind: "paused", sub: "Paused — MapleStory is not in focus", tone: "idle" });
  assert.equal(shownTile(paused, true), paused);
  const why = tile("mp", UNKNOWN, { kind: "unavailable", sub: "MP bar not calibrated", tone: "idle" });
  assert.equal(shownTile(why, true), why);
  const fresh = tile("hp", "80%", { kind: "fresh", progress: 0.8 });
  assert.equal(shownTile(fresh, false), fresh);
  // DELIBERATE CHANGE (WP2 review m4): a fresh Character reading is silenced too (this pinned "Found" as not a reading)
  assert.equal(shownTile(tile("character", "Found", { kind: "fresh" }), true).value, UNKNOWN);
  assert.equal(shownTile(tile("area", "Inside", { kind: "fresh" }), true).value, UNKNOWN);
  const geometry = tile("area", "Map geometry: ready");                                     // Smart Patrol: no kind
  assert.equal(shownTile(geometry, true), geometry);
  assert.equal(shownTile(tile("game", "Connected", { kind: "fresh" }), true).value, "Connected");   // not a reading
});

/* re-check R1: the farm loop's area bar never puts a green "inside" dot beside a "— Paused / Stale" tile */
test("shownArea: the character's dot only with a fresh area reading; the edges always", () => {
  const a = { left: 40, right: 80, x: 52 };
  assert.deepEqual(shownArea(a, { kind: "fresh" }), a);
  for (const kind of ["paused", "stale", "unavailable", "", undefined] as const) {
    assert.deepEqual(shownArea(a, { kind }), { left: 40, right: 80, x: null }, String(kind));
  }
  // through the page's own rule: a fresh tile silenced by a silent status channel loses its dot too
  const area = tile("area", "Inside", { kind: "fresh" });
  const shown = readings(snap({ recv: NOW - READING_SILENT_MS - 1 }, { tiles: [area] }), NOW).tiles[0];
  assert.equal(shownArea(a, shown).x, null);
  assert.equal(shownArea(a, readings(snap({}, { tiles: [area] }), NOW).tiles[0]).x, 52);
  assert.deepEqual(a, { left: 40, right: 80, x: 52 });                    // the snapshot's own value is not changed
  // the view model (not loadable in node: lucide-react, "@/") gives the bar the tile as shown, not the raw snapshot
  const model = readFileSync(new URL("../src/screens/dashboard-model.ts", import.meta.url), "utf8");
  assert.match(model, /shownArea\(x\.area, t\)/);
  assert.doesNotMatch(model, /\? x\.area :/);
});

/* WP2 review m2: the four states are distinct where only a title and a value fit (the Mini's grid, the MP row / cell) */
test("withState: the state word beside the title, only for a value that is not shown", () => {
  assert.equal(withState("HP", "stale", UNKNOWN), "HP · Stale");
  assert.equal(withState("Monsters", "paused", UNKNOWN), "Monsters · Paused");
  assert.equal(withState("HP", "unavailable", UNKNOWN), "HP · Unavailable");
  assert.equal(withState("HP", "fresh", "80%"), "HP");
  assert.equal(withState("HP", "unavailable", "Waiting"), "HP");                           // its value says it already
  assert.equal(withState("Game", undefined, UNKNOWN), "Game");
  const words = ["stale", "paused", "unavailable"].map((k) => withState("HP", k, UNKNOWN));
  assert.equal(new Set([...words, withState("HP", "fresh", "80%")]).size, 4);              // four distinct states
});

/* ---------------------------------------------------------------- G13 / G15: the map line */
test("mapText: the one displayed map, the setup note, the start-up basis and the profile name", () => {
  assert.deepEqual(mapText(snap()), { mapName: "The Forest", setupNote: null, mapShort: "The Forest" });
  const ident = { client: "cosmic", id: "100040000", label: "The Forest South of Ellinia (FSoE)", status: "OK", reason: "",
                  geometry: null, basis: "live" as const, live: true };
  const s = snap({ map_identity: ident, setup: { id: "100040000", name: "The Forest South of Ellinia", unknown: false } });
  assert.deepEqual(mapText(s), { mapName: ident.label, setupNote: null, mapShort: "The Forest South of Ellinia" });
  assert.equal(mapText(s, "Hunter").setupNote, "Profile: Hunter");
  assert.equal(mapText(s, "  ").setupNote, null);
  assert.equal(mapText(s, null).setupNote, null);
  const start = snap({ map_identity: { ...ident, basis: "startup", live: false } });
  assert.equal(mapText(start, "Hunter").setupNote, "recognised at start (not live) · Profile: Hunter");
  const other = snap({ map_identity: ident, setup: { id: "x", name: "HHG", unknown: false },
                       settings_map: { id: "104040000", label: "Henesys Hunting Ground I" } });
  assert.equal(mapText(other).setupNote, "Bot set up for Henesys Hunting Ground I - Change map to use this map");
  assert.equal(mapText(snap({ map_identity: { ...ident, id: null, label: null, live: true } })).mapName,
    "Map not recognised right now");
  assert.equal(mapText(snap({ map_identity: { ...ident, id: null, label: null, live: false } })).mapName,
    "Not connected - map not checked yet");
  assert.equal(mapText(snap({ map_identity: ident, setup: { id: "1", name: "X", unknown: true } })).setupNote,
    "No farming setup for this map - Practice only");
});

/* INV-70: Session information showed "Profile: unknown_map" (the legacy per-map setup profile) for a recognised map
   without a legacy pack link (HHG II, 104040001). The row is "Map settings": the confirmed map's settings name. */
test("mapSettingsText: the map whose settings the bot holds, by name; never the raw id 'unknown_map'", () => {
  const hhg2 = { id: "104040001", name: "Henesys Hunting Ground II", unknown: false };     // _setup_for in Smart Patrol
  assert.equal(mapSettingsText(snap({ setup: hhg2 })), "Henesys Hunting Ground II");
  assert.equal(mapSettingsText(snap({ setup: { ...hhg2, name: "  Henesys Hunting Ground II " } })), "Henesys Hunting Ground II");
  assert.equal(mapSettingsText(snap({ setup: null })), UNKNOWN);                           // no map settings held
  assert.equal(mapSettingsText(snap()), UNKNOWN);
  // the other modes: the selected legacy setup; its unknown-map setup is said in words
  assert.equal(mapSettingsText(snap({ mode: "movement_only", setup: { id: "unknown_map", name: "Unknown map", unknown: true } })),
    "No farming setup");
  assert.equal(mapSettingsText(snap({ setup: { id: "unknown_map", name: "unknown_map", unknown: false } })), "No farming setup");
  assert.equal(mapSettingsText(snap({ setup: { id: "x", name: "unknown_map", unknown: false } })), UNKNOWN);
  assert.equal(mapSettingsText(snap({ setup: { id: "x", name: "  ", unknown: false } })), UNKNOWN);
  for (const s of [hhg2, null, { id: "unknown_map", name: "unknown_map", unknown: true }])
    assert.doesNotMatch(mapSettingsText(snap({ setup: s })), /unknown_map/);
  // the Dashboard row uses it, labelled honestly; the legacy setup profile is no longer read there
  const page = readFileSync(new URL("../src/screens/dashboard.tsx", import.meta.url), "utf8");
  assert.match(page, /<Row label="Map settings" value=\{mapSettingsText\(snap\)\} \/>/);
  assert.doesNotMatch(page, /label="Profile"|settings\?\.profile/);
});

/* ---------------------------------------------------------------- G19: the sidebar's game line */
test("gameFooter: the Game tile's value and tone, not 'Connected' whenever the capture runs", () => {
  assert.deepEqual(gameFooter(snap()), { tone: "ok", text: "Game: Connected" });
  const notFound = snap({}, { tiles: [tile("game", "Not found", { tone: "bad" }), ...TILES.slice(1)], capturing: true });
  assert.deepEqual(gameFooter(notFound), { tone: "bad", text: "Game: Not found" });
  const away = snap({}, { tiles: [tile("game", "Not in front", { tone: "warn" })] });
  assert.deepEqual(gameFooter(away), { tone: "warn", text: "Game: Not in front" });
  assert.deepEqual(gameFooter(snap({}, { tiles: [], capturing: true })), { tone: "idle", text: "Game: Connecting" });
  assert.deepEqual(gameFooter(snap({}, { tiles: [], capturing: false })), { tone: "idle", text: "Game: Not connected" });
});

/* ---------------------------------------------------------------- G4 / G21: the Mini's messages */
const AWAY = "All keys are released. The bot resumes by itself when MapleStory is in front again.";
const KEY = "Stopped by user. The key right may still be held down in the game: press and release it once. "
  + "If the character still moves, press and release each movement key and the jump key once.";
test("miniNotes: the BAD / WARN detail in full (never clamped), then the problems the grid does not show", () => {
  const ok = { tone: "ok" as const, detail: "Searching", tiles: TILES.slice(0, 5) };
  assert.deepEqual(miniNotes(ok, false), []);
  const paused = { tone: "warn" as const, detail: AWAY, tiles: TILES };
  assert.deepEqual(miniNotes(paused, false), [{ tone: "warn", text: AWAY }, { tone: "warn", text: "Area: Edges not set" }]);
  const pending = { tone: "bad" as const, detail: KEY, tiles: TILES.slice(0, 5) };
  const n = miniNotes(pending, false);
  assert.equal(n.length, 1); assert.equal(n[0].tone, "bad");
  assert.equal(n[0].text, KEY);                                                              // the whole text, unshortened
  const estop = { tone: "bad" as const, detail: "F12 - reset it on the Farming page to continue", tiles: TILES };
  assert.deepEqual(miniNotes(estop, true).map((x) => x.tone), ["bad", "warn"]);
  const latchedWithoutTone = { tone: "info" as const, detail: "F12", tiles: [] };
  assert.deepEqual(miniNotes(latchedWithoutTone, true), [{ tone: "bad", text: "F12" }]);   // an e-stop is always BAD
  const grid = TILES.map((t) => (MINI_GRID.includes(t.key) ? { ...t, tone: "bad" as const } : t));
  assert.deepEqual(miniNotes({ tone: "info", detail: "x", tiles: grid }, false),
    [{ tone: "warn", text: "Area: Edges not set" }]);                                        // the grid already shows those
  assert.deepEqual(miniNotes({ tone: "warn", detail: "  ", tiles: [] }, false), []);
});

/* WP2 review M2: safety content first in the Mini's scrolling part (about 158 px high at 460 x 300) */
test("miniSections: the stale banner and every message come before the grid and the session strip", () => {
  const stop = { tone: "bad" as const, text: KEY }; const warn = { tone: "warn" as const, text: "Area: Edges not set" };
  assert.deepEqual(miniSections(true, [stop, warn]).map((x) => x.kind), ["stale", "note", "note", "grid", "session"]);
  assert.deepEqual(miniSections(false, [stop]), [{ kind: "note", note: stop }, { kind: "grid" }, { kind: "session" }]);
  assert.deepEqual(miniSections(false, []).map((x) => x.kind), ["grid", "session"]);
  // the e-stop / pending-key note is the first thing in the scrolling part, in full
  const s = miniSections(false, miniNotes({ tone: "bad", detail: KEY, tiles: TILES }, true));
  assert.equal(s[0].kind, "note"); assert.equal(s[0].kind === "note" && s[0].note.text, KEY);
  // the Mini renders exactly this order (mini.tsx maps miniSections; no other element in the scrolling part). Production
  // Mini (owner specification 2026-12-09): the scrolling part is .mini-dashboard__scroll, the grid is the vitals column,
  // the stale banner and the notes are full-width alert banners; Start / Stop / Emergency stop are below it, outside
  const mini = readFileSync(new URL("../src/screens/mini.tsx", import.meta.url), "utf8");
  const scroll = mini.slice(mini.indexOf('<div className="mini-dashboard__scroll">'), mini.indexOf('<div className="mini-dashboard__controls"'));
  assert.match(scroll, /^<div className="mini-dashboard__scroll">\s*\{miniSections\(!!stale, notes\)\.map\(/);
  assert.equal((scroll.match(/<MiniVitals |<MiniSession |<AlertBanner key="stale" /g) ?? []).length, 3);   // each once, inside the map
  assert.equal((scroll.match(/<AlertBanner /g) ?? []).length, 3);                    // the stale banner + the two note tones
  // Start / Stop and the one Emergency stop (or Reset) in the row after it, which never scrolls
  const controls = mini.slice(mini.indexOf('<div className="mini-dashboard__controls"'));
  assert.match(controls, /<StartStop small \/>\s*\{latched \? <ResetEstopButton small [^}]*\/> : <EstopButton small label="Emergency stop \(F12\)" \/>\}/);
  const css = readFileSync(new URL("../src/screens/dashboard/dashboard.css", import.meta.url), "utf8");
  assert.match(css, /\.mini-dashboard__scroll \{[^}]*overflow-y: auto;/);
  assert.match(css, /\.mini-dashboard__controls \{[^}]*flex: none;/);
});

/* ---------------------------------------------------------------- G10: readiness (WP2 review M1 / m1 / m3) */
test("readiness: a line is shown only for the situation it was asked in - never a stale verdict after a change", () => {
  const k0 = readinessKey(snap());
  // the reviewer's scenario: asked while not connected, then Connect on the same Dashboard
  const asked = { key: readinessKey(snap({}, { capturing: false, kind: "idle" })),
                  line: "Not ready to start: Game connection — Not connected to the game" };
  assert.notEqual(asked.key, k0);
  assert.equal(readinessShown(asked, k0, true), null);                     // the old verdict is hidden at once
  assert.equal(readinessShown({ ...asked, key: k0 }, k0, true), asked.line);    // the new reply is shown
  // every situation the line talks about changes the key
  const changed = [snap({}, { capturing: false }), snap({}, { kind: "running" }), snap({}, { farming: true }),
    snap({ map_identity: { client: "cosmic", id: "100040000", label: "FSoE", status: "OK", reason: "", geometry: null,
                           basis: "live", live: true } }), snap({ mode: "attack" })];
  for (const c of changed) assert.notEqual(readinessKey(c), k0);
  assert.notEqual(readinessKey(snap(), "[true,[]]"), k0);                  // the wizard's own verdict changed
  assert.equal(readinessKey(snap({ age_ms: 999, recv: 1 })), k0);         // nothing else asks again
  // not allowed (farming, a FarmLoop mode): hidden; "" (ready) and no reply: nothing
  assert.equal(readinessShown({ ...asked, key: k0 }, k0, false), null);
  assert.equal(readinessShown({ key: k0, line: "" }, k0, true), null);
  assert.equal(readinessShown(null, k0, true), null);
});

/* re-check N5: the line answers the Smart Patrol Start only (FarmPanel._start_smart_patrol is its one user) */
test("readiness: asked and shown only in the Smart Patrol mode, never while farming", () => {
  assert.deepEqual(READINESS_MODES, ["smart_patrol"]);
  assert.equal(readinessAllowed(snap()), true);
  assert.equal(readinessAllowed(snap({}, { farming: true })), false);
  // the FarmLoop lab modes and the internal no-key Smart Patrol run: their Start never asks readiness
  for (const mode of ["dry_run", "movement_only", "attack", "smart_patrol_dry", ""]) {
    assert.equal(readinessAllowed(snap({ mode })), false, mode);
  }
  const k = readinessKey(snap({ mode: "attack" }));
  assert.equal(readinessShown({ key: k, line: "Not ready to start: Keys — not set" }, k, readinessAllowed(snap({ mode: "attack" }))), null);
});

test("readiness: event-driven, at most once a second, never polled", () => {
  assert.equal(readinessDelay(null, NOW), 0);                              // first request: at once
  assert.equal(readinessDelay(NOW - 5000, NOW), 0);
  assert.equal(readinessDelay(NOW - 300, NOW), READINESS_GAP_MS - 300);    // a burst of changes: one request
  assert.equal(readinessDelay(NOW + 9999, NOW), READINESS_GAP_MS);         // a clock step back: bounded
  assert.equal(READINESS_GAP_MS, 1000);
});

/* re-check R4 / R2: the hook's behaviour, exercised on ReadinessAsker (the hook only wires it to React, the bridge and
   the page's timers): a fake clock and timers, and requests answered by the test */
type Answer = { ok: boolean; detail: string };
function askerRig() {
  let now = 0, nextId = 1;
  const timers: { id: number; at: number; f: () => void }[] = [];
  const sent: { at: number; answer: (r: Answer) => Promise<void> }[] = [];
  const shown: ReadinessLine[] = [];
  const settle = () => new Promise<void>((r) => setImmediate(r));
  const asker = new ReadinessAsker({
    send: () => new Promise<Answer>((resolve) => {
      sent.push({ at: now, answer: async (r) => { resolve(r); await settle(); } });
    }),
    set: (f, ms) => { const id = nextId++; timers.push({ id, at: now + ms, f }); return id; },
    clear: (id) => { const i = timers.findIndex((x) => x.id === id); if (i >= 0) timers.splice(i, 1); },
    now: () => now,
    show: (r) => { shown.push(r); },
  });
  const advance = (ms: number) => {
    const end = now + ms;
    for (;;) {
      timers.sort((a, b) => a.at - b.at);
      const next = timers[0];
      if (!next || next.at > end) break;
      timers.shift(); now = next.at; next.f();
    }
    now = end;
  };
  return { asker, timers, sent, shown, advance, at: () => now };
}
const READY: Answer = { ok: true, detail: "" };
const NOT_READY: Answer = { ok: true, detail: "Not ready to start: Keys — not set" };
const REFUSED: Answer = { ok: false, detail: "refused: answer the open question first" };
const NO_REPLY: Answer = { ok: false, detail: "no reply from the app" };

test("ReadinessAsker: a reply is kept with the situation it was asked in, and only for the latest request", async () => {
  const r = askerRig();
  r.asker.update("A", true); r.advance(0);
  assert.equal(r.sent.length, 1);                                          // asked at once on mount
  r.advance(200); r.asker.update("B", true);                               // the situation changes before the reply
  await r.sent[0].answer(NOT_READY);
  assert.deepEqual(r.shown, []);                                           // A's verdict is never shown for B
  r.advance(800);
  assert.equal(r.sent.length, 2);                                          // B asked, one gap after A
  await r.sent[1].answer(NOT_READY);
  assert.deepEqual(r.shown, [{ key: "B", line: NOT_READY.detail }]);       // the key captured with the request
  r.advance(60_000);
  assert.equal(r.sent.length, 2);                                          // never polled
  r.asker.update("C", true); r.advance(0);
  await r.sent[2].answer(READY);
  assert.deepEqual(r.shown.at(-1), { key: "C", line: "" });               // ready: nothing to show
});

test("ReadinessAsker: at most one request per second; a burst of changes asks once, for the last situation", async () => {
  const r = askerRig();
  r.asker.update("A", true); r.advance(0);
  await r.sent[0].answer(READY);
  r.advance(300); r.asker.update("B", true);
  r.advance(100); r.asker.update("C", true);
  r.advance(100); r.asker.update("D", true);
  r.advance(499);
  assert.equal(r.sent.length, 1);                                          // the gap holds (last request at 0)
  assert.equal(r.timers.length, 1);                                        // one pending request, not three
  r.advance(1);
  assert.deepEqual(r.sent.map((s) => s.at), [0, READINESS_GAP_MS]);
  await r.sent[1].answer(NOT_READY);
  assert.deepEqual(r.shown.at(-1), { key: "D", line: NOT_READY.detail });
  r.advance(5000); r.asker.update("E", true);
  assert.equal(r.timers[0].at, r.at());                                    // the gap is long over: at once
});

test("ReadinessAsker: never asks while not allowed (farming, a FarmLoop mode); a late reply is dropped", async () => {
  const r = askerRig();
  r.asker.update("farming", false); r.advance(10_000);
  assert.equal(r.sent.length, 0);
  r.asker.update("A", true); r.advance(0);
  r.asker.update("A-farming", false);                                      // a run starts with the request in flight
  await r.sent[0].answer(NOT_READY);
  assert.deepEqual(r.shown, []);
  r.advance(10_000);
  assert.equal(r.sent.length, 1);
  r.asker.update("B", true); r.asker.update("B-farming", false);          // a run starts before the request is sent
  assert.equal(r.timers.length, 0);                                        // the pending request is dropped at once
  r.advance(10_000);
  assert.equal(r.sent.length, 1);
  r.asker.update("C", true); r.advance(0); r.asker.stop();                 // the Dashboard unmounts mid-request
  await r.sent[1].answer(REFUSED);
  assert.deepEqual(r.shown, []);                                           // nothing shown at all
  assert.equal(r.timers.length, 0);                                        // and no retry after the unmount
});

test("ReadinessAsker: a refused or unanswered request is asked again ONCE after the gap (re-check R2)", async () => {
  const r = askerRig();
  r.asker.update("A", true); r.advance(0);
  await r.sent[0].answer(REFUSED);
  assert.deepEqual(r.shown, [{ key: "A", line: "" }]);                     // a refusal's text is never shown as readiness
  r.advance(READINESS_GAP_MS - 1);
  assert.equal(r.sent.length, 1);
  r.advance(1);
  assert.equal(r.sent.length, 2);                                          // the one retry, one gap later
  await r.sent[1].answer(NO_REPLY);
  r.advance(60_000);
  assert.equal(r.sent.length, 2);                                          // the retry's failure is final: no loop
  // a new situation gets its own request and its own single retry; a retry that answers is shown
  r.asker.update("B", true); r.advance(0);
  await r.sent[2].answer(NO_REPLY);
  r.advance(READINESS_GAP_MS);
  await r.sent[3].answer(NOT_READY);
  assert.deepEqual(r.shown.at(-1), { key: "B", line: NOT_READY.detail });
  assert.equal(r.sent.length, 4);
  // a pending retry is dropped when the situation changes or a run starts
  r.asker.update("C", true); r.advance(READINESS_GAP_MS);
  await r.sent[4].answer(REFUSED);
  r.asker.update("C-farming", false);
  r.advance(60_000);
  assert.equal(r.sent.length, 5);
});

test("readiness: the wizard's verdict is read only when it is a full one", () => {
  const ob = { phase: "main", reportScope: "full", error: null, startOk: false, blocking: ["keys"] };
  assert.equal(wizardVerdict(ob), JSON.stringify([false, ["keys"]]));
  assert.equal(wizardVerdict({ ...ob, reportScope: "error", error: "the readiness check failed" }), null);
  assert.equal(wizardVerdict({ ...ob, phase: "pre_main", reportScope: null }), null);
  assert.equal(wizardVerdict(null), null);
});

/* m3: the Dashboard never asks the setup wizard's state, so the wizard's first-run opening is exactly as before WP2 */
test("readiness: the Dashboard asks dash.readiness, never onboarding.* (the wizard is not opened by the Dashboard)", () => {
  assert.equal(READINESS_CMD, "dash.readiness");
  for (const f of ["../src/screens/dashboard.tsx", "../src/screens/mini.tsx", "../src/screens/dashboard/use-readiness.ts",
                   "../src/screens/dashboard/use-dash.ts", "../src/screens/dashboard/honesty.ts"]) {
    let src = readFileSync(new URL(f, import.meta.url), "utf8");
    // W1 R-8 (owner decision): the ONE deliberate exception - the user's Fix this click opens the first blocker's step
    // (test "W1 Dashboard: Fix this ..." below); nothing is asked or opened by itself
    if (f.endsWith("/dashboard.tsx")) src = src.replace('onClick={() => void act("Open setup", "onboarding.open", { step: ready.fix })}', "");
    assert.doesNotMatch(src, /usePollState|send\(\s*["']onboarding\.|act\([^)]*["']onboarding\./, f);
  }
  const hook = readFileSync(new URL("../src/screens/dashboard/use-readiness.ts", import.meta.url), "utf8");
  assert.match(hook, /send\(READINESS_CMD\)/);
  assert.doesNotMatch(hook, /setInterval/);                                // never polled
  // R4: the hook is a thin wrapper; the behaviour above is ReadinessAsker's, with the same gate and line rule
  assert.match(hook, /new ReadinessAsker\(/);
  assert.match(hook, /asker\.update\(key, allowed\)/);
  assert.match(hook, /asker\.stop\(\)/);
  assert.match(hook, /readinessAllowed\(snap\)/);
  assert.match(hook, /readinessShown\(got, key, allowed\)/);
});

/* R-m3 (INV-55 m-1; owner decision 2026-12-10): the headline never says "Ready" beside a readiness blocker */
test("R-m3 headline: connected and idle with a readiness blocker reads 'Connected – Not ready to start'", () => {
  assert.equal(NOT_READY_HEADLINE, "Connected – Not ready to start");
  const front = { kind: "ready", tone: "info" as const, title: "Ready", detail: "Connected to the game. Press Start to farm.", tiles: [] };
  const h = readinessHeadline(front, "not_ready");
  assert.equal(h.title, NOT_READY_HEADLINE);
  assert.equal(h.detail, "");                                 // "Press Start to farm" would contradict it
  assert.equal(h.tone, "info");                               // no styling change
  assert.equal(h.tiles, front.tiles);                         // everything else unchanged
  const back = { ...front, tone: "warn" as const, detail: "Connected, but the game is not in front - click the MapleStory window." };
  const hb = readinessHeadline(back, "not_ready");
  assert.equal(hb.title, NOT_READY_HEADLINE);
  assert.equal(hb.detail, back.detail);                       // the not-in-front advice stays
  assert.equal(hb.tone, "warn");
});

test("R-m3 headline: unchanged without an answered blocker, and in every other situation", () => {
  const front = { kind: "ready", tone: "info" as const, title: "Ready", detail: "Connected to the game. Press Start to farm." };
  for (const state of ["ready", "checking", "not_checked", "running", "other_mode"] as const) {
    assert.equal(readinessHeadline(front, state), front, state);           // the same object: nothing changed
  }
  const others = [
    { kind: "idle", tone: "idle" as const, title: "Ready", detail: "Press Start to connect to the game and farm." },
    { kind: "connecting", tone: "info" as const, title: "Connecting", detail: "Looking for the game window..." },
    { kind: "running", tone: "ok" as const, title: "Farming", detail: "" },
    { kind: "paused_focus", tone: "warn" as const, title: "Paused — MapleStory is not in focus", detail: "" },
    { kind: "estop", tone: "bad" as const, title: "Emergency stop", detail: "F12 - reset it on the Farming page to continue" },
    { kind: "stopped", tone: "warn" as const, title: "Stopped", detail: "stopped" },
    { kind: "", tone: "info" as const, title: "Ready", detail: "" },          // an older app without a kind
  ];
  for (const s of others) assert.equal(readinessHeadline(s, "not_ready"), s, s.kind);
});

test("R-m3 headline: the Desktop's Activity row and the Mini's headline both use it, from the existing readiness state", () => {
  const desk = readFileSync(new URL("../src/screens/dashboard.tsx", import.meta.url), "utf8");
  assert.match(desk, /const head = readinessHeadline\(s, ready\.state\)/);
  assert.match(desk, /<Row label="Activity" value=\{head\.title\} tone=\{head\.tone === "info" \? undefined : head\.tone\} sub=\{head\.detail \|\| null\} \/>/);
  const mini = readFileSync(new URL("../src/screens/mini.tsx", import.meta.url), "utf8");
  assert.match(mini, /const s = readinessHeadline\(model, useReadinessState\(snap\)\.state\)/);
  assert.match(mini, /<span className="mini-dashboard__headline" data-tone=\{s\.tone\}>\{s\.title\}<\/span>/);
  assert.doesNotMatch(mini, /send\(|act\(/);                     // the Mini asks only through the shared hook
});

/* ---------------------------------------------------------------- G9: a silent "dash" channel */
const EXACT = normalizeDash({
  schema: 1, state: "running", session_s: 1800, hp_pct: 60, mp_pct: 100, hp_status: "OK", mp_status: "OK", level: 9,
  exp: 77, exp_pct: 6.2, exp_gained: 70000, exp_gained_range: [70000, 70000], exp_per_hour: 140000,
  exp_per_hour_range: [140000, 140000], levels_gained: 1, levels_gained_min: 1, unknown: false, partial: false,
  unresolved: null, exp_reads: 40, exp_reads_ok: 38, read_errors: 0, seq: 12, wall_ms: 1.7e12,
}) as DashState;
test("dashSilence + statsView: a silent channel marks the figures stale with their age and keeps every value", () => {
  assert.deepEqual(dashSilence(null, NOW), { silent: false, ageMs: null });
  assert.deepEqual(dashSilence(NOW - 1000, NOW), { silent: false, ageMs: 1000 });
  assert.deepEqual(dashSilence(NOW - 5400, NOW), { silent: true, ageMs: 5400 });
  const live = statsView(EXACT, null, dashSilence(NOW - 1000, NOW));
  assert.equal(live.stale, false); assert.equal(live.header, "running · 30 min");
  const old = statsView(EXACT, null, dashSilence(NOW - 5400, NOW));
  assert.equal(old.stale, true);
  assert.equal(old.header, "running · 30 min · stale, no update for 5 s");
  assert.deepEqual(old.rows.map((r) => r.value), live.rows.map((r) => r.value));            // nothing blanked
  assert.equal(old.rows.find((r) => r.key === "exp")!.value, "70,000");
  assert.deepEqual(miniCells(EXACT, null, dashSilence(NOW - 5400, NOW)).map((c) => c.value),
    miniCells(EXACT, null, null).map((c) => c.value));
  assert.equal(statsView(null, null, dashSilence(NOW - 5400, NOW)).stale, false);           // nothing shown: nothing stale
  assert.equal(normalizeDash({ ...EXACT, seq: "x" })!.exp_gained, 70000);                    // the new fields are ignored
});

/* ---------------------------------------------------------------- W1 R-8 / C.4: the fix step and the capability rows */
const CAPS = { combat: { status: "action_required", reason: "On - NOT READY: Character feet not calibrated" },
  native: { status: "ready", reason: "On - ready" } };
const W1_NOT_READY: Answer = { ok: true, detail: JSON.stringify({ line: "Not ready to start: Character feet — not calibrated",
  fix: "feet", caps: CAPS }) };

test("W1 readiness reply: the JSON {line, fix, caps} is read; a plain string is the line alone; bad fields are dropped", () => {
  assert.deepEqual(readinessReply(W1_NOT_READY.detail), { line: "Not ready to start: Character feet — not calibrated", fix: "feet", caps: CAPS });
  assert.deepEqual(readinessReply(JSON.stringify({ line: "", fix: null, caps: {} })), { line: "" });
  for (const plain of ["", "Readiness could not be checked", "Not ready to start: Keys — not set", "{not json", "[1]", "{}",
    JSON.stringify({ line: 3 })]) assert.deepEqual(readinessReply(plain), { line: plain }, plain);
  assert.deepEqual(readinessReply(JSON.stringify({ line: "x", fix: 4, caps: { a: { status: "ready" }, b: "on", c: null,
    d: { status: "ready", reason: "On - ready" } } })), { line: "x", caps: { d: { status: "ready", reason: "On - ready" } } });
  assert.deepEqual(readinessReply(JSON.stringify({ line: "x", caps: [CAPS.combat] })), { line: "x" });
});

test("W1 ReadinessAsker: the fix step and the capability rows travel with the line and its situation", async () => {
  const r = askerRig();
  r.asker.update("A", true); r.advance(0);
  await r.sent[0].answer(W1_NOT_READY);
  assert.deepEqual(r.shown, [{ key: "A", line: "Not ready to start: Character feet — not calibrated", fix: "feet", caps: CAPS }]);
  r.advance(2000); r.asker.update("B", true); r.advance(0);
  await r.sent[1].answer({ ok: false, detail: JSON.stringify({ line: "x", fix: "keys" }) });   // refused: nothing at all
  assert.deepEqual(r.shown.at(-1), { key: "B", line: "" });
});

test("W1 readiness extras: Fix this only for not_ready of the current situation; caps for an answered verdict only", () => {
  const got = (key: string, detail: string): ReadinessLine => ({ key, ...readinessReply(detail) });
  const ok = (key: string) => ({ key, ok: true });
  const g = got("k", W1_NOT_READY.detail);
  const st = readinessStatus(false, true, "k", g, ok("k"));
  assert.equal(st.state, "not_ready");
  assert.deepEqual(readinessExtras(st.state, "k", g), { fix: "feet", caps: CAPS });
  const ready = got("k", JSON.stringify({ line: "", fix: null, caps: CAPS }));
  assert.deepEqual(readinessExtras(readinessStatus(false, true, "k", ready, ok("k")).state, "k", ready), { fix: null, caps: CAPS });
  for (const [state, key] of [["checking", "k"], ["not_checked", "k"], ["running", "k"], ["other_mode", "k"], ["not_ready", "k2"]] as const)
    assert.deepEqual(readinessExtras(state, key, g), { fix: null, caps: null }, `${state} ${key}`);
  assert.deepEqual(readinessExtras("not_ready", "k", null), { fix: null, caps: null });
  // a switch change on the Farming page is a new situation (asked again; the old rows hidden)
  assert.notEqual(readinessKey(snap(), null, "sp_combat:true:true"), readinessKey(snap(), null, "sp_combat:false:true"));
});

test("review R-m4: a sign-in, sign-out or role change asks readiness again; the trial clock does not", () => {
  const acct = (o: Record<string, unknown> = {}) => ({ state: "admin", email: "a@b.c", verified: true, role: "admin", trial: null,
    offline: false, busy: false, action: null, error: null, resend_in_s: 0, reset_in_s: 0, entitled: true, reason: "administrator", ...o });
  const k0 = readinessKey(snap(), null, null, accountSituation("main", acct()));
  assert.notEqual(k0, readinessKey(snap()));                               // the account is part of the situation
  assert.equal(readinessKey(snap()), readinessKey(snap(), null, null, null));
  const changed: [unknown, unknown][] = [
    ["account", acct()],                                                    // the app went back to the account screens
    ["main", acct({ state: "trial", role: null, reason: "trial" })],        // signed in as another (trial) account
    ["main", acct({ role: null })],                                         // the role changed
    ["main", acct({ entitled: false })],                                    // the server check lapsed
    ["main", acct({ state: "signed_out", role: null, entitled: false })],   // signed out
    ["main", null], ["main", "not an account"]];
  for (const [phase, a] of changed)
    assert.notEqual(readinessKey(snap(), null, null, accountSituation(phase, a)), k0, JSON.stringify([phase, a]));
  // the per-second and progress fields never ask again
  assert.equal(readinessKey(snap(), null, null, accountSituation("main", acct({ busy: true, action: "sync", resend_in_s: 9,
    trial: { remaining_s: 5, expires_at: 1 }, offline: true }))), k0);
  const trial = (s: number) => accountSituation("main", acct({ state: "trial", role: null, trial: { remaining_s: s, expires_at: 9 } }));
  assert.equal(trial(3000), trial(2999));
  // a payload that is missing or not understood reads as nulls, never as a known account
  assert.equal(accountSituation(undefined, undefined), JSON.stringify([null, null, null, null]));
  assert.equal(accountSituation("main", [acct()]), JSON.stringify(["main", null, null, null]));
  // both hooks put it in the key, read only (nothing asked on the account channel)
  const hook = readFileSync(new URL("../src/screens/dashboard/use-readiness.ts", import.meta.url), "utf8");
  assert.match(hook, /readinessKey\(snap, wizardVerdict\(useOnboarding\(\)\), extra, useAccountSituation\(\)\)/);
  assert.match(hook, /readinessKey\(snap, wizard, extra, account\)/);
  assert.match(hook, /subscribe\(CH\.app, read\)/);
  assert.match(hook, /subscribe\(ACCOUNT_CH, read\)/);
  assert.doesNotMatch(hook, /send\(\s*["'`]account\./);
});

test("M-3: a build without game input reads not ready with the app's line, no Fix this, and its capability rows", () => {
  const caps = { combat: { status: "unavailable", reason: "On - not available in this version" } };
  const line = "Not ready to start: Game input — Not available in this version: Smart Patrol presses game keys only in authorized testing";
  const g: ReadinessLine = { key: "k", ...readinessReply(JSON.stringify({ line, fix: null, caps })) };
  const st = readinessStatus(false, true, "k", g, { key: "k", ok: true });
  assert.equal(st.state, "not_ready");
  assert.deepEqual(readinessExtras(st.state, "k", g), { fix: null, caps });
});

test("W1 Dashboard: Fix this opens the first blocker's Setup step through onboarding.open, inside the readiness banner", () => {
  const src = readFileSync(new URL("../src/screens/dashboard.tsx", import.meta.url), "utf8");
  const banner = src.slice(src.indexOf('{!latched && ready.state === "not_ready" && ready.detail && ('), src.indexOf("{notes.map("));
  assert.match(banner, /<AlertBanner tone="warning" icon=\{TriangleAlert\} role="status" className="dashboard-readiness">/);
  assert.match(banner, /\{ready\.detail\}\{isStepId\(ready\.fix\) && \(/);
  assert.match(banner, /onClick=\{\(\) => void act\("Open setup", "onboarding\.open", \{ step: ready\.fix \}\)\}>Fix this: \{STEP_TITLES\[ready\.fix\]\}<\/Button>/);
  assert.equal((src.match(/"onboarding\./g) ?? []).length, 1, "one opener, no other onboarding command");
  const hook = readFileSync(new URL("../src/screens/dashboard/use-readiness.ts", import.meta.url), "utf8");
  assert.match(hook, /\.\.\.readinessExtras\(status\.state, key, got\)/);
});

/* INV-70 addition (coordinator, 2026-12-10): the customer Settings page's display-only "Setup (profile)" row showed the
   raw legacy setup id (page_data.py settings "profile"), "unknown_map" for HHG II. Same naming rule as the Dashboard. */
test("Settings 'Setup (profile)': the Dashboard's naming rule; never the raw id 'unknown_map'", () => {
  assert.equal(setupProfileText("unknown_map"), "No farming setup");
  assert.equal(setupProfileText(" unknown_map "), "No farming setup");
  assert.equal(setupProfileText("default"), "default");
  assert.equal(setupProfileText("henesys_hg1"), "henesys_hg1");
  for (const none of [null, undefined, "", "   ", 7]) assert.equal(setupProfileText(none), UNKNOWN);
  const src = readFileSync(new URL("../src/screens/settings.tsx", import.meta.url), "utf8");
  assert.match(src, /\["Setup \(profile\)", setupProfileText\(d\.profile\)\]/);
  assert.doesNotMatch(src, /\["Setup \(profile\)", d\.profile\]/);
});
