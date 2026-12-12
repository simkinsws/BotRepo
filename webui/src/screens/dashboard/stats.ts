/* The session statistics of the Dashboard and the Mini Dashboard (F-15): the "dash" channel's payload
   (msbot/ui/dashboard_commands.py, from msbot.dashboard_stats.DashboardSnapshot), its check and its display text.
   Pure (no React, no bridge): unit-tested in webui/tests/dashboard.test.ts.

   Rules (the provider's):
   - null is UNKNOWN: it is shown as "—", never as 0;
   - a range [lo, hi] holds the true figure; hi null = partial (only the lower bound is known): "at least lo";
   - nothing is estimated here. Rounding for display goes the honest way: a lower bound down, an upper bound up;
   - Mesos are not read by the app (optional F-15 item, not implemented): "not available", never a number.

   Display honesty (WP2, 2026-12-09):
   - G2: MP is the status snapshot's MP reading (view.mp: the HP tile's rules, 0.8 s, game in front), never the
     channel's mp_pct, which is the latest update only and is kept after Stop and through stalls;
   - G9: a silent channel (no push for more than 3 s; it pushes every second while a map is open) marks the figures
     stale with their age; every value stays (they are cumulative and were valid when sent). The silence itself is
     judged by honesty.dashSilence (the caller passes it in: this module stays import-free). */

export type DashSessionState = "idle" | "running" | "stopped";
export type Range = [lo: number, hi: number | null];

/* channel "dash" (schema 1): one full state, at most once per second while a map is open */
export interface DashState {
  schema: number;
  state: DashSessionState;          // idle: no farm session yet (or reset); running; stopped: the figures stay
  session_s: number | null;         // session duration (farm start -> now; frozen at stop)
  hp_pct: number | null; mp_pct: number | null;
  hp_status: string | null; mp_status: string | null;     // why a value is unknown (msbot.observation.Status)
  level: number | null;             // current level (display only)
  exp: number | null;               // current EXP value and EXP % (the latest confirmed status-bar value)
  exp_pct: number | null;
  exp_gained: number | null;        // gross session EXP, only when exact
  exp_gained_range: Range | null;
  exp_per_hour: number | null;      // by elapsed session time, only when exact
  exp_per_hour_range: Range | null;
  levels_gained: number | null;     // only when every step is determined
  levels_gained_min: number | null; // a lower bound
  unknown: boolean;                 // no confirmed EXP value yet
  partial: boolean;                 // only lower bounds (a stretch was not accounted)
  unresolved: string | null;        // the provider's reason; never used to infer exactness
  exp_reads: number; exp_reads_ok: number; read_errors: number;
  run_limit_s: number | null;       // the running Smart Patrol input run's own time limit (null: none / not running)
  run_left_s: number | null;        // and the time left of it, from the run's own clock
}

type Obj = Record<string, unknown>;
const isObj = (x: unknown): x is Obj => typeof x === "object" && x !== null && !Array.isArray(x);
const num = (x: unknown): number | null => (typeof x === "number" && Number.isFinite(x) ? x : null);
const count = (x: unknown): number => (typeof x === "number" && Number.isInteger(x) && x >= 0 ? x : 0);
const str = (x: unknown): string | null => (typeof x === "string" && x ? x : null);
const positive = (x: unknown): number | null => { const n = num(x); return n !== null && n > 0 ? n : null; };
const nonNegative = (x: unknown): number | null => { const n = num(x); return n !== null && n >= 0 ? n : null; };
const STATES: DashSessionState[] = ["idle", "running", "stopped"];

/** [lo, hi] with lo a number and hi a number >= lo or null; anything else is unknown (null). */
export function normalizeRange(x: unknown): Range | null {
  if (!Array.isArray(x) || x.length !== 2) return null;
  const lo = num(x[0]);
  if (lo === null) return null;
  if (x[1] === null) return [lo, null];
  const hi = num(x[1]);
  return hi !== null && hi >= lo ? [lo, hi] : null;
}

/** The "dash" payload, checked field by field. A field that is not understood is unknown (null), never 0; a payload
    that is not understood at all is null (nothing shown). */
export function normalizeDash(raw: unknown): DashState | null {
  if (!isObj(raw) || !STATES.includes(raw.state as DashSessionState)) return null;
  return {
    schema: count(raw.schema), state: raw.state as DashSessionState, session_s: num(raw.session_s),
    hp_pct: num(raw.hp_pct), mp_pct: num(raw.mp_pct), hp_status: str(raw.hp_status), mp_status: str(raw.mp_status),
    level: num(raw.level), exp: num(raw.exp), exp_pct: num(raw.exp_pct),
    exp_gained: num(raw.exp_gained), exp_gained_range: normalizeRange(raw.exp_gained_range),
    exp_per_hour: num(raw.exp_per_hour), exp_per_hour_range: normalizeRange(raw.exp_per_hour_range),
    levels_gained: num(raw.levels_gained), levels_gained_min: num(raw.levels_gained_min),
    unknown: raw.unknown !== false, partial: raw.partial === true, unresolved: str(raw.unresolved),
    exp_reads: count(raw.exp_reads), exp_reads_ok: count(raw.exp_reads_ok), read_errors: count(raw.read_errors),
    run_limit_s: positive(raw.run_limit_s), run_left_s: nonNegative(raw.run_left_s),
  };
}

/* ------------------------------------------------------------------------------------------------ display text */
export const UNKNOWN = "—";
export const MESOS_TEXT = "not available";

/** 1234567 -> "1,234,567" (whole numbers; the caller chooses the rounding). */
export function grouped(n: number): string {
  const s = String(Math.abs(Math.trunc(n)));
  return (n < 0 && Math.trunc(n) !== 0 ? "-" : "") + s.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
}

type Round = "near" | "down" | "up";
const rounded = (n: number, r: Round) => (r === "down" ? Math.floor(n) : r === "up" ? Math.ceil(n) : Math.round(n));

/** An exact value, else a range (a lower bound when hi is null), else unknown. short: "≥" instead of "at least ". */
export function figure(exact: number | null, range: Range | null, short = false): string {
  if (exact !== null) return grouped(rounded(exact, "near"));
  if (range === null) return UNKNOWN;
  const [lo, hi] = range;
  const l = grouped(rounded(lo, "down"));
  if (hi === null) return (short ? "≥" : "at least ") + l;
  const h = grouped(rounded(hi, "up"));
  return l === h ? l : `${l}-${h}`;
}

export function percent(v: number | null, decimals = 0): string {
  return v === null ? UNKNOWN : `${v.toFixed(decimals)}%`;
}

/** Why HP / MP is unknown (msbot.observation.Status), for a sub-line or a tooltip. */
export function vitalWhy(state: DashSessionState | null, status: string | null): string {
  if (state === null || state === "idle") return "Shown while farming";
  switch (status) {
    case "NOT_CONFIGURED": return "Bar not calibrated";
    case "SKIPPED": return "No game picture";
    case "EMPTY_OR_MISALIGNED": return "Bar not readable now";
    case "OUT_OF_FRAME": return "Bar outside the game picture";
    case "ERROR": return "Bar could not be read";
    case null: return "Not read yet";
    default: return "Not readable";
  }
}

/** 45 -> "45 s", 750 -> "12 min", 3930 -> "1 h 05 min" (whole units, rounded down). */
export function duration(s: number | null): string {
  if (s === null || s < 0) return UNKNOWN;
  const t = Math.floor(s);
  if (t < 60) return `${t} s`;
  const m = Math.floor(t / 60);
  if (m < 60) return `${m} min`;
  return `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")} min`;
}

export interface StatRow { key: string; label: string; value: string; title?: string; why?: string; faint?: boolean }
export interface StatsView {
  state: DashSessionState | null;
  header: string;                   // "waiting for the bot" / "starts with Start" / "running · 12 min" / "stopped · 12 min"
                                    // + " · stale, no update for 5 s" when the channel is silent (G9)
  stale: boolean;                   // the channel is silent: the figures are shown as old (never blanked)
  rows: StatRow[];                  // the Dashboard's rows, in order
  progress: number | null;          // EXP % as 0..1 for a bar (null: unknown)
  note: string | null;              // why the EXP figures are only bounds, or not read yet
  noteTitle: string | null;         // the provider's own reason (tooltip)
}

const gainedText = (d: DashState | null, short: boolean) => (d ? figure(d.exp_gained, d.exp_gained_range, short) : UNKNOWN);
const perHourText = (d: DashState | null, short: boolean) => (d ? figure(d.exp_per_hour, d.exp_per_hour_range, short) : UNKNOWN);
const levelsText = (d: DashState | null, short: boolean) => (!d ? UNKNOWN : d.levels_gained !== null ? grouped(d.levels_gained)
  : d.levels_gained_min !== null ? (short ? "≥" : "at least ") + grouped(d.levels_gained_min) : UNKNOWN);
const levelText = (d: DashState | null) => (d && d.level !== null ? grouped(d.level) : UNKNOWN);
const pctText = (d: DashState | null) => (d ? percent(d.exp_pct, 2) : UNKNOWN);

/** The MP reading of the status snapshot (view.mp, G1 / G2): its value only when fresh, otherwise "—" / "Waiting" and
    the reason. null: the status has no MP reading (an older app). */
export interface MpReading { value: string; sub: string; kind?: string }
const mpValue = (mp: MpReading | null) => (mp ? mp.value : UNKNOWN);
const mpWhy = (mp: MpReading | null) => (!mp ? "Not reported by the app" : mp.kind !== "fresh" ? mp.sub || undefined : undefined);

/* A reading's state in one short word beside its label where only a label and a value fit (the Mini's grid, the MP
   row and cell; WP2 review m2): "HP · Stale", "MP · Paused", "Monsters · Unavailable". Only when the value is "—"; a
   fresh reading and the other tiles keep their plain title. (Here rather than in honesty.ts: this module stays
   import-free for the node tests, and the Mini imports it.) */
export const READING_WORD: Record<string, string> = { stale: "Stale", paused: "Paused", unavailable: "Unavailable" };
export function withState(title: string, kind: string | undefined, value: string): string {
  const w = kind ? READING_WORD[kind] : undefined;
  return w && value === UNKNOWN ? `${title} · ${w}` : title;
}
const mpLabel = (label: string, mp: MpReading | null) => (mp ? withState(label, mp.kind, mp.value) : label);

/** The channel's silence (G9, honesty.dashSilence): silent = no push for more than 3 s; ageMs = since the last push. */
export interface Silence { silent: boolean; ageMs: number | null }

/** The rows of the Dashboard's session statistics card. d null = no data from the app yet. mp: the status snapshot's MP
    reading (G2). silence: the channel's silence (G9). */
export function statsView(d: DashState | null, mp: MpReading | null = null, silence: Silence | null = null): StatsView {
  const state = d?.state ?? null;
  const stale = d !== null && !!silence?.silent;
  const header = (d === null ? "waiting for the bot" : d.state === "idle" ? "starts with Start"
    : `${d.state} · ${duration(d.session_s)}`)
    + (stale ? ` · stale, no update for ${Math.floor((silence?.ageMs ?? 0) / 1000)} s` : "");
  const progress = d && d.exp !== null && d.exp_pct !== null ? `${grouped(d.exp)} (${pctText(d)})` : UNKNOWN;
  const rows: StatRow[] = [
    { key: "exp", label: "EXP this session", value: gainedText(d, false),
      title: "Gross EXP earned this session (a death's EXP loss is not deducted)" },
    { key: "exp_h", label: "EXP per hour", value: perHourText(d, false), title: "EXP this session per hour of session time" },
    { key: "levels", label: "Levels gained", value: levelsText(d, false) },
    { key: "level", label: "Level", value: levelText(d) },
    { key: "progress", label: "EXP progress", value: progress, title: "Current EXP and EXP % of this level, as the game shows them" },
    { key: "mp", label: mpLabel("MP", mp), value: mpValue(mp), why: mpWhy(mp) },
    { key: "mesos", label: "Mesos", value: MESOS_TEXT, faint: true, title: "Mesos are not read by the app" },
  ];
  let note: string | null = null;
  if (d && d.state !== "idle") {
    if (d.partial) note = "Part of the session could not be read: the EXP figures are lower bounds.";
    else if (d.unknown) note = "The EXP bar has not been read yet.";
  }
  return { state, header, stale, rows, progress: d && d.exp_pct !== null ? Math.max(0, Math.min(1, d.exp_pct / 100)) : null,
           note, noteTitle: d?.unresolved ?? null };
}

export interface Cell { key: string; label: string; value: string; title: string }

/** The Mini Dashboard's six compact cells: a lower bound reads "≥n"; the tooltip has the full text. Mesos are left
    out (not available). mp / silence: as statsView. */
export function miniCells(d: DashState | null, mp: MpReading | null = null, silence: Silence | null = null): Cell[] {
  const v = statsView(d, mp, silence);
  const t = (k: string) => {
    const r = v.rows.find((x) => x.key === k)!;
    return `${r.label}: ${r.value}${r.why ? ` (${r.why})` : ""}`;
  };
  return [
    { key: "exp", label: "EXP", value: gainedText(d, true), title: t("exp") },
    { key: "exp_h", label: "EXP/h", value: perHourText(d, true), title: t("exp_h") },
    { key: "levels", label: "Lv gained", value: levelsText(d, true), title: t("levels") },
    { key: "level", label: "Level", value: levelText(d), title: t("level") },
    { key: "pct", label: "EXP %", value: pctText(d), title: t("progress") },
    { key: "mp", label: mpLabel("MP", mp), value: mpValue(mp), title: t("mp") },
  ];
}

/* ------------------------------------------------------------------------------------------------ Dashboard cards */
/* The production Desktop / Compact / Mini Dashboard (owner specification 2026-12-09): the same figures as above, each
   shown once. Lower bounds use the short form ("≥n") so a figure is never cut; the card's sub-line says why. */
export type KpiKey = "exp" | "exp_h" | "levels" | "duration";
export interface Kpi { key: KpiKey; label: string; value: string; sub: string; title: string }
export interface KpiView { kpis: Kpi[]; stale: boolean }

/** The four KPI cards (EXP gained, EXP per hour, Levels gained, Session duration). d null = nothing from the app yet;
    silence: the channel's silence (G9): a silent channel keeps every value and says so in each sub-line. */
export function kpiView(d: DashState | null, silence: Silence | null = null): KpiView {
  const v = statsView(d, null, silence);
  const row = (k: string) => v.rows.find((r) => r.key === k)!;
  const idle = d === null || d.state === "idle";
  const wait = d === null ? "Waiting for the bot" : "Starts with Start";
  const staleSub = v.stale ? `Stale - no update for ${Math.floor((silence?.ageMs ?? 0) / 1000)} s` : null;
  /* Why a figure is not exact (D-4): a bound (part of the session not read: after a break it stays a bound for the
     session), a range (the readings do not pin a level-up's requirement, or a fall is not yet known as a death or a
     level-up), or levels that may miss a level-up. The tooltip adds the provider's latest note (unresolved), as its
     latest note only: never a proof of exactness. */
  const ranged = !idle && !d!.unknown && !d!.partial && d!.exp_gained === null;
  const levelsBound = !idle && d!.levels_gained === null && d!.levels_gained_min !== null;
  const note = !idle && d!.unresolved ? `. Latest note from the EXP accounting: ${d!.unresolved}` : "";
  const expSub = idle ? wait : d!.partial ? "A bound: part of the session was not read"
    : d!.unknown ? "The EXP bar has not been read yet" : ranged ? "A range: the readings fix it no closer"
    : "Gross EXP this session";
  const kpis: Kpi[] = [
    { key: "exp", label: "EXP gained", value: gainedText(d, true), sub: staleSub ?? expSub,
      title: (row("exp").title ?? "") + (d?.partial || ranged ? note : "") },
    { key: "exp_h", label: "EXP per hour", value: perHourText(d, true), sub: staleSub ?? (idle ? wait : "By session time"),
      title: row("exp_h").title ?? "" },
    { key: "levels", label: "Levels gained", value: levelsText(d, true),
      sub: staleSub ?? (idle ? wait : levelsBound ? "A bound: a level-up may be uncounted" : "This session"),
      title: "Levels gained this session, from the EXP accounting" + (levelsBound ? note : "") },
    { key: "duration", label: "Session duration", value: idle ? UNKNOWN : duration(d!.session_s),
      sub: staleSub ?? (idle ? wait : d!.state === "running" ? "Running" : "Stopped - the figures are kept"),
      title: "Time since Start (frozen at Stop)" },
  ];
  return { kpis, stale: v.stale };
}

/** The character's level and EXP progress (the status bar's latest confirmed reads; shown while a session has figures). */
export interface CharacterView { level: string; expPct: string; expAmount: string | null; progress: number | null; asOf: string | null }
/* After Stop the level and the EXP bar keep their last confirmed reads (the session's figures are kept), beside the live
   HP / MP: they are labelled with when they were read (review m6). The values are unchanged. */
export const AS_OF_STOP = "as of Stop";
export function characterView(d: DashState | null): CharacterView {
  return { level: levelText(d), expPct: pctText(d), expAmount: d && d.exp !== null ? `${grouped(d.exp)} EXP` : null,
           progress: d && d.exp_pct !== null ? Math.max(0, Math.min(1, d.exp_pct / 100)) : null,
           asOf: d && d.state === "stopped" && (d.level !== null || d.exp_pct !== null) ? AS_OF_STOP : null };
}

/** Session Information's remaining time, only from a real limit: the running Smart Patrol input run's own limit and
    clock, or (before a run) the configured run limit of the Smart Patrol mode. Never an estimate, never the account's
    trial time. farming: a run is active (the status); configuredMin: pages.farming.smart_patrol.minutes, passed only
    in the Smart Patrol mode. */
export function remainingView(d: DashState | null, farming: boolean, configuredMin: unknown): { value: string; sub: string | null } {
  if (farming) {
    if (d === null || d.state !== "running") return { value: UNKNOWN, sub: null };          // the figures are on their way
    if (d.run_limit_s !== null && d.run_left_s !== null) {
      return { value: `${duration(d.run_left_s)} left`, sub: `Run limit ${duration(d.run_limit_s)}` };
    }
    return { value: "No limit set", sub: null };
  }
  const m = typeof configuredMin === "number" && Number.isFinite(configuredMin) && configuredMin > 0 ? configuredMin : null;
  return { value: UNKNOWN, sub: m !== null ? `Run limit ${grouped(m)} min, counted from Start` : null };
}
