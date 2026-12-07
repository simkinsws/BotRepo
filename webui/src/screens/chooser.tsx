/* App phase "choose_map": the map chooser (replaces the native 'Choose your map' window). Cards with the map's
   picture, region, a Draft badge and the map the game shows now (detected). Choosing sends map.choose; the app checks
   it (and may ask through a prompt) and switches to the main phase. Quit sends app.quit. */
import { useEffect, useMemo, useState } from "react";
import { LogOut, MapPin, Play, Search, Swords } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { act } from "@/bridge/client";
import type { AppInfo, AppMap } from "@/bridge/types";
import { cn } from "@/lib/utils";

const DRAFT_NOTE = "Draft - built from recordings, not tested in the game yet. Start in Practice mode.";

function MapCard({ m, selected, current, onSelect }: { m: AppMap; selected: boolean; current: boolean; onSelect: () => void }) {
  return (
    <button type="button" onClick={onSelect} aria-pressed={selected}
      className={cn("flex min-w-0 flex-col gap-1.5 rounded-xl border bg-card p-2.5 text-left transition-colors [content-visibility:auto] [contain-intrinsic-size:auto_176px]",
        "hover:border-border-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/60",
        selected ? "border-primary ring-1 ring-primary/60" : m.detected ? "border-success/60" : "border-border")}>
      <div className="flex h-[92px] items-center justify-center overflow-hidden rounded-lg bg-[#0d1a33]">
        {m.picture ? <img src={m.picture} alt="" loading="lazy" className="max-h-full max-w-full object-contain [image-rendering:pixelated]" />
          : <span className="text-[11.5px] text-faint">No picture</span>}
      </div>
      <div className="min-w-0">
        <div className="truncate text-[13.5px] font-semibold" title={m.name}>{m.name}</div>
        <div className="truncate text-[12px] text-muted" title={m.region}>{m.region || "-"}</div>
      </div>
      <div className="flex flex-wrap gap-1">
        {m.detected && <Badge tone="ok" title="The game shows this map now (minimap title)">In the game now</Badge>}
        {current && <Badge tone="info">Current</Badge>}
        {m.draft && <Badge tone="warn" title={DRAFT_NOTE}>Draft</Badge>}
      </div>
    </button>
  );
}

export function MapChooser({ app }: { app: AppInfo }) {
  const detected = app.maps.find((m) => m.detected) ?? null;
  const [sel, setSel] = useState<string | null>(detected?.id ?? app.current_map ?? null);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (sel === null && detected) setSel(detected.id); }, [sel, detected]);
  const shown = useMemo(() => {
    const t = q.trim().toLowerCase();
    return t ? app.maps.filter((m) => `${m.name} ${m.region} ${m.id}`.toLowerCase().includes(t)) : app.maps;
  }, [app.maps, q]);
  const chosen = app.maps.find((m) => m.id === sel) ?? null;
  const choose = async () => {
    if (!chosen || busy) return;
    setBusy(true); await act("Open the bot", "map.choose", { id: chosen.id }); setBusy(false);
  };
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex flex-wrap items-center gap-3 border-b border-border bg-sidebar px-4 py-3">
        <div className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-primary text-white"><Swords className="size-5" /></div>
        <div className="min-w-0 flex-1">
          <h1 className="text-[19px] font-bold leading-tight tracking-tight">Choose your map</h1>
          <div className="text-[12.5px] text-muted">The map your character is standing on. The bot opens with this map's setup.</div>
        </div>
        <div className="text-right text-[11.5px] text-faint">{app.title || "MS Farm Bot"}{app.version && <div>Version {app.version}</div>}</div>
      </div>

      <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto p-4">
        {detected ? (
          <div className="flex flex-wrap items-center gap-2 rounded-lg border border-success/40 bg-success/8 px-3 py-2 text-[13px]">
            <MapPin className="size-4 shrink-0 text-success" />
            <span className="min-w-0 flex-1">The game shows <b>{detected.name}</b>{detected.region ? ` (${detected.region})` : ""}.</span>
            {sel !== detected.id && <Button size="sm" onClick={() => setSel(detected.id)}>Select it</Button>}
          </div>
        ) : (
          <div className="text-[12.5px] text-faint">The map the game shows is not recognised right now (is the minimap open?). Choose it from the list.</div>
        )}
        <div className="flex flex-wrap items-center gap-2">
          <label className="relative">
            <Search className="pointer-events-none absolute left-2 top-2 size-4 text-faint" />
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search maps..." aria-label="Search maps"
              className="h-8 w-64 rounded-md border border-border bg-card-2 pl-8 pr-2.5 text-[13px] outline-none focus:border-primary/60" />
          </label>
          <span className="text-[12px] text-muted">{shown.length === app.maps.length ? `${app.maps.length} maps` : `${shown.length} of ${app.maps.length} maps`}</span>
        </div>
        {app.maps.length === 0 ? (
          <div className="rounded-md border border-dashed border-border-strong bg-card-2 px-3 py-6 text-center text-[13px] text-muted">No maps installed</div>
        ) : shown.length === 0 ? (
          <div className="text-[13px] text-muted">No map matches "{q}"</div>
        ) : (
          <div className="grid gap-2.5 [grid-template-columns:repeat(auto-fill,minmax(190px,1fr))]">
            {shown.map((m) => <MapCard key={m.id} m={m} selected={m.id === sel} current={m.id === app.current_map} onSelect={() => setSel(m.id)} />)}
          </div>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2 border-t border-border bg-sidebar px-4 py-2.5">
        <div className="min-w-0 flex-1 text-[12.5px]">
          {chosen ? <><span className="text-muted">Selected: </span><b>{chosen.name}</b>
            {chosen.draft && <div className="truncate text-[11.5px] text-warning" title={DRAFT_NOTE}>{DRAFT_NOTE}</div>}</>
            : <span className="text-muted">Select a map</span>}
        </div>
        <Button onClick={() => void act("Quit", "app.quit")}><LogOut />Quit</Button>
        <Button variant="primary" disabled={!chosen || busy} onClick={choose}><Play className="fill-current" />Open the bot with this map</Button>
      </div>
    </div>
  );
}
