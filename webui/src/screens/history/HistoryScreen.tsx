/* The Session History screen (0.1.7; owner reference owner_reference_2.png and decisions 2026-12-14). Presentation only:
   the data is dash.history through useHistory (the app filters, pages and totals; the screen never computes a figure the
   app did not record), the words and figures are ./format.ts. The Dashboard's design system: its scope, panel surface
   (data-cat="dash-panel"), KPI cards, cards and buttons (screens/dashboard/dashboard.css), plus ./history.css for this
   screen's own parts. Static: no animation, transition, blur or backdrop filter.
   Desktop (window >= 1100 px): the details as a closable panel beside the list; Compact: the details in a dialog.
   Omitted on purpose (owner): the EXP chart, the Character filter, the average EXP per hour card, sorting, a page-size
   select (50 per page, fixed) and the raw stop text (each status has its plain sentence). */
import { useEffect, useState } from "react";
import { CalendarDays, ChevronLeft, ChevronRight, Clock, Eye, Filter, History, ListChecks, Map as MapIcon, RotateCcw,
  Sparkles, TriangleAlert, Trophy, X } from "lucide-react";
import { AlertBanner } from "@/components/ui/feedback";
import { Badge } from "@/components/ui/badge";
import { Button, IconButton } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { DsScope } from "@/components/ui/ds-scope";
import { SelectInput } from "@/components/ui/select";
import { useHistory } from "./useHistory";
import type { HistoryState } from "./loader";
import { NO_FILTER, filtered, type HistoryView, type Session, type Status } from "./model";
import { NOT_YET, RANGES, STATUS_LABEL, STATUS_ORDER, STATUS_SENTENCE, STATUS_TONE, chipTotal, clock, countText,
  durationText, elapsed, expText, fromSessions, levelText, levelsText, localText, mapText, modeText, num, pageList,
  playTimeText, rateText, resetText, showingText, sinceFor, toggleStatus, totalExpText, type RangeKey, type Shown }
  from "./format";
import "../dashboard/dashboard.css";
import "./history.css";

export const HISTORY_TITLE = "Session History";
export const HISTORY_SUBTITLE = "Your recent runs: map, length, how each ended and the EXP gained";

const EMPTY_TEXT = "No sessions yet - your runs appear here after you press Start";
const NO_MATCH = "No sessions match these filters";
const LIVE_NOTE = "Live session - figures update about once a minute";

/** a clock for the live elapsed time, ticking once a second only while a running run is shown */
function useTick(active: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active) return;
    setNow(Date.now());
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, [active]);
  return now;
}

/** a figure; a range may break after its hyphen in a narrow column (the text itself unchanged) */
function Figure({ v, className }: { v: Shown; className?: string }) {
  const range = v.text.split(/(?<=\d)-(?=\d)/);
  return (
    <span className={className} data-unknown={v.unknown || undefined} title={v.why ?? undefined}>
      {range.length === 2
        ? <><span className="history-nw">{range[0]}-</span><wbr /><span className="history-nw">{range[1]}</span></>
        : <span className="history-nw">{v.text}</span>}
    </span>
  );
}

function StatusTag({ st }: { st: Status }) {
  return <Badge tone={STATUS_TONE[st]} className="history-status" data-status={st}><span className="history-dot" aria-hidden="true" />{STATUS_LABEL[st]}</Badge>;
}

/* ------------------------------------------------------------------------------------------------ summary cards */
function Summary({ v }: { v: HistoryView }) {
  const t = v.totals;
  const play = playTimeText(t);
  const exp = totalExpText(t);
  const by = STATUS_ORDER.filter((st) => (t.byStatus[st] ?? 0) > 0);
  return (
    <div className="dashboard-kpis">
      <Card as="section" className="dashboard-kpi" data-cat="dash-exp" aria-label="Total play time">
        <Clock className="dashboard-kpi__icon" aria-hidden="true" />
        <div className="dashboard-kpi__text">
          <span className="dashboard-kpi__label">Total play time</span>
          <span className="dashboard-kpi__value">{play.text}</span>
          <span className="dashboard-kpi__sub">{play.sub ?? (t.sessions ? "Runs with a recorded end" : "No runs")}</span>
        </div>
      </Card>
      <Card as="section" className="dashboard-kpi" data-cat="dash-rate" aria-label="Total EXP gained">
        <Sparkles className="dashboard-kpi__icon" aria-hidden="true" />
        <div className="dashboard-kpi__text">
          <span className="dashboard-kpi__label">Total EXP gained</span>
          <span className="dashboard-kpi__value">{exp.text}</span>
          <span className="dashboard-kpi__sub">{fromSessions(t)}</span>
        </div>
      </Card>
      <Card as="section" className="dashboard-kpi" data-cat="dash-levels" aria-label="Total sessions">
        <Trophy className="dashboard-kpi__icon" aria-hidden="true" />
        <div className="dashboard-kpi__text">
          <span className="dashboard-kpi__label">Total sessions</span>
          <span className="dashboard-kpi__value">{num(t.sessions)}</span>
          <span className="dashboard-kpi__sub">{v.count === v.countAll ? "Every recorded run" : `Matching the filters, of ${num(v.countAll)}`}</span>
        </div>
      </Card>
      <Card as="section" className="dashboard-kpi history-kpi-status" data-cat="dash-duration" aria-label="Sessions by status">
        <ListChecks className="dashboard-kpi__icon" aria-hidden="true" />
        <div className="dashboard-kpi__text">
          <span className="dashboard-kpi__label">Sessions by status</span>
          {by.length === 0 ? <span className="dashboard-kpi__sub">No runs</span> : (
            <ul className="history-bystatus">
              {by.map((st) => (
                <li key={st} data-status={st} data-tone={STATUS_TONE[st]}>
                  <span className="history-dot" aria-hidden="true" /><b>{t.byStatus[st]}</b> {STATUS_LABEL[st]}
                </li>
              ))}
            </ul>
          )}
        </div>
      </Card>
    </div>
  );
}

/* ------------------------------------------------------------------------------------------------ filters */
function Filters({ v, h, range, setRange }: {
  v: HistoryView; h: ReturnType<typeof useHistory>; range: RangeKey; setRange: (r: RangeKey) => void;
}) {
  const f = h.state.filter;
  const any = filtered(f);
  const counts = v.statusCounts;
  const chips = STATUS_ORDER.filter((st) => (counts[st] ?? 0) > 0 || f.statuses?.includes(st));
  const clear = () => { setRange("all"); h.setFilter(NO_FILTER); };
  const maps = [{ value: "", label: "All maps" },
    ...v.maps.map((m) => ({ value: m.id, label: m.name ?? `Map ${m.id}` }))];
  if (f.mapId && !v.maps.some((m) => m.id === f.mapId)) maps.push({ value: f.mapId, label: `Map ${f.mapId}` });
  return (
    <Card as="section" className="dashboard-card history-filters" aria-labelledby="history-filters">
      <CardHeader icon={Filter} id="history-filters" title="Filters"
        actions={<Button size="sm" icon={RotateCcw} disabled={!any} tip={any ? null : "No filter is set"} onClick={clear}>Clear filters</Button>} />
      <div className="history-filters__row">
        <div className="history-field">
          <span className="ds-label history-field__label">Date range</span>
          <SelectInput label="Date range" icon={CalendarDays} value={range} options={RANGES}
            onChange={(r) => { setRange(r as RangeKey); h.setFilter({ ...f, since: sinceFor(r as RangeKey, Date.now()) }); }} />
        </div>
        <div className="history-field">
          <span className="ds-label history-field__label">Map</span>
          <SelectInput label="Map" icon={MapIcon} value={f.mapId ?? ""} options={maps}
            onChange={(m) => h.setFilter({ ...f, mapId: m || null })} />
        </div>
        <div className="history-field history-field--status">
          <span className="ds-label history-field__label" id="history-status-label">Status</span>
          <div className="history-chips" role="group" aria-labelledby="history-status-label">
            <button type="button" className="history-chip" data-tone="accent" aria-pressed={f.statuses === null}
              onClick={() => h.setFilter({ ...f, statuses: null })}>All ({num(chipTotal(counts))})</button>
            {chips.map((st) => (
              <button key={st} type="button" className="history-chip" data-tone={STATUS_TONE[st]} data-status={st}
                aria-pressed={!!f.statuses?.includes(st)} onClick={() => h.setFilter(toggleStatus(f, st))}>
                <span className="history-dot" aria-hidden="true" />{STATUS_LABEL[st]} ({num(counts[st] ?? 0)})
              </button>
            ))}
          </div>
        </div>
      </div>
    </Card>
  );
}

/* ------------------------------------------------------------------------------------------------ the list */
function Row({ s, n, now, selected, open }: { s: Session; n: number; now: number; selected: boolean; open: () => void }) {
  const live = elapsed(s, now);
  const running = s.status === "running";
  return (
    <tr data-running={running || undefined} aria-selected={selected}>
      <td className="history-num">{n}</td>
      <td>{localText(s.startedLocal) ?? <span data-unknown="true">Unknown</span>}</td>
      <td className="history-map" title={s.mapId ? `${mapText(s)} (ID ${s.mapId})` : undefined}>{mapText(s)}</td>
      <td>
        <span className="history-statuscell"><StatusTag st={s.status} />
          {live !== null && <span className="history-elapsed">{clock(live)}</span>}</span>
      </td>
      <td className="history-fig">{running ? NOT_YET : <Figure v={durationText(s, now)} />}</td>
      <td className="history-fig"><Figure v={expText(s)} /></td>
      <td className="history-fig"><Figure v={rateText(s)} /></td>
      <td className="history-fig"><Figure v={levelsText(s)} /></td>
      <td className="history-act"><Button size="sm" icon={Eye} onClick={open} aria-label={`View session ${n}`}>View</Button></td>
    </tr>
  );
}

function Pager({ v, h }: { v: HistoryView; h: ReturnType<typeof useHistory> }) {
  const pages = Math.max(1, Math.ceil(v.count / v.limit));
  const page = Math.floor(v.offset / v.limit) + 1;
  const go = (p: number) => h.showPage((p - 1) * v.limit);
  return (
    <div className="history-pager">
      <span className="history-pager__text">{showingText(v.offset, v.sessions.length, v.count)}</span>
      {pages > 1 && (
        <nav className="history-pager__pages" aria-label="Pages">
          <IconButton size="sm" icon={ChevronLeft} label="Previous page" disabled={page <= 1} onClick={() => go(page - 1)} />
          {pageList(page, pages).map((p, i) => p === null
            ? <span key={`gap${i}`} className="history-pager__gap">…</span>
            : <Button key={p} size="sm" variant={p === page ? "primary" : "secondary"} aria-current={p === page ? "page" : undefined}
                aria-label={`Page ${p}`} onClick={() => go(p)}>{String(p)}</Button>)}
          <IconButton size="sm" icon={ChevronRight} label="Next page" disabled={page >= pages} onClick={() => go(page + 1)} />
        </nav>
      )}
    </div>
  );
}

function List({ v, h, now, selected, select, clear }: {
  v: HistoryView; h: ReturnType<typeof useHistory>; now: number; selected: string | null; select: (s: Session) => void; clear: () => void;
}) {
  return (
    <Card as="section" className="dashboard-card history-list" aria-labelledby="history-list">
      <CardHeader icon={ListChecks} id="history-list" title="Session History" />
      {v.count === 0 ? (
        <div className="history-state history-state--inline">
          <Filter className="history-state__icon" aria-hidden="true" />
          <p>{NO_MATCH}</p>
          <Button size="sm" icon={RotateCcw} onClick={clear}>Clear filters</Button>
        </div>
      ) : (
        <>
          <div className="history-table-wrap">
            <table className="history-table">
              <thead>
                <tr>
                  <th scope="col">#</th><th scope="col">Start (local)</th><th scope="col">Map</th><th scope="col">Status</th>
                  <th scope="col" className="history-fig">Duration</th><th scope="col" className="history-fig">EXP gained</th>
                  <th scope="col" className="history-fig">EXP/h</th><th scope="col" className="history-fig">Levels</th>
                  <th scope="col" className="history-act">Actions</th>
                </tr>
              </thead>
              <tbody>
                {v.sessions.map((s, i) => (
                  <Row key={s.id} s={s} n={v.offset + i + 1} now={now} selected={s.id === selected} open={() => select(s)} />
                ))}
              </tbody>
            </table>
          </div>
          <Pager v={v} h={h} />
        </>
      )}
    </Card>
  );
}

/* ------------------------------------------------------------------------------------------------ details */
function DetailRows({ s, now }: { s: Session; now: number }) {
  const live = elapsed(s, now);
  const ended = s.ended;
  const end = ended ? localText(s.endedLocal) : null;
  const rows: [string, Shown | string][] = [
    ["Map", s.mapId ? `${mapText(s)} (ID ${s.mapId})` : mapText(s)],
    ["Mode", modeText(s.mode)],
    ["App version", s.appVersion ?? "Unknown"],
    ["Start time", localText(s.startedLocal) ? `${localText(s.startedLocal)} (local)` : "Unknown"],
    ["End time", s.status === "running" ? NOT_YET : end ? `${end} (local)` : "Not recorded"],
    ["Duration", s.status === "running" ? (live !== null ? `${clock(live)} so far` : NOT_YET) : durationText(s, now)],
    ["Level", levelText(s)],
  ];
  const stats: [string, Shown | string][] = [
    ["EXP gained", expText(s)], ["EXP per hour", rateText(s)], ["Levels gained", levelsText(s)],
    ["Attack bursts", countText(s, "attackBursts", "attack_bursts")], ["HP potions", countText(s, "hpPotions", "hp_potions")],
    ["MP potions", countText(s, "mpPotions", "mp_potions")], ["Dashboard Reset", resetText(s)],
  ];
  const dl = (items: [string, Shown | string][]) => (
    <dl className="history-dl">
      {items.map(([k, val]) => (
        <div key={k}><dt>{k}</dt><dd>{typeof val === "string" ? val : <Figure v={val} />}</dd></div>
      ))}
    </dl>
  );
  return (
    <div className="history-details__body">
      <div className="history-details__status" data-status={s.status} data-tone={STATUS_TONE[s.status]}>
        <StatusTag st={s.status} />{live !== null && <span className="history-elapsed history-elapsed--big">{clock(live)}</span>}
      </div>
      <p className="history-details__why">{STATUS_SENTENCE[s.status]}</p>
      {dl(rows)}
      <h3 className="history-details__h">Stats <span>{s.status === "running" || s.status === "interrupted" ? "(as of last update)" : "(at the end)"}</span></h3>
      {dl(stats)}
      {s.status === "running" && (
        <AlertBanner tone="info" icon={History} className="history-details__live" role="note">{LIVE_NOTE}</AlertBanner>
      )}
    </div>
  );
}

function DetailsPanel({ s, now, close }: { s: Session; now: number; close: () => void }) {
  return (
    <Card as="aside" className="dashboard-card history-details" aria-labelledby="history-details">
      <CardHeader id="history-details" title="Session Details"
        actions={<IconButton variant="ghost" size="sm" icon={X} label="Close the session details" onClick={close} />} />
      <DetailRows s={s} now={now} />
    </Card>
  );
}

/* ------------------------------------------------------------------------------------------------ states */
function StateCard({ icon: I, text, action }: { icon: typeof History; text: string; action?: { label: string; run: () => void } }) {
  return (
    <Card as="section" className="dashboard-card history-state" role="status">
      <I className="history-state__icon" aria-hidden="true" />
      <p>{text}</p>
      {action && <Button size="sm" icon={RotateCcw} onClick={action.run}>{action.label}</Button>}
    </Card>
  );
}

/** the static loading skeleton (no animation): the page's shape, no figure */
function Skeleton() {
  return (
    <div className="history-skeleton" aria-busy="true" aria-label="Loading the session history">
      <div className="dashboard-kpis">{[0, 1, 2, 3].map((i) => <Card key={i} className="dashboard-kpi"><span className="history-bone history-bone--kpi" /></Card>)}</div>
      <Card className="dashboard-card"><span className="history-bone" /><span className="history-bone history-bone--short" /></Card>
      <Card className="dashboard-card">{[0, 1, 2, 3, 4, 5].map((i) => <span key={i} className="history-bone" />)}</Card>
    </div>
  );
}

function problem(st: HistoryState, retry: () => void): { icon: typeof History; text: string; action?: { label: string; run: () => void } } | null {
  if (st.status === "refused") {
    if (st.refusal === "no_map") return { icon: MapIcon, text: "Open a map to see your session history" };
    if (st.refusal === "prompt_open") return { icon: TriangleAlert, text: "Answer the open question first - then the session history shows here", action: { label: "Retry", run: retry } };
    return { icon: TriangleAlert, text: "The app did not show the session history", action: { label: "Retry", run: retry } };
  }
  if (st.status === "no_answer") return { icon: TriangleAlert, text: "The app did not answer", action: { label: "Retry", run: retry } };
  if (st.status === "unreadable") return { icon: TriangleAlert, text: "Session history could not be read", action: { label: "Retry", run: retry } };
  return null;
}

/* ------------------------------------------------------------------------------------------------ the screen */
export function HistoryScreen({ compact }: { compact: boolean }) {
  const h = useHistory();
  const st = h.state;
  const v = st.view;
  const [range, setRange] = useState<RangeKey>("all");
  const [picked, setPicked] = useState<Session | null>(null);
  // the details follow the newest data of the session picked (a live run's figures), else the copy picked
  const shownSession = picked ? v?.sessions.find((s) => s.id === picked.id) ?? picked : null;
  const now = useTick(!!v?.sessions.some((s) => s.status === "running") || shownSession?.status === "running");
  const clear = () => { setRange("all"); h.setFilter(NO_FILTER); };
  const issue = problem(st, h.refresh);
  let body;
  if (!v && st.status === "loading") body = <Skeleton />;
  else if (!v || (issue && st.status !== "no_answer" && st.status !== "refused")) body = <StateCard {...(issue ?? { icon: TriangleAlert, text: "The app did not answer", action: { label: "Retry", run: h.refresh } })} />;
  else if (v.countAll === 0) body = <StateCard icon={History} text={EMPTY_TEXT} />;
  else body = (
    <>
      {issue && <AlertBanner tone="warning" icon={TriangleAlert} role="status" className="history-banner">
        {issue.text}{issue.action && <Button size="sm" icon={RotateCcw} onClick={issue.action.run}>{issue.action.label}</Button>}</AlertBanner>}
      <Summary v={v} />
      <Filters v={v} h={h} range={range} setRange={setRange} />
      <div className="history-main" data-details={(shownSession && !compact) || undefined}>
        <List v={v} h={h} now={now} selected={shownSession?.id ?? null} select={setPicked} clear={clear} />
        {shownSession && !compact && <DetailsPanel s={shownSession} now={now} close={() => setPicked(null)} />}
      </div>
    </>
  );
  return (
    <DsScope className="dashboard-scope km-editor history-scope">
      <div className="dashboard-content history-content" data-cat="dash-panel">{body}</div>
      {shownSession && compact && v && (
        <Dialog title="Session Details" size="lg" onClose={() => setPicked(null)} className="history-dialog">
          <DetailRows s={shownSession} now={now} />
        </Dialog>
      )}
    </DsScope>
  );
}
