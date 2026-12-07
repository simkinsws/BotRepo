/* Maps & Calibration: the selected map, the local geometry catalog and the title calibration state. */
/* eslint-disable @typescript-eslint/no-explicit-any */
import { useState, type ReactNode } from "react";
import { Activity, Eye, Map, ScanSearch, ScrollText } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { KV, Missing, Section, yes } from "@/components/common";
import { ActionButton } from "@/components/controls";
import { MapPreviewCard } from "@/components/status";
import { send } from "@/bridge/client";
import { useCatalogMap } from "@/bridge/hooks";
import { cn } from "@/lib/utils";
import { FactList } from "./chooser";

/* 0.1.3: Smart Patrol's map and how it is known (msbot/map_facts.py sp_status), in words - a map chosen by hand is
   always "not verified". */
const SP_STATE: Record<string, [string, "ok" | "info" | "warn" | "bad"]> = {
  recognised: ["Recognised", "ok"], recognised_startup: ["Recognised at start - not live", "info"],
  chosen: ["Chosen by hand - not verified", "warn"], wrong: ["Wrong map", "bad"], none: ["No map data", "bad"],
};

function SmartPatrolMap({ s }: { s: any }) {
  const [word, tone] = SP_STATE[s.state] ?? ["Unknown", "warn"];
  return <>
    <div className="flex flex-wrap items-center gap-2"><span className="text-[16px] font-semibold">{s.label ?? "No map for Smart Patrol"}</span>
      <Badge tone={tone}>{word}</Badge></div>
    <div className="text-[13px] text-muted">{s.text}</div>
    {Array.isArray(s.facts) && s.facts.length > 0 && <FactList facts={s.facts} className="mb-2 mt-1.5" />}
  </>;
}

export function MapsScreen({ d, preview, changeMap }: { d: any; preview: ReactNode; changeMap: boolean }) {
  const userTitle = (u: any) => !u ? "-" : u.active ? `confirmed (v${u.active})` : u.state;
  const [asked, setAsked] = useState<string | null>(null);
  const shown = useCatalogMap();
  return (
    <div className="grid gap-3 min-[1180px]:grid-cols-[minmax(0,1fr)_380px]">
      <div className="flex min-w-0 flex-col gap-3">
        <Section title="Map catalog (passive geometry)" icon={Map} right={<span className="text-[12px] text-muted">{d.catalog.length} maps</span>}>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-[12.5px]">
              <thead className="text-faint"><tr className="border-b border-border">
                <th className="py-1.5 pr-3 font-medium">Map</th><th className="pr-3 font-medium">Data</th><th className="pr-3 font-medium">Floors / ropes</th>
                <th className="pr-3 font-medium">Title evidence</th><th className="font-medium">Your calibration</th></tr></thead>
              <tbody>{d.catalog.map((m: any) => (
                <tr key={m.id} className={cn("border-b border-border/60 last:border-0", d.preview?.id === m.id && "bg-primary/8")}>
                  <td className="py-1.5 pr-3"><div className="font-medium">{m.label}</div><div className="flex items-center gap-2 text-[11px] text-faint">{m.id}
                    {m.status === "VALID" && <button className="flex items-center gap-1 text-primary hover:underline" title="Show this catalog map (display only)"
                      onClick={() => { setAsked(m.id); void send("map.preview", { id: m.id }); }}><Eye className="size-3" />preview</button>}</div></td>
                  <td className="pr-3"><Badge tone={m.status === "VALID" ? "ok" : "bad"}>{m.status}</Badge>
                    {m.warnings > 0 && <span className="ml-1.5 text-[11px] text-faint">{m.warnings} note{m.warnings > 1 ? "s" : ""}</span>}</td>
                  <td className="pr-3 tabular-nums text-muted">{m.floors} / {m.ropes}</td>
                  <td className="pr-3">{m.titles.length ? m.titles.join(", ") : <span className="text-faint">none</span>}</td>
                  <td>{userTitle(m.user_title)}</td></tr>))}</tbody>
            </table>
          </div>
        </Section>
        <Section title="Map setups" icon={ScrollText} right={<span className="text-[12px] text-muted">{d.packs.length} setups</span>}>
          {d.packs.length === 0 ? <Missing what="No map-library setups loaded in this session" /> :
            <div className="grid gap-1.5 min-[700px]:grid-cols-2">{d.packs.map((p: any) => (
              <div key={p.id} className={cn("flex items-center gap-2 rounded-md border border-border bg-card-2 px-3 py-1.5 text-[12.5px]",
                d.selected?.id === p.id && "border-primary/50")}>
                <span className="min-w-0 flex-1 truncate"><b className="font-semibold">{p.name}</b> <span className="text-muted">· {p.region || "-"}</span></span>
                {p.status === "draft" && <Badge tone="warn">draft</Badge>}{p.title && <Badge tone="info">title</Badge>}
              </div>))}</div>}
        </Section>
      </div>
      <div className="flex flex-col gap-3">
        <Section title="Current map" icon={Map}>
          {d.smart_patrol ? <SmartPatrolMap s={d.smart_patrol} /> : d.identity?.id ? <>
            {/* the displayed map (live title check, or the start-up identity while not connected) */}
            <div className="text-[16px] font-semibold">{d.identity.label}</div>
            <div className="text-[13px] text-muted">{d.identity.basis === "startup" ? "Recognised when the bot started - not live (Connect to check)" : "Recognised by its title (live)"} · {d.identity.client} {d.identity.id} · geometry {d.identity.geometry === "VALID" ? "available" : "not in the catalog"}</div>
            <div className="mb-2 text-[12.5px] text-faint">{!d.selected ? "No farming setup selected"
              : d.selected.unknown ? "No farming setup for this map - Practice only (Unknown map setup)"
              : `Farming setup: ${d.selected.name} (${d.selected.status})`}</div>
          </> : d.selected ? <>
            {/* identity present: the setup is never shown as the current map (A2) */}
            <div className="text-[16px] font-semibold">{d.identity ? (d.identity.live ? "Map not recognised right now" : "Not connected") : d.selected.name}</div>
            <div className="text-[13px] text-muted">{d.identity ? "Farming setup: " + d.selected.name + (d.selected.unknown ? " (Practice only)" : "")
              : `${d.selected.region} · ${d.selected.status} · minimap title ${yes(d.selected.title, "known", "not known")}`}</div>
            {d.identity?.live && <div className="mb-2 text-[12.5px] text-faint">{d.identity.status}: {d.identity.reason}</div>}
          </> : <div className="mb-2 text-[13px] text-muted">This setup has no map selected</div>}
          {preview}
          <div className="mt-3 flex flex-wrap gap-2">
            {d.lab && <ActionButton label="Calibrate map title..." icon={ScanSearch} cmd="ui.open_dialog" args={{ name: "map_title_wizard" }} />}
            {changeMap && <ActionButton label="Change map" icon={Map} cmd="map.change" />}</div>
        </Section>
        {asked && <Section title="Catalog preview" icon={Eye}>
          {shown && shown.id === asked ? <MapPreviewCard info={{ id: shown.id, label: shown.label, basis: null, reason: "" }} data={shown} height={190} />
            : <div className="text-[13px] text-muted">Loading {asked}...</div>}
        </Section>}
        <Section title="Geometry display (lab)" icon={Activity}>
          {d.lab ? <KV rows={[["Layer", d.geometry?.enabled ? "On" : "Off"], ["Status", d.geometry?.status ?? "-"],
            ["Detail", d.geometry?.reason ?? "-"], ["Title check", d.title_check ? `${d.title_check.status}${d.title_check.map_id ? ` · ${d.title_check.map_id}` : ""}` : "-"]]} />
            : <div className="text-[13px] text-muted">Not available in this setup</div>}
        </Section>
      </div>
    </div>
  );
}
