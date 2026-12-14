/* The production Desktop / Compact / Mini Dashboard (owner specification 2026-12-09, DASHBOARD_IMPLEMENTATION_SPEC.md):
   the pure parts of its data (KPI cards, remaining time, readiness state, Recent Activity, System Resources) and the
   source rules of the single emergency stop. The rendered checks (Qt WebEngine: the e-stop clicks, overflow, the
   sampler's lifetime) are in the evidence harness, poc_out/dashboard_ui_2026-12-09/scripts. Run: npm test. */
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { AS_OF_STOP, UNKNOWN, characterView, kpiView, normalizeDash, remainingView } from "../src/screens/dashboard/stats.ts";
import { DESKTOP_TILES, MINI_GRID, READINESS_NOT_CHECKED, ReadinessAsker, readinessStatus, type AskerIO, type ReadinessLine,
  type ReadinessVerdict, miniNotes, tileNotes } from "../src/screens/dashboard/honesty.ts";
import { ACTIVITY_MAX, activityEvent, mergeActivity } from "../src/screens/dashboard/activity.ts";
import { MEASURING, RAM_NA_TIP, RAM_TASK_MANAGER, RAM_TIP, RAM_WHAT, ResourcesSwitch, memoryText, normalizeResources, refusedResources, resourcesView } from "../src/screens/dashboard/resources.ts";
import { LIFT_CLASS, LIFT_VAR, liftPx } from "../src/screens/dashboard/estop-lift.ts";

const read = (rel: string) => readFileSync(new URL(`../${rel}`, import.meta.url), "utf8");
const code = (rel: string) => read(rel).replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:"'`])\/\/[^\n]*/g, "$1");

const IDLE = {
  schema: 1, state: "idle", session_s: null, hp_pct: null, mp_pct: null, hp_status: null, mp_status: null, level: null,
  exp: null, exp_pct: null, exp_gained: null, exp_gained_range: null, exp_per_hour: null, exp_per_hour_range: null,
  levels_gained: null, levels_gained_min: null, unknown: true, partial: false, excluded: 0, unresolved: null,
  exp_reads: 0, exp_reads_ok: 0, read_errors: 0, mesos: null, run_limit_s: null, run_left_s: null,
};
const RUN = { ...IDLE, state: "running", session_s: 3900, level: 37, exp: 123456, exp_pct: 45.6, exp_gained: 70000,
  exp_gained_range: [70000, 70000], exp_per_hour: 64615, exp_per_hour_range: [64615, 64615], levels_gained: 1,
  levels_gained_min: 1, unknown: false, run_limit_s: 1800, run_left_s: 754 };

/* ---------------------------------------------------------------------------------------------- dash payload */
test("dash: the run's own limit and time left are read when valid, otherwise unknown (never 0 or invented)", () => {
  const d = normalizeDash(RUN)!;
  assert.equal(d.run_limit_s, 1800); assert.equal(d.run_left_s, 754);
  const none = normalizeDash(IDLE)!;
  assert.equal(none.run_limit_s, null); assert.equal(none.run_left_s, null);
  const bad = normalizeDash({ ...RUN, run_limit_s: 0, run_left_s: -3 })!;
  assert.equal(bad.run_limit_s, null); assert.equal(bad.run_left_s, null);
  assert.equal(normalizeDash({ ...RUN, run_limit_s: "1800" })!.run_limit_s, null);
  const old = { ...RUN } as Record<string, unknown>; delete old.run_limit_s; delete old.run_left_s;
  assert.equal(normalizeDash(old)!.run_left_s, null);                     // an older app: no field, unknown
});

/* ---------------------------------------------------------------------------------------------- KPI cards */
test("KPI cards: the four figures; unknown is '—', a lower bound '≥n' with its reason, a silent channel says so", () => {
  const empty = kpiView(null);
  assert.deepEqual(empty.kpis.map((k) => k.key), ["exp", "exp_h", "levels", "duration"]);
  assert.deepEqual(empty.kpis.map((k) => k.label), ["EXP gained", "EXP per hour", "Levels gained", "Session duration"]);
  assert.ok(empty.kpis.every((k) => k.value === UNKNOWN && k.sub === "Waiting for the bot"));
  const run = kpiView(normalizeDash(RUN));
  assert.deepEqual(run.kpis.map((k) => k.value), ["70,000", "64,615", "1", "1 h 05 min"]);
  assert.equal(run.kpis[3].sub, "Running");
  const part = kpiView(normalizeDash({ ...RUN, exp_gained: null, exp_gained_range: [5000, null], exp_per_hour: null,
    exp_per_hour_range: [4600, null], levels_gained: null, levels_gained_min: 1, partial: true }));
  assert.deepEqual(part.kpis.slice(0, 3).map((k) => k.value), ["≥5,000", "≥4,600", "≥1"]);
  assert.equal(part.kpis[0].sub, "A bound: part of the session was not read");
  assert.equal(part.kpis[2].sub, "A bound: a level-up may be uncounted");
  /* D-4: a range says it is one; a bound's or a range's tooltip adds the provider's latest note; levels proven after a
     break stay exact beside an EXP bound */
  const why = "EXP 37536 [59.02%] -> 37719 [59.31%]: 30.5 s without a reading";
  const ranged = kpiView(normalizeDash({ ...RUN, exp_gained: null, exp_gained_range: [14142, 14145], exp_per_hour: null,
    exp_per_hour_range: [13054, 13057], unresolved: null }));
  assert.deepEqual(ranged.kpis.slice(0, 3).map((k) => k.value), ["14,142-14,145", "13,054-13,057", "1"]);
  assert.deepEqual(ranged.kpis.slice(0, 3).map((k) => k.sub), ["A range: the readings fix it no closer", "By session time",
    "This session"]);
  assert.equal(ranged.kpis[0].title, "Gross EXP earned this session (a death's EXP loss is not deducted)");
  const broken = kpiView(normalizeDash({ ...RUN, exp_gained: null, exp_gained_range: [5000, null], exp_per_hour: null,
    exp_per_hour_range: [4600, null], partial: true, unresolved: why }));
  assert.deepEqual(broken.kpis.slice(0, 3).map((k) => k.value), ["≥5,000", "≥4,600", "1"]);
  assert.equal(broken.kpis[2].sub, "This session");
  assert.equal(broken.kpis[0].title, "Gross EXP earned this session (a death's EXP loss is not deducted). Latest note from "
    + `the EXP accounting: ${why}`);
  assert.equal(broken.kpis[2].title, "Levels gained this session, from the EXP accounting");
  const levelsLost = kpiView(normalizeDash({ ...RUN, exp_gained: null, exp_gained_range: [5000, null],
    exp_per_hour: null, exp_per_hour_range: [4600, null], levels_gained: null, levels_gained_min: 1, partial: true,
    unresolved: why }));                                  // review NIT: a levels bound carries the note too
  assert.equal(levelsLost.kpis[2].value, "≥1");
  assert.equal(levelsLost.kpis[2].sub, "A bound: a level-up may be uncounted");
  assert.equal(levelsLost.kpis[2].title, "Levels gained this session, from the EXP accounting. Latest note from the "
    + `EXP accounting: ${why}`);
  assert.equal(part.kpis[2].title, "Levels gained this session, from the EXP accounting");    // no note, none added
  const exactNote = kpiView(normalizeDash({ ...RUN, unresolved: "EXP 0 [5.00%] is impossible" }));   // never a proof
  assert.equal(exactNote.kpis[0].sub, "Gross EXP this session");
  assert.equal(exactNote.kpis[0].title, "Gross EXP earned this session (a death's EXP loss is not deducted)");
  const silent = kpiView(normalizeDash(RUN), { silent: true, ageMs: 4200 });
  assert.equal(silent.stale, true);
  assert.deepEqual(silent.kpis.map((k) => k.value), ["70,000", "64,615", "1", "1 h 05 min"]);   // kept, never blanked
  assert.ok(silent.kpis.every((k) => k.sub === "Stale - no update for 4 s"));
  const stopped = kpiView(normalizeDash({ ...RUN, state: "stopped" }));
  assert.equal(stopped.kpis[3].sub, "Stopped - the figures are kept");
});

test("character: level and EXP progress only from the status bar's reads; the amount only when present", () => {
  assert.deepEqual(characterView(null), { level: UNKNOWN, expPct: UNKNOWN, expAmount: null, progress: null, asOf: null });
  const c = characterView(normalizeDash(RUN));
  assert.equal(c.level, "37"); assert.equal(c.expAmount, "123,456 EXP"); assert.ok(Math.abs(c.progress! - 0.456) < 1e-9);
  assert.equal(c.asOf, null);                                             // running: current reads, no label
  assert.equal(characterView(normalizeDash({ ...RUN, exp: null })).expAmount, null);
});

/* review m6: after Stop the level and the EXP bar keep their last reads, labelled; the values are unchanged */
test("character: after Stop the level and EXP are labelled 'as of Stop' (same values); nothing read, no label", () => {
  const run = characterView(normalizeDash(RUN)); const stopped = characterView(normalizeDash({ ...RUN, state: "stopped" }));
  assert.equal(stopped.asOf, AS_OF_STOP);
  assert.deepEqual({ ...stopped, asOf: null }, run);
  assert.equal(characterView(normalizeDash({ ...IDLE, state: "stopped" })).asOf, null);
  for (const f of ["src/screens/dashboard.tsx", "src/screens/mini.tsx"]) {
    const t = code(f);
    assert.match(t, /\{c\.asOf && <small className="dashboard-asof">\{c\.asOf\}<\/small>\}/, f);
    assert.match(t, /label=\{c\.asOf \? `EXP · \$\{c\.asOf\}` : "EXP"\}/, f);
  }
});

/* ---------------------------------------------------------------------------------------------- remaining time */
test("time remaining: only from a real limit - the running run's own clock, or the configured Smart Patrol limit", () => {
  const run = normalizeDash(RUN);
  assert.deepEqual(remainingView(run, true, 30), { value: "12 min left", sub: "Run limit 30 min" });
  assert.deepEqual(remainingView(normalizeDash({ ...RUN, run_limit_s: null, run_left_s: null }), true, 30),
    { value: "No limit set", sub: null });
  assert.deepEqual(remainingView(normalizeDash(IDLE), true, 30), { value: UNKNOWN, sub: null });   // figures on their way
  assert.deepEqual(remainingView(null, false, 30), { value: UNKNOWN, sub: "Run limit 30 min, counted from Start" });
  assert.deepEqual(remainingView(null, false, null), { value: UNKNOWN, sub: null });               // another mode / none
  assert.deepEqual(remainingView(null, false, 0), { value: UNKNOWN, sub: null });
  assert.deepEqual(remainingView(null, false, "30"), { value: UNKNOWN, sub: null });
});

/* ---------------------------------------------------------------------------------------------- readiness */
test("readiness state: ready only for an answered '' of the current situation; refused / unanswered = not checked", () => {
  const got = (key: string, line: string): ReadinessLine => ({ key, line });
  const ok = (key: string): ReadinessVerdict => ({ key, ok: true });
  assert.equal(readinessStatus(true, true, "k", got("k", ""), ok("k")).state, "running");
  assert.equal(readinessStatus(false, false, "k", got("k", ""), ok("k")).state, "other_mode");
  assert.equal(readinessStatus(false, true, "k", null, null).state, "checking");
  assert.equal(readinessStatus(false, true, "k2", got("k", ""), ok("k")).state, "checking");      // asked for another situation
  assert.equal(readinessStatus(false, true, "k", got("k", ""), { key: "k", ok: false }).state, "not_checked");
  assert.equal(readinessStatus(false, true, "k", got("k", ""), ok("k")).state, "ready");
  assert.equal(readinessStatus(false, true, "k", got("k", READINESS_NOT_CHECKED), ok("k")).state, "not_checked");
  const nr = readinessStatus(false, true, "k", got("k", "Not ready to start: Character — not calibrated"), ok("k"));
  assert.deepEqual(nr, { state: "not_ready", line: "Not ready to start: Character — not calibrated" });   // in full
});

test("readiness row: a latched emergency stop shows 'Blocked by the emergency stop', never 'Ready to start'", () => {
  const src = read("src/screens/dashboard.tsx");
  assert.match(src, /const READY_LATCHED[^\n]*\["Blocked by the emergency stop", "bad", "Reset the emergency stop before Start"\]/);
  assert.match(src, /const latched = !!snap\.view\.estop;\s+const \[rWord, rTone, rSub\] = latched \? READY_LATCHED : READY\[ready\.state\];/);
  assert.ok(src.includes("{!latched && ready.state === \"not_ready\" && ready.detail && ("));
});

test("readiness asker: reports each answer's verdict with its situation (the line rule unchanged)", async () => {
  const verdicts: ReadinessVerdict[] = []; const shown: ReadinessLine[] = [];
  let reply = { ok: true, detail: "" };
  const io: AskerIO = { send: async () => reply, set: (f) => setTimeout(f, 0), clear: (t) => clearTimeout(t as number),
    now: () => 0, show: (r) => shown.push(r), verdict: (v) => verdicts.push(v) };
  const tick = () => new Promise((r) => setTimeout(r, 5));
  const a = new ReadinessAsker(io);
  a.update("k1", true); await tick();
  assert.deepEqual(verdicts, [{ key: "k1", ok: true }]); assert.deepEqual(shown, [{ key: "k1", line: "" }]);
  reply = { ok: false, detail: "open a map first" };
  a.update("k2", true); await tick();
  assert.deepEqual(verdicts.at(-1), { key: "k2", ok: false }); assert.deepEqual(shown.at(-1), { key: "k2", line: "" });
  a.stop();
});

/* ---------------------------------------------------------------------------------------------- the Mini */
test("Mini: the game connection and HP are its own; every other reading's problem is one of its messages", () => {
  assert.deepEqual(MINI_GRID, ["game", "hp"]);
});

/* ---------------------------------------------------------------------------------------------- Recent Activity */
test("Recent Activity: the app's own log events in customer wording; everything else is left out", () => {
  const ev = (msg: string, level = "INFO") => activityEvent(["18:38:27", level, msg]);
  assert.deepEqual(ev("bot opened for map 'The Forest South of Ellinia' (React shell)"),
    { key: "18:38:27|INFO|bot opened for map 'The Forest South of Ellinia' (React shell)", time: "18:38", text: "Bot opened for The Forest South of Ellinia", tone: "info" });
  assert.equal(ev("map recognised from the minimap title: The Forest South of Ellinia")!.text, "Map recognised: The Forest South of Ellinia");
  assert.equal(ev("map recognised from the minimap title (catalog, 3 pictures): 100040000 The Forest South of Ellinia")!.text,
    "Map recognised: The Forest South of Ellinia");
  assert.equal(ev("map chosen by hand (not verified): Ant Tunnel I -> setup 'ant1'")!.text, "Map chosen by hand: Ant Tunnel I (not verified)");
  assert.equal(ev("smart patrol run started WITH GAME INPUT: map 100040000, 1800 s, keys ['left', 'right']")!.text,
    "Smart Patrol started, run limit 30 min");
  assert.equal(ev("smart patrol run started (no keys are sent): map 100040000")!.text, "Smart Patrol started without game input (no keys)");
  assert.equal(ev("smart patrol run stopped: run limit reached")!.text, "Smart Patrol stopped: run limit reached");
  assert.equal(ev("HP potion worked: 42% -> 88%")!.text, "HP potion used: 42% to 88%");
  assert.deepEqual([ev("EMERGENCY STOP: F12", "WARNING")!.text, ev("EMERGENCY STOP: F12", "WARNING")!.tone], ["Emergency stop: F12", "bad"]);
  assert.equal(ev("emergency stop reset by the user")!.text, "Emergency stop reset");
  assert.equal(ev("Lie Detector window detected (template) - farm stopped, alerting", "WARNING")!.tone, "bad");
  assert.equal(ev("START FARM refused (smart patrol): the character is not calibrated", "WARNING")!.text,
    "Start refused: the character is not calibrated");
  assert.equal(ev("markers on the game window: on (hidden from the bot's capture)")!.text, "Detection overlay turned on");
  assert.equal(ev("farm loop latched stop: HP below 30%")!.tone, "bad");
  // developer lines and anything unknown: left out (they stay in Logs)
  for (const m of ["UI command farm.start: accepted - started", "UI command map.change: REJECTED - busy", "rb8 thread: 12 ms",
                   "registration confirmed (1,-53)", "", "something new"]) assert.equal(ev(m), null, m);
  assert.equal(ev("an unknown failure", "ERROR"), null);                  // an unknown error is not invented into an event
});

test("Recent Activity: the card keeps the events it has seen, newest last, bounded, each once", () => {
  const tail = (n: number) => Array.from({ length: n }, (_, i) => [`18:0${i}:00`, "INFO", `map chosen: Map ${i}`] as [string, string, string]);
  const a = mergeActivity([], [...tail(3), ["18:09:00", "INFO", "UI command x: accepted - y"]]);
  assert.deepEqual(a.map((e) => e.text), ["Map chosen: Map 0", "Map chosen: Map 1", "Map chosen: Map 2"]);
  assert.equal(mergeActivity(a, tail(3)), a);                             // nothing new: the same list (no re-render)
  const more = Array.from({ length: 12 }, (_, i) => [`19:${String(i).padStart(2, "0")}:00`, "INFO", `map chosen: M${i}`] as [string, string, string]);
  const b = mergeActivity(a, more);
  assert.equal(b.length, ACTIVITY_MAX); assert.equal(b.at(-1)!.text, "Map chosen: M11");
});

/* ---------------------------------------------------------------------------------------------- System Resources */
test("System Resources: the app's measured CPU and RAM; 'Measuring...' before two samples, '—' with the reason", () => {
  assert.equal(normalizeResources(null), null); assert.equal(normalizeResources({ on: "yes" }), null);
  assert.deepEqual(resourcesView(null).cpu, MEASURING);
  const first = normalizeResources({ schema: 1, on: true, available: true, cpu_pct: null, ram_mb: 412, processes: 4, cpus: 16,
    interval_s: 5, reason: null });
  const v1 = resourcesView(first);
  assert.equal(v1.cpu, MEASURING); assert.equal(v1.cpuBar, null); assert.equal(v1.ram, "412 MiB");
  assert.equal(v1.ramSub, "Physical memory (private working set), 4 processes"); assert.equal(v1.ramTip, RAM_TIP);
  assert.ok(v1.ramSub.length <= 60, "about one line: the Task Manager mapping is in the tooltip");
  assert.equal(v1.note, "Sampled every 5 s while this card is shown");
  const v2 = resourcesView({ ...first!, cpu_pct: 3.25 });
  assert.equal(v2.cpu, "3.3%"); assert.equal(v2.cpuSub, "Share of all 16 logical processors, about a 5 s average"); assert.ok(Math.abs(v2.cpuBar! - 0.0325) < 1e-9);
  const na = resourcesView(normalizeResources({ on: true, available: false, reason: "the app's processes could not be read" }));
  assert.deepEqual([na.cpu, na.ram, na.cpuSub], [UNKNOWN, UNKNOWN, "Not available: the app's processes could not be read"]);
  assert.equal(resourcesView(normalizeResources({ on: false, available: null })).cpu, MEASURING);
  assert.equal(memoryText(1536), "1,536 MiB"); assert.equal(memoryText(12.4), "12 MiB");
});

/* INV-66: the RAM figure is physical memory (the private working set), named with its unit and its Task Manager column;
   a reading without it (Windows did not report it for every process) is "—", never another counter */
test("System Resources: the RAM figure says what it is, which Task Manager column matches, and MiB", () => {
  assert.equal(RAM_WHAT, "Physical memory (private working set)");
  assert.match(RAM_TASK_MANAGER, /Memory column/); assert.match(RAM_TASK_MANAGER, /Processes/);
  assert.match(RAM_TASK_MANAGER, /Details tab: add up the app's MSFarmBot row and its QtWebEngineProcess rows/);
  assert.match(RAM_TASK_MANAGER, /during a run leave out the second MSFarmBot row \(the key-release guard\)/);
  assert.match(RAM_TASK_MANAGER, /"MB" is MiB/); assert.match(RAM_TASK_MANAGER, /key-release guard/);
  const none = resourcesView(normalizeResources({ on: true, available: true, cpu_pct: 2, ram_mb: null, processes: 3, cpus: 8 }));
  assert.deepEqual([none.cpu, none.ram], ["2.0%", UNKNOWN]);
  assert.equal(none.ramSub, "Not available: not reported for every app process"); assert.equal(none.ramTip, RAM_NA_TIP);
  assert.ok(RAM_TIP.includes(RAM_TASK_MANAGER));
  assert.equal(resourcesView(refusedResources("open a map first")).ramTip, null);
  // the tooltip goes on the existing RAM meter through the design system's tooltip attribute: no CSS or layout change
  assert.match(code("src/screens/dashboard.tsx"), /<div className="dashboard-meter" data-ds-tip=\{v\.ramTip \?\? undefined\}>/);
  assert.doesNotMatch(code("src/screens/dashboard/resources.ts"), /Private Bytes\)|\bGB\b`/);
});

test("System Resources: sampling is asked only while the card is shown and the page visible; off on unmount", () => {
  const sent: boolean[] = []; const sw = new ResourcesSwitch((on) => sent.push(on));
  sw.update(true, false); assert.deepEqual(sent, []);                     // hidden at mount: nothing asked
  sw.update(true, true); sw.update(true, true); assert.deepEqual(sent, [true]);
  sw.update(true, false); assert.deepEqual(sent, [true, false]);          // the page was hidden
  sw.update(true, true); sw.update(false, false); assert.deepEqual(sent, [true, false, true, false]);   // unmounted
  const never = new ResourcesSwitch((on) => sent.push(on)); never.update(false, false);
  assert.equal(sent.length, 4);                                           // never switched on: nothing to switch off
  const hook = code("src/screens/dashboard/use-resources.ts");
  assert.match(hook, /document\.addEventListener\("visibilitychange", onVis\)/);
  assert.match(hook, /return \(\) => \{ alive = false; document\.removeEventListener\("visibilitychange", onVis\); sw\.update\(false, false\); off\(\); \};/);
  assert.doesNotMatch(hook, /setInterval|replay: true/);                  // no page-side polling, no old reading replayed
  // only the Desktop / Compact card mounts it; the Mini never does
  assert.match(code("src/screens/dashboard.tsx"), /const v = resourcesView\(useResources\(\)\);/);
  assert.doesNotMatch(code("src/screens/mini.tsx"), /useResources|ResourcesCard|resources/);
});

/* review m5: a refused or unanswered dash.resources never leaves "Measuring..." on screen */
test("System Resources: a refused or unanswered request to measure is said, with the app's reason", () => {
  const v = resourcesView(refusedResources("open a map first"));
  assert.deepEqual([v.cpu, v.ram, v.cpuSub, v.cpuBar], [UNKNOWN, UNKNOWN, "Not measured: open a map first", null]);
  assert.equal(resourcesView(refusedResources("  ")).cpuSub, "Not measured: no reason given");
  assert.equal(resourcesView(refusedResources("no reply from the app")).ramSub, "Not measured: no reply from the app");
  assert.notEqual(v.cpu, MEASURING);
  // a later reading replaces it (the push is normalised as before)
  assert.equal(resourcesView(normalizeResources({ on: true, available: true, cpu_pct: 1, ram_mb: 10, processes: 2, cpus: 4 })).cpu, "1.0%");
  const hook = code("src/screens/dashboard/use-resources.ts");
  assert.match(hook, /if \(!on \|\| !alive\) return;\s*if \(!reply\.ok\) setR\(refusedResources\(reply\.detail\)\);/);
  // re-check m5: a later accepted "on" clears the refusal (back to "Measuring..."), never a reading that already arrived
  assert.match(hook, /else setR\(\(cur\) => \(cur\?\.refused \? null : cur\)\);/);
});

/* ---------------------------------------------------------------------------------------------- floating layers (B1) */
test("floating layers: the update notice and the toasts are kept above the Dashboard's and the Mini's control row", () => {
  assert.equal(liftPx(700, 800), 100); assert.equal(liftPx(699.2, 800), 101); assert.equal(liftPx(900, 800), 0);
  assert.equal(LIFT_VAR, "--dashboard-estop-lift"); assert.equal(LIFT_CLASS, "dashboard-estop-lift");
  const lift = code("src/screens/dashboard/estop-lift.ts");
  assert.match(lift, /closest<HTMLElement>\("\[data-estop-zone\]"\)/);                 // it measures the e-stop row itself
  assert.match(lift, /root\.classList\.remove\(LIFT_CLASS\);\s*root\.style\.removeProperty\(LIFT_VAR\);/);  // gone on unmount
  // re-check N1: also measured again when the scroll region changes size (the header above it changed)
  assert.match(lift, /ro\.observe\(el\.closest<HTMLElement>\("\.app-shell__content"\) \?\? document\.body\);/);
  assert.match(lift, /return \(\) => \{\s*ro\.disconnect\(\);/);                     // every observed element released
  // both control rows publish it, from inside their [data-estop-zone]
  const dash = code("src/screens/dashboard.tsx");
  assert.match(dash, /useEstopLift\(row\);/); assert.match(dash, /<div className="dashboard-controls" ref=\{row\}>/);
  const mini = code("src/screens/mini.tsx");
  assert.match(mini, /useEstopLift\(controls\);/);
  assert.match(mini, /<div className="mini-dashboard__controls" role="region" aria-label="Controls" data-estop-zone="" ref=\{controls\}>/);
  // the two layers are found by their wrappers (screens/update is not edited)
  const app = code("src/App.tsx");
  assert.match(app, /\{UpdatePlugin && <div id="app-update"><UpdatePlugin \/><\/div>\}/);
  assert.match(app, /<div id="app-toasts"><Toaster \/><\/div>/);
  const css = read("src/screens/dashboard/dashboard.css");
  assert.match(css, /\.dashboard-estop-lift #app-update > div \{\s*bottom: calc\(var\(--dashboard-estop-lift\) \+ var\(--ds-space-2\)\);\s*\}/);
  // re-check N2: when the stack does not fit, the OLDEST toasts are cut (the newest is listed last, bridge/toasts.ts)
  assert.match(css, /\.dashboard-estop-lift #app-toasts > div \{\s*max-height: calc\(100% - var\(--dashboard-estop-lift\) - var\(--ds-space-4\)\);\s*overflow: hidden;\s*justify-content: flex-end;\s*\}/);
});

/* ---------------------------------------------------------------------------------------------- the Mini's labels (m2) */
test("Mini controls: no button narrower than its label; a narrow window puts the Emergency stop on its own line", () => {
  const css = read("src/screens/dashboard/dashboard.css");
  assert.match(css, /\.mini-dashboard__controls \{\s*display: flex;\s*flex: none;\s*flex-wrap: wrap;/);
  assert.match(css, /\.mini-dashboard__controls \.ds-btn \{\s*flex: 1 1 0;\s*min-width: max-content;/);
  assert.match(css, /\.mini-dashboard__controls > \.ds-btn:last-child \{\s*flex-grow: 1\.4;\s*\}/);
  // the shared button's own label rule (W1 item R-7): never cut, it wraps (tests/onboarding.test.ts checks the markup)
  assert.match(code("src/components/controls.tsx"), /<AlertTriangle \/><span className="whitespace-normal">\{label\}<\/span>/);
});

/* ---------------------------------------------------------------------------------------------- tile problems (m3) */
test("tile problems: the Desktop lists the problems of the tiles it does not show, by the Mini's rule", () => {
  const t = (key: string, title: string, value: string, tone: "ok" | "warn" | "bad" | "idle" | "info") => ({ key, title, value, tone });
  const tiles = [t("game", "Game", "Not connected", "warn"), t("character", "Character", "Not visible", "warn"),
    t("monsters", "Monsters", UNKNOWN, "idle"), t("hp", "HP", UNKNOWN, "idle"), t("map", "Map check", "Different map", "warn"),
    t("area", "Smart Patrol", "Cosmic client only", "bad")];
  assert.deepEqual(DESKTOP_TILES, ["game", "character", "hp", "map"]);
  assert.deepEqual(tileNotes(tiles, DESKTOP_TILES), [{ tone: "warn", text: "Smart Patrol: Cosmic client only" }]);
  const both = [...tiles.slice(0, 5), t("monsters", "Monsters", "Not readable", "warn"), tiles[5]];
  assert.deepEqual(tileNotes(both, DESKTOP_TILES), [{ tone: "warn", text: "Monsters: Not readable · Smart Patrol: Cosmic client only" }]);
  assert.deepEqual(tileNotes(tiles.map((x) => ({ ...x, tone: "ok" as const })), DESKTOP_TILES), []);
  // one rule: the Mini's tile part is the same function over its own grid
  const mini = miniNotes({ tone: "info", detail: "x", tiles }, false);
  assert.deepEqual(mini, tileNotes(tiles, MINI_GRID));
  const dash = code("src/screens/dashboard.tsx");
  assert.match(dash, /const notes = tileNotes\(s\.tiles, DESKTOP_TILES\);/);
  assert.match(dash, /\{notes\.map\(\(n\) => \(\s*<AlertBanner key=\{n\.text\} tone="warning" icon=\{TriangleAlert\} role="status" className="dashboard-readiness">\{n\.text\}<\/AlertBanner>/);
});

/* ---------------------------------------------------------------------------------------------- one emergency stop */
test("one emergency stop: the Dashboard and the Mini in their control rows; the header has none there; others keep theirs", () => {
  const app = code("src/App.tsx");
  // the header: the update age and the F12 notice on the Dashboard; the shared EstopBar (with its button) on the others
  // Session History (0.1.7): the Dashboard's full F12 note plus the Emergency stop every other screen keeps
  assert.match(app, /<div className="ml-auto">\{dashboard \? <F12Hint \/> : history \? \([\s\S]*?<F12Hint \/>\{latched \? <ResetEstopButton small label="Reset e-stop" className="shrink-0" \/> : <EstopButton small className="shrink-0" \/>\}[\s\S]*?\) : <EstopBar latched=\{latched\} \/>\}<\/div>/);
  assert.match(app, /const dashboard = !screen;/);
  assert.match(app, /\{fresh && !history && <FreshPill f=\{fresh\} \/>\}/);   // History: its data is the history file, not the status
  assert.equal(app.match(/<EstopBar /g)?.length, 1);
  // the waiting page and every dialog keep their own Emergency stop
  assert.match(app, /function Waiting\(\)[\s\S]*?<EstopButton small label="Emergency stop \(F12\)" \/>/);
  assert.match(app, /function ModalFooter[\s\S]*?\{latched \? <ResetEstopButton small label="Reset e-stop" className="shrink-0" \/> : <EstopButton small className="shrink-0" \/>\}/);
  // the Mini returns before the header: its one e-stop is its own
  assert.match(app, /if \(layout === "mini"\) return <MiniView s=\{model\} snap=\{snap\} stale=\{stale\} fresh=\{fresh\} \/>;/);
  const controls = code("src/components/controls.tsx");
  const hint = controls.slice(controls.indexOf("export function F12Hint"), controls.indexOf("export function EstopBar"));
  assert.match(hint, /\{F12_TEXT\}/); assert.doesNotMatch(hint, /Button|act\(/);
  // the Dashboard: exactly one Emergency stop (or its Reset), in the sticky control area; the Mini: in its bottom row
  const dash = code("src/screens/dashboard.tsx");
  assert.equal(dash.match(/<EstopButton |<ResetEstopButton /g)?.length, 2);
  assert.match(dash, /\{latched \? <ResetEstopButton big label="Reset emergency stop" \/> : <EstopButton big label="Emergency stop \(F12\)" \/>\}/);
  assert.match(dash, /<StickyActionBar className="dashboard-controlbar" role="region" aria-label="Controls" data-estop-zone="">/);
  const mini = code("src/screens/mini.tsx");
  assert.equal(mini.match(/<EstopButton |<ResetEstopButton /g)?.length, 2);
  // the control bar is never dimmed with stale cards, and stays at the bottom of the scroll region; System resources
  // (its own channel and freshness) is not dimmed with the game status either (owner, final visual polish 2026-12-09)
  const css = read("src/screens/dashboard/dashboard.css");
  assert.match(css, /\.dashboard-content\[data-stale="true"\] > :not\(\.dashboard-controlbar\):not\(\.dashboard-secondary\),\s*\.dashboard-content\[data-stale="true"\] > \.dashboard-secondary > :not\(\.dashboard-resources\) \{\s*opacity: 0\.45;\s*filter: grayscale\(1\);\s*\}/);
  assert.match(dash, /<Card as="section" className="dashboard-card dashboard-resources" aria-labelledby="dash-resources">/);
  assert.equal((css.match(/data-stale/g) ?? []).length, 4, "the stale rules: the two card selectors, the KPI text, the Mini panel");
  assert.match(app, /<div className=\{cn\("app-shell__body", stale && !dashboard && !history && "opacity-45 grayscale"\)\}>/);
});

/* ---------------------------------------------------------------------------------------------- scope */
test("scope: no Mesos, no kill count, no mock values; no animation, transition, blur or backdrop filter", () => {
  for (const f of ["src/screens/dashboard.tsx", "src/screens/mini.tsx", "src/screens/dashboard/activity.ts",
                   "src/screens/dashboard/resources.ts", "src/screens/dashboard/use-resources.ts"]) {
    const t = code(f);
    assert.doesNotMatch(t, /mesos|kills?\b|kill count|fixture|sample data|mock/i, f);
  }
  const css = read("src/screens/dashboard/dashboard.css").replace(/\/\*[\s\S]*?\*\//g, "");
  assert.doesNotMatch(css, /animation|transition|backdrop-filter|blur\(|@keyframes/);
  // the owner's accent variables, exactly as given (B.4)
  for (const [k, v] of [["exp", "#b779ff"], ["rate", "#56baff"], ["levels", "#ffd166"], ["duration", "#52dfa3"], ["hp", "#ef476f"],
                        ["mp", "#3498ff"], ["exp-bar", "#a855f7"]]) assert.match(css, new RegExp(`--dashboard-${k}-accent: ${v};`));
  // the owner's grid (B.2), verbatim
  assert.match(css, /\.dashboard-kpis \{\s*display: grid;\s*grid-template-columns: repeat\(4, minmax\(0, 1fr\)\);\s*gap: 16px;\s*\}/);
  assert.match(css, /\.dashboard-controls \{\s*display: grid;\s*grid-template-columns:\s*minmax\(0, 1fr\)\s*minmax\(0, 1fr\)\s*minmax\(0, 1\.4fr\);\s*gap: 12px;\s*\}/);
  // final visual polish: the ~30 px KPI figure is a scoped value on the full layout only (Compact 26 px, narrow 20 px)
  assert.match(css, /\.dashboard-kpi__value \{\s*font-size: 30px;/);
  assert.equal((css.match(/font-size: 30px/g) ?? []).length, 1);
  assert.match(css, /@container dashboard \(width < 1100px\) \{[^@]*\.dashboard-kpi__value \{ font-size: var\(--ds-fs-display\); \}/);
  assert.match(css, /@container dashboard \(width < 600px\) \{[^@]*\.dashboard-kpi__value \{ font-size: var\(--ds-fs-3xl\); \}/);
  // developer items only in a development build, BEFORE the controls (review B2: the control area is the last row, so
  // an expanded developer section can never push the sticky bar's e-stop off screen); every part inside a
  // PartBoundary (review m1; re-check m1: each card of the third row on its own, so a fault in System resources or Recent
  // activity never hides Session information's readiness line; final re-check R1: Character status and Current map on
  // their own too, so a map-card fault never hides the HP reading and a character-card fault never hides the map check),
  // the control area outside all of them
  const dash = code("src/screens/dashboard.tsx");
  assert.match(dash, /\{!release && <PartBoundary label="The developer section"><DeveloperSection snap=\{snap\} lab=\{lab\} \/><\/PartBoundary>\}\s*<ControlArea snap=\{snap\} \/>\s*<\/div>\s*<\/DsScope>/);
  const body = dash.slice(dash.indexOf('<div className="dashboard-content"'), dash.indexOf("<ControlArea snap={snap} />"));
  assert.equal(body.match(/<PartBoundary /g)?.length, 7);
  assert.equal(body.match(/<\/PartBoundary>/g)?.length, 7);
  assert.match(body, /<div className="dashboard-primary">\s*<PartBoundary label="Character status"><CharacterCard s=\{model\} \/><\/PartBoundary>\s*<PartBoundary label="Current map">\s*<MapCard [^>]*\/>\s*<\/PartBoundary>\s*<\/div>/);
  assert.match(body, /<div className="dashboard-secondary">\s*<PartBoundary label="Session information"><SessionCard snap=\{snap\} model=\{model\} \/><\/PartBoundary>\s*<PartBoundary label="System resources"><ResourcesCard \/><\/PartBoundary>\s*<PartBoundary label="Recent activity"><ActivityCard log=\{snap\.log\} \/><\/PartBoundary>\s*<\/div>/);
  for (const part of ["<KpiRow />", "<CharacterCard ", "<MapCard ", "<SessionCard ", "<ResourcesCard />", "<ActivityCard "]) {
    const at = body.indexOf(part); assert.ok(at > 0, part);
    assert.ok(body.lastIndexOf("<PartBoundary ", at) > body.lastIndexOf("</PartBoundary>", at), `${part} is inside a boundary`);
  }
  assert.match(dash, /export class PartBoundary extends Component/);
  // re-check m1, the Mini: only the vitals and the session figures are inside a boundary; the stale banner and every
  // safety message render outside, so a fault in either reading leaves them (and the control row) on screen
  const mini = code("src/screens/mini.tsx");
  const scroll = mini.slice(mini.indexOf('<div className="mini-dashboard__scroll">'), mini.indexOf('<div className="mini-dashboard__controls"'));
  assert.equal(scroll.match(/<PartBoundary /g)?.length, 2);
  assert.match(scroll, /<PartBoundary key="grid" label="Level, HP, MP and EXP"><MiniVitals s=\{s\} stale=\{!!stale\} \/><\/PartBoundary>/);
  assert.match(scroll, /<PartBoundary key="session" label="The session figures"><MiniSession stale=\{!!stale\} \/><\/PartBoundary>/);
  for (const banner of ['<AlertBanner key="stale"', '<AlertBanner key={i} tone="danger"', '<AlertBanner key={i} tone="warning"']) {
    const at = scroll.indexOf(banner); assert.ok(at > 0, banner);
    assert.ok(scroll.lastIndexOf("<PartBoundary ", at) <= scroll.lastIndexOf("</PartBoundary>", at), `${banner} is outside every boundary`);
  }
  assert.ok(mini.indexOf("<PartBoundary") > mini.indexOf('<div className="mini-dashboard__scroll">'));   // none around the scroll part
  assert.match(dash, /static getDerivedStateFromError\(\) \{ return \{ failed: true \}; \}/);
});
