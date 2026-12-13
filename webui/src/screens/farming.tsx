/* Farming: where the bot farms (edges) and how it fights. Texts follow the Qt Farming page's own rules.
   0.1.6 Farming UI (owner specification FARMING_UI_SPEC_2026-12-13.md, reference owner_reference_2026-12-13.png): a
   design-system screen in its own DsScope with its own scoped stylesheet (./farming/farming.css, the owner's values as
   --farm-* variables). Panels: Combat (left), Session and Potions (right), the Advanced settings accordion (collapsed by
   default; no saved preference exists), the footer with the page's main Save. Presentation only: every command, value,
   validation, save path and text is the one before. The persistence model is unchanged and the footer says it as it is:
   the capability switches and the preset session lengths are saved at once (settings.set); Save combat settings saves the
   combat skill, jump attack and MP potion settings (combat.save); a custom length has Set, the advanced values Save farm
   settings. DOM order: Session, Potions, Combat, Advanced, footer (the desktop grid shows Combat on the left; the keys
   wiring test pins the HP potion row before the attack key). */
/* eslint-disable @typescript-eslint/no-explicit-any */
import { useId, useState, type ReactNode } from "react";
import {
  ArrowLeftToLine, ArrowRightToLine, ChevronDown, Droplet, Eraser, Eye, FlaskConical, Footprints, Heart, Info, Keyboard,
  MoveHorizontal, Save, Settings, Swords, Timer, TrainTrack, TriangleAlert, type LucideIcon,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { DsScope } from "@/components/ui/ds-scope";
import { AlertBanner } from "@/components/ui/feedback";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { ActionButton, ReplyNote, ResetEstopButton, useLatestMsg } from "@/components/controls";
import { AreaBar } from "@/components/status";
import { send } from "@/bridge/client";
import type { Reply } from "@/bridge/types";
import { cn } from "@/lib/utils";
import { Choice } from "@/screens/calibration/shared";
import { keyText } from "@/features/keyboard-mapping/state/characterKeys";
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

/* A switch's state word, from its actual (or edited) state - the reference's "Enabled" */
const stateWord = (on: boolean) => (on ? "Enabled" : "Disabled");

/* Combat values: the same settings the Qt Farming page edits (SettingsModel -> bound widgets); Save = farm.save. INV-79
   (owner decision, 0.1.6 C1): in customer builds the attack range is read-only "Range: automatic" - Smart Patrol's basic
   attack keeps its built-in range, the saved value is left untouched and never sent; development builds keep the number
   box. Farming UI: in the Advanced settings; its values live in FarmingBody (useFarmDraft), so a combat save (which
   reloads the combat form) never discards an unsaved tolerance. */
function CombatForm({ d, release, cs, draft }: { d: any; release?: boolean; cs: CombatSkill | null; draft: FarmDraft }) {
  const { range, setRange, tol, setTol, msg, setMsg } = draft;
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
      {release
        ? <div className="farming-setting-row"><div className="farming-setting-text"><span className="farming-field-label">Attack range</span></div>
          <div className="farming-setting-control farming-setting-control--text"><span className="farming-value">{RANGE_AUTOMATIC}</span>
            <span className="farming-help-text">{basicRangeNote(cs)}</span></div></div>
        : <label className="farming-setting-row"><span className="farming-field-label">Attack range (px)</span>
          <Input type="number" min={5} max={600} className="farming-number" value={range} onChange={(e) => setRange(Math.round(Number(e.target.value)))} /></label>}
      <label className="farming-setting-row"><span className="farming-field-label">Platform tolerance (px)</span>
        <Input type="number" min={0} max={100} className="farming-number" value={tol} onChange={(e) => setTol(Math.round(Number(e.target.value)))} /></label>
      <div className="farming-actions"><Button onClick={apply}><Save />Save farm settings</Button>
        <ReplyNote r={msg} className="farming-reply" /></div>
    </div>
  );
}

/* What the Combat skill control puts on the page (Farming UI): its rows in the Combat panel, the MP potion switch and level
   in the Potions panel (`controls` beside the label, `details` under them), its Save in the footer. `dirty`: the edited
   values differ from the saved ones (the app's payload). */
interface CombatParts { skill: ReactNode; jump: ReactNode | null; mp: { controls: ReactNode; details: ReactNode } | null; mpOn: boolean;
  dirty: boolean; save: ReactNode }

/* 0.1.6 C1: the "Combat skill" control - a skill the app offers (an attack skill of the combat profile that is on a key
   in Keyboard Mapping), on / off, the passive level when the skill has one, and the resulting range with the source label
   the app sends. Save = combat.save; the app writes combat.json and reads it back ("Saved" only then). Nothing here makes
   the bot press the skill: this version does not use it. Existing components only (Choice, Switch, Button, ReplyNote).
   `msg`: the Save answer, held by CombatSkillSection so it outlives the form's reset.
   0.1.6 settings: the jump attack switch (one, on by default) and the MP potion switch, with the app's own lines for the
   SAVED setting (what a run does with them now: "not used in this version" unless an app run may use them); ONE Save
   sends everything (combatSaveArgs). `mpPotion`: the Smart Patrol map's potion data (its MP potion level).
   Farming UI: the form builds its parts and `layout` places them on the page (the reset by key reloads only the parts;
   the page's other edited values are held above it, in FarmingBody). */
function CombatSkillForm({ cs, running, msg, setMsg, mpPotion, layout }: { cs: CombatSkill; running: boolean; msg: Reply | null;
  setMsg: (r: Reply) => void; mpPotion: SpPotion | null; layout: (p: CombatParts | null) => ReactNode }) {
  const first = cs.skill && cs.choices.some((c) => c.id === cs.skill) ? cs.skill : NO_SKILL;
  const [skill, setSkill] = useState<string>(first);
  const [on, setOn] = useState<boolean>(cs.enabled);
  const [level, setLevel] = useState<number | null>(cs.passiveLevel);
  const [jump, setJump] = useState<boolean>(cs.jumpAttacks === true);
  const [mp, setMp] = useState<boolean>(cs.mpPotions === true);
  const choice = cs.choices.find((c) => c.id === skill) ?? null;
  const range = rangeFor(choice, level);
  const line = skillLine(cs);
  const none = skill === NO_SKILL;
  const dirty = skill !== first || on !== cs.enabled || level !== cs.passiveLevel || jump !== (cs.jumpAttacks === true) || mp !== (cs.mpPotions === true);
  const save = async () => {
    const r = await send("combat.save", combatSaveArgs(cs, skill, on, level, jump, mp));
    setMsg({ ...r, detail: saveReplyText(r.ok, r.detail) });
  };
  /* the skill (the reference's "Primary Skill") and its on / off switch on two rows; the app's line under the skill,
     across the panel (DOM: label, control, line) */
  const skillRows = (<>
    <div className="farming-setting-row farming-setting-row--wide">
      <span className="farming-field-label">Combat skill</span>
      <div className="farming-setting-control">
        <Choice label="Combat skill" value={skill} options={skillOptions(cs)} disabled={running} className="farming-select"
          onChange={(v) => { setSkill(v); if (v === NO_SKILL) setOn(false); }} /></div>
      <div className={line.warn ? "text-[12.5px] text-warning" : "farming-setting-description"}>{line.text}</div>
      {cs.profileNote && <div className="text-[12.5px] text-warning">{cs.profileNote}</div>}
    </div>
    <div className="farming-setting-row">
      <span className="farming-field-label">Use the combat skill</span>
      <div className="farming-setting-control"><span className="farming-toggle"><Switch className="farming-switch" checked={!none && on}
        disabled={running || none} aria-label="Use the combat skill" onCheckedChange={(v) => setOn(v === true)} />
        <span className="farming-state">{stateWord(!none && on)}</span></span></div>
    </div>
    {choice?.passive && <div className="farming-setting-row">
      <div className="farming-setting-text"><span className="farming-field-label">{choice.passive.name} level</span>
        <div className="farming-setting-description">Your character's current {choice.passive.name} level.</div></div>
      <div className="farming-setting-control">
        <Choice label={`${choice.passive.name} level`} value={level == null ? LEVEL_UNSET : String(level)} options={levelOptions(choice)}
          disabled={running} className="farming-select" onChange={(v) => setLevel(v === LEVEL_UNSET ? null : Number(v))} /></div>
    </div>}
    {range && <div className="farming-setting-row">
      <div className="farming-setting-text"><span className="farming-field-label">Skill range</span></div>
      <div className="farming-setting-control farming-setting-control--text"><span className="farming-value">{range.text}</span>
        {range.note && <span className="farming-help-text">{range.note}</span>}</div>
    </div>}
  </>);
  /* the switch keeps its visible words ("Use jump attacks", "Use MP potions"); the state word follows. DOM order: label,
     switch, the app's line, state (the grid puts the state beside the switch) */
  const jumpRow = cs.jumpAttacks === null ? null : (
    <div className="farming-setting-row farming-setting-row--switch">
      <span className="farming-field-label">Jump attacks</span>
      <span className="farming-toggle">
        <Switch className="farming-switch" checked={jump} disabled={running} aria-label="Use jump attacks" onCheckedChange={(v) => setJump(v === true)} />
        <span className="farming-switch-label">Use jump attacks</span></span>
      {cs.jumpText && <div className="farming-setting-description">{cs.jumpText}</div>}
      <span className="farming-state">{stateWord(jump)}</span>
    </div>);
  const mpRow = cs.mpPotions === null ? null : {
    controls: <>
      <span className="farming-toggle"><Switch className="farming-switch" checked={mp} disabled={running} aria-label="Use MP potions"
        onCheckedChange={(v) => setMp(v === true)} /><span className="farming-switch-label">Use MP potions</span>
        <span className="farming-state">{stateWord(mp)}</span></span>
      <span className="farming-potion-key"><span className="farming-help-text">MP potion level</span>
        <span className="farming-value">{mpLevelText(mpPotion)}</span></span>
    </>,
    details: <>
      {mpPotion && mpPotion.mpPct != null && <div className="farming-help-text">For {mpPotion.label} (its map settings).</div>}
      {cs.mpText && <div className="farming-setting-description">{cs.mpText}</div>}
    </>,
  };
  return <>{layout({
    skill: skillRows, jump: jumpRow, mp: mpRow, mpOn: mp, dirty,
    save: <><ReplyNote r={msg} className="farming-reply" /><Button variant="primary" className="farming-save-button" disabled={running} onClick={save}><Save />Save combat settings</Button></>,
  })}</>;
}

/* The Combat skill control with its Save answer: a saved setting arrives as a new payload and resets the form to the
   app's values (key), while the answer ("Saved") stays here and remains visible. */
function CombatSkillSection({ cs, running, mpPotion, layout }: { cs: CombatSkill; running: boolean; mpPotion: SpPotion | null;
  layout: (p: CombatParts | null) => ReactNode }) {
  const [msg, setMsg] = useLatestMsg();
  return <CombatSkillForm key={`${cs.skill}|${cs.enabled}|${cs.passiveLevel}|${cs.jumpAttacks}|${cs.mpPotions}|${cs.choices.map((c) => c.label).join(",")}`}
    cs={cs} running={running} mpPotion={mpPotion} layout={layout} msg={msg} setMsg={setMsg} />;
}

/* F-13 completion: the Smart Patrol session settings (settings.set sp_*). Every change is refused while a run is active;
   the Start confirmation names what is on. MP potions are never settable as a capability (0.1.6: their switch belongs to
   the combat settings, shown in Potions). The HP potion key and level are the character's (Keyboard Mapping, spec 7.6):
   shown read-only for the map Smart Patrol runs on. Farming UI: the session length in the Session panel, the switches
   where the reference puts them (Combat in the Combat header, HP potions in Potions, the others in Advanced settings); the
   edited length and the last answer live in FarmingBody (useSpDraft), reset when the app's values change, as before. */
const local = (detail: string): Reply => ({ id: null, cmd: null, ok: false, detail });   // refused on the page

/* Farming UI: a capability's icon (presentation only; the five names normalizeSmartPatrol keeps) */
const CAP_ICONS: Record<string, LucideIcon> = {
  sp_combat: Swords, sp_hp_potions: FlaskConical, sp_native: Eye, sp_stand_jump_grab: TrainTrack, sp_located_walk: Footprints,
};

/* W1 fix round, owner item 2: a switch's label in the customer wording the setup wizard's Final check uses
   (onboarding/model CAP_LABELS, by the readiness id cap_<name>); the others keep the app's name. Labels only. */
function capLabel(c: SpCapability): string {
  const l = CAP_LABELS[`cap_${c.name.replace(/^sp_/, "")}`] ?? c.label;
  return l[0].toUpperCase() + l.slice(1);
}

/* W1 C.4: the capabilities' REAL readiness next to their switches - the Dashboard's readiness request (dash.readiness,
   the same report as the Start refusal), asked when the situation or a switch changes (never polled), shown only for
   the situation it was asked in; only while Smart Patrol's settings exist (as before). Without an answer: plain lines. */
function SpReadiness({ s, children }: { s: SpSettings; children: (ready: Record<string, CapReadiness> | null) => ReactNode }) {
  const ready = useCapReadiness(s.capabilities.map((c) => `${c.name}:${c.on}:${c.approved}`).join(","));
  return <>{children(ready)}</>;
}

interface SpDraft { length: string; setLength: (v: string) => void; minutes: string; setMinutes: (v: string) => void; msg: Reply | null; setMsg: (r: Reply) => void }
/* The session length being edited: from the app's values, and again whenever they change (the former keyed reset) */
function useSpDraft(s: SpSettings | null): SpDraft {
  const sig = s ? `${s.minutes}|${s.potion?.map}|${s.potion?.key}|${s.potion?.pct}|${s.running}` : "";
  const init = () => ({ sig, length: s ? durationChoice(s.minutes, s) : CUSTOM_MINUTES, minutes: s ? String(s.minutes) : "" });
  const [st, setSt] = useState(init);
  const [msg, setMsg] = useLatestMsg();
  if (st.sig !== sig) setSt(init());
  return { length: st.length, setLength: (length) => setSt((o) => ({ ...o, length })), minutes: st.minutes,
    setMinutes: (minutes) => setSt((o) => ({ ...o, minutes })), msg, setMsg };
}

interface FarmDraft { range: number; setRange: (v: number) => void; tol: number; setTol: (v: number) => void; msg: Reply | null; setMsg: (r: Reply) => void }
function useFarmDraft(d: any): FarmDraft {
  const [range, setRange] = useState<number>(d.combat.attack_range_px);
  const [tol, setTol] = useState<number>(d.combat.platform_tol_px);
  const [msg, setMsg] = useLatestMsg();
  return { range, setRange, tol, setTol, msg, setMsg };
}

/* A capability switch with its state word (the switch's own state) */
function CapSwitch({ c, off, onSet }: { c: SpCapability; off: boolean; onSet: (c: SpCapability, v: boolean) => void }) {
  const label = capLabel(c);
  return (
    <span className="farming-toggle">
      <Switch className="farming-switch" checked={c.on} disabled={off || !c.approved} aria-label={label} onCheckedChange={(v) => onSet(c, v === true)} />
      <span className="farming-state">{stateWord(c.on)}</span>
    </span>
  );
}
/* ...and the app's line when it says more than on / off (readiness, approval) */
function capDetail(c: SpCapability, ready: Record<string, CapReadiness> | null): ReactNode {
  const line = capabilityLine(c, ready);
  if (line.text === "on" || line.text === "off (your setting)") return null;
  return <div className="farming-help-text" data-tone={line.warn ? "warn" : undefined}>{line.text}</div>;
}

/* The HP potion as Keyboard Mapping sends it: the key on a keycap and its level (potionRow's text, split for the keycap) */
function hpParts(p: SpPotion): { key: string; level: string } | null {
  return p.key ? { key: keyText(p.key), level: `below ${p.pct} % HP` } : null;
}

function FarmingBody({ d, release, sp, cs, ready }: { d: any; release?: boolean; sp: SpSettings | null; cs: CombatSkill | null;
  ready: Record<string, CapReadiness> | null }) {
  const f = (v: number | null) => (v == null ? "not set" : v.toFixed(1));
  const draft = useSpDraft(sp);
  const farm = useFarmDraft(d);
  const [advanced, setAdvanced] = useState(false);       // collapsed by default: no saved preference exists
  const advId = useId();
  const off = sp ? sp.running : true;
  const atk = attackRow(d.combat.attack_key, d.combat.keys_note);
  const cap = (name: string) => sp?.capabilities.find((c) => c.name === name) ?? null;
  /* the app's answer to a switch shows in the footer, to the session length in the Session panel (the latest one only) */
  const [capMsg, setCapMsg] = useLatestMsg();
  const setCap = async (c: SpCapability, v: boolean) => setCapMsg(await send("settings.set", { name: c.name, value: v }));
  const saveMinutes = async () => {
    if (!sp) return;
    const n = minutesValue(draft.minutes, sp);
    if (n == null) { draft.setMsg(local(`minutes must be a whole number from ${sp.minMinutes} to ${sp.maxMinutes}`)); return; }
    draft.setMsg(await send("settings.set", { name: "sp_minutes", value: n }));
  };
  const chooseLength = async (v: string) => {         // a preset is set at once (as the switches); Custom shows the box
    draft.setLength(v);
    if (v === CUSTOM_MINUTES) return;
    draft.setMinutes(v); draft.setMsg(await send("settings.set", { name: "sp_minutes", value: Number(v) }));
  };
  const combat = cap("sp_combat"), hp = cap("sp_hp_potions");
  const advancedCaps = ["sp_native", "sp_stand_jump_grab", "sp_located_walk"].map(cap).filter((c): c is SpCapability => !!c);
  const potion = sp ? potionRow(sp.potion) : null;
  const hpKey = sp?.potion ? hpParts(sp.potion) : null;

  const place = (p: CombatParts | null) => {
    const potions = !!sp || !!p?.mp;
    const info = [sp ? "The Combat, HP potion and advanced switches and the preset session lengths are saved at once." : "",
      p ? "The combat skill, jump attack and MP potion settings are kept only after you save them." : ""].filter(Boolean).join(" ");
    return (<>
      <div className="farming-grid" data-right={potions ? undefined : "none"}>
        {potions && <div className="farming-right-column">
          {sp && <section className="farming-panel farming-session-panel">
            <div className="farming-panel-header"><h2 className="farming-panel-heading"><Timer aria-hidden="true" />Session</h2></div>
            <div className="farming-panel-body">
              <div className="farming-setting-row">
                <div className="farming-setting-text"><span className="farming-field-label">Session duration</span>
                  <div className="farming-setting-description">How long a Smart Patrol run lasts.</div></div>
                <div className="farming-setting-control farming-setting-control--stack">
                  <Choice label="Session duration" value={draft.length} options={durationOptions(sp)} disabled={off} className="farming-select" onChange={chooseLength} />
                  {draft.length === CUSTOM_MINUTES && <label className="farming-minutes">
                    <Input type="number" min={sp.minMinutes} max={sp.maxMinutes} step={1} disabled={off} aria-label="Session duration in minutes"
                      className="farming-number" value={draft.minutes} onChange={(e) => draft.setMinutes(e.target.value)} />
                    <span className="farming-minutes__unit">minutes</span>
                    <Button disabled={off} onClick={saveMinutes}><Save />Set</Button></label>}
                  <ReplyNote r={draft.msg} className="farming-reply" />
                </div>
              </div>
            </div>
          </section>}
          <section className="farming-panel farming-potions-panel">
            <div className="farming-panel-header"><h2 className="farming-panel-heading"><FlaskConical aria-hidden="true" />Potions</h2></div>
            <div className="farming-panel-body farming-potions">
              {sp && <div className="farming-potion-row farming-potion-row--hp">
                <Heart className="farming-hp-icon" aria-hidden="true" />
                <div className="farming-setting-text"><span className="farming-field-label">{hp ? capLabel(hp) : "HP potions"}</span></div>
                {hp && <CapSwitch c={hp} off={off} onSet={setCap} />}
                {sp.potion && potion && <span className="farming-potion-key"><span className="farming-help-text">HP potion key</span>
                  {hpKey ? <><span className="farming-keycap">{hpKey.key}</span><span className="farming-value">{hpKey.level}</span></>
                    : <span className="farming-value">{potion.text}</span>}</span>}
                <div className="farming-potion-row__details">
                  {sp.potion && potion && <div className="farming-help-text farming-hint-line"><Keyboard className="farming-hint-icon" aria-hidden="true" />{EDIT_HINT}</div>}
                  {sp.potion && <div className="farming-help-text">For {sp.potion.label} ({sp.potion.source}).</div>}
                  {hp && capDetail(hp, ready)}
                </div>
              </div>}
              <div className="farming-potion-row farming-potion-row--mp">
                <Droplet className="farming-mp-icon" aria-hidden="true" />
                <div className="farming-setting-text"><span className="farming-field-label">MP potions</span></div>
                {p?.mp?.controls}
                <div className="farming-potion-row__details">
                  {p?.mp?.details}
                  {sp && <div className="farming-help-text">{sp.mp}</div>}
                </div>
              </div>
              {p && p.mp && p.mpOn && hp && !hp.on && <div className="farming-warning" role="status">
                <Info aria-hidden="true" /><span><strong>Note:</strong> MP potions currently require HP potions to be enabled.</span></div>}
            </div>
          </section>
        </div>}
        <section className="farming-panel farming-combat-panel">
          <div className="farming-panel-header"><h2 className="farming-panel-heading"><Swords aria-hidden="true" />Combat</h2>
            {combat && <CapSwitch c={combat} off={off} onSet={setCap} />}</div>
          <div className="farming-panel-body">
            {combat && capDetail(combat, ready)}
            {p?.skill}
            {p?.jump}
            <div className="farming-setting-row farming-setting-row--key">
              <span className="farming-field-label">Attack key</span>
              <span className={atk.warn ? "text-warning" : "farming-keycap"}>{atk.text}</span>
              <span className="farming-key-hint"><Keyboard className="farming-hint-icon" aria-hidden="true" />{EDIT_HINT}</span>
              {!atk.warn && <div className="farming-setting-description">The basic attack key saved in Keyboard Mapping.</div>}
            </div>
          </div>
        </section>
      </div>
      <section className="farming-advanced">
        <button type="button" className="farming-advanced-trigger" aria-expanded={advanced} aria-controls={advId} onClick={() => setAdvanced((v) => !v)}>
          <Settings className="farming-advanced-trigger__icon" aria-hidden="true" />
          <span className="farming-advanced-trigger__text"><span className="farming-section-title">Advanced settings</span>
            <span className="farming-setting-description">Platform tolerance, recognition, ropes &amp; ladders, and other advanced options.</span></span>
          <ChevronDown className="farming-advanced-trigger__chevron" aria-hidden="true" />
        </button>
        <div id={advId} className="farming-advanced-body" hidden={!advanced}>
          {advancedCaps.length > 0 && <div className="farming-panel farming-advanced-group">
            <div className="farming-panel-header"><h3 className="farming-panel-heading farming-panel-heading--sub">Smart Patrol</h3></div>
            <div className="farming-panel-body">
              {advancedCaps.map((c) => { const Icon = CAP_ICONS[c.name]; return (
                <div key={c.name} className="farming-setting-row">
                  <div className="farming-setting-text farming-setting-text--icon">{Icon && <Icon className="farming-cap-icon" aria-hidden="true" />}
                    <span className="farming-field-label">{capLabel(c)}</span>{capDetail(c, ready)}</div>
                  <div className="farming-setting-control"><CapSwitch c={c} off={off} onSet={setCap} /></div>
                </div>); })}
            </div>
          </div>}
          <div className="farming-panel farming-advanced-group">
            <div className="farming-panel-header"><h3 className="farming-panel-heading farming-panel-heading--sub">Basic attack</h3></div>
            <div className="farming-panel-body"><CombatForm d={d} release={release} cs={cs} draft={farm} /></div>
          </div>
        </div>
      </section>
      <footer className="farming-footer">
        {info && <div className="farming-footer__info"><Info className="farming-footer__icon" aria-hidden="true" /><span>{info}</span></div>}
        <div className="farming-footer__status">
          {p?.dirty && <span className="farming-unsaved" role="status">Unsaved changes</span>}
          <ReplyNote r={capMsg} className="farming-reply" />
        </div>
        {p && <div className="farming-footer__save">{p.save}</div>}
      </footer>
    </>);
  };

  return (<>
    {d.estop.latched && <AlertBanner tone="danger" icon={TriangleAlert} role="status" className="farming-estop">
      <span className="farming-estop__text"><strong>Emergency stop ACTIVE - {d.estop.reason}.</strong> Stops farming and sends a release for every held
        key at once. If the game may have missed one, the status names the key to press. The F12 key does the same during a run.</span>
      <ResetEstopButton /></AlertBanner>}
    {sp?.running && <AlertBanner tone="warning" icon={TriangleAlert} role="status">Smart Patrol is running - stop it to change these settings.</AlertBanner>}
    {sp?.mapRefusal && <AlertBanner tone="warning" icon={TriangleAlert} role="status">{sp.mapRefusal}</AlertBanner>}
    {/* F-13: the LEFT / RIGHT edges belong to the internal FarmLoop modes - not in the customer build (Smart Patrol) */}
    {!release && <section className="farming-panel">
      <div className="farming-panel-header"><h2 className="farming-panel-heading"><MoveHorizontal aria-hidden="true" />Farming area</h2></div>
      <div className="farming-panel-body farming-area">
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
      </div>
    </section>}
    {/* fails closed: without a readable run state the control is disabled (the app refuses a save during a run too) */}
    {cs ? <CombatSkillSection cs={cs} running={sp ? sp.running : true} mpPotion={sp ? sp.potion : null} layout={place} /> : place(null)}
  </>);
}

export function FarmingScreen({ d, release }: { d: any; release?: boolean }) {
  const sp = normalizeSmartPatrol(d.smart_patrol);
  const cs = normalizeCombatSkill(d.combat_skill);
  return (
    <DsScope className="farming-scope km-editor">
      <div className="farming-page" data-cat="farm-panel">
        {sp ? <SpReadiness s={sp}>{(ready) => <FarmingBody d={d} release={release} sp={sp} cs={cs} ready={ready} />}</SpReadiness>
          : <FarmingBody d={d} release={release} sp={null} cs={cs} ready={null} />}
      </div>
    </DsScope>
  );
}
