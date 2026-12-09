/* Dashboard, Full (>= 1100 px wide) and Compact (a window next to the game, ~800x600) layouts, as in the prototype.
   Everything needed to monitor (status, controls, emergency stop + F12 notice, the six tiles) is above the fold. */
import { useState } from "react";
import { Activity, ChartColumn, ChevronDown, ChevronRight, Eye, Gamepad2, Layers, Map, MapPin, Plug, RotateCcw, ScanSearch, Unplug } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { Dot, IconWell, TONE_BG, TONE_TEXT, headText, type Icon } from "@/components/common";
import { ActionButton, EstopButton, F12Notice, ResetEstopButton, StartStop, useCtl } from "@/components/controls";
import { AreaBar, FreshPill, MapPreviewCard, StatChips, type Fresh } from "@/components/status";
import { cn } from "@/lib/utils";
import type { MapPayload, ReceivedSnapshot, Tone } from "@/bridge/types";
import { usePages } from "@/bridge/hooks";
import { LEVEL_TONE, mapText, type Model, type Tile } from "./dashboard-model";
import { readinessNote } from "./dashboard/honesty";
import { UNKNOWN, statsView } from "./dashboard/stats";
import { resetDash, useDash, useDashSilence } from "./dashboard/use-dash";
import { useOnboarding, usePollState } from "./onboarding/session";

const HERO: Record<Tone, string> = {
  ok: "border-success/35 bg-[linear-gradient(135deg,rgba(34,197,94,0.14),rgba(17,23,35,0.0)_55%)]",
  info: "border-primary/35", warn: "border-warning/40 bg-[linear-gradient(135deg,rgba(245,158,11,0.13),rgba(17,23,35,0)_55%)]",
  bad: "border-danger/45 bg-[linear-gradient(135deg,rgba(239,68,68,0.16),rgba(17,23,35,0)_55%)]", idle: "",
};

function ConnectButton({ dense }: { dense?: boolean }) {
  const c = useCtl();
  const connected = !!c?.connected;
  if (dense) {
    return (
      <button onClick={c?.toggleConn} disabled={!c || c.farming} title={connected ? "Disconnect (stop watching the game)" : "Connect - watch the game without farming, no keys are pressed"}
        className="flex h-5 items-center gap-1 rounded border border-border bg-card-2 px-1.5 text-[10.5px] text-muted hover:text-foreground disabled:cursor-not-allowed disabled:opacity-60">
        {connected ? <><Unplug className="size-3" />Disconnect</> : <><Plug className="size-3" />Connect</>}
      </button>
    );
  }
  return (
    <Button size="sm" className="mt-2" disabled={!c || c.farming} onClick={c?.toggleConn} title="Watch the game without farming - no keys are pressed">
      {connected ? <><Unplug />Disconnect</> : <><Plug />Connect</>}
    </Button>
  );
}

function StatusTile({ t }: { t: Tile }) {
  return (
    <Card className="flex min-h-[96px] gap-3 p-3.5">
      <IconWell icon={t.icon} />
      <div className="min-w-0 flex-1">
        <div className="flex items-center justify-between">
          <span className="text-[12.5px] text-muted">{t.title}</span>
          <Dot tone={t.tone} />
        </div>
        <div className={cn("mt-0.5 text-[19px] font-bold leading-tight tracking-tight", t.tone === "warn" && "text-warning",
          t.tone === "bad" && "text-danger")}>{t.value}</div>
        <div className="truncate text-[12.5px] text-muted">{t.sub}</div>
        {t.progress !== undefined && (
          <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-card-2">
            <div className={cn("h-full rounded-full", TONE_BG[t.tone])} style={{ width: `${t.progress * 100}%` }} />
          </div>
        )}
        {t.area && <AreaBar a={t.area} />}
        {t.key === "game" && <ConnectButton />}
      </div>
    </Card>
  );
}

/* Compact: one-line header per tile, ~74 px high, 3 per row */
function DenseTile({ t }: { t: Tile }) {
  return (
    <Card className="flex min-w-0 flex-col gap-0.5 px-3 py-2">
      <div className="flex items-center gap-1.5">
        <t.icon className={cn("size-3.5 shrink-0", t.tone === "ok" || t.tone === "idle" ? "text-muted" : TONE_TEXT[t.tone])} />
        <span className="truncate text-[12px] text-muted">{t.title}</span>
        <span className="ml-auto flex items-center gap-1.5">
          {t.key === "game" && <ConnectButton dense />}
          <Dot tone={t.tone} className="size-2" />
        </span>
      </div>
      <div className={cn("truncate text-[16.5px] font-bold leading-tight tracking-tight", t.tone === "warn" && "text-warning",
        t.tone === "bad" && "text-danger")}>{t.value}</div>
      <div className="truncate text-[11.5px] text-muted">{t.sub}</div>
      {t.area && <AreaBar a={t.area} small />}
      {t.progress !== undefined && (
        <div className="relative mt-1 h-1 rounded-full bg-card-2">
          <div className={cn("h-full rounded-full", TONE_BG[t.tone])} style={{ width: `${t.progress * 100}%` }} />
        </div>
      )}
    </Card>
  );
}

function SwitchRow({ icon, title, caption, checked, onChange }: {
  icon: Icon; title: string; caption: string; checked: boolean; onChange: (v: boolean) => void;
}) {
  return (
    <Card className="flex items-center gap-3 px-4 py-3">
      <IconWell icon={icon} />
      <div className="min-w-0 flex-1">
        <div className="text-sm font-semibold">{title}</div>
        <div className="text-[12px] leading-snug text-muted">{caption}</div>
      </div>
      <Switch checked={checked} onCheckedChange={onChange} aria-label={title} />
    </Card>
  );
}

function AdvancedRows({ rows }: { rows: [string, string][] }) {
  return (
    <div className="border-t border-border px-3 py-2 text-[12px] text-muted">
      {rows.length === 0 ? "Nothing to show yet" : rows.map(([k, v]) => (
        <div key={k} className="grid grid-cols-[minmax(0,180px)_1fr] gap-2 py-0.5"><span className="truncate text-faint">{k}</span><span className="break-words">{v}</span></div>
      ))}
    </div>
  );
}

function ModeSelect({ compact }: { compact?: boolean }) {
  const c = useCtl();
  return (
    <Select value={c?.mode} onValueChange={(v) => c?.setMode(v)} disabled={!c || c.latched || c.farming}>
      <SelectTrigger className={compact ? "h-8 w-[172px]" : "w-[164px]"} title="Mode"><span className="flex items-center gap-2"><Gamepad2 className="size-4 text-muted" /><SelectValue /></span></SelectTrigger>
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

function LiveActivity({ log, compact }: { log: Model["log"]; compact?: boolean }) {
  return (
    <ul className="flex flex-col">
      {log.length === 0 && <li className="py-1 text-[12px] text-faint">No activity yet</li>}
      {log.map(([t, lvl, msg], i) => (
        <li key={i} className={cn("grid items-center gap-2 border-b border-border/60 last:border-0",
          compact ? "grid-cols-[54px_50px_1fr] py-[3px] text-[12px]" : "grid-cols-[58px_52px_1fr] py-2 text-[12.5px]")}>
          <span className="tabular-nums text-faint">{t}</span>
          <Badge tone={LEVEL_TONE[lvl]}>{lvl}</Badge>
          <span className="truncate text-foreground/90">{msg}</span>
        </li>
      ))}
    </ul>
  );
}

/* F-15 session statistics: the app's "dash" channel (msbot/ui/dashboard_commands.py). Unknown shows "—", a bound or a
   range exactly as the app reports it; nothing is estimated here (screens/dashboard/stats.ts). HP is the HP tile; MP is
   the status snapshot's MP reading (G2). A silent channel shows the figures dimmed with their age, never blanked (G9). */
function SessionStats({ compact, mp }: { compact?: boolean; mp: Tile | null }) {
  const d = useDash(); const v = statsView(d, mp, useDashSilence());
  return (
    <Card className={compact ? "px-3 py-2" : "p-4"}>
      <div className={cn("flex items-center gap-2 font-semibold", compact ? "mb-1 text-[13px]" : "mb-2 text-[15px]")}>
        <ChartColumn className={cn("text-primary", compact ? "size-4" : "size-[18px]")} />Session statistics
        <span className="ml-auto truncate text-[11px] font-normal text-faint">{v.header}</span>
        {d && d.state !== "idle" && (
          <button onClick={() => void resetDash()} title="Reset the session statistics"
            className="flex h-5 shrink-0 items-center gap-1 rounded border border-border bg-card-2 px-1.5 text-[10.5px] font-normal text-muted hover:text-foreground">
            <RotateCcw className="size-3" />Reset
          </button>
        )}
      </div>
      <div className={cn("grid gap-x-3 gap-y-0.5", compact ? "grid-cols-3 text-[11.5px]" : "grid-cols-2 text-[12.5px]",
        v.stale && "opacity-45 grayscale")}>
        {v.rows.map((r) => (
          <div key={r.key} className="flex min-w-0 justify-between gap-2" title={[r.title, r.why].filter(Boolean).join(" - ") || undefined}>
            <span className="truncate text-muted">{r.label}</span>
            <span className={cn("truncate tabular-nums", r.faint || r.value === UNKNOWN ? "text-faint" : "font-semibold")}>{r.value}</span>
          </div>
        ))}
      </div>
      {v.progress !== null && (
        <div className="mt-1.5 h-1 overflow-hidden rounded-full bg-card-2" title="EXP % of this level">
          <div className="h-full rounded-full bg-primary" style={{ width: `${v.progress * 100}%` }} />
        </div>
      )}
      {v.note && <div className="mt-1 truncate text-[11px] text-warning" title={v.noteTitle ?? undefined}>{v.note}</div>}
    </Card>
  );
}

export interface DashboardProps {
  snap: ReceivedSnapshot; model: Model; fresh: Fresh | null; mapData: MapPayload | null; lab: boolean; changeMap: boolean;
  release: boolean;      // F-13: the customer build has ONE mode (Smart Patrol) - no mode selector
}

function HeaderActions({ lab, changeMap }: { lab: boolean; changeMap: boolean }) {
  return <>
    {lab && <ActionButton label="Calibrate map title..." icon={ScanSearch} cmd="ui.open_dialog" args={{ name: "map_title_wizard" }} />}
    {changeMap && <ActionButton label="Change map" icon={Map} cmd="map.change" />}
  </>;
}

export function CompactDashboard({ snap, model: s, fresh, mapData, lab, changeMap, release }: DashboardProps) {
  const ctl = useCtl(); const [advanced, setAdvanced] = useState(false);
  const { mapName, setupNote } = mapText(snap, usePages()?.settings?.profile); const latched = !!ctl?.latched;
  usePollState(false, 0); const ready = readinessNote(useOnboarding(), snap.view.farming);   // G10: once per mount, no poll
  return (
    <div className="flex flex-col gap-2.5 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 items-baseline gap-2.5">
          <h1 className="text-[19px] font-bold leading-tight tracking-tight">Dashboard</h1>
          {fresh && <FreshPill f={fresh} />}
          <span className="flex min-w-0 items-center gap-1 truncate text-[12.5px] text-muted">
            <MapPin className="size-3.5 shrink-0 text-primary" />{mapName}{setupNote && <span className="text-faint"> · {setupNote}</span>}</span>
        </div>
        <div className="flex flex-wrap gap-1.5"><HeaderActions lab={lab} changeMap={changeMap} /></div>
      </div>

      <Card className={cn("p-3", HERO[s.tone])}>
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
          <div className="flex min-w-0 items-start gap-2.5">
            <Dot tone={s.tone} className="mt-1.5 size-3 shrink-0" />
            <div className="min-w-0">
              <div className={cn("text-[19px] font-bold leading-tight tracking-tight", headText(s.tone))}>{s.title}</div>
              <div className="text-[12.5px] text-muted">{s.detail}</div>
              {ready && <div className="text-[12.5px] text-muted">{ready}</div>}
            </div>
          </div>
          <div className="flex items-center gap-3">
            {!release && <ModeSelect compact />}
            <label className="flex items-center gap-1.5 whitespace-nowrap text-[12.5px]">
              <Checkbox checked={snap.watching} onCheckedChange={(v) => ctl?.setWatching(v === true)} />I'm watching
            </label>
          </div>
        </div>
        {snap.view.stats.length > 0 && <div className="mt-2"><StatChips stats={snap.view.stats} /></div>}
        <div className="mt-2.5 grid grid-cols-3 gap-2">
          <StartStop />
          {latched ? <ResetEstopButton label="Reset e-stop" /> : <EstopButton />}
        </div>
        <div className="mt-2"><F12Notice small /></div>
      </Card>

      <div className="grid grid-cols-2 gap-2 min-[640px]:grid-cols-3">
        {s.tiles.map((t) => <DenseTile key={t.key} t={t} />)}
      </div>

      <div className="grid gap-2.5 min-[700px]:grid-cols-[minmax(0,1fr)_260px]">
        <Card className="px-3 py-2">
          <div className="mb-1 flex items-center gap-2 text-[13px] font-semibold"><Activity className="size-4 text-primary" />Live activity</div>
          <LiveActivity log={s.log} compact />
        </Card>
        <Card className="flex flex-col px-3 py-2">
          <div className="mb-1.5 flex items-center gap-2 text-[13px] font-semibold"><Map className="size-4 text-primary" />Current map</div>
          <MapPreviewCard info={snap.map_preview} data={mapData} height={104} />
        </Card>
      </div>

      <SessionStats compact mp={s.mp} />

      <div className="grid gap-2.5 min-[700px]:grid-cols-2">
        <SwitchRow icon={Eye} title="Detection overlay" caption="Status HUD on the game window: state, target, monsters seen, picture age, HP and MP. No markers on the game picture."
          checked={snap.overlay} onChange={(v) => ctl?.setting("overlay", v, "Detection overlay")} />
        {lab && <SwitchRow icon={Layers} title="Show map geometry (lab)" caption="Static floors and ropes on the minimap (lab only)"
          checked={snap.geometry} onChange={(v) => ctl?.setting("geometry", v, "Show map geometry")} />}
      </div>
      <Card>
        <button className="flex w-full items-center gap-2 px-3 py-2 text-[13px] font-semibold text-muted hover:text-foreground"
          onClick={() => setAdvanced(!advanced)}>
          {advanced ? <ChevronDown className="size-4" /> : <ChevronRight className="size-4" />}Advanced diagnostics
        </button>
        {advanced && <AdvancedRows rows={snap.view.advanced} />}
      </Card>
    </div>
  );
}

export function FullDashboard({ snap, model: s, fresh, mapData, lab, changeMap, release }: DashboardProps) {
  const ctl = useCtl(); const [advanced, setAdvanced] = useState(false);
  const { mapName, setupNote } = mapText(snap, usePages()?.settings?.profile); const latched = !!ctl?.latched;
  usePollState(false, 0); const ready = readinessNote(useOnboarding(), snap.view.farming);   // G10: once per mount, no poll
  return (
    <div className="mx-auto flex max-w-[1400px] flex-col gap-3 p-4 min-[1100px]:p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex items-center gap-2.5">
            <h1 className="text-[26px] font-bold leading-tight tracking-tight">Dashboard</h1>{fresh && <FreshPill f={fresh} />}
          </div>
          <div className="mt-0.5 flex items-center gap-1.5 text-[14px] text-muted">
            <MapPin className="size-4 text-primary" />{mapName}{setupNote && <span className="text-faint"> · {setupNote}</span>}
          </div>
        </div>
        <div className="flex flex-wrap gap-2"><HeaderActions lab={lab} changeMap={changeMap} /></div>
      </div>

      <div className="grid gap-3 min-[1180px]:grid-cols-[minmax(0,1fr)_340px]">
        <div className="flex min-w-0 flex-col gap-3">
          <Card className={cn("p-4 min-[1100px]:p-5", HERO[s.tone])}>
            <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
              <div className="flex items-start gap-3">
                <Dot tone={s.tone} className="mt-2.5 size-3.5 shadow-[0_0_0_4px_rgba(255,255,255,0.04)]" />
                <div>
                  <div className={cn("text-[24px] font-bold leading-tight tracking-tight", headText(s.tone))}>{s.title}</div>
                  <div className="text-[14px] text-muted">{s.detail}</div>
                  {ready && <div className="text-[14px] text-muted">{ready}</div>}
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
                {!release && <div className="flex items-center gap-2">
                  <span className="text-[13px] text-muted">Mode</span>
                  <ModeSelect />
                </div>}
                <label className="flex items-center gap-2 text-[13.5px]">
                  <Checkbox checked={snap.watching} onCheckedChange={(v) => ctl?.setWatching(v === true)} />I'm watching the game
                </label>
              </div>
            </div>
            {snap.view.stats.length > 0 && <div className="mt-3"><StatChips stats={snap.view.stats} /></div>}
            <div className="mt-4 grid gap-2.5 min-[700px]:grid-cols-3">
              <StartStop big />
              {latched ? <ResetEstopButton big className="text-foreground" /> : <EstopButton big />}
            </div>
            <div className="mt-3"><F12Notice /></div>
          </Card>

          <div className="grid grid-cols-2 gap-3 min-[1100px]:grid-cols-3">
            {s.tiles.map((t) => <StatusTile key={t.key} t={t} />)}
          </div>

          <div className="grid gap-3 min-[900px]:grid-cols-2">
            <SwitchRow icon={Eye} title="Detection overlay" caption="Status HUD on the game window: state, target, monsters seen, picture age, HP and MP. No markers on the game picture."
              checked={snap.overlay} onChange={(v) => ctl?.setting("overlay", v, "Detection overlay")} />
            {lab && <SwitchRow icon={Layers} title="Show map geometry (lab)" caption="Static floors and ropes on the minimap (lab only)"
              checked={snap.geometry} onChange={(v) => ctl?.setting("geometry", v, "Show map geometry")} />}
          </div>

          <Card>
            <button className="flex w-full items-center gap-2 px-4 py-3 text-[14px] font-semibold text-muted hover:text-foreground"
              onClick={() => setAdvanced(!advanced)}>
              {advanced ? <ChevronDown className="size-4" /> : <ChevronRight className="size-4" />}Advanced diagnostics
            </button>
            {advanced && <AdvancedRows rows={snap.view.advanced} />}
          </Card>
        </div>

        {/* right column: current map, session statistics, live activity (below the page on small windows) */}
        <div className="grid gap-3 min-[700px]:grid-cols-2 min-[1180px]:grid-cols-1 min-[1180px]:content-start">
          <Card className="p-4">
            <div className="mb-3 flex items-center gap-2 text-[15px] font-semibold"><Map className="size-[18px] text-primary" />Current map</div>
            <MapPreviewCard info={snap.map_preview} data={mapData} height={170} />
          </Card>
          <SessionStats mp={s.mp} />
          <Card className="p-4">
            <div className="mb-2 flex items-center gap-2 text-[15px] font-semibold"><Activity className="size-[18px] text-primary" />Live activity</div>
            <LiveActivity log={s.log} />
          </Card>
        </div>
      </div>
    </div>
  );
}
