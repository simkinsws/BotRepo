/* Dashboard display honesty (WP2, owner-approved 2026-12-09; G15): the page-side rules of what the Dashboard and the
   Mini Dashboard may show as current (webui/src/screens/dashboard/honesty.ts). Pure: no React, no bridge.
   Run: npm test. */
import { test } from "node:test";
import assert from "node:assert/strict";
import { INSTANT, MINI_GRID, SILENT_MS, SILENT_SUB, UNKNOWN, dashSilence, freshness, gameFooter, mapText, miniNotes,
  readinessNote, readings, shownTile, updatedText } from "../src/screens/dashboard/honesty.ts";
import { miniCells, normalizeDash, statsView, type DashState } from "../src/screens/dashboard/stats.ts";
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
  const s = readings(snap({ recv: NOW - SILENT_MS - 1 }), NOW);
  for (const t of [s.tiles.find((t) => t.key === "hp")!, s.tiles.find((t) => t.key === "monsters")!, s.mp!]) {
    assert.deepEqual([t.value, t.kind, t.progress, t.sub, t.tone], [UNKNOWN, "stale", null, SILENT_SUB, "idle"], t.key);
  }
  assert.equal(s.tiles.find((t) => t.key === "game")!.value, "Connected");                  // not a reading: unchanged
  assert.equal(s.tiles.find((t) => t.key === "area")!.value, "Edges not set");
  assert.equal(readings(snap({}, { mp: undefined }), NOW).mp, null);                       // an older app: no MP reading
  assert.deepEqual(INSTANT, ["hp", "monsters", "mp"]);
});

test("shownTile: only a FRESH reading is silenced; paused / stale / unavailable keep their own reason", () => {
  const paused = tile("hp", UNKNOWN, { kind: "paused", sub: "Paused — MapleStory is not in front", tone: "idle" });
  assert.equal(shownTile(paused, true), paused);
  const why = tile("mp", UNKNOWN, { kind: "unavailable", sub: "MP bar not calibrated", tone: "idle" });
  assert.equal(shownTile(why, true), why);
  const fresh = tile("hp", "80%", { kind: "fresh", progress: 0.8 });
  assert.equal(shownTile(fresh, false), fresh);
  assert.equal(shownTile(tile("character", "Found", { kind: "fresh" }), true).value, "Found");   // not an instant reading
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

/* ---------------------------------------------------------------- G10: readiness */
const OB = {
  phase: "main", startOk: false, blocking: ["character", "hp_bar"],
  items: [{ id: "character", label: "Character head", reason: "Not calibrated" },
          { id: "hp_bar", label: "HP bar", reason: "" }, { id: "keys", label: "Keys", reason: "fine" }],
};
test("readinessNote: the readiness report's own Start blockers, only when not ready and not farming", () => {
  assert.equal(readinessNote(OB, false), "Not ready to start: Character head — Not calibrated; HP bar");
  assert.equal(readinessNote({ ...OB, blocking: [] }, false), "Not ready to start: see Setup");
  assert.equal(readinessNote({ ...OB, blocking: ["unknown_id"] }, false), "Not ready to start: unknown_id");
  assert.equal(readinessNote({ ...OB, startOk: true }, false), null);
  assert.equal(readinessNote(OB, true), null);                                               // farming: the run speaks
  assert.equal(readinessNote({ ...OB, phase: "pre_main" }, false), null);
  assert.equal(readinessNote(null, false), null);                                            // no report yet: nothing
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
