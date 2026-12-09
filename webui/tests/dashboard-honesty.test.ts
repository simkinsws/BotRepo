/* Dashboard display honesty (WP2, owner-approved 2026-12-09; G15): the page-side rules of what the Dashboard and the
   Mini Dashboard may show as current (webui/src/screens/dashboard/honesty.ts). Pure: no React, no bridge.
   Run: npm test. */
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { INSTANT, MINI_GRID, READINESS_CMD, READINESS_GAP_MS, READING_SILENT_MS, SILENT_MS, SILENT_SUB, UNKNOWN,
  dashSilence, freshness, gameFooter, mapText, miniNotes, miniSections, readinessDelay, readinessKey, readinessShown,
  readings, shownTile, updatedText, wizardVerdict } from "../src/screens/dashboard/honesty.ts";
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
  assert.equal(hp(2400).kind, "stale");                                    // the :00 / :30 stall (1.1-2.4 s)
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
  // the Mini renders exactly this order (mini.tsx maps miniSections; no other element in the scrolling part)
  const mini = readFileSync(new URL("../src/screens/mini.tsx", import.meta.url), "utf8");
  const scroll = mini.slice(mini.indexOf("overflow-y-auto"), mini.indexOf("<StartStop"));
  assert.match(scroll, /miniSections\(!!stale, notes\)\.map/);
  assert.equal((scroll.match(/<MiniStat |<MiniSession |<StaleBanner /g) ?? []).length, 3);   // each once, inside the map
});

/* ---------------------------------------------------------------- G10: readiness (WP2 review M1 / m1 / m3) */
test("readiness: a line is shown only for the situation it was asked in - never a stale verdict after a change", () => {
  const k0 = readinessKey(snap());
  // the reviewer's scenario: asked while not connected, then Connect on the same Dashboard
  const asked = { key: readinessKey(snap({}, { capturing: false, kind: "idle" })),
                  line: "Not ready to start: Game connection — Not connected to the game" };
  assert.notEqual(asked.key, k0);
  assert.equal(readinessShown(asked, k0, false), null);                    // the old verdict is hidden at once
  assert.equal(readinessShown({ ...asked, key: k0 }, k0, false), asked.line);   // the new reply is shown
  // every situation the line talks about changes the key
  const changed = [snap({}, { capturing: false }), snap({}, { kind: "running" }), snap({}, { farming: true }),
    snap({ map_identity: { client: "cosmic", id: "100040000", label: "FSoE", status: "OK", reason: "", geometry: null,
                           basis: "live", live: true } })];
  for (const c of changed) assert.notEqual(readinessKey(c), k0);
  assert.notEqual(readinessKey(snap(), "[true,[]]"), k0);                  // the wizard's own verdict changed
  assert.equal(readinessKey(snap({ age_ms: 999, recv: 1 })), k0);         // nothing else asks again
  // farming: hidden (the run speaks); "" (ready) and no reply: nothing
  assert.equal(readinessShown({ ...asked, key: k0 }, k0, true), null);
  assert.equal(readinessShown({ key: k0, line: "" }, k0, false), null);
  assert.equal(readinessShown(null, k0, false), null);
});

test("readiness: event-driven, at most once a second, never polled", () => {
  assert.equal(readinessDelay(null, NOW), 0);                              // first request: at once
  assert.equal(readinessDelay(NOW - 5000, NOW), 0);
  assert.equal(readinessDelay(NOW - 300, NOW), READINESS_GAP_MS - 300);    // a burst of changes: one request
  assert.equal(readinessDelay(NOW + 9999, NOW), READINESS_GAP_MS);         // a clock step back: bounded
  assert.equal(READINESS_GAP_MS, 1000);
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
    const src = readFileSync(new URL(f, import.meta.url), "utf8");
    assert.doesNotMatch(src, /usePollState|send\(\s*["']onboarding\.|act\([^)]*["']onboarding\./, f);
  }
  const hook = readFileSync(new URL("../src/screens/dashboard/use-readiness.ts", import.meta.url), "utf8");
  assert.match(hook, /send\(READINESS_CMD\)/);
  assert.doesNotMatch(hook, /setInterval/);                                // never polled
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
