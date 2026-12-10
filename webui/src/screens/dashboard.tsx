/* The production Dashboard, Desktop (window >= 1100 px wide) and Compact (520-1099 px) - owner specification 2026-12-09
   (C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/DASHBOARD_IMPLEMENTATION_SPEC.md, sections A and B; the lead's interpretations
   in its section C). One component for both: the internal grid follows the Dashboard's own width (dashboard.css,
   container queries); the window breakpoints are unchanged.

   Rows: four KPI cards; Character status + Current map; Session information + System resources + Recent activity; the
   control area (sticky at the bottom of the shell's scroll region: Start, Stop and the ONE Emergency stop, or its Reset,
   never scroll away). The header's Emergency stop button is omitted on the Dashboard (App.tsx); every other screen and
   every dialog keeps its own.

   Data: only the existing providers, under the display-honesty rules (screens/dashboard/honesty.ts, stats.ts): the status
   snapshot (headline, tiles under the 0.8 s rule, MP, log), the "dash" session statistics, dash.readiness, the pages
   channel (profile, calibration, run limit), the map preview and the "resources" channel. Unknown is "—" or a labelled
   bound, never 0; nothing is estimated or invented. Each figure appears once. Development builds only: one collapsed
   "Developer" section BEFORE the controls (review B2: the control area is always the last row, so the sticky bar can
   never scroll away with an expanded section under it; mode, lab switches, run counters, recognition rows).

   The control area is never removed by a card: the KPI row, the Character / Map row and each card of the third row
   (Session information on its own, so its readiness line survives a fault in a neighbour: re-check m1) render inside a
   PartBoundary (review m1), which shows a short message in place of the part whose render failed. The update notice
   and the toast stack are kept above the control area (review B1; ./dashboard/estop-lift.ts). */
import { Component, memo, useEffect, useRef, useState, type ErrorInfo, type ReactNode } from "react";
import { ChevronDown, ChevronRight, Clock, Gauge, Gamepad2, History, Layers, ListChecks, Map, Plug, RotateCcw, ScanSearch,
  Sparkles, Timer, TrendingUp, TriangleAlert, Trophy, Unplug, UserRound, Wrench } from "lucide-react";
import { StatusBadge, type BadgeTone } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { DsScope } from "@/components/ui/ds-scope";
import { AlertBanner, StickyActionBar } from "@/components/ui/feedback";
import { ProductMark } from "@/components/ui/product-mark";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { ActionButton, EstopButton, ResetEstopButton, StartStop, useCtl } from "@/components/controls";
import { MapPreviewCard, StatChips, type Fresh } from "@/components/status";
import type { Icon } from "@/components/common";
import type { MapPayload, ReceivedSnapshot, Tone } from "@/bridge/types";
import { usePages } from "@/bridge/hooks";
import { act } from "@/bridge/client";
import { mapText, type Model, type Tile } from "./dashboard-model";
import { mergeActivity, type ActivityEvent } from "./dashboard/activity";
import { useEstopLift } from "./dashboard/estop-lift";
import { DESKTOP_TILES, mapSettingsText, readinessHeadline, tileNotes } from "./dashboard/honesty";
import { UNKNOWN, characterView, kpiView, remainingView, withState, type KpiKey } from "./dashboard/stats";
import { resourcesView } from "./dashboard/resources";
import { resetDash, useDash, useDashSilence } from "./dashboard/use-dash";
import { useReadinessState, type Readiness } from "./dashboard/use-readiness";
import { STEP_TITLES, isStepId } from "./onboarding/model";
import { useResources } from "./dashboard/use-resources";
import "./dashboard/dashboard.css";

export const DASHBOARD_TITLE = "Dashboard";
export const DASHBOARD_SUBTITLE = "Your session, character and map - Start, Stop and the emergency stop stay at the bottom";

/* a tile's tone as a design-system badge tone; a reading that is not current is the neutral grey stale (U3) */
const BADGE: Record<Tone, BadgeTone> = { ok: "success", info: "info", warn: "warning", bad: "danger", idle: "neutral" };
const badgeTone = (t: Pick<Tile, "tone" | "kind">): BadgeTone => (t.kind && t.kind !== "fresh" ? "stale" : BADGE[t.tone]);

/* ------------------------------------------------------------------------------------------------ KPI row */
const KPI_ICON: Record<KpiKey, Icon> = { exp: Sparkles, exp_h: TrendingUp, levels: Trophy, duration: Timer };
const KPI_CAT: Record<KpiKey, string> = { exp: "dash-exp", exp_h: "dash-rate", levels: "dash-levels", duration: "dash-duration" };

function KpiRow() {
  const v = kpiView(useDash(), useDashSilence());
  return (
    <div className="dashboard-kpis" data-stale={v.stale || undefined}>
      {v.kpis.map((k) => {
        const I = KPI_ICON[k.key];
        return (
          <Card key={k.key} as="section" className="dashboard-kpi" data-cat={KPI_CAT[k.key]} aria-label={k.label}>
            <I className="dashboard-kpi__icon" aria-hidden="true" />
            <div className="dashboard-kpi__text" title={k.title || undefined}>
              <span className="dashboard-kpi__label">{k.label}</span>
              <span className="dashboard-kpi__value" data-unknown={k.value === UNKNOWN || undefined}>{k.value}</span>
              <span className="dashboard-kpi__sub">{k.sub}</span>
            </div>
          </Card>
        );
      })}
    </div>
  );
}

/* ------------------------------------------------------------------------------------------------ meters */
/** One labelled bar. The fill only for a current reading (a fresh tile, or a dash value); otherwise "—", the reading's
    state beside the label and the reason underneath. */
export function Meter({ kind, label, value, progress, sub }: {
  kind: "hp" | "mp" | "exp" | "cpu"; label: string; value: string; progress: number | null; sub?: string | null;
}) {
  return (
    <div className="dashboard-meter">
      <div className="dashboard-meter__head">
        <span className="dashboard-meter__label">{label}</span>
        <span className="dashboard-meter__value" data-unknown={value === UNKNOWN || undefined}>{value}</span>
      </div>
      <div className="dashboard-bar" data-kind={kind} role="presentation">
        {progress !== null && <div className="dashboard-bar__fill" style={{ width: `${Math.max(0, Math.min(1, progress)) * 100}%` }} />}
      </div>
      {sub && <div className="dashboard-meter__sub">{sub}</div>}
    </div>
  );
}

/** A status tile (HP, MP) as a meter: Python's 0.8 s rule decides (kind); only a fresh reading has a fill. */
export function TileMeter({ kind, label, t }: { kind: "hp" | "mp"; label: string; t: Tile | null | undefined }) {
  if (!t) return <Meter kind={kind} label={label} value={UNKNOWN} progress={null} sub="Not reported by the app" />;
  const current = (!t.kind || t.kind === "fresh") && typeof t.progress === "number";
  return <Meter kind={kind} label={withState(label, t.kind, t.value)} value={t.value} progress={current ? t.progress as number : null} sub={t.sub || null} />;
}

/* ------------------------------------------------------------------------------------------------ Character status */
const CALIBRATION: Record<string, [string, BadgeTone]> = {
  none: ["Calibration: not available", "neutral"], no: ["Not calibrated", "warning"],
  yes: ["Calibrated", "success"], unsaved: ["Calibration not saved yet", "warning"],
};
/** The character calibration, worded as Settings shows it (pages.settings.character; null: not available). */
function calibration(ch: unknown): [string, BadgeTone] | null {
  if (ch === undefined) return null;                                       // the pages channel has not arrived yet
  if (!ch || typeof ch !== "object") return CALIBRATION.none;
  const c = ch as { calibrated?: unknown; in_use?: unknown };
  return !c.calibrated ? CALIBRATION.no : c.in_use ? CALIBRATION.yes : CALIBRATION.unsaved;
}

function CharacterCard({ s }: { s: Model }) {
  const pages = usePages(); const d = useDash(); const silence = useDashSilence();
  const c = characterView(d);
  const detect = s.tiles.find((t) => t.key === "character");
  const cal = calibration(pages ? pages.settings?.character : undefined);
  const idle = !d || d.state === "idle";
  const expSub = silence.silent ? `Stale - no update for ${Math.floor((silence.ageMs ?? 0) / 1000)} s`
    : c.expAmount ?? (idle ? "Read from the game while farming" : "Not read yet");
  return (
    <Card as="section" className="dashboard-card" aria-labelledby="dash-character">
      <CardHeader icon={UserRound} id="dash-character" title="Character status" />
      <div className="dashboard-character__top">
        <span className="dashboard-character__art"><ProductMark /></span>
        <div className="dashboard-character__who">
          <span className="dashboard-character__level" data-unknown={c.level === UNKNOWN || undefined}
            title={idle ? "Read from the game's status bar while farming" : undefined}>Level {c.level}
            {c.asOf && <small className="dashboard-asof">{c.asOf}</small>}</span>
          <div className="dashboard-badges">
            {detect && <StatusBadge tone={badgeTone(detect)} tip={detect.sub || undefined}>
              {withState("Character", detect.kind, detect.value)}: {detect.value}</StatusBadge>}
            {cal && <StatusBadge tone={cal[1]}>{cal[0]}</StatusBadge>}
          </div>
        </div>
      </div>
      <div className="dashboard-character__bars">
        <TileMeter kind="hp" label="HP" t={s.tiles.find((t) => t.key === "hp")} />
        <TileMeter kind="mp" label="MP" t={s.mp} />
        <Meter kind="exp" label={c.asOf ? `EXP · ${c.asOf}` : "EXP"} value={c.expPct} progress={silence.silent ? null : c.progress} sub={expSub} />
      </div>
    </Card>
  );
}

/* ------------------------------------------------------------------------------------------------ Current map */
function MapCard({ snap, model: s, mapData, changeMap, compact }: { snap: ReceivedSnapshot; model: Model; mapData: MapPayload | null; changeMap: boolean; compact: boolean }) {
  const { mapName, setupNote } = mapText(snap);                // the map settings are in Session information (shown once)
  const check = s.tiles.find((t) => t.key === "map");
  return (
    <Card as="section" className="dashboard-card" aria-labelledby="dash-map">
      <CardHeader icon={Map} id="dash-map" title="Current map"
        actions={changeMap ? <ActionButton label="Change map" icon={Map} cmd="map.change" /> : undefined} />
      <MapPreviewCard info={snap.map_preview} data={mapData} height={compact ? 112 : 120} />
      <div className="dashboard-map__name">{mapName}</div>
      <div className="dashboard-map__status">
        {check && <StatusBadge tone={badgeTone(check)}>Map check: {check.value}</StatusBadge>}
        {check?.sub && check.tone !== "ok" && <span>{check.sub}</span>}
        {setupNote && <span>{setupNote}</span>}
      </div>
    </Card>
  );
}

/* ------------------------------------------------------------------------------------------------ Session information */
const READY: Record<Readiness["state"], [string, Tone, string | null]> = {
  ready: ["Ready to start", "ok", null],
  not_ready: ["Not ready to start", "warn", null],
  checking: ["Checking...", "idle", null],
  not_checked: ["Could not be checked", "warn", "Start checks again and names anything missing"],
  running: ["Checked before each start", "idle", null],
  other_mode: ["Checked for Smart Patrol only", "idle", null],
};
/* a latched emergency stop blocks Start whatever the readiness check says: never "Ready to start" then */
const READY_LATCHED: [string, Tone, string | null] = ["Blocked by the emergency stop", "bad", "Reset the emergency stop before Start"];

function Row({ label, value, tone, sub }: { label: string; value: string; tone?: Tone; sub?: string | null }) {
  return (
    <div className="dashboard-row">
      <dt className="dashboard-row__label">{label}</dt>
      <dd className="dashboard-row__value" data-tone={tone}>{value}{sub && <small>{sub}</small>}</dd>
    </div>
  );
}

function SessionCard({ snap, model: s }: { snap: ReceivedSnapshot; model: Model }) {
  const pages = usePages(); const d = useDash(); const ready = useReadinessState(snap);
  const game = s.tiles.find((t) => t.key === "game");
  const limit = remainingView(d, snap.view.farming, snap.mode === "smart_patrol" ? pages?.farming?.smart_patrol?.minutes : null);
  const latched = !!snap.view.estop;
  const [rWord, rTone, rSub] = latched ? READY_LATCHED : READY[ready.state];
  const notes = tileNotes(s.tiles, DESKTOP_TILES);           // the Mini's rule (review m3): area, monsters
  const head = readinessHeadline(s, ready.state);            // R-m3: never "Ready" beside a readiness blocker
  return (
    <Card as="section" className="dashboard-card" aria-labelledby="dash-session">
      <CardHeader icon={ListChecks} id="dash-session" title="Session information" />
      <dl className="dashboard-rows">
        <Row label="Activity" value={head.title} tone={head.tone === "info" ? undefined : head.tone} sub={head.detail || null} />
        {/* INV-70: whose farm settings the bot holds, by name; never the legacy setup profile ("unknown_map") */}
        <Row label="Map settings" value={mapSettingsText(snap)} />
        <Row label="Game" value={game ? game.value : UNKNOWN} tone={game && game.tone !== "info" ? game.tone : undefined} sub={game?.sub || null} />
        <Row label="Time remaining" value={limit.value} sub={limit.sub} />
        <Row label="Readiness" value={rWord} tone={rTone} sub={rSub} />
      </dl>
      {!latched && ready.state === "not_ready" && ready.detail && (
        <AlertBanner tone="warning" icon={TriangleAlert} role="status" className="dashboard-readiness">
          <span>{ready.detail}{isStepId(ready.fix) && (
            /* W1 R-8: the Setup step of the first blocker that has one (review R-m2), opened through the
               existing onboarding.open; the wizard's own Fix this. Only opens the step: nothing is checked or changed */
            <Button size="sm" variant="secondary" icon={Wrench} className="mt-2 flex w-fit"
              onClick={() => void act("Open setup", "onboarding.open", { step: ready.fix })}>Fix this: {STEP_TITLES[ready.fix]}</Button>
          )}</span>
        </AlertBanner>
      )}
      {notes.map((n) => (
        <AlertBanner key={n.text} tone="warning" icon={TriangleAlert} role="status" className="dashboard-readiness">{n.text}</AlertBanner>
      ))}
    </Card>
  );
}

/* ------------------------------------------------------------------------------------------------ System resources */
/* Its own channel and its own render: a sample re-renders this card only (memo, no props). Mounted = sampling asked
   for (use-resources.ts); hidden page or another screen = stopped. */
const ResourcesCard = memo(function ResourcesCard() {
  const v = resourcesView(useResources());
  return (
    <Card as="section" className="dashboard-card dashboard-resources" aria-labelledby="dash-resources">
      <CardHeader icon={Gauge} id="dash-resources" title="System resources" description="This app and its page renderer" />
      <div className="dashboard-character__bars">
        <Meter kind="cpu" label="App CPU" value={v.cpu} progress={v.cpuBar} sub={v.cpuSub} />
        <div className="dashboard-meter" data-ds-tip={v.ramTip ?? undefined}>
          <div className="dashboard-meter__head">
            <span className="dashboard-meter__label">App RAM</span>
            <span className="dashboard-meter__value" data-unknown={v.ram === UNKNOWN || undefined}>{v.ram}</span>
          </div>
          <div className="dashboard-meter__sub">{v.ramSub}</div>
        </div>
      </div>
      <div className="dashboard-note"><Clock aria-hidden="true" width={12} height={12} /> {v.note}</div>
    </Card>
  );
});

/* ------------------------------------------------------------------------------------------------ Recent activity */
function ActivityCard({ log }: { log: ReceivedSnapshot["log"] }) {
  const [events, setEvents] = useState<ActivityEvent[]>(() => mergeActivity([], log));
  useEffect(() => { setEvents((p) => mergeActivity(p, log)); }, [log]);
  const shown = [...events].reverse();                                    // newest first
  return (
    <Card as="section" className="dashboard-card" aria-labelledby="dash-activity">
      <CardHeader icon={History} id="dash-activity" title="Recent activity" description="The full record is in Logs" />
      {shown.length === 0 ? <div className="dashboard-empty">Nothing to show yet</div> : (
        <ul className="dashboard-activity">
          {shown.map((e) => (
            <li key={e.key} className="dashboard-activity__item">
              <span className="dashboard-activity__time">{e.time}</span>
              <span className="dashboard-activity__mark" data-tone={e.tone} aria-hidden="true" />
              <span className="dashboard-activity__text">{e.text}</span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

/* ------------------------------------------------------------------------------------------------ control area */
const OVERLAY_TIP = "Status HUD on the game window: state, target, monsters seen, picture age, HP and MP. No markers on the game picture.";

function ControlArea({ snap }: { snap: ReceivedSnapshot }) {
  const ctl = useCtl(); const d = useDash();
  const latched = !!ctl?.latched; const connected = !!ctl?.connected;
  const noFigures = !d || d.state === "idle";
  const row = useRef<HTMLDivElement>(null);
  useEstopLift(row);                                         // B1: the update notice and the toasts stay above this bar
  return (
    <StickyActionBar className="dashboard-controlbar" role="region" aria-label="Controls" data-estop-zone="">
      <div className="dashboard-controls" ref={row}>
        <StartStop big />
        {latched ? <ResetEstopButton big label="Reset emergency stop" /> : <EstopButton big label="Emergency stop (F12)" />}
      </div>
      <div className="dashboard-controls__more">
        <label className="dashboard-toggle">
          <Checkbox checked={snap.watching} onCheckedChange={(v) => ctl?.setWatching(v === true)} />I'm watching the game
        </label>
        <label className="dashboard-toggle" data-ds-tip={OVERLAY_TIP}>
          <Switch checked={snap.overlay} onCheckedChange={(v) => ctl?.setting("overlay", v, "Detection overlay")} aria-label="Detection overlay" />
          Detection overlay
        </label>
        <span className="dashboard-controls__actions">
          <Button size="sm" icon={connected ? Unplug : Plug} disabled={!ctl || ctl.farming} onClick={ctl?.toggleConn}
            tip={ctl?.farming ? "Stop the run first" : connected ? "Stop watching the game" : "Watch the game without farming - no keys are pressed"}>
            {connected ? "Disconnect" : "Connect"}</Button>
          <Button size="sm" icon={RotateCcw} disabled={noFigures} onClick={() => void resetDash()}
            tip={noFigures ? "No session figures to reset yet" : "Clear this session's EXP figures (asks first)"}>Reset statistics</Button>
        </span>
      </div>
    </StickyActionBar>
  );
}

/* ------------------------------------------------------------------------------------------------ developer section */
/* Development builds only (release false): never in the customer view. */
function ModeSelect() {
  const c = useCtl();
  return (
    <Select value={c?.mode} onValueChange={(v) => c?.setMode(v)} disabled={!c || c.latched || c.farming}>
      <SelectTrigger className="w-[200px]" title="Mode"><span className="flex items-center gap-2"><Gamepad2 aria-hidden="true" width={16} height={16} /><SelectValue /></span></SelectTrigger>
      <SelectContent>
        <SelectItem value="practice">Practice</SelectItem>
        <SelectItem value="walk">Walk only</SelectItem>
        <SelectItem value="attack">Walk + attack</SelectItem>
        <SelectItem value="patrol">Smart Patrol</SelectItem>
        <SelectItem value="patrol_dry">Smart Patrol - no keys</SelectItem>
      </SelectContent>
    </Select>
  );
}

function DeveloperSection({ snap, lab }: { snap: ReceivedSnapshot; lab: boolean }) {
  const ctl = useCtl(); const [open, setOpen] = useState(false);
  return (
    <Card as="section" aria-label="Developer">
      <button type="button" className="dashboard-dev__toggle" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? <ChevronDown aria-hidden="true" /> : <ChevronRight aria-hidden="true" />}<Wrench aria-hidden="true" />Developer
      </button>
      {open && (
        <div className="dashboard-dev__body">
          <div className="dashboard-dev__row">
            <ModeSelect />
            {lab && <label className="dashboard-toggle">
              <Switch checked={snap.geometry} onCheckedChange={(v) => ctl?.setting("geometry", v, "Show map geometry")} aria-label="Show map geometry (lab)" />
              <Layers aria-hidden="true" width={16} height={16} />Show map geometry (lab)
            </label>}
            {lab && <ActionButton label="Calibrate map title..." icon={ScanSearch} cmd="ui.open_dialog" args={{ name: "map_title_wizard" }} />}
          </div>
          <StatChips stats={snap.view.stats} />
          <dl className="dashboard-dev__table">
            {snap.view.advanced.length === 0 ? <><dt>Recognition</dt><dd>Nothing to show yet</dd></>
              : snap.view.advanced.map(([k, v]) => <div key={k} className="contents"><dt>{k}</dt><dd>{v}</dd></div>)}
          </dl>
        </div>
      )}
    </Card>
  );
}

/* ------------------------------------------------------------------------------------------------ part boundary */
/* Review m1: a render error inside a part shows this short message in place of that part; the other parts and the
   control area (outside every boundary) stay. It stays until the screen is opened again (no automatic retry: a fault
   that repeats would repeat on every update). The error goes to the page's console. */
export class PartBoundary extends Component<{ label: string; children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  componentDidCatch(error: unknown, info: ErrorInfo) {
    console.error(`Dashboard: ${this.props.label} could not be shown`, error, info.componentStack);
  }
  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <AlertBanner tone="warning" icon={TriangleAlert} role="status" className="dashboard-part-error">
        {this.props.label} could not be shown. Start, Stop and the emergency stop still work.
      </AlertBanner>
    );
  }
}

/* ------------------------------------------------------------------------------------------------ the Dashboard */
export interface DashboardProps {
  snap: ReceivedSnapshot; model: Model; fresh: Fresh | null; mapData: MapPayload | null; lab: boolean; changeMap: boolean;
  release: boolean;      // F-13: the customer build has ONE mode (Smart Patrol) - no developer section
  stale: boolean;        // the status is stale or silent: the cards are dimmed, the control area and System resources (own freshness) are not
  compact: boolean;      // the Compact window layout (the internal grid follows the Dashboard's own width)
}

export function Dashboard({ snap, model, mapData, lab, changeMap, release, stale, compact }: DashboardProps) {
  return (
    <DsScope className="dashboard-scope km-editor">
      <div className="dashboard-content" data-cat="dash-panel" data-stale={stale || undefined}>
        <PartBoundary label="The session figures"><KpiRow /></PartBoundary>
        <div className="dashboard-primary">
          <PartBoundary label="Character status"><CharacterCard s={model} /></PartBoundary>
          <PartBoundary label="Current map">
            <MapCard snap={snap} model={model} mapData={mapData} changeMap={changeMap} compact={compact} />
          </PartBoundary>
        </div>
        <div className="dashboard-secondary">
          <PartBoundary label="Session information"><SessionCard snap={snap} model={model} /></PartBoundary>
          <PartBoundary label="System resources"><ResourcesCard /></PartBoundary>
          <PartBoundary label="Recent activity"><ActivityCard log={snap.log} /></PartBoundary>
        </div>
        {!release && <PartBoundary label="The developer section"><DeveloperSection snap={snap} lab={lab} /></PartBoundary>}
        <ControlArea snap={snap} />
      </div>
    </DsScope>
  );
}
