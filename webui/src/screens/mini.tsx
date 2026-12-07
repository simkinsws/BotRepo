/* Mini: a small always-visible monitor window next to the game (width < 520 or height < 360), as in the prototype.
   Status headline, 2x2 Game / HP / Monsters / Map, the session statistics strip (F-15: EXP, EXP/h, levels gained,
   level, EXP %, MP from the app's "dash" channel; unknown "—", a lower bound "≥n"), one-line warning, Start / Stop,
   Emergency stop (F12) full width. */
import { AlertTriangle, OctagonX } from "lucide-react";
import { Dot, TONE_BG, TONE_TEXT, headText } from "@/components/common";
import { EstopButton, MODE_NAME, ResetEstopButton, StartStop, useCtl } from "@/components/controls";
import { FreshPill, StaleBanner, type Fresh } from "@/components/status";
import { cn } from "@/lib/utils";
import type { Model, Tile } from "./dashboard-model";
import { UNKNOWN, miniCells } from "./dashboard/stats";
import { useDash } from "./dashboard/use-dash";

function MiniStat({ t }: { t: Tile | undefined }) {
  if (!t) return <div className="rounded-lg border border-dashed border-border bg-card px-2 py-1 text-[11px] text-faint">-</div>;
  return (
    <div className="flex min-w-0 items-center gap-2 rounded-lg border border-border bg-card px-2 py-1">
      <t.icon className={cn("size-4 shrink-0", t.tone === "ok" || t.tone === "idle" ? "text-muted" : TONE_TEXT[t.tone])} />
      <div className="min-w-0 flex-1">
        <div className="text-[10.5px] leading-none text-faint">{t.title}</div>
        <div className={cn("truncate text-[13px] font-bold leading-tight", t.tone === "warn" && "text-warning", t.tone === "bad" && "text-danger")}>{t.value}</div>
        {t.progress !== undefined && <div className="mt-0.5 h-1 overflow-hidden rounded-full bg-card-2">
          <div className={cn("h-full rounded-full", TONE_BG[t.tone])} style={{ width: `${t.progress * 100}%` }} /></div>}
      </div>
      <Dot tone={t.tone} className="size-2" />
    </div>
  );
}

const MINI_GRID = ["game", "hp", "monsters", "map"];

/* the session statistics: 3 x 2 compact cells; the full text (a range, why a value is unknown) is the tooltip */
function MiniSession() {
  const cells = miniCells(useDash());
  return (
    <div className="grid grid-cols-3 gap-x-2 gap-y-0.5 rounded-lg border border-border bg-card px-2 py-1">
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
  // the grid already colours Game / HP / Monsters / Map; the strip names the problems the grid cannot show
  const warnings = s.tiles.filter((t) => (t.tone === "warn" || t.tone === "bad") && !MINI_GRID.includes(t.key));
  const text = warnings.map((t) => `${t.title}: ${t.value}`).join(" · ");
  const modeName = c ? MODE_NAME[c.mode] ?? c.mode : "";
  return (
    <div className={cn("flex h-full flex-col gap-1.5 p-2.5", s.tone === "bad" && "bg-[linear-gradient(180deg,rgba(239,68,68,0.10),transparent_45%)]",
      s.tone === "warn" && "bg-[linear-gradient(180deg,rgba(245,158,11,0.08),transparent_45%)]")}>
      <div className="flex items-center gap-2">
        <Dot tone={s.tone} className="size-3 shrink-0" />
        <div className="min-w-0 flex-1">
          <div className={cn("truncate text-[15px] font-bold leading-tight", headText(s.tone))} title={s.detail}>{s.title}</div>
          <div className="flex items-center gap-1 text-[11px] text-muted">{fresh && <FreshPill f={fresh} small />}<span className="truncate">{mapShort} · {modeName}</span></div>
        </div>
      </div>
      <div className={cn("grid grid-cols-2 gap-1.5", stale && "opacity-45 grayscale")}>
        {MINI_GRID.map((k) => <MiniStat key={k} t={s.tiles.find((t) => t.key === k)} />)}
      </div>
      <div className={cn(stale && "opacity-45 grayscale")}><MiniSession /></div>
      {stale ? <StaleBanner text={stale} small /> : latched ? (
        <div className="flex items-start gap-1.5 rounded-md border border-danger/40 bg-danger/10 px-2 py-1 text-[11.5px] font-medium leading-snug text-danger" title={s.detail}>
          <OctagonX className="mt-px size-3.5 shrink-0" /><span className="line-clamp-2">{s.detail}</span>
        </div>
      ) : warnings.length > 0 && (
        <div className="flex items-start gap-1.5 rounded-md border border-warning/40 bg-warning/10 px-2 py-1 text-[11.5px] font-medium leading-snug text-warning" title={text}>
          <AlertTriangle className="mt-px size-3.5 shrink-0" /><span className="line-clamp-2">{text}</span>
        </div>
      )}
      <div className="mt-auto grid grid-cols-2 gap-1.5">
        <StartStop small />
      </div>
      {latched ? <ResetEstopButton small label="Reset emergency stop" /> : <EstopButton small label="Emergency stop (F12)" />}
    </div>
  );
}
