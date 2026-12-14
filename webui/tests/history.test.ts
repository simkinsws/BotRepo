/* 0.1.7 session history, the page side of dash.history (src/screens/history: model.ts, loader.ts, useHistory.ts). No
   screen exists yet (the owner's design comes first).
   - model: the view read as the app sends it (produced by msbot/session_history.py view() on a synthetic history) and
     the honesty rules - running / interrupted never finished, EXP exact only where the app says so, wrong types
     unknown, an unknown status "unknown", a newer schema not a view; the "history" / "history_changed" pushes;
   - loader: one request at a time, the result taken only for its request and page, paging, live refresh at most once
     per second, refusals (no map, a question open) and no answer as typed states;
   - the hook: wiring only (the channels, no replay, no text). Run: npm test. */
import "./keyboard-mapping.resolve.ts";            // extensionless relative imports (loader.ts -> ./model)
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import * as M from "../src/screens/history/model.ts";

const L = await import("../src/screens/history/loader.ts");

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
  const r = M.asHistoryResult(JSON.parse(JSON.stringify({ schema: 1, request: 3, view: REPLY })));
  assert.equal(r?.request, 3);
  const v = r?.view;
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

test("empty, unreadable, a newer schema, the pushes", () => {
  const empty = M.asHistory({ ...REPLY, count: 0, more: false, sessions: [],
    totals: { ...TOTALS, sessions: 0, by_status: {}, exp_gained_min: 0 } });
  assert.ok(empty);
  assert.deepEqual([empty.readable, empty.sessions, empty.count], [true, [], 0]);
  assert.equal(L.statusOf(empty), "empty");
  const bad = M.asHistory({ ...REPLY, readable: false, count: 0, sessions: [] });
  assert.equal(bad?.readable, false);
  assert.equal(L.statusOf(bad!), "unreadable");
  assert.equal(L.statusOf(M.asHistory(REPLY)!), "ready");
  assert.equal(M.asHistory({ ...REPLY, schema: 2 }), null);
  assert.equal(M.asHistory({ ...REPLY, totals: null }), null);
  assert.equal(M.asHistoryResult({ schema: 1, request: -1, view: REPLY }), null);
  assert.equal(M.asHistoryResult({ schema: 1, request: 1, view: "x" }), null);
  assert.equal(M.asHistoryResult("open a map first"), null);
  assert.equal(M.asChanged({ schema: 1, seq: 4 }), 4);
  assert.equal(M.asChanged({ schema: 2, seq: 4 }), null);
  assert.equal(M.asChanged(null), null);
  assert.deepEqual([M.HISTORY_CMD, M.HISTORY_CH, M.HISTORY_CHANGED_CH], ["dash.history", "history", "history_changed"]);
});

test("a page's arguments stay inside the app's bound", () => {
  assert.deepEqual(M.historyArgs(), { limit: 50, offset: 0, request: 0 });
  assert.deepEqual(M.historyArgs(100, 10, 7), { limit: 10, offset: 100, request: 7 });
  assert.deepEqual(M.historyArgs(-5, 1000), { limit: M.PAGE_MAX, offset: 0, request: 0 });
  assert.deepEqual(M.historyArgs(Number.NaN, 0), { limit: 1, offset: 0, request: 0 });
  assert.equal(M.historyArgs(1e12).offset, M.OFFSET_MAX);
});

/* ------------------------------------------------------------------------------------------------ the loader */
interface Sent { cmd: string; args: { limit: number; offset: number; request: number }; reply: (ok: boolean, detail?: string) => void }
function rig(limit = 50) {
  let t = 0, nextId = 0;
  const timers = new Map<number, { at: number; f: () => void }>();
  const sent: Sent[] = [], states: unknown[] = [];
  const l = new L.HistoryLoader({
    send: (cmd, args) => new Promise((resolve) => {
      sent.push({ cmd, args: args as Sent["args"], reply: (ok, detail = "") => resolve({ ok, detail }) });
    }),
    set: (f, ms) => { const id = ++nextId; timers.set(id, { at: t + ms, f }); return id; },
    clear: (id) => { timers.delete(id as number); },
    now: () => t, emit: (s) => states.push(s),
  }, limit);
  const advance = (ms: number) => {
    t += ms;
    for (const [id, x] of [...timers].sort((a, b) => a[1].at - b[1].at)) if (x.at <= t) { timers.delete(id); x.f(); }
  };
  const view = (offset = 0, count = 3, readable = true) => ({ ...clone(REPLY), offset, count, readable,
    sessions: count ? clone(REPLY.sessions) : [] });
  const answer = (i: number, v: unknown = view(sent[i].args.offset)) => {
    sent[i].reply(true);
    l.result({ schema: 1, request: sent[i].args.request, view: v });
  };
  return { l, sent, states, advance, view, answer };
}
const tick = () => new Promise((r) => setTimeout(r, 0));

test("loading, then the view; one request at a time", async () => {
  const r = rig();
  assert.deepEqual(r.l.state(), L.initialState());
  assert.equal(r.l.state().status, "loading");
  r.l.start();
  assert.equal(r.sent.length, 1);
  assert.deepEqual([r.sent[0].cmd, r.sent[0].args], ["dash.history", { limit: 50, offset: 0, request: 1 }]);
  assert.equal(r.l.state().refreshing, true);
  r.l.changed({ schema: 1, seq: 1 });
  r.l.refresh();
  assert.equal(r.sent.length, 1);                                    // in flight: asked once after it
  r.answer(0);
  await tick();
  assert.deepEqual([r.l.state().status, r.l.state().view?.count, r.l.state().refreshing], ["ready", 3, true]);
  assert.equal(r.sent.length, 2);                                    // the waiting one (refresh: at once)
  r.answer(1, r.view(0, 0));
  assert.deepEqual([r.l.state().status, r.l.state().refreshing], ["empty", false]);
  assert.equal(r.sent.length, 2);
});

test("a result is taken only for its request and the page chosen", async () => {
  const r = rig();
  r.l.start();
  r.l.result({ schema: 1, request: 99, view: r.view() });            // another request's (an earlier mount, a replay)
  assert.equal(r.l.state().status, "loading");
  r.l.page(50);                                                      // the user turns the page meanwhile
  r.answer(0);                                                       // the old page's view: not shown
  assert.equal(r.l.state().view, null);
  assert.equal(r.sent.length, 2);
  assert.equal(r.sent[1].args.offset, 50);                           // asked at once
  r.answer(1, { ...r.view(50), more: false });
  assert.deepEqual([r.l.state().status, r.l.state().offset, r.l.state().view?.offset], ["ready", 50, 50]);
  r.answer(1);                                                       // the same result twice: ignored
  assert.equal(r.sent.length, 2);
});

test("live refresh: at most once per second, never stacked", async () => {
  const r = rig();
  r.l.start();
  r.answer(0);
  r.l.changed({ schema: 1, seq: 1 });                                // 0 ms after the last request: held back
  r.l.changed({ schema: 1, seq: 2 });
  r.l.changed("garbage");                                            // not a history_changed push: ignored
  assert.equal(r.sent.length, 1);
  r.advance(L.REFRESH_GAP_MS - 1);
  assert.equal(r.sent.length, 1);
  r.advance(1);
  assert.equal(r.sent.length, 2);                                    // one request for both
  assert.equal(r.l.state().view?.count, 3);                          // the view stays while it refreshes
  r.answer(1);
  r.advance(5 * L.REFRESH_GAP_MS);
  assert.equal(r.sent.length, 2);                                    // no change: no request (never polled)
  r.l.changed({ schema: 1, seq: 3 });
  assert.equal(r.sent.length, 3);                                    // long after the last: at once
});

test("refusals and no answer are typed states", async () => {
  const r = rig();
  r.l.start();
  r.answer(0);
  r.l.refresh();
  r.sent[1].reply(false, "open a map first");
  await tick();
  assert.deepEqual([r.l.state().status, r.l.state().refusal, r.l.state().detail, r.l.state().view],
    ["refused", "no_map", "open a map first", null]);                 // another map's runs are never kept
  r.l.refresh();
  r.sent[2].reply(false, "a question is open - answer it first");
  await tick();
  assert.deepEqual([r.l.state().status, r.l.state().refusal], ["refused", "prompt_open"]);
  r.l.refresh();
  r.sent[3].reply(false, "expected {}");
  await tick();
  assert.equal(r.l.state().refusal, "other");
  r.l.refresh();
  r.sent[4].reply(false, "no reply from the app");
  await tick();
  assert.deepEqual([r.l.state().status, r.l.state().refusal, r.l.state().refreshing], ["no_answer", null, false]);
  r.l.refresh();                                                     // accepted, but the view never comes
  r.sent[5].reply(true);
  await tick();
  r.advance(L.RESULT_TIMEOUT_MS);
  assert.deepEqual([r.l.state().status, r.l.state().refreshing], ["no_answer", false]);
  r.l.refresh();
  r.answer(6, r.view(0, 0, false));
  assert.equal(r.l.state().status, "unreadable");
});

test("stopped: nothing is asked or shown any more", async () => {
  const r = rig();
  r.l.start();
  r.l.stop();
  r.answer(0);
  r.l.changed({ schema: 1, seq: 1 });
  r.l.page(50);
  r.advance(L.RESULT_TIMEOUT_MS * 2);
  assert.equal(r.sent.length, 1);
  assert.equal(r.l.state().status, "loading");
});

/* ------------------------------------------------------------------------------------------------ the hook */
test("the hook only wires the loader: its channels, the command, no replay, no text", () => {
  const src = readFileSync(new URL("../src/screens/history/useHistory.ts", import.meta.url), "utf8");
  const code = src.replace(/\/\*[\s\S]*?\*\//g, "").replace(/\/\/.*$/gm, "");
  assert.match(code, /subscribe\(HISTORY_CH, \(p\) => l\.result\(p\)\)/);
  assert.match(code, /subscribe\(HISTORY_CHANGED_CH, \(p\) => l\.changed\(p\)\)/);
  assert.match(code, /subscribe\(CH\.app,/);
  assert.doesNotMatch(code, /replay/);                               // an earlier mount's view is never shown
  assert.match(code, /l\.stop\(\); offResult\(\); offChanged\(\); offApp\(\)/);
  assert.doesNotMatch(code, /<\/|\/>|className|style=|\.css/);          // no component (JSX), no styling
  const texts = (code.match(/"[^"]*"/g) ?? []).filter((x) => x !== '"react"' && x !== '"@/bridge"' && !x.startsWith('"./'));
  assert.deepEqual(texts, []);                                       // no user-facing text
  for (const f of ["model.ts", "loader.ts"]) {
    const s = readFileSync(new URL(`../src/screens/history/${f}`, import.meta.url), "utf8");
    assert.doesNotMatch(s, /from "react"|from "@\/bridge"|<\/|\/>/, f);   // pure: no React, no bridge, no JSX
  }
});
