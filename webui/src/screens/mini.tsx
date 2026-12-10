/* The production Mini Dashboard (window narrower than 520 px or lower than 360 px; no sidebar) - owner specification
   2026-12-09 (DASHBOARD_IMPLEMENTATION_SPEC.md sections A.6 / B.6; lead's interpretations in section C).
   - Top: the activity (status headline), the game connection, the map and the status's freshness.
   - The middle part scrolls. Safety and problem messages come FIRST and in full (G4; honesty.miniSections: the stale
     banner, the status detail when bad / warning or latched, every problem of a reading the Mini does not show itself),
     then two columns: the level and the HP / MP / EXP bars | EXP gained, EXP per hour, levels gained, duration.
   - One bottom row that never scrolls: Start, Stop and the ONE Emergency stop (F12), or its Reset when latched. The
     window header has no other emergency stop button on the Mini (App.tsx). Its labels are never cut (review m2): each
     button is at least as wide as its label, and a window too narrow for the row puts the Emergency stop on its own
     full-width line (dashboard.css). The update notice and the toasts stay above the row (review B1,
     ./dashboard/estop-lift.ts). A render error in the vitals or the session figures replaces only that part (review m1,
     PartBoundary): the stale banner, the messages and the row stay (re-check m1).
   Not on the Mini: CPU / RAM, map art, the activity list, developer items.
   Data and honesty rules as on the Desktop Dashboard (./dashboard.tsx): unknown is "—", a reading that is not current
   names its state and has no bar fill, a silent "dash" channel keeps the figures dimmed. */
import { useRef } from "react";
import { OctagonX, TriangleAlert } from "lucide-react";
import { Badge, type BadgeTone } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { DsScope } from "@/components/ui/ds-scope";
import { AlertBanner } from "@/components/ui/feedback";
import { EstopButton, ResetEstopButton, StartStop, useCtl } from "@/components/controls";
import type { Fresh } from "@/components/status";
import type { ReceivedSnapshot } from "@/bridge/types";
import { mapText, type Model } from "./dashboard-model";
import { Meter, PartBoundary, TileMeter } from "./dashboard";
import { useEstopLift } from "./dashboard/estop-lift";
import { miniNotes, miniSections, readinessHeadline } from "./dashboard/honesty";
import { UNKNOWN, characterView, kpiView } from "./dashboard/stats";
import { useDash, useDashSilence } from "./dashboard/use-dash";
import { useReadinessState } from "./dashboard/use-readiness";
import "./dashboard/dashboard.css";

const FRESH: Record<Fresh["kind"], [string, BadgeTone]> = {
  live: ["Updated", "neutral"], stale: ["Stale", "stale"], silent: ["No update", "stale"],
  not_connected: ["Not connected", "neutral"], no_data: ["Waiting for picture", "neutral"],
};
const STAT_LABEL: Record<string, string> = { exp: "EXP gained", exp_h: "EXP per hour", levels: "Levels gained", duration: "Duration" };

/** The left column: level and the HP / MP / EXP bars (a fill only for a current reading). */
function MiniVitals({ s, stale }: { s: Model; stale: boolean }) {
  const d = useDash(); const silence = useDashSilence(); const c = characterView(d);
  return (
    <Card variant="inset" as="section" className="mini-dashboard__panel" aria-label="Character" data-stale={stale || undefined}>
      <span className="mini-dashboard__level" data-unknown={c.level === UNKNOWN || undefined}>Level {c.level}
        {c.asOf && <small className="dashboard-asof">{c.asOf}</small>}</span>
      <TileMeter kind="hp" label="HP" t={s.tiles.find((t) => t.key === "hp")} />
      <TileMeter kind="mp" label="MP" t={s.mp} />
      <Meter kind="exp" label={c.asOf ? `EXP · ${c.asOf}` : "EXP"} value={c.expPct} progress={silence.silent ? null : c.progress} />
    </Card>
  );
}

/** The right column: the four session figures (the Desktop's KPI cards: the same values and the same unknown). */
function MiniSession({ stale }: { stale: boolean }) {
  const v = kpiView(useDash(), useDashSilence());
  return (
    <Card variant="inset" as="section" className="mini-dashboard__panel" aria-label="Session" data-stale={stale || v.stale || undefined}>
      <dl className="mini-dashboard__stats">
        {v.kpis.map((k) => (
          <div key={k.key} className="mini-dashboard__stat" data-stat={k.key} title={`${k.label}: ${k.value} - ${k.sub}`}>
            <dt>{STAT_LABEL[k.key]}</dt>
            <dd data-unknown={k.value === UNKNOWN || undefined}>{k.value}</dd>
          </div>
        ))}
      </dl>
    </Card>
  );
}

export function MiniView({ s: model, snap, stale, fresh }: { s: Model; snap: ReceivedSnapshot; stale: string | null; fresh: Fresh | null }) {
  const c = useCtl(); const latched = !!c?.latched;
  const s = readinessHeadline(model, useReadinessState(snap).state);   // R-m3: never "Ready" beside a readiness blocker
  const notes = miniNotes(s, latched);                    // in full, also while stale (G4)
  const controls = useRef<HTMLDivElement>(null);
  useEstopLift(controls);                                 // B1: the update notice and the toasts stay above the row
  const game = s.tiles.find((t) => t.key === "game");
  const { mapShort } = mapText(snap);
  const f = fresh ? FRESH[fresh.kind] : null;
  return (
    <DsScope className="mini-dashboard-scope km-editor">
      <div className="mini-dashboard" data-cat="dash-panel">
        <header className="mini-dashboard__top">
          <span className="mini-dashboard__dot" data-tone={s.tone} aria-hidden="true" />
          <div className="mini-dashboard__status">
            <span className="mini-dashboard__headline" data-tone={s.tone}>{s.title}</span>
            <span className="mini-dashboard__meta">
              {game && <span data-tone={game.tone}>Game: {game.value}</span>}
              <span>Map: {mapShort}</span>
              {f && fresh && <Badge size="sm" tone={f[1]} tip={fresh.text}>{fresh.label ?? f[0]}</Badge>}
            </span>
          </div>
        </header>
        <div className="mini-dashboard__scroll">
          {miniSections(!!stale, notes).map((x, i) => x.kind === "stale"
            ? <AlertBanner key="stale" tone="warning" icon={TriangleAlert} role="alert">{stale}</AlertBanner>
            : x.kind === "grid" ? <PartBoundary key="grid" label="Level, HP, MP and EXP"><MiniVitals s={s} stale={!!stale} /></PartBoundary>
            : x.kind === "session" ? <PartBoundary key="session" label="The session figures"><MiniSession stale={!!stale} /></PartBoundary>
            : x.note.tone === "bad"
              ? <AlertBanner key={i} tone="danger" icon={OctagonX} role="alert">{x.note.text}</AlertBanner>
              : <AlertBanner key={i} tone="warning" icon={TriangleAlert} role="status">{x.note.text}</AlertBanner>)}
        </div>
        <div className="mini-dashboard__controls" role="region" aria-label="Controls" data-estop-zone="" ref={controls}>
          <StartStop small />
          {latched ? <ResetEstopButton small label="Reset emergency stop" /> : <EstopButton small label="Emergency stop (F12)" />}
        </div>
      </div>
    </DsScope>
  );
}
