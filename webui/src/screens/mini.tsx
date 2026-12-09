/* Mini: a small always-visible monitor window next to the game (width < 520 or height < 360), as in the prototype.
   Status headline, 2x2 Game / HP / Monsters / Map, the session statistics strip (F-15: EXP, EXP/h, levels gained,
   level, EXP %, MP from the app's "dash" channel; unknown "—", a lower bound "≥n"), one-line warning, Start / Stop,
   Emergency stop (F12) full width.
   Display honesty (WP2, 2026-12-09): every BAD / WARN message is shown in full (G4: no line clamp, nothing only in a
   tooltip), also while the status is stale; the middle part scrolls, so Start / Stop and Emergency stop / Reset stay
   visible in every state (G21). The stale banner and the messages come FIRST in the scrolling part, then the grid and
   the session strip (WP2 review M2: no safety text below the fold at 460 x 300; honesty.miniSections). A reading
   that is not current names its state beside its title ("HP · Stale", stats.withState; m2). MP is the status
   snapshot's MP reading (G2); a silent "dash" channel dims the session figures and keeps them (G9). The look is
   unchanged (existing components and classes only). */
import { AlertTriangle, OctagonX } from "lucide-react";
import { Dot, TONE_BG, TONE_TEXT, headText } from "@/components/common";
import { EstopButton, MODE_NAME, ResetEstopButton, StartStop, useCtl } from "@/components/controls";
import { FreshPill, StaleBanner, type Fresh } from "@/components/status";
import { cn } from "@/lib/utils";
import type { Model, Tile } from "./dashboard-model";
import { MINI_GRID, miniNotes, miniSections } from "./dashboard/honesty";
import { UNKNOWN, miniCells, withState } from "./dashboard/stats";
import { useDash, useDashSilence } from "./dashboard/use-dash";

function MiniStat({ t }: { t: Tile | undefined }) {
  if (!t) return <div className="rounded-lg border border-dashed border-border bg-card px-2 py-1 text-[11px] text-faint">-</div>;
  return (
    <div className="flex min-w-0 items-center gap-2 rounded-lg border border-border bg-card px-2 py-1">
      <t.icon className={cn("size-4 shrink-0", t.tone === "ok" || t.tone === "idle" ? "text-muted" : TONE_TEXT[t.tone])} />
      <div className="min-w-0 flex-1">
        <div className="text-[10.5px] leading-none text-faint">{withState(t.title, t.kind, t.value)}</div>
        <div className={cn("truncate text-[13px] font-bold leading-tight", t.tone === "warn" && "text-warning", t.tone === "bad" && "text-danger")}>{t.value}</div>
        {t.progress !== undefined && <div className="mt-0.5 h-1 overflow-hidden rounded-full bg-card-2">
          <div className={cn("h-full rounded-full", TONE_BG[t.tone])} style={{ width: `${t.progress * 100}%` }} /></div>}
      </div>
      <Dot tone={t.tone} className="size-2" />
    </div>
  );
}

/* the session statistics: 3 x 2 compact cells; the full text (a range, why a value is unknown) is the tooltip */
function MiniSession({ mp }: { mp: Tile | null }) {
  const silence = useDashSilence(); const cells = miniCells(useDash(), mp, silence);
  return (
    <div className={cn("grid grid-cols-3 gap-x-2 gap-y-0.5 rounded-lg border border-border bg-card px-2 py-1",
      silence.silent && "opacity-45 grayscale")}>
      {cells.map((c) => (
        <div key={c.key} className="min-w-0" title={c.title}>
          <div className="text-[10px] leading-none text-faint">{c.label}</div>
          <div className={cn("truncate text-[12px] font-semibold leading-tight tabular-nums", c.value === UNKNOWN && "font-normal text-faint")}>{c.value}</div>
        </div>
      ))}
    </div>
  );
}

export function MiniView({ s, mapShort, stale, fresh }: { s: Model; mapShort: string; stale: string | null; fresh: Fresh | null }) {
  const c = useCtl(); const latched = !!c?.latched;
  // the status detail when BAD / WARN, then the problems the grid cannot show: in full, also while stale (G4)
  const notes = miniNotes(s, latched);
  const modeName = c ? MODE_NAME[c.mode] ?? c.mode : "";
  return (
    <div className={cn("flex h-full flex-col gap-1.5 p-2.5", s.tone === "bad" && "bg-[linear-gradient(180deg,rgba(239,68,68,0.10),transparent_45%)]",
      s.tone === "warn" && "bg-[linear-gradient(180deg,rgba(245,158,11,0.08),transparent_45%)]")}>
      <div className="flex items-center gap-2">
        <Dot tone={s.tone} className="size-3 shrink-0" />
        <div className="min-w-0 flex-1">
          <div className={cn("text-[15px] font-bold leading-tight", headText(s.tone))} title={s.detail}>{s.title}</div>
          <div className="flex items-center gap-1 text-[11px] text-muted">{fresh && <FreshPill f={fresh} small />}<span className="truncate">{mapShort} · {modeName}</span></div>
        </div>
      </div>
      <div className="flex min-h-0 flex-1 flex-col gap-1.5 overflow-y-auto">
        {miniSections(!!stale, notes).map((x, i) => x.kind === "stale" ? <StaleBanner key="stale" text={stale ?? ""} small />
          : x.kind === "grid" ? (
            <div key="grid" className={cn("grid grid-cols-2 gap-1.5", stale && "opacity-45 grayscale")}>
              {MINI_GRID.map((k) => <MiniStat key={k} t={s.tiles.find((t) => t.key === k)} />)}
            </div>
          ) : x.kind === "session" ? <div key="session" className={cn(stale && "opacity-45 grayscale")}><MiniSession mp={s.mp} /></div>
          : x.note.tone === "bad" ? (
            <div key={i} className="flex items-start gap-1.5 rounded-md border border-danger/40 bg-danger/10 px-2 py-1 text-[11.5px] font-medium leading-snug text-danger">
              <OctagonX className="mt-px size-3.5 shrink-0" /><span>{x.note.text}</span>
            </div>
          ) : (
            <div key={i} className="flex items-start gap-1.5 rounded-md border border-warning/40 bg-warning/10 px-2 py-1 text-[11.5px] font-medium leading-snug text-warning">
              <AlertTriangle className="mt-px size-3.5 shrink-0" /><span>{x.note.text}</span>
            </div>
          ))}
      </div>
      <div className="mt-auto grid grid-cols-2 gap-1.5">
        <StartStop small />
      </div>
      {latched ? <ResetEstopButton small label="Reset emergency stop" /> : <EstopButton small label="Emergency stop (F12)" />}
    </div>
  );
}
