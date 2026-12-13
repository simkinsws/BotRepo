/* Farming: where the bot farms (edges) and how it fights. Texts follow the Qt Farming page's own rules.
   0.1.6 Farming UI (owner direction 2026-12-13): the page in the approved visual reference
   (farming_redesign_reference/owner_reference_2026-12-11.png), in the accepted Dashboard / Keyboard Mapping style - a
   design-system screen in its own DsScope with its own scoped stylesheet (./farming/farming.css). Presentation only:
   every command, value, validation, save path and text is the one before; the cards regroup the same rows (Smart
   Patrol, Potions & recovery, Combat with Basic attack and Combat skill, Emergency stop). */
/* eslint-disable @typescript-eslint/no-explicit-any */
import { memo, useState } from "react";
import {
  ArrowLeftToLine, ArrowRightToLine, Crosshair, Droplet, Eraser, Eye, FlaskConical, Footprints, Heart, MoveHorizontal, Route, Save,
  Sparkles, Swords, TrainTrack, TriangleAlert, type LucideIcon,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { DsScope } from "@/components/ui/ds-scope";
import { AlertBanner } from "@/components/ui/feedback";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { ActionButton, EstopButton, ReplyNote, ResetEstopButton, useLatestMsg } from "@/components/controls";
import { AreaBar } from "@/components/status";
import { send } from "@/bridge/client";
import type { Reply } from "@/bridge/types";
import { cn } from "@/lib/utils";
import { Choice } from "@/screens/calibration/shared";
import {
  CUSTOM_MINUTES, LEVEL_UNSET, NO_SKILL, RANGE_AUTOMATIC, basicRangeNote, capabilityLine, combatSaveArgs, durationChoice,
  durationOptions, levelOptions, minutesValue,
  mpLevelText, normalizeCombatSkill, normalizeSmartPatrol, rangeFor, saveReplyText, skillLine, skillOptions, type CombatSkill,
  type SpCapability, type SpPotion, type SpSettings,
} from "./farming-model";
import { CAP_LABELS } from "./onboarding/model";
import type { CapReadiness } from "./dashboard/honesty";
import { useCapReadiness } from "./dashboard/use-readiness";
import { EDIT_HINT, attackRow, potionRow } from "./keyboard";
import "./farming/farming.css";

/* Combat values: the same settings the Qt Farming page edits (SettingsModel -> bound widgets); Save = farm.save. The
   attack key is the character's (Keyboard Mapping, spec 7.6): shown read-only as K-5 sends it. INV-79 (owner decision,
   0.1.6 C1): in customer builds the attack range is read-only "Range: automatic" - Smart Patrol's basic attack keeps its
   built-in range, the saved value is left untouched and never sent; development builds keep the number box.
   Farming UI: the attack key in the Keyboard Mapping key pill; the "could not be read" note keeps its warning text. */
function CombatForm({ d, release, cs }: { d: any; release?: boolean; cs: CombatSkill | null }) {
  const atk = attackRow(d.combat.attack_key, d.combat.keys_note);
  const [range, setRange] = useState<number>(d.combat.attack_range_px);
  const [tol, setTol] = useState<number>(d.combat.platform_tol_px);
  const [msg, setMsg] = useLatestMsg();
  const apply = async () => {
    for (const [name, v, cur] of [...(release ? [] : [["attack_range_px", range, d.combat.attack_range_px]]),
      ["platform_tol_px", tol, d.combat.platform_tol_px]] as [string, unknown, unknown][]) {
      if (v !== cur) { const r = await send("settings.set", { name, value: v }); if (!r.ok) { setMsg(r); return; } }
    }
    await new Promise((r) => setTimeout(r, 150));                 // the settings are applied before saving
    setMsg(await send("farm.save"));
  };
  return (
    <div className="farming-rows">
      <div className="farming-row"><span className="farming-row__label">Attack key</span>
        <span className={atk.warn ? "text-warning" : "farming-keycap"}>{atk.text}</span><span className="farming-row__note">{EDIT_HINT}</span></div>
      {release
        ? <div className="farming-row"><span className="farming-row__label">Attack range</span>
          <span className="farming-row__value">{RANGE_AUTOMATIC}</span><span className="farming-row__note">{basicRangeNote(cs)}</span></div>
        : <label className="farming-row"><span className="farming-row__label">Attack range (px)</span>
          <Input type="number" min={5} max={600} className="farming-number" value={range} onChange={(e) => setRange(Math.round(Number(e.target.value)))} /></label>}
      <label className="farming-row"><span className="farming-row__label">Platform tolerance (px)</span>
        <Input type="number" min={0} max={100} className="farming-number" value={tol} onChange={(e) => setTol(Math.round(Number(e.target.value)))} /></label>
      <div className="farming-actions"><Button onClick={apply}><Save />Save farm settings</Button>
        <ReplyNote r={msg} /></div>
    </div>
  );
}

/* 0.1.6 C1: the "Combat skill" control - a skill the app offers (an attack skill of the combat profile that is on a key
   in Keyboard Mapping), on / off, the passive level when the skill has one, and the resulting range with the source label
   the app sends. Save = combat.save; the app writes combat.json and reads it back ("Saved" only then). Nothing here makes
   the bot press the skill: this version does not use it. Existing components only (Choice, Switch, Button, ReplyNote).
   `msg`: the Save answer, held by CombatSkillSection so it outlives the form's reset.
   0.1.6 settings: under it the jump attack switch (one, on by default) and the MP potion switch, with the app's own lines for
   the SAVED setting (what a run does with them now: "not used in this version" unless an app run may use them); ONE Save
   sends everything (combatSaveArgs). `mpPotion`: the Smart Patrol map's potion data (its MP potion level).
   Farming UI: the rows in the page's row layout; the warning lines keep their classes. */
function CombatSkillForm({ cs, running, msg, setMsg, mpPotion }: { cs: CombatSkill; running: boolean; msg: Reply | null; setMsg: (r: Reply) => void; mpPotion: SpPotion | null }) {
  const [skill, setSkill] = useState<string>(cs.skill && cs.choices.some((c) => c.id === cs.skill) ? cs.skill : NO_SKILL);
  const [on, setOn] = useState<boolean>(cs.enabled);
  const [level, setLevel] = useState<number | null>(cs.passiveLevel);
  const [jump, setJump] = useState<boolean>(cs.jumpAttacks === true);
  const [mp, setMp] = useState<boolean>(cs.mpPotions === true);
  const choice = cs.choices.find((c) => c.id === skill) ?? null;
  const range = rangeFor(choice, level);
  const line = skillLine(cs);
  const none = skill === NO_SKILL;
  const save = async () => {
    const r = await send("combat.save", combatSaveArgs(cs, skill, on, level, jump, mp));
    setMsg({ ...r, detail: saveReplyText(r.ok, r.detail) });
  };
  return (
    <div className="farming-rows">
      <div className="farming-row farming-row--skill"><span className="farming-row__label">Combat skill</span>
        <Choice label="Combat skill" value={skill} options={skillOptions(cs)} disabled={running} className="w-56"
          onChange={(v) => { setSkill(v); if (v === NO_SKILL) setOn(false); }} />
        <Switch checked={!none && on} disabled={running || none} aria-label="Use the combat skill" onCheckedChange={(v) => setOn(v === true)} /></div>
      {choice?.passive && <div className="farming-row"><span className="farming-row__label">{choice.passive.name} level</span>
        <Choice label={`${choice.passive.name} level`} value={level == null ? LEVEL_UNSET : String(level)} options={levelOptions(choice)}
          disabled={running} className="w-28" onChange={(v) => setLevel(v === LEVEL_UNSET ? null : Number(v))} /></div>}
      {range && <div className="farming-row"><span className="farming-row__label">Skill range</span>
        <span className="farming-row__value">{range.text}</span>{range.note && <span className="farming-row__note">{range.note}</span>}</div>}
      <div className={line.warn ? "text-[12.5px] text-warning" : "farming-line"}>{line.text}</div>
      {cs.profileNote && <div className="text-[12.5px] text-warning">{cs.profileNote}</div>}
      {cs.jumpAttacks !== null && <div className="farming-row"><span className="farming-row__label">Jump attacks</span>
        <Switch checked={jump} disabled={running} aria-label="Use jump attacks" onCheckedChange={(v) => setJump(v === true)} />
        <span>Use jump attacks</span></div>}
      {cs.jumpAttacks !== null && cs.jumpText && <div className="farming-line">{cs.jumpText}</div>}
      {cs.mpPotions !== null && <div className="farming-row"><span className="farming-row__label">MP potions</span>
        <Switch checked={mp} disabled={running} aria-label="Use MP potions" onCheckedChange={(v) => setMp(v === true)} />
        <span>Use MP potions</span></div>}
      {cs.mpPotions !== null && cs.mpText && <div className="farming-line">{cs.mpText}</div>}
      {cs.mpPotions !== null && <div className="farming-row"><span className="farming-row__label">MP potion level</span>
        <span className="farming-row__value">{mpLevelText(mpPotion)}</span>{mpPotion && mpPotion.mpPct != null && <span className="farming-row__note">For {mpPotion.label} (its map settings).</span>}</div>}
      <div className="farming-actions"><Button variant="primary" disabled={running} onClick={save}><Save />Save combat settings</Button>
        <ReplyNote r={msg} /></div>
    </div>
  );
}

/* The Combat skill control with its Save answer: a saved setting arrives as a new payload and resets the form to the
   app's values (key), while the answer ("Saved") stays here and remains visible. */
function CombatSkillSection({ cs, running, mpPotion }: { cs: CombatSkill; running: boolean; mpPotion: SpPotion | null }) {
  const [msg, setMsg] = useLatestMsg();
  return <CombatSkillForm key={`${cs.skill}|${cs.enabled}|${cs.passiveLevel}|${cs.jumpAttacks}|${cs.mpPotions}|${cs.choices.map((c) => c.label).join(",")}`}
    cs={cs} running={running} mpPotion={mpPotion} msg={msg} setMsg={setMsg} />;
}

/* F-13 completion: the Smart Patrol session settings (settings.set sp_*). Every change is refused while a run is active;
   the Start confirmation names what is on. MP potions are never settable here (0.1.6: their switch is in Combat). The HP potion key and level are the
   character's (Keyboard Mapping, spec 7.6): shown read-only for the map Smart Patrol runs on (Farming UI: in the
   Potions & recovery card, PotionRows). */
const local = (detail: string): Reply => ({ id: null, cmd: null, ok: false, detail });   // refused on the page

/* Farming UI: a capability's icon in the reference (presentation only; the five names normalizeSmartPatrol keeps - any
   other has no icon) */
const CAP_ICONS: Record<string, LucideIcon> = {
  sp_combat: Swords, sp_hp_potions: FlaskConical, sp_native: Eye, sp_stand_jump_grab: TrainTrack, sp_located_walk: Footprints,
};

const SmartPatrolForm = memo(function SmartPatrolForm({ s, ready }: { s: SpSettings; ready: Record<string, CapReadiness> | null }) {
  const [minutes, setMinutes] = useState<string>(String(s.minutes));
  const [length, setLength] = useState<string>(durationChoice(s.minutes, s));   // 0.1.6 D-1: a preset or Custom
  const [msg, setMsg] = useLatestMsg();
  const off = s.running;
  const saveMinutes = async () => {
    const n = minutesValue(minutes, s);
    if (n == null) { setMsg(local(`minutes must be a whole number from ${s.minMinutes} to ${s.maxMinutes}`)); return; }
    setMsg(await send("settings.set", { name: "sp_minutes", value: n }));
  };
  const chooseLength = async (v: string) => {         // a preset is set at once (as the switches); Custom shows the box
    setLength(v);
    if (v === CUSTOM_MINUTES) return;
    setMinutes(v); setMsg(await send("settings.set", { name: "sp_minutes", value: Number(v) }));
  };
  return (
    <div className="farming-rows">
      {s.running && <AlertBanner tone="warning" icon={TriangleAlert} role="status">Smart Patrol is running - stop it to change these settings.</AlertBanner>}
      {s.mapRefusal && <AlertBanner tone="warning" icon={TriangleAlert} role="status">{s.mapRefusal}</AlertBanner>}
      <div className="farming-row"><span className="farming-row__label">Session length</span>
        <Choice label="Session length" value={length} options={durationOptions(s)} disabled={off} className="w-40" onChange={chooseLength} />
        {length === CUSTOM_MINUTES && <label className="farming-minutes">
          <Input type="number" min={s.minMinutes} max={s.maxMinutes} step={1} disabled={off} aria-label="Session length in minutes"
            className="farming-number" value={minutes} onChange={(e) => setMinutes(e.target.value)} />
          <span className="farming-row__note">minutes</span>
          <Button disabled={off} onClick={saveMinutes}><Save />Set</Button></label>}</div>
      <hr className="farming-divider" />
      {s.capabilities.map((c) => { const line = capabilityLine(c, ready), label = capLabel(c), Icon = CAP_ICONS[c.name]; return (
        <div key={c.name} className="farming-cap">
          {Icon && <Icon className="farming-cap__icon" aria-hidden="true" />}
          <span className="farming-cap__label">{label}</span>
          <Switch checked={c.on} disabled={off || !c.approved} aria-label={label}
            onCheckedChange={async (v) => setMsg(await send("settings.set", { name: c.name, value: v === true }))} />
          <span className="farming-cap__state" data-tone={line.warn ? "warn" : undefined}>{line.text}</span>
        </div>); })}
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

/* Farming UI: the HP potion key and level (read-only, the character's: Keyboard Mapping) and the app's MP potion line, the
   rows Smart Patrol's settings showed before, in their own card (reference: Potions & Recovery) */
function PotionRows({ s }: { s: SpSettings }) {
  const potion = potionRow(s.potion);
  return (
    <div className="farming-rows">
      {s.potion && potion && <div className="farming-potion">
        <Heart className="farming-potion__icon" data-kind="hp" aria-hidden="true" />
        <div className="farming-row">
          <span className="farming-row__label">HP potion key</span>
          <span className="farming-row__value">{potion.text}</span><span className="farming-row__note">{EDIT_HINT}</span>
          <div className="farming-row__wide farming-row__note">For {s.potion.label} ({s.potion.source}).</div>
        </div>
      </div>}
      <div className="farming-potion">
        <Droplet className="farming-potion__icon" data-kind="mp" aria-hidden="true" />
        <div className="farming-potion__mp">{s.mp}</div>
      </div>
    </div>
  );
}

export function FarmingScreen({ d, release }: { d: any; release?: boolean }) {
  const f = (v: number | null) => (v == null ? "not set" : v.toFixed(1));
  const sp = normalizeSmartPatrol(d.smart_patrol);
  const cs = normalizeCombatSkill(d.combat_skill);
  return (
    <DsScope className="farming-scope km-editor">
      <div className="farming-page" data-cat="farm-panel">
        {/* F-13: the LEFT / RIGHT edges belong to the internal FarmLoop modes - not in the customer build (Smart Patrol) */}
        {!release && <Card as="section" className="farming-card">
          <CardHeader icon={MoveHorizontal} title="Farming area" />
          {d.values_for && d.identity?.id && d.identity.id !== d.values_for.id &&
            <AlertBanner tone="warning" icon={TriangleAlert} role="status" className="mb-2">
              These values belong to {d.values_for.label}; the game now shows {d.identity.label}. Nothing is switched
              automatically - use Change map to work on this map.</AlertBanner>}
          {d.values_for && <div className="mb-1 text-[12px] text-faint">Values for {d.values_for.label}</div>}
          <div className="text-[15px] font-semibold">Left edge {f(d.area.left)} · Right edge {f(d.area.right)}</div>
          <AreaBar a={d.area} />
          <div className={cn("mt-1 text-[13px]", d.inside === true ? "text-success" : d.inside === false ? "text-warning" : "text-muted")}>{d.where}</div>
          {d.saved_msg && <div className={cn("text-[12.5px]", d.saved ? "text-success" : "text-warning")}>{d.saved_msg}</div>}
          {(d.area.left_y != null || d.area.right_y != null) && <div className="mt-1 text-[12px] text-faint">Platform height (minimap y): {f(d.area.left_y)} / {f(d.area.right_y)}</div>}
          {d.identity_values && <Card variant="inset" className="mt-2 text-[12.5px]">
            {/* the displayed map's own values - read only, NOT the active values above */}
            <div className="font-medium">Saved for {d.identity_values.label}: Left {f(d.identity_values.area.left)} · Right {f(d.identity_values.area.right)}</div>
            <div className="text-[11.5px] text-faint">{d.identity_values.source} · display only - not in use until the bot is opened for this map</div></Card>}
          <div className="mt-3 flex flex-wrap gap-2">
            <ActionButton label="Set left edge here" icon={ArrowLeftToLine} cmd="edges.set" args={{ side: "left" }} />
            <ActionButton label="Set right edge here" icon={ArrowRightToLine} cmd="edges.set" args={{ side: "right" }} />
            <ActionButton label="Clear edges" icon={Eraser} cmd="edges.clear" destructive ask="Remove both edges? (Not saved until Save farm settings.)" /></div>
        </Card>}
        <div className="farming-grid" data-patrol={sp ? undefined : "none"}>
          {sp && <Card as="section" className="farming-card farming-card--patrol">
            <CardHeader icon={Route} title="Smart Patrol" />
            {/* key: a new payload after a save / map change starts the form from the app's values */}
            <SmartPatrolSection key={`${sp.minutes}|${sp.potion?.map}|${sp.potion?.key}|${sp.potion?.pct}|${sp.running}`} s={sp} />
          </Card>}
          {sp && <Card as="section" className="farming-card farming-card--potions">
            <CardHeader icon={FlaskConical} title="Potions & recovery" />
            <PotionRows s={sp} />
          </Card>}
          <Card as="section" className="farming-card farming-card--combat">
            <CardHeader icon={Swords} title="Combat" />
            <div className="farming-subs">
              <Card as="section" variant="inset" className="farming-sub">
                <CardHeader level={3} icon={Crosshair} title="Basic attack" />
                <CombatForm d={d} release={release} cs={cs} />
              </Card>
              {/* fails closed: without a readable run state the control is disabled (the app refuses a save during a run too) */}
              {cs && <Card as="section" variant="inset" className="farming-sub">
                <CardHeader level={3} icon={Sparkles} title="Combat skill" />
                <CombatSkillSection cs={cs} running={sp ? sp.running : true} mpPotion={sp ? sp.potion : null} />
              </Card>}
            </div>
          </Card>
          <Card as="section" className="farming-card farming-card--estop">
            <CardHeader icon={TriangleAlert} iconTone="danger" title="Emergency stop" />
            <div className="farming-estop">
              <div className="farming-estop__text">
                <div className="farming-estop__state" data-latched={d.estop.latched ? "true" : undefined}>{d.estop.latched ? `ACTIVE - ${d.estop.reason}` : "Not active"}</div>
                <div className="farming-estop__help">Stops farming and sends a release for every held key at once. If the game may have missed one, the status names the key to press. The F12 key does the same during a run.</div>
              </div>
              {d.estop.latched ? <ResetEstopButton big /> : <EstopButton big />}
            </div>
          </Card>
        </div>
      </div>
    </DsScope>
  );
}
