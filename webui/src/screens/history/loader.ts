/* The session history list's request logic (0.1.7, non-visual): one page of dash.history at a time, its result taken
   from the "history" channel, a live refresh on "history_changed" (and when the app's phase changes). Pure: the bridge,
   the timers and the clock are given (useHistory.ts wires them to React); unit-tested in webui/tests/history.test.ts.
   No text: every state is a typed value; the app's own refusal text is kept as data (detail), never composed.
   Rules:
   - one request in flight; anything asked meanwhile is asked once, after it (the latest page wins);
   - a live refresh asks at most once per REFRESH_GAP_MS (the app announces at most once per second too);
   - a page the user picks is asked at once (when nothing is in flight);
   - a refused request (no open map, a question open, any other refusal) or one never answered is a typed state; the
     view of an earlier map is never kept once the app says no map is open;
   - a result is taken only for the request in flight and the page now chosen. */
import { HISTORY_CMD, NO_FILTER, PAGE, asChanged, asHistoryResult, historyArgs, type HistoryFilter, type HistoryView } from "./model";

export const REFRESH_GAP_MS = 1000;        // a live refresh at most once per second
export const RESULT_TIMEOUT_MS = 15000;    // no view by then: no_answer (the app gives up its parse after 10 s)

/** loading: the first view is asked; ready: a view with runs; empty: no run recorded; unreadable: the history file could
    not be read; refused: the app refused the request (refusal says why); no_answer: no reply or no view in time. */
export type HistoryStatus = "loading" | "ready" | "empty" | "unreadable" | "refused" | "no_answer";
/** no_map: no map is open (the history is the open map's data folder); prompt_open: a question is open in the app. */
export type Refusal = "no_map" | "prompt_open" | "other";

export interface HistoryState {
  status: HistoryStatus;
  view: HistoryView | null;   // the latest view (kept while a refresh loads or after a later no_answer)
  offset: number;             // the page chosen
  limit: number;
  filter: HistoryFilter;      // the filters chosen (applied by the app)
  refreshing: boolean;        // a request is in flight (a live refresh included)
  refusal: Refusal | null;    // status refused: why
  detail: string | null;      // the app's refusal text, unchanged (data)
}

export interface LoaderDeps {
  send: (cmd: string, args: Record<string, unknown>) => Promise<{ ok: boolean; detail: string }>;
  set: (f: () => void, ms: number) => unknown;
  clear: (t: unknown) => void;
  now: () => number;
  emit: (s: HistoryState) => void;
}

const NO_MAP = "open a map first";                              // msbot/ui/command_bridge.py / dashboard_commands.py
const PROMPT_OPEN = "a question is open - answer it first";     // msbot/ui/command_bridge.py
const NO_REPLY = "no reply from the app";                       // webui/src/bridge/core.ts

export function refusalOf(detail: string): Refusal {
  return detail === NO_MAP ? "no_map" : detail === PROMPT_OPEN ? "prompt_open" : "other";
}

export function statusOf(view: HistoryView): HistoryStatus {
  // empty: nothing recorded yet; runs that only miss the filters are a ready view with no row (the screen says so)
  return !view.readable ? "unreadable" : view.countAll === 0 ? "empty" : "ready";
}

/** The state before the first view: loading the newest page. */
export function initialState(limit = PAGE): HistoryState {
  return { status: "loading", view: null, offset: 0, limit: historyArgs(0, limit).limit, filter: NO_FILTER, refreshing: false,
    refusal: null, detail: null };
}

export class HistoryLoader {
  private s: HistoryState;
  private seq = 0;
  private inflight: { request: number; offset: number; filter: HistoryFilter } | null = null;
  private pending: "now" | "later" | null = null;   // asked while a request was in flight: asked after it
  private lastAsk = -Infinity;
  private gapTimer: unknown = null;
  private resultTimer: unknown = null;
  private stopped = false;

  private d: LoaderDeps;

  constructor(deps: LoaderDeps, limit = PAGE) {
    this.d = deps;
    this.s = initialState(limit);
  }

  state(): HistoryState { return this.s; }

  /** Ask the first page (on mount). */
  start(): void { this.ask(true); }

  /** Ask the page starting at `offset` (the newest runs are at 0). */
  page(offset: number): void {
    this.update({ offset: historyArgs(offset, this.s.limit).offset });
    this.ask(true);
  }

  /** Filter the runs (the app applies it): back to the first page, asked at once. */
  setFilter(filter: HistoryFilter): void {
    this.update({ filter, offset: 0 });
    this.ask(true);
  }

  /** Ask the current page again now (e.g. a retry after refused / no_answer). */
  refresh(): void { this.ask(true); }

  /** A "history_changed" push (or the app's phase changed): ask again, at most once per REFRESH_GAP_MS. */
  changed(payload?: unknown): void {
    if (payload !== undefined && asChanged(payload) === null) return;
    this.ask(false);
  }

  /** A "history" push: taken only when it answers the request in flight for the page chosen. */
  result(payload: unknown): void {
    const r = asHistoryResult(payload);
    if (this.stopped || !r || !this.inflight || r.request !== this.inflight.request) return;
    const forPage = this.inflight.offset === this.s.offset && this.inflight.filter === this.s.filter;
    this.finish();
    if (forPage) this.update({ status: statusOf(r.view), view: r.view, refusal: null, detail: null });
    else this.pending = "now";                                   // the user chose another page meanwhile
    this.next();
  }

  stop(): void {
    this.stopped = true;
    this.clearTimers();
    this.inflight = null;
  }

  // ------------------------------------------------------------------------------------------------ internals
  private ask(now: boolean): void {
    if (this.stopped) return;
    if (this.inflight) { this.pending = now || this.pending === "now" ? "now" : "later"; return; }
    const wait = this.lastAsk + REFRESH_GAP_MS - this.d.now();
    if (!now && wait > 0) {
      if (this.gapTimer === null) this.gapTimer = this.d.set(() => { this.gapTimer = null; this.ask(true); }, wait);
      return;
    }
    if (this.gapTimer !== null) { this.d.clear(this.gapTimer); this.gapTimer = null; }
    const request = this.seq = (this.seq % 2147483646) + 1;
    const offset = this.s.offset, filter = this.s.filter;
    this.inflight = { request, offset, filter };
    this.lastAsk = this.d.now();
    this.update({ refreshing: true });
    this.resultTimer = this.d.set(() => {                       // no view in time: no_answer (the view is kept)
      if (this.inflight?.request !== request) return;
      this.finish();
      this.update({ status: "no_answer", refusal: null, detail: null });
      this.next();
    }, RESULT_TIMEOUT_MS);
    this.d.send(HISTORY_CMD, { ...historyArgs(offset, this.s.limit, request, filter) }).then((reply) => {
      if (this.stopped || this.inflight?.request !== request || reply.ok) return;   // ok: the view follows by push
      this.finish();
      if (reply.detail === NO_REPLY) this.update({ status: "no_answer", refusal: null, detail: null });
      else {
        const refusal = refusalOf(reply.detail);
        this.update({ status: "refused", refusal, detail: reply.detail, view: refusal === "no_map" ? null : this.s.view });
      }
      this.next();
    }, () => {
      if (this.stopped || this.inflight?.request !== request) return;
      this.finish();
      this.update({ status: "no_answer", refusal: null, detail: null });
      this.next();
    });
  }

  private finish(): void {
    this.inflight = null;
    if (this.resultTimer !== null) { this.d.clear(this.resultTimer); this.resultTimer = null; }
    this.update({ refreshing: false });
  }

  private next(): void {
    const p = this.pending;
    if (p === null) return;
    this.pending = null;
    this.ask(p === "now");
  }

  private clearTimers(): void {
    if (this.gapTimer !== null) { this.d.clear(this.gapTimer); this.gapTimer = null; }
    if (this.resultTimer !== null) { this.d.clear(this.resultTimer); this.resultTimer = null; }
  }

  private update(p: Partial<HistoryState>): void {
    if (this.stopped) return;
    const n = { ...this.s, ...p };
    if ((Object.keys(p) as (keyof HistoryState)[]).every((k) => n[k] === this.s[k])) return;
    this.s = n;
    this.d.emit(n);
  }
}
