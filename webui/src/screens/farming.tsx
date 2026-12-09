/* Farming: where the bot farms (edges) and how it fights. Texts follow the Qt Farming page's own rules. */
/* eslint-disable @typescript-eslint/no-explicit-any */
import { memo, useState } from "react";
import { ArrowLeftToLine, ArrowRightToLine, Eraser, MoveHorizontal, OctagonX, Route, Save, Swords } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { Section, field } from "@/components/common";
import { ActionButton, EstopButton, ReplyNote, ResetEstopButton, useLatestMsg } from "@/components/controls";
import { AreaBar } from "@/components/status";
import { send } from "@/bridge/client";
import type { Reply } from "@/bridge/types";
import { cn } from "@/lib/utils";
import { capabilityLine, minutesValue, normalizeSmartPatrol, type SpCapability, type SpSettings } from "./farming-model";
import { CAP_LABELS } from "./onboarding/model";
import type { CapReadiness } from "./dashboard/honesty";
import { useCapReadiness } from "./dashboard/use-readiness";
import { EDIT_HINT, attackRow, potionRow } from "./keyboard";

/* Combat values: the same settings the Qt Farming page edits (SettingsModel -> bound widgets); Save = farm.save. The
   attack key is the character's (Keyboard Mapping, spec 7.6): shown read-only as K-5 sends it. */
function CombatForm({ d }: { d: any }) {
  const atk = attackRow(d.combat.attack_key, d.combat.keys_note);
  const [range, setRange] = useState<number>(d.combat.attack_range_px);
  const [tol, setTol] = useState<number>(d.combat.platform_tol_px);
  const [msg, setMsg] = useLatestMsg();
  const apply = async () => {
    for (const [name, v, cur] of [["attack_range_px", range, d.combat.attack_range_px],
      ["platform_tol_px", tol, d.combat.platform_tol_px]] as [string, unknown, unknown][]) {
      if (v !== cur) { const r = await send("settings.set", { name, value: v }); if (!r.ok) { setMsg(r); return; } }
    }
    await new Promise((r) => setTimeout(r, 150));                 // the settings are applied before saving
    setMsg(await send("farm.save"));
  };
  return (
    <div className="flex flex-col gap-2 text-[13px]">
      <div className="flex flex-wrap items-center gap-3"><span className="w-36 text-muted">Attack key</span>
        <span className={cn(atk.warn && "text-warning")}>{atk.text}</span><span className="text-[12px] text-faint">{EDIT_HINT}</span></div>
      <label className="flex items-center gap-3"><span className="w-36 text-muted">Attack range (px)</span>
        <input type="number" min={5} max={600} className={cn(field, "w-24")} value={range} onChange={(e) => setRange(Math.round(Number(e.target.value)))} /></label>
      <label className="flex items-center gap-3"><span className="w-36 text-muted">Platform tolerance (px)</span>
        <input type="number" min={0} max={100} className={cn(field, "w-24")} value={tol} onChange={(e) => setTol(Math.round(Number(e.target.value)))} /></label>
      <div className="flex items-center gap-2"><Button size="sm" onClick={apply}><Save />Save farm settings</Button>
        <ReplyNote r={msg} /></div>
    </div>
  );
}

/* F-13 completion: the Smart Patrol session settings (settings.set sp_*). Every change is refused while a run is active;
   the Start confirmation names what is on. MP potions are never settable. The HP potion key and level are the
   character's (Keyboard Mapping, spec 7.6): shown read-only for the map Smart Patrol runs on. */
const local = (detail: string): Reply => ({ id: null, cmd: null, ok: false, detail });   // refused on the page

const SmartPatrolForm = memo(function SmartPatrolForm({ s, ready }: { s: SpSettings; ready: Record<string, CapReadiness> | null }) {
  const [minutes, setMinutes] = useState<string>(String(s.minutes));
  const [msg, setMsg] = useLatestMsg();
  const potion = potionRow(s.potion);
  const off = s.running;
  const saveMinutes = async () => {
    const n = minutesValue(minutes, s);
    if (n == null) { setMsg(local(`minutes must be a whole number from ${s.minMinutes} to ${s.maxMinutes}`)); return; }
    setMsg(await send("settings.set", { name: "sp_minutes", value: n }));
  };
  return (
    <div className="flex flex-col gap-2 text-[13px]">
      {s.running && <div className="text-[12.5px] text-warning">Smart Patrol is running - stop it to change these settings.</div>}
      {s.mapRefusal && <div className="text-[12.5px] text-warning">{s.mapRefusal}</div>}
      <label className="flex items-center gap-3"><span className="w-36 text-muted">Session length (minutes)</span>
        <input type="number" min={s.minMinutes} max={s.maxMinutes} disabled={off} className={cn(field, "w-24")} value={minutes}
          onChange={(e) => setMinutes(e.target.value)} />
        <Button size="sm" disabled={off} onClick={saveMinutes}><Save />Set</Button></label>
      {s.capabilities.map((c) => { const line = capabilityLine(c, ready), label = capLabel(c); return (
        <div key={c.name} className="flex items-center gap-3">
          <span className="w-36 text-muted">{label}</span>
          <Switch checked={c.on} disabled={off || !c.approved} aria-label={label}
            onCheckedChange={async (v) => setMsg(await send("settings.set", { name: c.name, value: v === true }))} />
          <span className={cn("text-[12px]", line.warn ? "text-warning" : "text-faint")}>{line.text}</span>
        </div>); })}
      {s.potion && potion && <div className="flex flex-wrap items-center gap-3">
        <span className="w-36 text-muted">HP potion key</span>
        <span>{potion.text}</span><span className="text-[12px] text-faint">{EDIT_HINT}</span>
        <div className="w-full text-[12px] text-faint">For {s.potion.label} ({s.potion.source}).</div>
      </div>}
      <div className="text-[12.5px] text-muted">{s.mp}</div>
      <ReplyNote r={msg} />
    </div>
  );
});

/* W1 fix round, owner item 2: a switch's label in the customer wording the setup wizard's Final check uses
   (onboarding/model CAP_LABELS, by the readiness id cap_<name>); the others keep the app's name. Labels only. */
function capLabel(c: SpCapability): string {
  const l = CAP_LABELS[`cap_${c.name.replace(/^sp_/, "")}`] ?? c.label;
  return l[0].toUpperCase() + l.slice(1);
}

/* W1 C.4: the capabilities' REAL readiness next to their switches - the Dashboard's readiness request (dash.readiness,
   the same report as the Start refusal), asked when the situation or a switch changes (never polled), shown only for
   the situation it was asked in. Without a snapshot or an answer: the plain lines. */
function SmartPatrolSection({ s }: { s: SpSettings }) {
  const ready = useCapReadiness(s.capabilities.map((c) => `${c.name}:${c.on}:${c.approved}`).join(","));
  return <SmartPatrolForm s={s} ready={ready} />;
}

export function FarmingScreen({ d, release }: { d: any; release?: boolean }) {
  const f = (v: number | null) => (v == null ? "not set" : v.toFixed(1));
  const sp = normalizeSmartPatrol(d.smart_patrol);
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
      {sp && <Section title="Smart Patrol" icon={Route}>
        {/* key: a new payload after a save / map change starts the form from the app's values */}
        <SmartPatrolSection key={`${sp.minutes}|${sp.potion?.map}|${sp.potion?.key}|${sp.potion?.pct}|${sp.running}`} s={sp} />
      </Section>}
      <Section title="Combat" icon={Swords}>
        <CombatForm d={d} />
      </Section>
      <Section title="Emergency stop" icon={OctagonX}>
        <div className={cn("mb-1 text-[15px] font-semibold", d.estop.latched ? "text-danger" : "")}>{d.estop.latched ? `ACTIVE - ${d.estop.reason}` : "Not active"}</div>
        <div className="mb-3 text-[12.5px] text-muted">Stops farming and sends a release for every held key at once. If the game may have missed one, the status names the key to press. The F12 key does the same while Walk only / Walk + attack runs.</div>
        <div className="flex gap-2"><div className="flex-1">{d.estop.latched ? <ResetEstopButton small /> : <EstopButton />}</div></div>
      </Section>
    </div>
  );
}
