/* 0.1.7 session history, the page-side contract of dash.history (src/screens/history/model.ts). No screen exists yet
   (the owner's design comes first): only the reply read as the app sends it (a reply produced by
   msbot/session_history.py view() on a synthetic history), and the honesty rules - running / interrupted never finished,
   EXP exact only where the app says so, wrong types unknown, an unknown status "unknown", a refusal or a newer schema
   not a view. Run: npm test. */
import { test } from "node:test";
import assert from "node:assert/strict";
import * as M from "../src/screens/history/model.ts";

const RUNNING = {
  id: "20261213T080820-5a3bc12e", app_version: "0.1.7", mode: "smart_patrol", map_id: "104040001",
  map_name: "Henesys Hunting Ground II (Victoria Road)", status: "running", end_reason: null,
  started_at: "2026-12-13T08:08:20+00:00", started_local: "2026-12-13T10:08:20+02:00", ended_at: null, ended_local: null,
  last_seen_at: "2026-12-13T08:08:20+00:00", duration_s: null, duration_min_s: 0.0, stats: null,
  unknown: { stats: "no session figures were recorded", end_reason: "the run has not ended yet",
    ended_at: "the run has not ended yet", duration_s: "the run has not ended yet" },
};
const COMPLETED = {
  id: "20261213T080140-b959732d", app_version: "0.1.7", mode: "smart_patrol", map_id: "104040001",
  map_name: "Henesys Hunting Ground II", status: "completed", end_reason: "session time limit 300 s",
  started_at: "2026-12-13T08:01:40+00:00", started_local: "2026-12-13T10:01:40+02:00",
  ended_at: "2026-12-13T08:06:40+00:00", ended_local: "2026-12-13T10:06:40+02:00", last_seen_at: "2026-12-13T08:06:40+00:00",
  duration_s: 300.0, duration_min_s: 300.0,
  stats: { scope: "run", reset_at: null, final: true, exp_exactness: "range", exp_gained: null, exp_gained_min: 1200,
    exp_gained_max: 1500, exp_per_hour: null, exp_per_hour_min: 14400.0, exp_per_hour_max: 18000.0, levels_gained: null,
    levels_gained_min: 0, level: 31, exp_note: "a stretch was not read", attack_bursts: 40, hp_potions: 3, mp_potions: 1 },
  unknown: { "stats.exp": "only a range is known: a stretch was not read",
    "stats.levels_gained": "not every level change was determined: a stretch was not read" },
};
const TOTALS = { sessions: 3, by_status: { interrupted: 1, completed: 1, running: 1 }, play_time_s: 300.0,
  play_time_unknown: 2, play_time_min_s: 360.0, exp_gained: null, exp_gained_min: 1250, exp_gained_max: null, exp_unknown: 1 };
const REPLY = { schema: 1, readable: true, count: 3, offset: 0, limit: 2, more: true, corrupt_lines: 0,
  sessions: [RUNNING, COMPLETED], totals: TOTALS };
const clone = <T>(x: T): T => JSON.parse(JSON.stringify(x)) as T;

test("the app's reply is read as sent, newest first, with its totals", () => {
  const v = M.parseHistory(JSON.stringify(REPLY));
  assert.ok(v);
  assert.equal(M.HISTORY_CMD, "dash.history");
  assert.deepEqual([v.readable, v.count, v.offset, v.limit, v.more, v.corruptLines], [true, 3, 0, 2, true, 0]);
  assert.deepEqual(v.sessions.map((s) => s.id), [RUNNING.id, COMPLETED.id]);
  const c = v.sessions[1];
  assert.deepEqual([c.status, c.ended, c.durationS, c.mapName, c.startedLocal, c.endReason],
    ["completed", true, 300, "Henesys Hunting Ground II", "2026-12-13T10:01:40+02:00", "session time limit 300 s"]);
  assert.ok(c.stats);
  assert.deepEqual([c.stats.expExactness, c.stats.expGained, c.stats.expGainedMin, c.stats.expGainedMax],
    ["range", null, 1200, 1500]);
  assert.deepEqual([c.stats.attackBursts, c.stats.hpPotions, c.stats.mpPotions, c.stats.level, c.stats.levelsGained],
    [40, 3, 1, 31, null]);
  assert.equal(c.unknown["stats.exp"], "only a range is known: a stretch was not read");
  assert.deepEqual(v.totals, { sessions: 3, byStatus: { interrupted: 1, completed: 1, running: 1 }, playTimeS: 300,
    playTimeUnknown: 2, playTimeMinS: 360, expGained: null, expGainedMin: 1250, expGainedMax: null, expUnknown: 1 });
});

test("a running or interrupted run is never finished", () => {
  const r = clone(RUNNING) as Record<string, unknown>;
  Object.assign(r, { duration_s: 99, ended_at: "2026-12-13T09:00:00+00:00" });          // inconsistent: never trusted
  const i = { ...clone(r), id: "x-interrupted", status: "interrupted", duration_min_s: 60 };
  const v = M.asHistory({ ...clone(REPLY), sessions: [r, i] });
  assert.ok(v);
  for (const s of v.sessions) {
    assert.equal(s.ended, false);
    assert.equal(s.durationS, null);
    assert.equal(s.endedAt, null);
  }
  assert.equal(v.sessions[0].status, "running");
  assert.deepEqual([v.sessions[1].status, v.sessions[1].durationMinS], ["interrupted", 60]);
  assert.equal(v.sessions[0].stats, null);                                                // no figures: null, never 0
});

test("EXP is exact only where the app says so; wrong types are unknown", () => {
  const s = clone(COMPLETED) as Record<string, unknown>;
  s.stats = { ...COMPLETED.stats, exp_exactness: "at_least", exp_gained: 1300, exp_per_hour: 15000, level: -1,
    hp_potions: 2.5, attack_bursts: "40" };
  const t = clone(COMPLETED) as Record<string, unknown>;
  t.stats = { ...COMPLETED.stats, exp_exactness: "guess", exp_gained_min: 5 };
  const v = M.asHistory({ ...clone(REPLY), sessions: [s, t] });
  assert.ok(v);
  const a = v.sessions[0].stats!, b = v.sessions[1].stats!;
  assert.deepEqual([a.expExactness, a.expGained, a.expPerHour, a.expGainedMin], ["at_least", null, null, 1200]);
  assert.deepEqual([a.level, a.hpPotions, a.attackBursts], [null, null, null]);
  assert.deepEqual([b.expExactness, b.expGainedMin, b.expGainedMax], ["unknown", null, null]);
});

test("an unknown status reads unknown; a run without an id is dropped", () => {
  const v = M.asHistory({ ...clone(REPLY), sessions: [{ ...clone(COMPLETED), status: "paused_forever" },
    { ...clone(COMPLETED), id: "" }, { ...clone(COMPLETED), id: 5 }, null, "x"] });
  assert.ok(v);
  assert.equal(v.sessions.length, 1);
  assert.deepEqual([v.sessions[0].status, v.sessions[0].ended, v.sessions[0].durationS], ["unknown", false, null]);
});

test("empty, unreadable, a refusal, a newer schema", () => {
  const empty = M.parseHistory(JSON.stringify({ ...REPLY, count: 0, more: false, sessions: [],
    totals: { ...TOTALS, sessions: 0, by_status: {}, exp_gained_min: 0 } }));
  assert.ok(empty);
  assert.deepEqual([empty.readable, empty.sessions, empty.count], [true, [], 0]);
  const bad = M.parseHistory(JSON.stringify({ ...REPLY, readable: false, count: 0, sessions: [] }));
  assert.equal(bad?.readable, false);
  assert.equal(M.parseHistory("open a map first"), null);
  assert.equal(M.parseHistory("{not json"), null);
  assert.equal(M.parseHistory(JSON.stringify({ ...REPLY, schema: 2 })), null);
  assert.equal(M.parseHistory(JSON.stringify({ ...REPLY, totals: null })), null);
});

test("a page's arguments stay inside the app's bound", () => {
  assert.deepEqual(M.historyArgs(), { limit: 50, offset: 0 });
  assert.deepEqual(M.historyArgs(100, 10), { limit: 10, offset: 100 });
  assert.deepEqual(M.historyArgs(-5, 1000), { limit: M.PAGE_MAX, offset: 0 });
  assert.deepEqual(M.historyArgs(Number.NaN, 0), { limit: 1, offset: 0 });
});
