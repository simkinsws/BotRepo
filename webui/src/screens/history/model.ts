/* The session history list's page-side contract (0.1.7, non-visual read path): dash.history
   (msbot/ui/dashboard_commands.py; its data is msbot/session_history.py view()). The command's reply is {"request": r}
   at once; the view follows on the channel "history" as {schema, request: r, view}; "history_changed" {schema, seq}
   tells that the history file changed (a run began, progressed or ended). Pure (no React, no bridge, no text, no
   formatting): unit-tested in webui/tests/history.test.ts. The history screen itself waits for the owner's design.
   Fails closed: a field of the wrong type is unknown (null), never guessed; an unknown status reads "unknown"; a run
   that has not ended (running, interrupted) never has a finished duration; EXP is exact only where the app says so. */

export const HISTORY_CMD = "dash.history";
export const HISTORY_CH = "history";                 // the view of one request: {schema, request, view}
export const HISTORY_CHANGED_CH = "history_changed"; // the history changed: {schema, seq}
export const PAGE = 50;                    // the default page
export const PAGE_MAX = 100;               // msbot/session_history.py PAGE_MAX: the most runs one view holds
export const REQUEST_MAX = 2 ** 31 - 1;   // msbot/ui/dashboard_commands.py REQUEST_MAX
export const OFFSET_MAX = 1_000_000;      // msbot/session_history.py OFFSET_MAX

export type Status = "running" | "completed" | "stopped_by_user" | "emergency_stop" | "app_closed" | "restarted"
  | "stopped" | "error" | "interrupted" | "unknown";
export type Exactness = "exact" | "range" | "at_least" | "unknown";

/** A run's figures as recorded (msbot/session_history.py stats_from); null = unknown, never 0. */
export interface SessionStats {
  scope: "run" | "since_reset" | null;     // since_reset: a Dashboard Reset during the run (resetAt)
  resetAt: string | null;
  final: boolean;                          // false: as of the run's last progress line (running / interrupted)
  expExactness: Exactness;
  expGained: number | null;                // exact only
  expGainedMin: number | null;
  expGainedMax: number | null;             // null: no upper bound known
  expPerHour: number | null;               // exact only
  expPerHourMin: number | null;
  expPerHourMax: number | null;
  levelsGained: number | null;
  levelsGainedMin: number | null;
  level: number | null;
  attackBursts: number | null;
  hpPotions: number | null;
  mpPotions: number | null;
  expNote: string | null;                  // the EXP provider's unresolved text, as recorded
}

export interface Session {
  id: string;
  status: Status;
  ended: boolean;                          // the run's end was recorded (not running, interrupted or unknown)
  mode: string | null;
  mapId: string | null;
  mapName: string | null;
  appVersion: string | null;
  startedAt: string | null;                // ISO 8601, UTC
  startedLocal: string | null;             // ISO 8601, the PC's local offset
  endedAt: string | null;
  endedLocal: string | null;
  lastSeenAt: string | null;
  durationS: number | null;                // only for an ended run
  durationMinS: number | null;             // how long it is known to have run (the bound of an unended run)
  endReason: string | null;                // the run's own stop text, unchanged (technical wording)
  stats: SessionStats | null;              // null: no figures were recorded
  unknown: Record<string, string>;         // {field: reason} of every unknown value, as recorded
}

export interface Totals {
  sessions: number;
  byStatus: Record<string, number>;
  playTimeS: number;                       // the runs with a known duration
  playTimeUnknown: number;                 // runs without one
  playTimeMinS: number;                    // adds the known part of running / interrupted runs
  expGained: number | null;                // only when every run's EXP is exact
  expGainedMin: number;
  expGainedMax: number | null;
  expUnknown: number;
}

export interface HistoryView {
  readable: boolean;                       // false: the history file could not be read (nothing listed)
  count: number;                           // runs in the history
  offset: number;
  limit: number;
  more: boolean;                           // older runs beyond this page
  corruptLines: number;                    // lines skipped as unreadable
  sessions: Session[];                     // newest first
  totals: Totals;                          // of every run, not only this page
}

const STATUSES: Status[] = ["running", "completed", "stopped_by_user", "emergency_stop", "app_closed", "restarted",
  "stopped", "error", "interrupted"];
const EXACTNESS: Exactness[] = ["exact", "range", "at_least", "unknown"];
const UNENDED: Status[] = ["running", "interrupted", "unknown"];

const isObj = (x: unknown): x is Record<string, unknown> => typeof x === "object" && x !== null && !Array.isArray(x);
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const count = (v: unknown): number | null => (Number.isInteger(v) && (v as number) >= 0 ? v as number : null);
const str = (v: unknown): string | null => (typeof v === "string" ? v : null);

function asStats(x: unknown): SessionStats | null {
  if (!isObj(x)) return null;
  const ex = EXACTNESS.includes(x.exp_exactness as Exactness) ? x.exp_exactness as Exactness : "unknown";
  const exact = ex === "exact", known = ex !== "unknown";
  return {
    scope: x.scope === "run" || x.scope === "since_reset" ? x.scope : null, resetAt: str(x.reset_at),
    final: x.final === true, expExactness: ex,
    expGained: exact ? num(x.exp_gained) : null, expGainedMin: known ? num(x.exp_gained_min) : null,
    expGainedMax: known ? num(x.exp_gained_max) : null,
    expPerHour: exact ? num(x.exp_per_hour) : null, expPerHourMin: known ? num(x.exp_per_hour_min) : null,
    expPerHourMax: known ? num(x.exp_per_hour_max) : null,
    levelsGained: count(x.levels_gained), levelsGainedMin: count(x.levels_gained_min), level: count(x.level),
    attackBursts: count(x.attack_bursts), hpPotions: count(x.hp_potions), mpPotions: count(x.mp_potions),
    expNote: str(x.exp_note),
  };
}

function asSession(x: unknown): Session | null {
  if (!isObj(x) || typeof x.id !== "string" || !x.id) return null;
  const status = STATUSES.includes(x.status as Status) ? x.status as Status : "unknown";
  const ended = !UNENDED.includes(status);
  const unknown: Record<string, string> = {};
  if (isObj(x.unknown)) for (const [k, v] of Object.entries(x.unknown)) if (typeof v === "string") unknown[k] = v;
  return {
    id: x.id, status, ended, mode: str(x.mode), mapId: str(x.map_id), mapName: str(x.map_name),
    appVersion: str(x.app_version), startedAt: str(x.started_at), startedLocal: str(x.started_local),
    endedAt: ended ? str(x.ended_at) : null, endedLocal: ended ? str(x.ended_local) : null, lastSeenAt: str(x.last_seen_at),
    durationS: ended ? num(x.duration_s) : null, durationMinS: num(x.duration_min_s), endReason: str(x.end_reason),
    stats: asStats(x.stats), unknown,
  };
}

function asTotals(x: unknown): Totals | null {
  if (!isObj(x) || count(x.sessions) === null) return null;
  const byStatus: Record<string, number> = {};
  if (isObj(x.by_status)) for (const [k, v] of Object.entries(x.by_status)) { const n = count(v); if (n !== null) byStatus[k] = n; }
  return {
    sessions: x.sessions as number, byStatus, playTimeS: num(x.play_time_s) ?? 0,
    playTimeUnknown: count(x.play_time_unknown) ?? 0, playTimeMinS: num(x.play_time_min_s) ?? 0,
    expGained: num(x.exp_gained), expGainedMin: num(x.exp_gained_min) ?? 0, expGainedMax: num(x.exp_gained_max),
    expUnknown: count(x.exp_unknown) ?? 0,
  };
}

/** A dash.history view (a "history" push's view) as a HistoryView, or null when it is not one (a newer schema, a
    malformed view). Runs that are not records (no id) are dropped. */
export function asHistory(x: unknown): HistoryView | null {
  if (!isObj(x) || x.schema !== 1 || typeof x.readable !== "boolean" || !Array.isArray(x.sessions)) return null;
  const totals = asTotals(x.totals);
  if (!totals) return null;
  const sessions = x.sessions.map(asSession).filter((s): s is Session => s !== null);
  return {
    readable: x.readable, count: count(x.count) ?? sessions.length, offset: count(x.offset) ?? 0,
    limit: count(x.limit) ?? PAGE_MAX, more: x.more === true, corruptLines: count(x.corrupt_lines) ?? 0, sessions, totals,
  };
}

/** A "history" push: the request it answers and its view, or null when it is not one. */
export function asHistoryResult(x: unknown): { request: number; view: HistoryView } | null {
  if (!isObj(x) || x.schema !== 1 || count(x.request) === null) return null;
  const view = asHistory(x.view);
  return view ? { request: x.request as number, view } : null;
}

/** A "history_changed" push: its number, or null when it is not one. */
export function asChanged(x: unknown): number | null {
  return isObj(x) && x.schema === 1 ? count(x.seq) : null;
}

/** The arguments of one page of dash.history (the newest first); request: the page's own number, echoed. */
export function historyArgs(offset = 0, limit = PAGE, request = 0): { limit: number; offset: number; request: number } {
  const l = Math.min(PAGE_MAX, Math.max(1, Math.floor(Number.isFinite(limit) ? limit : PAGE)));
  return { limit: l, offset: Math.min(OFFSET_MAX, Math.max(0, Math.floor(Number.isFinite(offset) ? offset : 0))),
    request: Math.max(0, Math.floor(Number.isFinite(request) ? request : 0)) % REQUEST_MAX };
}
