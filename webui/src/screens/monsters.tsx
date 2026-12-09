/* Monsters: the monsters this setup hunts. The Monster Wizard and calibration open as full-window screens of this page
   (monster.open / calib.open, screens/calibration). */
/* eslint-disable @typescript-eslint/no-explicit-any */
import { Save, ScanSearch, Wand2 } from "lucide-react";
import { Card } from "@/components/ui/card";
import { Missing, num } from "@/components/common";
import { ActionButton } from "@/components/controls";
import { cn } from "@/lib/utils";

export function MonstersScreen({ d, nearby, release = false }: { d: any; nearby: string | null; release?: boolean }) {
  // W1 (owner item 1): a customer build never opens the developer calibration panel here; the Monster Wizard
  // (monster.open) is the customer path. Development builds keep the panel.
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <ActionButton label="Open Monster Wizard" icon={Wand2} cmd="monster.open" />
        {!release && <ActionButton label="Open calibration" icon={ScanSearch} cmd="calib.open" />}
        <ActionButton label="Save setup" icon={Save} cmd="setup.save" />
        <span className="ml-auto text-[13px] text-muted">{d.list.length} configured · {d.hunted} hunted{nearby ? ` · now: ${nearby}` : ""}</span>
      </div>
      <div className="text-[12px] text-faint">{release
        ? "The Monster Wizard needs a picture of the game (Connect first). To change a monster's pictures, record it again with the Monster Wizard."
        : "The Wizard and calibration need a picture of the game (Connect first). To change or remove a monster, use Open calibration."}</div>
      {d.list.length === 0 ? <Missing what="No monsters configured for this setup" /> :
        <div className="grid gap-3 [grid-template-columns:repeat(auto-fill,minmax(190px,1fr))]">{d.list.map((m: any) => (
          <Card key={m.name} className="p-3">
            <div className="flex h-24 items-center justify-center rounded-lg bg-background">
              {m.picture ? <img src={m.picture} alt={m.name} className="max-h-[90px] max-w-full [image-rendering:pixelated]" /> : <span className="text-[12px] text-faint">no picture</span>}
            </div>
            <div className="mt-2 text-[14px] font-semibold capitalize">{m.name.replace(/_/g, " ")}</div>
            <div className="flex items-center gap-1.5 text-[12px] text-muted">
              <span className={cn("inline-block size-2 rounded-full", m.enabled ? "bg-success" : "bg-faint")} />{m.enabled ? "Hunting" : "Off"}
              {m.group && m.group !== m.name && <span>· pose of {m.group.replace(/_/g, " ")}</span>}</div>
            <div className="mt-1 text-[11px] text-faint">template {m.template ?? "-"} · threshold {num(m.threshold)} · feet {m.feet_offset} px</div>
          </Card>))}</div>}
    </div>
  );
}
