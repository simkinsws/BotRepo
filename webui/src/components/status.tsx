/* Status pieces shared by the Dashboard and the other screens (from the prototype). */
import { memo } from "react";
import { Activity, CircleCheck, CircleHelp, Clock, Cpu, Footprints, Heart, Hourglass, Image as ImageIcon, Info, Repeat, Unplug, Zap } from "lucide-react";
import { cn } from "@/lib/utils";
import type { Area, MapPayload, ReceivedSnapshot, Snapshot } from "@/bridge/types";
import type { Icon } from "./common";

/* The farming edges and the character's minimap x, drawn like the Qt Dashboard's AreaBar: zoomed to the edges
   (+12 % padding), L / R marks, a dot green inside / amber outside. */
export function AreaBar({ a, small }: { a: Area; small?: boolean }) {
  if (a.left == null || a.right == null) {
    return <div className={cn("text-faint", small ? "mt-0.5 text-[10.5px]" : "mt-1.5 text-[11.5px]")}>Edges not set</div>;
  }
  const xs = [a.left, a.right, ...(a.x != null ? [a.x] : [])];
  let lo = Math.min(...xs), hi = Math.max(...xs);
  const pad = Math.max(4, (hi - lo) * 0.12); lo -= pad; hi += pad;
  const pct = (v: number) => ((v - lo) / (hi - lo)) * 100;
  const inside = a.x != null && a.left - 1 <= a.x && a.x <= a.right + 1;
  return (
    <div className={cn("relative", small ? "mt-1.5 mb-0.5 h-1" : "mt-2.5 mb-1 h-1.5")} title={`Edges ${a.left.toFixed(0)}-${a.right.toFixed(0)}`
      + (a.x != null ? `, character at ${a.x.toFixed(0)}` : "")}>
      <div className="absolute inset-0 rounded-full bg-card-2" />
      <div className="absolute inset-y-0 rounded-full bg-primary/55" style={{ left: `${pct(a.left)}%`, width: `${pct(a.right) - pct(a.left)}%` }} />
      {[a.left, a.right].map((v, i) => <span key={i} className="absolute -top-1 w-0.5 rounded bg-primary" style={{ left: `calc(${pct(v)}% - 1px)`, height: "calc(100% + 8px)" }} />)}
      {a.x != null && <span className={cn("absolute -top-[3px] rounded-full ring-2 ring-card", small ? "size-2.5" : "size-3",
        inside ? "bg-success" : "bg-warning")} style={{ left: `calc(${pct(a.x)}% - ${small ? 5 : 6}px)` }} />}
    </div>
  );
}

/* F-13 completion: the Smart Patrol input run adds verified / unverified level changes, HP potions, the native state
   (DEGRADED / FAULT shown as the app writes it) and the R-B8 picture age (msbot/ui/shell/status_view.py). */
const CHIP_ICON: Record<string, Icon> = { Attacks: Zap, Walks: Footprints, Turns: Repeat, "Verified level changes": CircleCheck,
  Unverified: CircleHelp, "HP potions": Heart, Native: Cpu, "R-B8 picture": ImageIcon };
export function StatChips({ stats }: { stats: [string, string][] }) {
  if (!stats.length) return null;
  return (
    <div className="flex flex-wrap gap-1.5">
      {stats.map(([k, v]) => { const I = CHIP_ICON[k] ?? Info; return (
        <span key={k} className="flex items-center gap-1.5 rounded-md border border-border bg-card-2 px-2 py-0.5 text-[12px] text-muted">
          <I className="size-3.5" />{k}<b className="tabular-nums text-foreground">{v}</b></span>); })}
    </div>
  );
}

export const SILENT_MS = 3000;
/* Four clearly different situations:
   live           - green "Live" pill
   stale / silent - VIOLET "Stale" / "No update" pill + banner, status dimmed and greyed (old data)
   not connected  - grey "Not connected" pill (no game picture; tiles say so)
   warnings       - amber, from the bot's own status (hero, tiles) - unchanged by freshness */
export type FreshKind = "live" | "stale" | "silent" | "not_connected" | "no_data";
export interface Fresh { kind: FreshKind; text: string | null }
export function freshness(x: ReceivedSnapshot | null, now: number): Fresh | null {
  if (!x) return null;
  const silentMs = Math.max(0, now - x.recv);
  if (silentMs > SILENT_MS) return { kind: "silent", text: `No update from the bot for ${Math.round(silentMs / 1000)} s - the status shown is out of date` };
  if (x.freshness === "stale") return { kind: "stale", text: `Game picture not updating for ${Math.round((x.age_ms ?? 0) / 1000)} s - the status shown may be out of date` };
  return { kind: x.freshness, text: null };
}
const FRESH: Record<FreshKind, [string, string, Icon]> = {
  live: ["Live", "border-success/50 bg-success/10 text-success", Activity],
  stale: ["Stale", "border-stale/60 bg-stale/15 text-stale", Clock],
  silent: ["No update", "border-stale/60 bg-stale/15 text-stale", Clock],
  not_connected: ["Not connected", "border-border-strong bg-card-2 text-muted", Unplug],
  no_data: ["Waiting for picture", "border-border-strong bg-card-2 text-muted", Hourglass],
};
export function FreshPill({ f, small }: { f: Fresh; small?: boolean }) {
  const [label, cls, I] = FRESH[f.kind];
  return <span className={cn("flex shrink-0 items-center gap-1 rounded-md border font-bold uppercase tracking-wide", cls,
    small ? "px-1 py-px text-[9.5px]" : "px-1.5 py-0.5 text-[10.5px]")} title={f.text ?? label}>
    <I className={small ? "size-2.5" : "size-3"} />{label}</span>;
}

export function StaleBanner({ text, small }: { text: string; small?: boolean }) {
  return (
    <div role="alert" className={cn("flex items-start gap-2 rounded-md border border-stale/60 bg-stale/15 font-semibold leading-snug text-stale",
      small ? "px-2 py-1 text-[11.5px]" : "px-3 py-2 text-[13px]")}>
      <Clock className={cn("shrink-0", small ? "mt-px size-3.5" : "mt-0.5 size-4")} /><span className={small ? "line-clamp-2" : ""}>{text}</span>
    </div>
  );
}

/* The selected map from the local catalog: picture + floors (blue) and ropes (amber) in the same pixel space. Display
   only: a picture of the map the bot is set up for, not what the game shows, and no character marker (no verified
   minimap-to-catalog alignment). Re-renders only when the map changes. */
export type MapRef = Snapshot["map_preview"];
export const MapPreviewCard = memo(function MapPreviewCard({ info, data, height }: { info: MapRef | null; data: MapPayload | null; height: number }) {
  if (!info?.id || !data || data.id !== info.id) {
    return (
      <div className="flex flex-col justify-center gap-1 rounded-md border border-dashed border-border-strong bg-card-2 px-3 text-[12px] text-muted" style={{ minHeight: height }}>
        <span className="font-semibold text-foreground/85">No map preview</span><span>{info?.reason ?? "Waiting for the map"}</span>
      </div>
    );
  }
  return (
    <div>
      <div className="relative overflow-hidden rounded-md border border-border bg-[#0d1a33]" style={{ height }}>
        {/* picture at its real pixel size, geometry in the same pixel space (no scaling, as msbot.geometry) */}
        <svg viewBox={`0 0 ${Math.max(data.w, data.img_w)} ${Math.max(data.h, data.img_h)}`} preserveAspectRatio="xMidYMid meet" className="absolute inset-0 size-full" role="img" aria-label={`Map ${data.label}`}>
          <image href={data.png} x={0} y={0} width={data.img_w} height={data.img_h} style={{ imageRendering: "pixelated" }} />
          <g stroke="#38bdf8" strokeWidth={0.9} strokeLinecap="round" opacity={0.9}>
            {data.floors.map((f, i) => <line key={i} x1={f[0]} y1={f[1]} x2={f[2]} y2={f[3]} />)}</g>
          <g stroke="#f59e0b" strokeWidth={0.9} strokeLinecap="round" opacity={0.95}>
            {data.ropes.map((r, i) => <line key={i} x1={r[0]} y1={r[1]} x2={r[0]} y2={r[2]} />)}</g>
        </svg>
      </div>
      <div className="mt-1.5 flex items-center gap-3 text-[11px] text-faint">
        <span className="flex items-center gap-1"><span className="h-0.5 w-3 rounded bg-[#38bdf8]" />floors</span>
        <span className="flex items-center gap-1"><span className="h-3 w-0.5 rounded bg-[#f59e0b]" />ropes</span>
        <span className="truncate">{info.basis === "title" ? "Recognised by its title" : info.basis === "startup" ? "Recognised at start (not live)" : "Selected map"} · local catalog · display only</span>
      </div>
    </div>
  );
}, (a, b) => a.info?.id === b.info?.id && a.info?.reason === b.info?.reason && a.data === b.data && a.height === b.height);
