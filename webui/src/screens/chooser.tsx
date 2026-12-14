/* App phase "choose_map": the map chooser (replaces the native 'Choose your map' window). Choosing sends map.choose;
   the app checks it (and may ask through a prompt) and switches to the main phase. Quit sends app.quit.
   - Setups (Classic, the lab): cards with the map's picture, region, a Draft badge and the map the game shows now.
   - 0.1.3 catalog (a Cosmic client): a searchable list of the geometry catalog's maps (name, street, id), each with its
     four facts in words - map geometry, automatic recognition, monster data, lab validation - and "My map is not
     listed". A map chosen by hand is always shown as not verified.
   - 0.1.7: rows built without a game picture (app.no_game; the catalog for a Cosmic client, else the setups): the note
     says so (its banner), and the "not recognised right now" line is not shown. */
import { useEffect, useMemo, useState } from "react";
import { Check, Info, LogOut, MapPin, Minus, Play, Search, Swords } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { act } from "@/bridge/client";
import type { AppInfo, AppMap, MapFact } from "@/bridge/types";
import { PRODUCT_NAME } from "@/lib/brand";
import { cn } from "@/lib/utils";

const DRAFT_NOTE = "Draft - built from recordings, not tested in the game yet. Start in Practice mode.";
const BY_HAND = "Chosen by hand - not verified. Smart Patrol checks the map in the game at Start, before it presses any key.";

/* Each fact in words, with a mark that is also words for screen readers (never colour alone). */
export function FactList({ facts, className }: { facts: MapFact[]; className?: string }) {
  return (
    <ul className={cn("flex flex-wrap gap-x-3 gap-y-0.5 text-[11.5px]", className)}>
      {facts.map((f) => (
        <li key={f.key} className={cn("flex items-center gap-1", f.ok ? "text-foreground" : "text-muted")}>
          {f.ok ? <Check className="size-3 shrink-0 text-success" aria-hidden /> : <Minus className="size-3 shrink-0 text-faint" aria-hidden />}
          <span>{f.text}</span>
        </li>))}
    </ul>
  );
}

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

/* 0.1.3: one catalog map (or "My map is not listed") as a compact row. */
function MapRow({ m, selected, current, onSelect }: { m: AppMap; selected: boolean; current: boolean; onSelect: () => void }) {
  return (
    <button type="button" onClick={onSelect} aria-pressed={selected}
      className={cn("flex w-full min-w-0 flex-col gap-1 rounded-lg border bg-card px-3 py-2 text-left transition-colors [content-visibility:auto] [contain-intrinsic-size:auto_64px]",
        "hover:border-border-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/60",
        selected ? "border-primary ring-1 ring-primary/60" : m.detected ? "border-success/60" : "border-border")}>
      <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
        <span className="truncate text-[13.5px] font-semibold" title={m.name}>{m.name}</span>
        <span className="truncate text-[12px] text-muted">{m.kind === "catalog" ? `${m.region || "-"} · ${m.id}` : m.region}</span>
        <span className="ml-auto flex flex-wrap gap-1">
          {m.detected && <Badge tone="ok" title="Recognised from the minimap title the game shows now">In the game now</Badge>}
          {current && <Badge tone="info">Current</Badge>}
        </span>
      </div>
      {m.kind === "catalog" ? <FactList facts={m.facts} /> : m.note && <div className="text-[11.5px] text-muted">{m.note}</div>}
    </button>
  );
}

export function MapChooser({ app }: { app: AppInfo }) {
  const catalog = app.maps.some((m) => m.kind === "catalog");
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
  const count = shown.length === app.maps.length ? `${app.maps.length} ${catalog ? "entries" : "maps"}`
    : `${shown.length} of ${app.maps.length} ${catalog ? "entries" : "maps"}`;
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex flex-wrap items-center gap-3 border-b border-border bg-sidebar px-4 py-3">
        <div className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-primary text-white"><Swords className="size-5" /></div>
        <div className="min-w-0 flex-1">
          <h1 className="text-[19px] font-bold leading-tight tracking-tight">Choose your map</h1>
          <div className="text-[12.5px] text-muted">{catalog ? "The map your character is standing on. Smart Patrol uses this map's geometry."
            : "The map your character is standing on. The bot opens with this map's setup."}</div>
        </div>
        <div className="text-right text-[11.5px] text-faint">{app.title || PRODUCT_NAME}{app.version && <div>Version {app.version}</div>}</div>
      </div>

      <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto p-4">
        {app.note && (
          <div className="flex items-start gap-2 rounded-lg border border-warning/40 bg-warning/8 px-3 py-2 text-[12.5px]">
            <Info className="mt-0.5 size-4 shrink-0 text-warning" /><span className="min-w-0 flex-1">{app.note}</span>
          </div>
        )}
        {detected ? (
          <div className="flex flex-wrap items-center gap-2 rounded-lg border border-success/40 bg-success/8 px-3 py-2 text-[13px]">
            <MapPin className="size-4 shrink-0 text-success" />
            <span className="min-w-0 flex-1">The game shows <b>{detected.name}</b>{detected.region ? ` (${detected.region})` : ""}
              {catalog ? " - recognised from its minimap title." : "."}</span>
            {sel !== detected.id && <Button size="sm" onClick={() => setSel(detected.id)}>Select it</Button>}
          </div>
        ) : !app.no_game && (
          <div className="text-[12.5px] text-faint">{catalog
            ? "The map the game shows is not recognised automatically right now (is the minimap open with its title visible?). Search for it below and choose it by hand."
            : "The map the game shows is not recognised right now (is the minimap open?). Choose it from the list."}</div>
        )}
        {catalog && app.summary && <div className="text-[12px] text-muted">{app.summary}</div>}
        <div className="flex flex-wrap items-center gap-2">
          <label className="relative">
            <Search className="pointer-events-none absolute left-2 top-2 size-4 text-faint" />
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={catalog ? "Search by name, street or map id..." : "Search maps..."} aria-label="Search maps"
              className="h-8 w-64 rounded-md border border-border bg-card-2 pl-8 pr-2.5 text-[13px] outline-none focus:border-primary/60" />
          </label>
          <span className="text-[12px] text-muted">{count}</span>
        </div>
        {app.maps.length === 0 ? (
          <div className="rounded-md border border-dashed border-border-strong bg-card-2 px-3 py-6 text-center text-[13px] text-muted">No maps installed</div>
        ) : shown.length === 0 ? (
          <div className="text-[13px] text-muted">No map matches "{q}"</div>
        ) : catalog ? (
          <div className="flex flex-col gap-1.5">
            {shown.map((m) => <MapRow key={m.id} m={m} selected={m.id === sel} current={m.id === app.current_map} onSelect={() => setSel(m.id)} />)}
          </div>
        ) : (
          <div className="grid gap-2.5 [grid-template-columns:repeat(auto-fill,minmax(190px,1fr))]">
            {shown.map((m) => <MapCard key={m.id} m={m} selected={m.id === sel} current={m.id === app.current_map} onSelect={() => setSel(m.id)} />)}
          </div>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2 border-t border-border bg-sidebar px-4 py-2.5">
        <div className="min-w-0 flex-1 text-[12.5px]">
          {chosen ? <><span className="text-muted">Selected: </span><b>{chosen.name}</b>
            {chosen.draft && <div className="truncate text-[11.5px] text-warning" title={DRAFT_NOTE}>{DRAFT_NOTE}</div>}
            {chosen.kind === "catalog" && <div className="truncate text-[11.5px] text-muted" title={BY_HAND}>{BY_HAND}</div>}
            {chosen.kind === "unknown" && chosen.note && <div className="truncate text-[11.5px] text-warning" title={chosen.note}>{chosen.note}</div>}</>
            : <span className="text-muted">Select a map</span>}
        </div>
        <Button onClick={() => void act("Quit", "app.quit")}><LogOut />Quit</Button>
        <Button variant="primary" disabled={!chosen || busy} onClick={choose}><Play className="fill-current" />Open the bot with this map</Button>
      </div>
    </div>
  );
}
