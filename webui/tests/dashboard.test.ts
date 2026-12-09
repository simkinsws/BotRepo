/* Dashboard / Mini Dashboard session statistics (F-15): the "dash" payload check and the display text.
   Unknown is "—" (never 0), a bound or a range is shown as the app reports it, nothing is estimated.
   Run: npm test. */
import { test } from "node:test";
import assert from "node:assert/strict";
import { MESOS_TEXT, UNKNOWN, duration, figure, grouped, miniCells, normalizeDash, normalizeRange, statsView, vitalWhy,
  type DashState, type MpReading } from "../src/screens/dashboard/stats.ts";

/* the payload msbot/ui/dashboard_commands.py pushes for an idle session (every figure unknown) */
const IDLE = {
  schema: 1, state: "idle", session_s: null, hp_pct: null, mp_pct: null, hp_status: null, mp_status: null, level: null,
  exp: null, exp_pct: null, exp_gained: null, exp_gained_range: null, exp_per_hour: null, exp_per_hour_range: null,
  levels_gained: null, levels_gained_min: null, unknown: true, partial: false, excluded: 0, unresolved: null,
  exp_reads: 0, exp_reads_ok: 0, read_errors: 0, mesos: null,
};
/* the provider's own example (tests/test_dashboard_stats.py): 70,000 gross over 30 min = 140,000 EXP/hour, exact */
const EXACT = { ...IDLE, state: "running", session_s: 1800, hp_pct: 60, mp_pct: 100, hp_status: "OK", mp_status: "OK",
  level: 9, exp: 77, exp_pct: 6.2, exp_gained: 70000, exp_gained_range: [70000, 70000], exp_per_hour: 140000,
  exp_per_hour_range: [140000, 140000], levels_gained: 1, levels_gained_min: 1, unknown: false, exp_reads: 40, exp_reads_ok: 38 };

const dash = (x: unknown) => normalizeDash(x) as DashState;
/* the status snapshot's MP reading (view.mp, msbot/ui/shell/status_view.py): MP comes from it, never from dash (G2) */
const MP_FRESH: MpReading = { value: "100%", sub: "", kind: "fresh" };
const row = (d: DashState | null, k: string, mp: MpReading | null = MP_FRESH) => statsView(d, mp).rows.find((r) => r.key === k)!;
const cell = (d: DashState | null, k: string, mp: MpReading | null = MP_FRESH) => miniCells(d, mp).find((c) => c.key === k)!;

test("normalizeDash: an idle payload keeps every figure unknown (null), never 0", () => {
  const d = dash(IDLE);
  assert.equal(d.state, "idle");
  for (const k of ["session_s", "hp_pct", "mp_pct", "level", "exp", "exp_pct", "exp_gained", "exp_gained_range",
                   "exp_per_hour", "exp_per_hour_range", "levels_gained", "levels_gained_min"] as const) {
    assert.equal(d[k], null, k);
  }
  assert.equal(d.unknown, true);
  for (const r of statsView(d).rows.filter((r) => r.key !== "mesos")) assert.equal(r.value, UNKNOWN, r.key);
  for (const c of miniCells(d)) assert.equal(c.value, UNKNOWN, c.key);
});

test("normalizeDash: not understood -> null; a bad field -> unknown, never a number", () => {
  for (const x of [undefined, null, "x", 5, [], {}, { state: "farming" }, { state: 1 }]) assert.equal(normalizeDash(x), null);
  const d = dash({ ...EXACT, exp_gained: "70000", exp_per_hour: NaN, level: Infinity, mp_pct: true, exp: [77],
                   exp_gained_range: [5], exp_per_hour_range: [10, 5], exp_reads: -1, unknown: "no" });
  assert.equal(d.exp_gained, null); assert.equal(d.exp_per_hour, null); assert.equal(d.level, null);
  assert.equal(d.mp_pct, null); assert.equal(d.exp, null);
  assert.equal(d.exp_gained_range, null);                              // not a pair
  assert.equal(d.exp_per_hour_range, null);                            // hi < lo is not a range
  assert.equal(d.exp_reads, 0);
  assert.equal(d.unknown, true);                                       // only an explicit false means known
  assert.equal(row(d, "exp").value, UNKNOWN);
  assert.equal(row(d, "exp_h").value, UNKNOWN);
});

test("normalizeRange: [lo, hi], [lo, null] (partial); anything else unknown", () => {
  assert.deepEqual(normalizeRange([1, 2]), [1, 2]);
  assert.deepEqual(normalizeRange([1, null]), [1, null]);
  for (const x of [null, [], [1], [null, 2], [1, 2, 3], ["1", 2], [2, 1], [1, undefined], [NaN, 1]]) assert.equal(normalizeRange(x), null);
});

test("exact figures: grouped, as reported", () => {
  const d = dash(EXACT);
  assert.equal(row(d, "exp").value, "70,000");
  assert.equal(row(d, "exp_h").value, "140,000");
  assert.equal(row(d, "levels").value, "1");
  assert.equal(row(d, "level").value, "9");
  assert.equal(row(d, "progress").value, "77 (6.20%)");
  assert.equal(row(d, "mp").value, "100%");
  assert.equal(statsView(d).progress, 0.062);
  assert.equal(statsView(d).header, "running · 30 min");
  assert.equal(statsView(d).note, null);
  assert.deepEqual(miniCells(d, MP_FRESH).map((c) => [c.key, c.value]),
    [["exp", "70,000"], ["exp_h", "140,000"], ["levels", "1"], ["level", "9"], ["pct", "6.20%"], ["mp", "100%"]]);
});

test("a real 0 (confirmed, nothing gained) shows 0; unknown never does", () => {
  const zero = dash({ ...EXACT, exp_gained: 0, exp_gained_range: [0, 0], exp_per_hour: 0, exp_per_hour_range: [0, 0],
                      levels_gained: 0, levels_gained_min: 0 });
  assert.equal(row(zero, "exp").value, "0");
  assert.equal(row(zero, "exp_h").value, "0");
  assert.equal(row(zero, "levels").value, "0");
  const unknown = dash({ ...EXACT, exp_gained: null, exp_gained_range: null, exp_per_hour: null, exp_per_hour_range: null,
                         levels_gained: null, levels_gained_min: null, unknown: true });
  assert.equal(row(unknown, "exp").value, UNKNOWN);
  assert.equal(row(unknown, "levels").value, UNKNOWN);
  assert.equal(statsView(unknown).note, "The EXP bar has not been read yet.");
});

test("partial: lower bounds read 'at least' (Mini '≥'), rounded down; the provider's reason is the tooltip", () => {
  const d = dash({ ...EXACT, exp_gained: null, exp_gained_range: [1200, null], exp_per_hour: null,
                   exp_per_hour_range: [1999.9, null], levels_gained: null, levels_gained_min: 2, partial: true,
                   unresolved: "EXP not read for the last 6.5 s" });
  assert.equal(row(d, "exp").value, "at least 1,200");
  assert.equal(row(d, "exp_h").value, "at least 1,999");                // a lower bound never rounds up
  assert.equal(row(d, "levels").value, "at least 2");
  assert.equal(cell(d, "exp").value, "≥1,200");
  assert.equal(cell(d, "exp").title, "EXP this session: at least 1,200");
  assert.equal(cell(d, "levels").value, "≥2");
  const v = statsView(d);
  assert.equal(v.note, "Part of the session could not be read: the EXP figures are lower bounds.");
  assert.equal(v.noteTitle, "EXP not read for the last 6.5 s");
});

test("a range (not partial) shows both ends; per hour lo rounds down, hi up", () => {
  const d = dash({ ...EXACT, exp_gained: null, exp_gained_range: [1150, 1300], exp_per_hour: null,
                   exp_per_hour_range: [2299.6, 2600.2], levels_gained: null, levels_gained_min: 1 });
  assert.equal(row(d, "exp").value, "1,150-1,300");
  assert.equal(row(d, "exp_h").value, "2,299-2,601");
  assert.equal(cell(d, "exp").value, "1,150-1,300");
  assert.equal(statsView(d).note, null);
});

test("unresolved alone never changes an exact figure (the provider: never infer exactness from it)", () => {
  const d = dash({ ...EXACT, unresolved: "EXP 5 [0.01%] is impossible" });
  assert.equal(row(d, "exp").value, "70,000");
  assert.equal(statsView(d).note, null);
});

test("Mesos: never a number - 'not available' on the Dashboard, left out of the Mini", () => {
  for (const d of [null, dash(IDLE), dash({ ...EXACT, mesos: 123456 })]) {
    assert.equal(row(d, "mesos").value, MESOS_TEXT);
  }
  assert.equal(miniCells(dash(EXACT)).some((c) => /meso/i.test(c.key + c.label)), false);
});

test("no data yet: every value unknown, the header says so", () => {
  const v = statsView(null);
  assert.equal(v.header, "waiting for the bot");
  assert.equal(v.progress, null);
  for (const r of v.rows.filter((r) => r.key !== "mesos")) assert.equal(r.value, UNKNOWN, r.key);
});

/* DELIBERATE CHANGE (display honesty G2, owner-approved 2026-12-09): MP no longer comes from dash.mp_pct / mp_status
   (the latest push only, kept after Stop and through stalls) but from the status snapshot's MP reading, with its own
   reason. This test pinned the dash reason; it now pins that the dash MP is ignored and the reading's reason is shown. */
test("MP: the status snapshot's reading and its reason, never the dash channel's mp_pct", () => {
  const d = dash({ ...EXACT, mp_pct: 100, mp_status: "OK" });                // the dash still says 100 %
  const mp: MpReading = { value: UNKNOWN, sub: "Stale — no new reading for over 0.8 s", kind: "stale" };
  assert.equal(row(d, "mp", mp).value, UNKNOWN);
  assert.equal(row(d, "mp", mp).why, "Stale — no new reading for over 0.8 s");
  assert.equal(cell(d, "mp", mp).value, UNKNOWN);
  // DELIBERATE CHANGE (WP2 review m2): the state word now stands beside the label (was "MP: — (...)")
  assert.equal(cell(d, "mp", mp).title, "MP · Stale: — (Stale — no new reading for over 0.8 s)");
  assert.equal(row(d, "mp", mp).label, "MP · Stale"); assert.equal(cell(d, "mp", mp).label, "MP · Stale");
  assert.equal(row(d, "mp", MP_FRESH).label, "MP");
  assert.equal(row(d, "mp", null).value, UNKNOWN);                         // no reading from the app: unknown
  assert.equal(row(d, "mp", null).why, "Not reported by the app");
  assert.equal(row(d, "mp", { value: "40%", sub: "", kind: "fresh" }).value, "40%");
  assert.equal(row(d, "mp", { value: "40%", sub: "", kind: "fresh" }).why, undefined);
  assert.equal(row(null, "mp", { value: "Waiting", sub: "Shown after Connect or Start", kind: "unavailable" }).why,
    "Shown after Connect or Start");
  assert.equal(vitalWhy("running", "SKIPPED"), "No game picture");
  assert.equal(vitalWhy("running", "EMPTY_OR_MISALIGNED"), "Bar not readable now");
  assert.equal(vitalWhy("idle", "OK"), "Shown while farming");
  assert.equal(vitalWhy("running", "SOMETHING_NEW"), "Not readable");
});

test("stopped: the figures stay, the header shows the frozen duration", () => {
  const d = dash({ ...EXACT, state: "stopped", session_s: 3930 });
  assert.equal(statsView(d).header, "stopped · 1 h 05 min");
  assert.equal(row(d, "exp").value, "70,000");
});

test("helpers: grouped, figure, duration", () => {
  assert.equal(grouped(0), "0"); assert.equal(grouped(999), "999"); assert.equal(grouped(1000), "1,000");
  assert.equal(grouped(1234567890), "1,234,567,890");
  assert.equal(figure(null, null), UNKNOWN);
  assert.equal(figure(1499.5, [1, 2]), "1,500");                          // exact wins over the range
  assert.equal(figure(null, [7, 7]), "7");
  assert.equal(duration(null), UNKNOWN); assert.equal(duration(0), "0 s"); assert.equal(duration(59.9), "59 s");
  assert.equal(duration(60), "1 min"); assert.equal(duration(3599), "59 min"); assert.equal(duration(7260), "2 h 01 min");
});
