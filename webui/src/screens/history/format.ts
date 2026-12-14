/* The Session History screen's words and figures (0.1.7; owner decisions 2026-12-14). Pure: unit-tested in
   webui/tests/history.test.ts. Honesty: a figure is exact only where the app says so - a range "40,000-45,200", a lower
   bound "≥ 62,450", an unknown figure "Unknown" (muted, its stored reason as the tooltip), never 0; a run that has not
   ended has no finished duration (interrupted: "≥ 22m" from what is known; running: the live elapsed time); a figure a
   running run has not recorded yet is "-". The raw stop text is never shown: each status has its one plain sentence. */
import type { HistoryFilter, Session, SessionStats, Status, Totals } from "./model";

export const STATUS_LABEL: Record<Status, string> = {
  running: "Running", completed: "Completed", stopped_by_user: "Stopped by you", emergency_stop: "Emergency stop",
  app_closed: "App closed", restarted: "Restarted", stopped: "Stopped", error: "Error", interrupted: "Interrupted",
  unknown: "Unknown",
};
export const STATUS_SENTENCE: Record<Status, string> = {
  running: "Running now",
  completed: "Ended at its time limit",
  stopped_by_user: "You pressed Stop",
  emergency_stop: "Emergency stop (F12 or the button)",
  app_closed: "The app or its map was closed during the run",
  restarted: "A new Start replaced this run",
  stopped: "Stopped by a safety or functional check",
  error: "Ended with an error",
  interrupted: "No end was recorded (the app closed unexpectedly or the PC shut down)",
  unknown: "This version does not know how the run ended",
};
/** the design system's badge tone of each status (the reference's colours, from the existing status tokens) */
export type StatusTone = "success" | "info" | "warning" | "danger" | "neutral" | "accent";
export const STATUS_TONE: Record<Status, StatusTone> = {
  running: "success", completed: "info", stopped_by_user: "warning", emergency_stop: "danger", app_closed: "neutral",
  restarted: "accent", stopped: "warning", error: "danger", interrupted: "warning", unknown: "neutral",
};
/** the order of the status chips and the status summary */
export const STATUS_ORDER: Status[] = ["running", "completed", "stopped_by_user", "stopped", "emergency_stop", "app_closed",
  "restarted", "error", "interrupted", "unknown"];

export const NOT_YET = "-";              // a figure a running run has not recorded yet
export const UNKNOWN_TEXT = "Unknown";

/** A shown figure: its text, whether it is unknown (muted), and the stored reason (the tooltip). */
export interface Shown { text: string; unknown: boolean; why: string | null }
const known = (text: string): Shown => ({ text, unknown: false, why: null });
const notKnown = (why: string | null): Shown => ({ text: UNKNOWN_TEXT, unknown: true, why });

const GROUP = /\B(?=(\d{3})+(?!\d))/g;
/** 329880 -> "329,880" (whole numbers; a fraction is rounded) */
export function num(n: number): string {
  const r = Math.round(n);
  return `${r < 0 ? "-" : ""}${String(Math.abs(r)).replace(GROUP, ",")}`;
}

function reason(s: Session, ...keys: string[]): string | null {
  for (const k of keys) if (s.unknown[k]) return s.unknown[k];
  return null;
}
/** the figures of a run that has not recorded any yet: "-" while it runs, else Unknown with its reason */
function noFigures(s: Session, ...keys: string[]): Shown | null {
  if (s.stats) return null;
  return s.status === "running" ? known(NOT_YET) : notKnown(reason(s, ...keys, "stats"));
}

/** EXP gained: exact, a range, a lower bound or unknown. */
export function expText(s: Session): Shown {
  const none = noFigures(s, "stats.exp");
  if (none) return none;
  const st = s.stats as SessionStats;
  if (st.expExactness === "exact" && st.expGained !== null) return known(num(st.expGained));
  if (st.expExactness === "range" && st.expGainedMin !== null && st.expGainedMax !== null)
    return known(`${num(st.expGainedMin)}-${num(st.expGainedMax)}`);
  if (st.expExactness === "at_least" && st.expGainedMin !== null) return known(`≥ ${num(st.expGainedMin)}`);
  return notKnown(reason(s, "stats.exp"));
}

/** EXP per hour, by the same rules. */
export function rateText(s: Session): Shown {
  const none = noFigures(s, "stats.exp");
  if (none) return none;
  const st = s.stats as SessionStats;
  if (st.expExactness === "exact" && st.expPerHour !== null) return known(num(st.expPerHour));
  if (st.expExactness === "range" && st.expPerHourMin !== null && st.expPerHourMax !== null)
    return known(`${num(st.expPerHourMin)}-${num(st.expPerHourMax)}`);
  if (st.expExactness === "at_least" && st.expPerHourMin !== null) return known(`≥ ${num(st.expPerHourMin)}`);
  return notKnown(reason(s, "stats.exp_per_hour", "stats.exp"));
}

/** Levels gained: "+1", "≥ +1" or Unknown. */
export function levelsText(s: Session): Shown {
  const none = noFigures(s, "stats.levels_gained");
  if (none) return none;
  const st = s.stats as SessionStats;
  if (st.levelsGained !== null) return known(`+${st.levelsGained}`);
  if (st.levelsGainedMin !== null) return known(`≥ +${st.levelsGainedMin}`);
  return notKnown(reason(s, "stats.levels_gained", "stats.levels_gained_min"));
}

/** A count of the run (attack bursts, potions). */
export function countText(s: Session, key: "attackBursts" | "hpPotions" | "mpPotions", stored: string): Shown {
  const none = noFigures(s, `stats.${stored}`);
  if (none) return none;
  const v = (s.stats as SessionStats)[key];
  return v === null ? notKnown(reason(s, `stats.${stored}`)) : known(num(v));
}

/** 7230 s -> "2h 00m"; 1800 -> "30m"; 45 -> "45s" */
export function dur(sec: number): string {
  const t = Math.max(0, Math.floor(sec));
  const h = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60);
  if (h > 0) return `${h}h ${String(m).padStart(2, "0")}m`;
  return m > 0 ? `${m}m` : `${t}s`;
}
/** 1104 s -> "00:18:24" (the live elapsed time of a running run) */
export function clock(sec: number): string {
  const t = Math.max(0, Math.floor(sec));
  const p = (n: number) => String(n).padStart(2, "0");
  return `${p(Math.floor(t / 3600))}:${p(Math.floor((t % 3600) / 60))}:${p(t % 60)}`;
}
/** the live elapsed seconds of a running run (from started_at), or null */
export function elapsed(s: Session, nowMs: number): number | null {
  const t = s.startedAt ? Date.parse(s.startedAt) : NaN;
  return s.status === "running" && Number.isFinite(t) ? Math.max(0, (nowMs - t) / 1000) : null;
}

/** Duration: an ended run's length; an unended one only its known part ("≥ 22m"); a running one its live time. */
export function durationText(s: Session, nowMs: number): Shown {
  if (s.status === "running") {
    const e = elapsed(s, nowMs);
    return e === null ? known(NOT_YET) : known(clock(e));
  }
  if (s.durationS !== null) return known(dur(s.durationS));
  if (s.durationMinS !== null && s.durationMinS > 0) return known(`≥ ${dur(s.durationMinS)}`);
  return notKnown(reason(s, "duration_s"));
}

/** An ISO time as the PC showed it when it was recorded ("2026-12-14T11:42:05+02:00" -> "14/12/2026 11:42"). */
export function localText(iso: string | null): string | null {
  const m = iso ? /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(iso) : null;
  return m ? `${m[3]}/${m[2]}/${m[1]} ${m[4]}:${m[5]}` : null;
}
/** "2026-12-14T11:42:05+02:00" -> "11:42" */
export function timeText(iso: string | null): string | null {
  const m = iso ? /T(\d{2}):(\d{2})/.exec(iso) : null;
  return m ? `${m[1]}:${m[2]}` : null;
}

export const MODE_LABEL: Record<string, string> = { smart_patrol: "Smart Patrol", smart_patrol_dry: "Smart Patrol - no keys" };
export const modeText = (mode: string | null): string => (mode ? MODE_LABEL[mode] ?? mode : UNKNOWN_TEXT);
/** the map as a list shows it: its name, else its id */
export const mapText = (s: Pick<Session, "mapName" | "mapId">): string => s.mapName ?? (s.mapId ? `Map ${s.mapId}` : UNKNOWN_TEXT);

/** The last level read, with when it was read. */
export function levelText(s: Session): Shown {
  const lv = s.stats?.level ?? null;
  if (lv === null) return s.status === "running" && !s.stats ? known(NOT_YET) : notKnown(reason(s, "stats.level", "stats"));
  return known(`${lv} (${s.status === "running" || s.status === "interrupted" ? "as of last update" : "as of the end"})`);
}

/** Dashboard Reset during the run: "Yes (since 11:50)" (this PC's local time, like the start times) / "No". */
export function resetText(s: Session): string {
  if (s.stats?.scope !== "since_reset") return "No";
  const t = s.stats.resetAt ? Date.parse(s.stats.resetAt) : NaN;
  if (!Number.isFinite(t)) return "Yes";
  const d = new Date(t), p = (n: number) => String(n).padStart(2, "0");
  return `Yes (since ${p(d.getHours())}:${p(d.getMinutes())})`;
}

/* ------------------------------------------------------------------------------------------------ the summary cards */
/** Total play time: the known durations, with the runs whose time is unknown. */
export function playTimeText(t: Totals): { text: string; sub: string | null } {
  return { text: dur(t.playTimeS), sub: t.playTimeUnknown > 0 ? `(${t.playTimeUnknown} run${t.playTimeUnknown === 1 ? "" : "s"} with unknown time)` : null };
}
/** Total EXP gained: exact only when every run is exact; else a range or a lower bound. */
export function totalExpText(t: Totals): Shown {
  if (t.sessions === 0) return known("0");
  if (t.expGained !== null) return known(num(t.expGained));
  if (t.expGainedMax !== null) return known(`${num(t.expGainedMin)}-${num(t.expGainedMax)}`);
  return known(`≥ ${num(t.expGainedMin)}`);
}
export const fromSessions = (t: Totals) => `(from ${t.sessions} session${t.sessions === 1 ? "" : "s"}${
  t.expUnknown > 0 ? `, ${t.expUnknown} with unknown EXP` : ""})`;

/* ------------------------------------------------------------------------------------------------ date range */
export type RangeKey = "all" | "today" | "7d" | "30d";
export const RANGES: { value: RangeKey; label: string }[] = [
  { value: "all", label: "All time" }, { value: "today", label: "Today" }, { value: "7d", label: "Last 7 days" },
  { value: "30d", label: "Last 30 days" },
];
const RANGE_DAYS: Record<RangeKey, number | null> = { all: null, today: 1, "7d": 7, "30d": 30 };
/** The start of a range in UTC epoch seconds: local midnight of today, 6 or 29 days back (local days); all: null. */
export function sinceFor(range: RangeKey, nowMs: number): number | null {
  const days = RANGE_DAYS[range];
  if (days === null) return null;
  const d = new Date(nowMs);
  d.setHours(0, 0, 0, 0);
  d.setDate(d.getDate() - (days - 1));
  return Math.floor(d.getTime() / 1000);
}

/** The status chips' total: every run within the date and map filters. */
export const chipTotal = (counts: Partial<Record<Status, number>>) => Object.values(counts).reduce((a, n) => a + (n ?? 0), 0);

/** The pages of a list: 1-based page numbers with null for a gap (1 … 4 5 6 … 20). */
export function pageList(page: number, pages: number): (number | null)[] {
  if (pages <= 7) return Array.from({ length: pages }, (_, i) => i + 1);
  const keep = new Set([1, pages, page - 1, page, page + 1]);
  const out: (number | null)[] = [];
  for (let p = 1; p <= pages; p++) {
    if (keep.has(p)) out.push(p);
    else if (out[out.length - 1] !== null) out.push(null);
  }
  return out;
}

/** "Showing 1–50 of 132 sessions" */
export function showingText(offset: number, shown: number, count: number): string {
  if (count === 0 || shown === 0) return `Showing 0 of ${count} session${count === 1 ? "" : "s"}`;
  return `Showing ${offset + 1}–${offset + shown} of ${count} session${count === 1 ? "" : "s"}`;
}

/** a filter with one status toggled (null: all statuses) */
export function toggleStatus(f: HistoryFilter, st: Status): HistoryFilter {
  const cur = f.statuses ?? [];
  const next = cur.includes(st) ? cur.filter((x) => x !== st) : [...cur, st];
  return { ...f, statuses: next.length ? next : null };
}
