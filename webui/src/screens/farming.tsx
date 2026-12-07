/* Farming: where the bot farms (edges) and how it fights. Texts follow the Qt Farming page's own rules. */
/* eslint-disable @typescript-eslint/no-explicit-any */
import { useState } from "react";
import { ArrowLeftToLine, ArrowRightToLine, Eraser, MoveHorizontal, OctagonX, Save, Swords } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Section, field } from "@/components/common";
import { ActionButton, EstopButton, ReplyNote, ResetEstopButton, useLatestMsg } from "@/components/controls";
import { AreaBar } from "@/components/status";
import { send } from "@/bridge/client";
import { cn } from "@/lib/utils";

/* Combat values: the same settings the Qt Farming page edits (SettingsModel -> bound widgets); Save = farm.save. */
function CombatForm({ d }: { d: any }) {
  const [key, setKey] = useState<string>(d.combat.attack_key);
  const [range, setRange] = useState<number>(d.combat.attack_range_px);
  const [tol, setTol] = useState<number>(d.combat.platform_tol_px);
  const [msg, setMsg] = useLatestMsg();
  const apply = async () => {
    for (const [name, v, cur] of [["attack_key", key, d.combat.attack_key], ["attack_range_px", range, d.combat.attack_range_px],
      ["platform_tol_px", tol, d.combat.platform_tol_px]] as [string, unknown, unknown][]) {
      if (v !== cur) { const r = await send("settings.set", { name, value: v }); if (!r.ok) { setMsg(r); return; } }
    }
    await new Promise((r) => setTimeout(r, 150));                 // the settings are applied before saving
    setMsg(await send("farm.save"));
  };
  return (
    <div className="flex flex-col gap-2 text-[13px]">
      <label className="flex items-center gap-3"><span className="w-36 text-muted">Attack key</span>
        <select className={field} value={key} onChange={(e) => setKey(e.target.value)}>{(d.keys ?? [d.combat.attack_key]).map((k: string) => <option key={k} value={k}>{k}</option>)}</select></label>
      <label className="flex items-center gap-3"><span className="w-36 text-muted">Attack range (px)</span>
        <input type="number" min={5} max={600} className={cn(field, "w-24")} value={range} onChange={(e) => setRange(Math.round(Number(e.target.value)))} /></label>
      <label className="flex items-center gap-3"><span className="w-36 text-muted">Platform tolerance (px)</span>
        <input type="number" min={0} max={100} className={cn(field, "w-24")} value={tol} onChange={(e) => setTol(Math.round(Number(e.target.value)))} /></label>
      <div className="flex items-center gap-2"><Button size="sm" onClick={apply}><Save />Save farm settings</Button>
        <ReplyNote r={msg} /></div>
    </div>
  );
}

export function FarmingScreen({ d, release }: { d: any; release?: boolean }) {
  const f = (v: number | null) => (v == null ? "not set" : v.toFixed(1));
  return (
    <div className="grid gap-3 min-[1000px]:grid-cols-2">
      {/* F-13: the LEFT / RIGHT edges belong to the internal FarmLoop modes - not in the customer build (Smart Patrol) */}
      {!release && <Section title="Farming area" icon={MoveHorizontal}>
        {d.values_for && d.identity?.id && d.identity.id !== d.values_for.id &&
          <div className="mb-2 rounded-md border border-warning/40 bg-warning/8 px-2.5 py-1.5 text-[12.5px] text-warning">
            These values belong to {d.values_for.label}; the game now shows {d.identity.label}. Nothing is switched
            automatically - use Change map to work on this map.</div>}
        {d.values_for && <div className="mb-1 text-[12px] text-faint">Values for {d.values_for.label}</div>}
        <div className="text-[15px] font-semibold">Left edge {f(d.area.left)} · Right edge {f(d.area.right)}</div>
        <AreaBar a={d.area} />
        <div className={cn("mt-1 text-[13px]", d.inside === true ? "text-success" : d.inside === false ? "text-warning" : "text-muted")}>{d.where}</div>
        {d.saved_msg && <div className={cn("text-[12.5px]", d.saved ? "text-success" : "text-warning")}>{d.saved_msg}</div>}
        {(d.area.left_y != null || d.area.right_y != null) && <div className="mt-1 text-[12px] text-faint">Platform height (minimap y): {f(d.area.left_y)} / {f(d.area.right_y)}</div>}
        {d.identity_values && <div className="mt-2 rounded-md border border-border bg-card-2 px-2.5 py-1.5 text-[12.5px]">
          {/* the displayed map's own values - read only, NOT the active values above */}
          <div className="font-medium">Saved for {d.identity_values.label}: Left {f(d.identity_values.area.left)} · Right {f(d.identity_values.area.right)}</div>
          <div className="text-[11.5px] text-faint">{d.identity_values.source} · display only - not in use until the bot is opened for this map</div></div>}
        <div className="mt-3 flex flex-wrap gap-2">
          <ActionButton label="Set left edge here" icon={ArrowLeftToLine} cmd="edges.set" args={{ side: "left" }} />
          <ActionButton label="Set right edge here" icon={ArrowRightToLine} cmd="edges.set" args={{ side: "right" }} />
          <ActionButton label="Clear edges" icon={Eraser} cmd="edges.clear" destructive ask="Remove both edges? (Not saved until Save farm settings.)" /></div>
      </Section>}
      <Section title="Combat" icon={Swords}>
        <CombatForm d={d} />
      </Section>
      <Section title="Emergency stop" icon={OctagonX}>
        <div className={cn("mb-1 text-[15px] font-semibold", d.estop.latched ? "text-danger" : "")}>{d.estop.latched ? `ACTIVE - ${d.estop.reason}` : "Not active"}</div>
        <div className="mb-3 text-[12.5px] text-muted">Stops farming and releases every key at once. The F12 key does the same while Walk only / Walk + attack runs.</div>
        <div className="flex gap-2"><div className="flex-1">{d.estop.latched ? <ResetEstopButton small /> : <EstopButton />}</div></div>
      </Section>
    </div>
  );
}
