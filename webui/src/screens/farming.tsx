/* Farming: where the bot farms (edges) and how it fights. Texts follow the Qt Farming page's own rules.
   0.1.6 Farming UI (owner specification FARMING_UI_SPEC_2026-12-13.md, reference owner_reference_2026-12-13.png): a
   design-system screen in its own DsScope with its own scoped stylesheet (./farming/farming.css, the owner's values as
   --farm-* variables). The page draws its own title (FarmingFrame; the shell keeps the freshness pill and the Emergency
   stop, App.tsx). Panels in reading, tab and one-column order: Combat, then Session and Potions (the desktop grid's right
   column), the Advanced settings accordion (collapsed by default; no saved preference exists), the footer with the page's
   main Save. Presentation only: every command, value, validation and save path is the one before. The persistence model
   is unchanged and the footer says it as it is: the Combat, HP potion and advanced switches and the preset session lengths
   are saved at once (settings.set); Save combat settings saves the combat skill, jump attack and MP potion settings
   (combat.save); a custom length has Set, the advanced values Save farm settings - each edit that waits for its button
   shows "Unsaved" beside it.
   Round 2 (independent visual review 2026-12-13, M1-M7): the page header; an (i) with the design system's tooltip beside
   each field label (hover and keyboard focus; the texts are DRAFTS for the owner); a real "Open Keyboard Mapping" link
   through the app's own page change (`openKeyboard`, App.tsx -> Screen); one-line descriptions with the app's longer
   explanations in the tooltips (warnings, problems and "not enabled" stay visible); a capability that is not enabled in
   this build is shown disabled and off with "Not enabled in this build" (M6 with the owner's correction: a CURRENT build
   restriction, not the release scope; only the capability's own state the app sends decides - its "not used" text from
   combat_config's skill / jump / MP live state - never a release or test-build check, so an approved flip shows it
   available with no UI change; the saved value is kept and sent back unchanged). */
/* eslint-disable @typescript-eslint/no-explicit-any */
import { useId, useState, type ReactNode } from "react";
import {
  ArrowLeftToLine, ArrowRight, ArrowRightToLine, ChevronDown, Compass, Crosshair, Droplet, Eraser, Eye, FlaskConical, Footprints,
  Heart, Info, Keyboard, MoveHorizontal, Save, Settings, Swords, Timer, TrainTrack, TriangleAlert, type LucideIcon,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { tip } from "@/components/ui/ds-context";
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
  durationOptions, hpSourceText, levelOptions, minutesValue, MP_LEVEL_MAX, MP_LEVEL_MIN, MP_LEVEL_REFUSED, mpLevelArg, mpLevelBox,
  mpLevelSourceText, mpLevelText, normalizeCombatSkill, normalizeSmartPatrol, rangeFor, saveReplyText, skillLine, skillOptions, type CombatSkill,
  type SpCapability, type SpPotion, type SpSettings,
} from "./farming-model";
import { CAP_LABELS } from "./onboarding/model";
import type { CapReadiness } from "./dashboard/honesty";
import { useCapReadiness } from "./dashboard/use-readiness";
import { EDIT_HINT, attackRow, potionRow } from "./keyboard";
import { PatrolAreaEntry } from "./patrol-area/PatrolAreaDialog";
import "./farming/farming.css";

/* A switch's state word, from its actual (or edited) state - the reference's "Enabled" */
const stateWord = (on: boolean) => (on ? "Enabled" : "Disabled");

/* M6: a capability not enabled in this build, from the capability's OWN state as the app sends it: msbot/combat_config.py
   ends its texts with NOT_USED_YET (the saved skill's status), JUMP_NOT_USED (the jump attack line) and MP_NOT_USED (the
   MP potion line) exactly while skill_live() / jump_live() / mp_live() are false; when one turns true the app sends
   other words and the switch is available again, with no change here. farming-ui.test.ts checks the app still says them.
   The combat skill's state also arrives with no saved skill (re-check R2-M1): combat_config.page's "skill_use_text"
   (skill_use_text: NOT_USED_YET exactly while skill_live() is false), so a skill picked but not yet saved is never shown
   as usable; the saved skill's status text (it ends with the same sentence) still counts for an app that does not send
   the field. */
export const NOT_USED = {
  skill: "This version does not use the combat skill yet.",
  jump: "This version does not use jump attacks yet.",
  mp: "MP potions are not used in this version.",
};
/* combat_config USED_TEXT's ending: the saved skill is used by a run (its short line on the page) */
export const SKILL_USED = "it uses this skill while MP allows; otherwise your Attack key.";
/* DRAFT texts (owner approval at visual acceptance): the current build only, never the release scope */
export const NOT_ENABLED = "Not enabled in this build";
/* round 4 R3-m3: the line under a skill choice that differs from the saved one, until Save */
export const SKILL_NOT_SAVED = "Not saved yet.";
/* round 4 R3-m2: the line under the Attack key (the reviewer's neutral wording) */
export const ATTACK_KEY_LINE = "Your basic attack key. Set in Keyboard Mapping.";
const NOT_ENABLED_TIP = "This capability is still being tested and is not enabled in this build.";
interface Inert { skill: boolean; jump: boolean; mp: boolean }
function inertOf(cs: CombatSkill): Inert {
  return {
    skill: cs.skillUseText.startsWith(NOT_USED.skill) || cs.text.includes(NOT_USED.skill),
    jump: cs.jumpAttacks !== null && cs.jumpText.startsWith(NOT_USED.jump),
    mp: cs.mpPotions !== null && cs.mpText.endsWith(NOT_USED.mp),
  };
}
/* a combat setting's (i): what it does, then either the save note or "not enabled", then the app's own line */
const SAVE_NOTE = "The change is kept after Save combat settings.";
const capTip = (what: string, inert: boolean, app?: string | null) => [what, inert ? NOT_ENABLED_TIP : SAVE_NOTE, app].filter(Boolean).join(" ");
/* the app's line without its "not used" sentence, where the switch already says "Not enabled in this build" - on the
   page and in the (i) alike (re-check R2-M2: the (i) never repeats the fact in the version's words); the rest of the
   line (the key, a problem) stays */
const drop = (line: string, sentence: string) => line.replace(sentence, "").replace(/\s{2,}/g, " ").trim();
const appLine = (inert: boolean, line: string, sentence: string) => (inert ? drop(line, sentence) : line);
/* "a", "a and b", "a, b and c" */
const listed = (xs: string[]) => (xs.length < 2 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`);

/* M2: the (i) beside a field label - the design system's tooltip (hover and keyboard focus, tip()); the texts are
   DRAFTS for the owner's approval at visual acceptance */
function InfoTip({ label, text }: { label: string; text: string }) {
  return <span className="farming-info" tabIndex={0} role="img" aria-label={`${label}: ${text}`} {...tip(text)}><Info aria-hidden="true" /></span>;
}
function FieldLabel({ text, info }: { text: string; info: string }) {
  return <span className="farming-label"><span className="farming-field-label">{text}</span><InfoTip label={text} text={info} /></span>;
}
const TIP = {
  skill: "The attack skill the bot may use in combat. Only skills that are on a key in Keyboard Mapping are listed.",
  useSkill: "Switches the chosen skill on or off.",
  level: (name: string) => `Your character's ${name} level, used to estimate the skill's range.`,
  range: "How far the skill reaches, estimated from its level. It is not measured in the game.",
  jump: "Attacking while jumping, where the platform leaves room.",
  attackKey: "Your basic attack key. Change it in Keyboard Mapping.",
  duration: "A run stops by itself after this time. A preset is saved at once; a custom length is saved with Set.",
  patrolArea: "A part of the map you choose for farming. Smart Patrol does not use it yet: it patrols the whole map.",
  hp: "Drinks your HP potion when HP falls below the level. The key and the level are set in Keyboard Mapping.",
  mp: "Drinks your MP potion when MP falls below the level, while HP potions are on. The key is set in Keyboard Mapping.",
  /* round 4 NIT-7: the level's part of the (i); "until you save one" only where the box can be saved */
  mpLevel: "A level saved for your character is used on every map; otherwise the map's level.",
  mpLevelSave: "The level is your character's, the same on every map; until you save one, the map's level applies.",
  attackRange: "Set automatically for the basic attack.",
  attackRangeDev: "How close a monster must be for a basic attack, in pixels.",
  tolerance: "How far above or below your character's feet a monster may stand and still count as on your level, in pixels.",
  caps: {
    sp_native: "Finds monsters on screen faster, with the same results.",
    sp_stand_jump_grab: "Lets your character jump to grab ropes and ladders that start above its reach.",
    sp_located_walk: "Lets your character keep walking along its platform for a moment while scenery hides it.",
  } as Record<string, string>,
};
const withApp = (draft: string, app: string | null | undefined) => (app ? `${draft} ${app}` : draft);

/* Combat values: the same settings the Qt Farming page edits (SettingsModel -> bound widgets); Save = farm.save. INV-79
   (owner decision, 0.1.6 C1): in customer builds the attack range is read-only "Range: automatic" - Smart Patrol's basic
   attack keeps its built-in range, the saved value is left untouched and never sent; development builds keep the number
   box. Farming UI: in the Advanced settings; its values live in FarmingBody (useFarmDraft), so a combat save (which
   reloads the combat form) never discards an unsaved tolerance; M7: "Unsaved" while they differ from the saved ones. */
function CombatForm({ d, release, cs, draft, dirty }: { d: any; release?: boolean; cs: CombatSkill | null; draft: FarmDraft; dirty: boolean }) {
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
        ? <div className="farming-setting-row"><div className="farming-setting-text"><FieldLabel text="Attack range" info={TIP.attackRange} /></div>
          <div className="farming-setting-control farming-setting-control--text"><span className="farming-value">{RANGE_AUTOMATIC}</span>
            <span className="farming-help-text">{basicRangeNote(cs)}</span></div></div>
        : <div className="farming-setting-row"><FieldLabel text="Attack range (px)" info={TIP.attackRangeDev} />
          <Input type="number" min={5} max={600} aria-label="Attack range (px)" className="farming-number" value={range} onChange={(e) => setRange(Math.round(Number(e.target.value)))} /></div>}
      {/* round 4 m7: the unit in words, not "px" (text only) */}
      <div className="farming-setting-row"><FieldLabel text="Platform tolerance (pixels)" info={TIP.tolerance} />
        <Input type="number" min={0} max={100} aria-label="Platform tolerance (pixels)" className="farming-number" value={tol} onChange={(e) => setTol(Math.round(Number(e.target.value)))} /></div>
      <div className="farming-actions"><Button onClick={apply}><Save />Save farm settings</Button>
        {dirty && <span className="farming-unsaved" role="status">Unsaved</span>}
        <ReplyNote r={msg} className="farming-reply" /></div>
    </div>
  );
}

/* What the Combat skill control puts on the page (Farming UI): its rows in the Combat panel, the MP potion switch (beside
   the MP potions label) and its lines (under it) in the Potions panel, its Save in the footer. `dirty`: the edited values
   differ from the saved ones (the app's payload). */
interface CombatParts { skill: ReactNode; jump: ReactNode | null; mp: { toggle: ReactNode; details: ReactNode; tip: string } | null; mpOn: boolean;
  dirty: boolean; save: ReactNode }

/* The MP potion's key as the app sends it (combat_config.page "mp_potion": state "ok" = exactly one key the bot can
   press, "keys" its name, "name" the item) for a keycap, and the app's line after its "<item> on key <key>." opening.
   null: no single key, or a line that does not open so - the whole line is shown as before. */
function mpKeyParts(raw: unknown, text: string): { key: string; rest: string } | null {
  if (!raw || typeof raw !== "object") return null;
  const m = raw as { state?: unknown; keys?: unknown; name?: unknown };
  if (m.state !== "ok" || !Array.isArray(m.keys) || m.keys.length !== 1 || typeof m.keys[0] !== "string" || typeof m.name !== "string") return null;
  const lead = `${m.name} on key ${m.keys[0]}.`;
  return text.startsWith(lead) ? { key: m.keys[0], rest: text.slice(lead.length).trim() } : null;
}

/* A switch with its state word; a capability not enabled in this build (M6): disabled, off, "Not enabled in this build" */
function Toggle({ label, on, disabled, inert, onChange }: { label: string; on: boolean; disabled: boolean; inert: boolean; onChange: (v: boolean) => void }) {
  return (
    <span className="farming-toggle">
      <Switch className="farming-switch" checked={!inert && on} disabled={disabled || inert} aria-label={label} onCheckedChange={(v) => onChange(v === true)} />
      {inert ? <span className="farming-state farming-state--unavailable">{NOT_ENABLED}</span> : <span className="farming-state">{stateWord(on)}</span>}
    </span>
  );
}

/* 0.1.6 C1: the "Combat skill" control - a skill the app offers (an attack skill of the combat profile that is on a key
   in Keyboard Mapping), on / off, the passive level when the skill has one, and the resulting range with the source label
   the app sends. Save = combat.save; the app writes combat.json and reads it back ("Saved" only then). Existing
   components only (Choice, Switch, Button, ReplyNote). `msg`: the Save answer, held by CombatSkillSection so it outlives
   the form's reset.
   0.1.6 settings: the jump attack switch (one, on by default) and the MP potion switch, with the app's own lines for the
   SAVED setting; ONE Save sends everything (combatSaveArgs). `mpPotion`: the Smart Patrol map's potion data (its MP potion
   level: 0.1.6 key scope P2, the fallback while the character has none saved); `mpRaw`: the app's MP potion lookup (its
   key, for the keycap).
   Farming UI: the form builds its parts and `layout` places them on the page (the reset by key reloads only the parts;
   the page's other edited values are held above it, in FarmingBody). */
function CombatSkillForm({ cs, running, msg, setMsg, mpPotion, mpRaw, layout }: { cs: CombatSkill; running: boolean; msg: Reply | null;
  setMsg: (r: Reply) => void; mpPotion: SpPotion | null; mpRaw: unknown; layout: (p: CombatParts | null) => ReactNode }) {
  const first = cs.skill && cs.choices.some((c) => c.id === cs.skill) ? cs.skill : NO_SKILL;
  const [skill, setSkill] = useState<string>(first);
  const [on, setOn] = useState<boolean>(cs.enabled);
  const [level, setLevel] = useState<number | null>(cs.passiveLevel);
  const [jump, setJump] = useState<boolean>(cs.jumpAttacks === true);
  const [mp, setMp] = useState<boolean>(cs.mpPotions === true);
  const [mpBox, setMpBox] = useState<string>(mpLevelBox(cs));       // 0.1.6 key scope P2: the MP potion level typed
  const choice = cs.choices.find((c) => c.id === skill) ?? null;
  const range = rangeFor(choice, level);
  const line = skillLine(cs);
  const none = skill === NO_SKILL;
  const inert = inertOf(cs);
  const mpLevel = mpLevelArg(cs, mpBox);
  const dirty = skill !== first || on !== cs.enabled || level !== cs.passiveLevel || jump !== (cs.jumpAttacks === true) || mp !== (cs.mpPotions === true)
    || !mpLevel.ok || mpLevel.value !== cs.mpLevel;
  const save = async () => {
    if (!mpLevel.ok) { setMsg(local(MP_LEVEL_REFUSED)); return; }         // refused on the page: nothing sent
    const r = await send("combat.save", combatSaveArgs(cs, skill, on, level, jump, mp, mpLevel.value));
    setMsg({ ...r, detail: saveReplyText(r.ok, r.detail) });
  };
  /* the line under the skill: the app's line whenever it says something the user must see (a problem, nothing chosen,
     switched off); a saved skill the build uses gets one line (the app's whole line is then in the (i)), and one not
     enabled in this build its line without the "not used" sentence (the switch says it) */
  const used = !line.warn && !!cs.skill && cs.enabled && line.text === cs.text && cs.text.endsWith(SKILL_USED);
  const skillApp = appLine(inert.skill, line.text, NOT_USED.skill);
  /* round 4 R3-m3 (D-2): the app's line describes the SAVED skill; while the choice or its switch differs from it, the
     line says so instead (the app's line returns after Save) - never a saved state that contradicts the control */
  const skillDraft = skill !== first || (!none && on) !== (first !== NO_SKILL && cs.enabled);
  const shown = skillDraft ? SKILL_NOT_SAVED : used ? "Used in combat while MP allows; otherwise your Attack key." : skillApp;
  const skillRows = (<>
    <div className="farming-setting-row farming-setting-row--wide">
      <FieldLabel text="Combat skill" info={withApp(TIP.skill, !skillDraft && shown !== skillApp ? skillApp : null)} />
      <div className="farming-setting-control">
        <Choice label="Combat skill" value={skill} options={skillOptions(cs)} disabled={running} className="farming-select"
          onChange={(v) => { setSkill(v); if (v === NO_SKILL) setOn(false); }} /></div>
      <div className={line.warn && !skillDraft ? "text-[12.5px] text-warning" : "farming-setting-description"}>{shown}</div>
      {cs.profileNote && <div className="text-[12.5px] text-warning">{cs.profileNote}</div>}
    </div>
    <div className="farming-setting-row">
      <FieldLabel text="Use the combat skill" info={capTip(TIP.useSkill, inert.skill)} />
      <div className="farming-setting-control"><Toggle label="Use the combat skill" on={!none && on} disabled={running || none} inert={inert.skill}
        onChange={setOn} /></div>
    </div>
    {choice?.passive && <div className="farming-setting-row">
      <div className="farming-setting-text"><FieldLabel text={`${choice.passive.name} level`} info={TIP.level(choice.passive.name)} />
        <div className="farming-setting-description">Your character's current {choice.passive.name} level.</div></div>
      <div className="farming-setting-control">
        <Choice label={`${choice.passive.name} level`} value={level == null ? LEVEL_UNSET : String(level)} options={levelOptions(choice)}
          disabled={running} className="farming-select" onChange={(v) => setLevel(v === LEVEL_UNSET ? null : Number(v))} /></div>
    </div>}
    {range && <div className="farming-setting-row">
      <div className="farming-setting-text"><FieldLabel text="Skill range" info={TIP.range} /></div>
      <div className="farming-setting-control farming-setting-control--text"><span className="farming-value">{range.text}</span>
        {range.note && <span className="farming-help-text">{range.note}</span>}</div>
    </div>}
  </>);
  /* the switch's name is its aria-label; the visible words beside it are its state (DOM: label, switch, state, line) */
  const jumpRow = cs.jumpAttacks === null ? null : (
    <div className="farming-setting-row farming-setting-row--switch">
      <FieldLabel text="Jump attacks" info={capTip(TIP.jump, inert.jump, appLine(inert.jump, cs.jumpText, NOT_USED.jump))} />
      <Toggle label="Use jump attacks" on={jump} disabled={running} inert={inert.jump} onChange={setJump} />
      <div className="farming-setting-description">Attack while jumping where the platform leaves room.</div>
    </div>);
  const key = mpKeyParts(mpRaw, cs.mpText);
  const mpLine = appLine(inert.mp, cs.mpText, NOT_USED.mp);
  /* 0.1.6 key scope P2: the character's MP potion level, on the key's line like the HP row ("MP potion key [1] below
     [20] % MP", round 4 R3-M2); saved with Save combat settings. Not enabled in this build (inert) or during a run: the
     box is disabled like the switch, shows no placeholder (R3-m4), and its value is sent back unchanged. Until one is
     saved the enabled box is empty and shows the map's level (the fallback a run uses) as its placeholder. A value the
     page refuses marks the box (aria-invalid, the design system's invalid border; N-h). Without a single MP potion key
     the line opens "MP potion level". An app that sends no level keeps the former read-only line (the map's level). */
  const fallback = mpPotion && mpPotion.mpPct != null ? String(mpPotion.mpPct) : undefined;
  const boxOff = running || inert.mp;
  const levelBox = cs.mpLevelSent && <>
    <span className="farming-value">below</span>
    <Input type="number" min={MP_LEVEL_MIN} max={MP_LEVEL_MAX} step={1} disabled={boxOff} aria-label="MP potion level (%)"
      aria-invalid={!mpLevel.ok || undefined} className="farming-number" value={mpBox}
      placeholder={cs.mpLevel == null && !boxOff ? fallback : undefined} onChange={(e) => setMpBox(e.target.value)} />
    <span className="farming-value">% MP</span></>;
  const mpRow = cs.mpPotions === null ? null : {
    tip: capTip([TIP.mp, cs.mpLevelSent ? (inert.mp ? TIP.mpLevel : TIP.mpLevelSave) : ""].filter(Boolean).join(" "), inert.mp, mpLine),
    toggle: <Toggle label="Use MP potions" on={mp} disabled={running} inert={inert.mp} onChange={setMp} />,
    details: <>
      {key && <span className="farming-potion-key"><span className="farming-help-text">MP potion key</span><span className="farming-keycap">{key.key}</span>
        {cs.mpLevelSent ? levelBox : <span className="farming-value">{mpLevelText(mpPotion)}</span>}</span>}
      {!key && <span className="farming-potion-key"><span className="farming-help-text">MP potion level</span>
        {cs.mpLevelSent ? levelBox : <span className="farming-value">{mpLevelText(mpPotion)}</span>}</span>}
      {cs.mpLevelSent
        ? <div className="farming-help-text">{mpLevelSourceText(cs, mpPotion)}</div>
        : mpPotion && mpPotion.mpPct != null && <div className="farming-help-text">For {mpPotion.label} (its map settings).</div>}
      {/* without the keycap the app's line names the key or the problem: shown; with it, the rest is in the (i) */}
      {!key && mpLine && <div className="farming-setting-description">{mpLine}</div>}
    </>,
  };
  return <>{layout({
    skill: skillRows, jump: jumpRow, mp: mpRow, mpOn: mp && !inert.mp, dirty,
    save: <><ReplyNote r={msg} className="farming-reply" /><Button variant="primary" className="farming-save-button" disabled={running} onClick={save}><Save />Save combat settings</Button></>,
  })}</>;
}

/* The Combat skill control with its Save answer: a saved setting arrives as a new payload and resets the form to the
   app's values (key), while the answer ("Saved") stays here and remains visible. */
function CombatSkillSection({ cs, running, mpPotion, mpRaw, layout }: { cs: CombatSkill; running: boolean; mpPotion: SpPotion | null; mpRaw: unknown;
  layout: (p: CombatParts | null) => ReactNode }) {
  const [msg, setMsg] = useLatestMsg();
  return <CombatSkillForm key={`${cs.skill}|${cs.enabled}|${cs.passiveLevel}|${cs.jumpAttacks}|${cs.mpPotions}|${cs.mpLevel}|${cs.choices.map((c) => c.label).join(",")}`}
    cs={cs} running={running} mpPotion={mpPotion} mpRaw={mpRaw} layout={layout} msg={msg} setMsg={setMsg} />;
}

/* F-13 completion: the Smart Patrol session settings (settings.set sp_*). Every change is refused while a run is active;
   the Start confirmation names what is on. MP potions are never settable as a capability (0.1.6: their switch belongs to
   the combat settings, shown in Potions). The HP potion key and level are the character's (Keyboard Mapping, spec 7.6):
   shown read-only, used on every map (0.1.6 key scope P1: no map named; before the first save in Keyboard Mapping, the
   saved keys of the map Smart Patrol runs on, hpSourceText). Farming UI: the session length in the Session panel, the switches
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

function FarmingBody({ d, release, sp, cs, ready, openKeyboard }: { d: any; release?: boolean; sp: SpSettings | null; cs: CombatSkill | null;
  ready: Record<string, CapReadiness> | null; openKeyboard?: () => void }) {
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
  /* M7: the edits that wait for their own button (the saved values are the app's) */
  const minutesDirty = !!sp && draft.length === CUSTOM_MINUTES && draft.minutes.trim() !== String(sp.minutes);
  const farmDirty = farm.tol !== d.combat.platform_tol_px || (!release && farm.range !== d.combat.attack_range_px);
  const combat = cap("sp_combat"), hp = cap("sp_hp_potions");
  const advancedCaps = ["sp_native", "sp_stand_jump_grab", "sp_located_walk"].map(cap).filter((c): c is SpCapability => !!c);
  const potion = sp ? potionRow(sp.potion) : null;
  const hpKey = sp?.potion ? hpParts(sp.potion) : null;

  const place = (p: CombatParts | null) => {
    const potions = !!sp || !!p?.mp;
    /* the real persistence model, for the parts this page shows */
    const waits = p ? listed(["skill", ...(p.jump ? ["jump attack"] : []), ...(p.mp ? ["MP potion"] : [])]) : "";
    const info = [sp ? "Combat, HP potion and advanced switches save at once." : "",
      waits ? `${waits[0].toUpperCase()}${waits.slice(1)} changes are kept only after you save them.` : ""].filter(Boolean).join(" ");
    return (<>
      <div className="farming-grid" data-right={potions ? undefined : "none"}>
        <section className="farming-panel farming-combat-panel">
          <div className="farming-panel-header"><h2 className="farming-panel-heading"><Swords aria-hidden="true" />Combat</h2>
            {combat && <CapSwitch c={combat} off={off} onSet={setCap} />}</div>
          <div className="farming-panel-body">
            {combat && capDetail(combat, ready)}
            {p?.skill}
            {p?.jump}
            <div className="farming-setting-row farming-setting-row--key">
              <FieldLabel text="Attack key" info={TIP.attackKey} />
              <span className={atk.warn ? "text-warning" : "farming-keycap"}>{atk.text}</span>
              {/* round 4 R3-m2: true before and after the first Keyboard Mapping save (where the key comes from is not named) */}
              {!atk.warn && <div className="farming-setting-description">{ATTACK_KEY_LINE}</div>}
            </div>
            {/* M3: the app's own page change (App.tsx); without it (a page rendered alone) the plain hint, never a dead link */}
            <div className="farming-link-row">
              {openKeyboard
                ? <button type="button" className="farming-link" onClick={openKeyboard}><Keyboard className="farming-hint-icon" aria-hidden="true" />
                  <span className="farming-link__text">Open Keyboard Mapping</span><ArrowRight className="farming-link__arrow" aria-hidden="true" /></button>
                : <span className="farming-key-hint"><Keyboard className="farming-hint-icon" aria-hidden="true" />{EDIT_HINT}</span>}
            </div>
          </div>
        </section>
        {potions && <div className="farming-right-column">
          {sp && <section className="farming-panel farming-session-panel">
            <div className="farming-panel-header"><h2 className="farming-panel-heading"><Timer aria-hidden="true" />Session</h2></div>
            <div className="farming-panel-body">
              <div className="farming-setting-row">
                <div className="farming-setting-text"><FieldLabel text="Session duration" info={TIP.duration} />
                  <div className="farming-setting-description">How long a Smart Patrol run lasts.</div></div>
                <div className="farming-setting-control farming-setting-control--stack">
                  <Choice label="Session duration" value={draft.length} options={durationOptions(sp)} disabled={off} className="farming-select" onChange={chooseLength} />
                  {draft.length === CUSTOM_MINUTES && <span className="farming-minutes-row"><label className="farming-minutes">
                    <Input type="number" min={sp.minMinutes} max={sp.maxMinutes} step={1} disabled={off} aria-label="Session duration in minutes"
                      className="farming-number" value={draft.minutes} onChange={(e) => draft.setMinutes(e.target.value)} />
                    <span className="farming-minutes__unit">minutes</span>
                    <Button disabled={off} onClick={saveMinutes}><Save />Set</Button></label>
                    {minutesDirty && <span className="farming-unsaved" role="status">Unsaved</span>}</span>}
                  <ReplyNote r={draft.msg} className="farming-reply" />
                </div>
              </div>
              <PatrolAreaEntry map={d.values_for ?? null} label={<FieldLabel text="Patrol area" info={TIP.patrolArea} />} />
            </div>
          </section>}
          <section className="farming-panel farming-potions-panel">
            <div className="farming-panel-header"><h2 className="farming-panel-heading"><FlaskConical aria-hidden="true" />Potions</h2></div>
            <div className="farming-panel-body farming-potions">
              {sp && <div className="farming-potion-row farming-potion-row--hp">
                <Heart className="farming-hp-icon" aria-hidden="true" />
                <div className="farming-setting-text"><FieldLabel text={hp ? capLabel(hp) : "HP potions"} info={TIP.hp} /></div>
                {hp && <CapSwitch c={hp} off={off} onSet={setCap} />}
                <div className="farming-potion-row__details">
                  {sp.potion && potion && <span className="farming-potion-key"><span className="farming-help-text">HP potion key</span>
                    {hpKey ? <><span className="farming-keycap">{hpKey.key}</span><span className="farming-value">{hpKey.level}</span></>
                      : <span className="farming-value">{potion.text}</span>}</span>}
                  {sp.potion && <div className="farming-help-text">{hpSourceText(sp.potion)}</div>}
                  {hp && capDetail(hp, ready)}
                </div>
              </div>}
              <div className="farming-potion-row farming-potion-row--mp">
                <Droplet className="farming-mp-icon" aria-hidden="true" />
                <div className="farming-setting-text"><FieldLabel text="MP potions" info={p?.mp ? p.mp.tip : TIP.mp} /></div>
                {p?.mp?.toggle}
                <div className="farming-potion-row__details">
                  {p?.mp?.details}
                  {/* the Smart Patrol line only where the combat settings show no MP row (never the same fact twice) */}
                  {!p?.mp && sp && <div className="farming-setting-description">{sp.mp}</div>}
                </div>
              </div>
              {p && p.mp && p.mpOn && hp && !hp.on && <div className="farming-warning" role="status">
                <Info aria-hidden="true" /><span><strong>Note:</strong> MP potions currently require HP potions to be enabled.</span></div>}
            </div>
          </section>
        </div>}
      </div>
      <section className="farming-advanced">
        <button type="button" className="farming-advanced-trigger" aria-expanded={advanced} aria-controls={advId} onClick={() => setAdvanced((v) => !v)}>
          <Settings className="farming-advanced-trigger__icon" aria-hidden="true" />
          <span className="farming-advanced-trigger__text"><span className="farming-section-title">Advanced settings</span>
            <span className="farming-setting-description">Platform tolerance, recognition, ropes &amp; ladders, and other advanced options.</span></span>
          {farmDirty && <span className="farming-unsaved">Unsaved</span>}
          <ChevronDown className="farming-advanced-trigger__chevron" aria-hidden="true" />
        </button>
        <div id={advId} className="farming-advanced-body" hidden={!advanced}>
          {advancedCaps.length > 0 && <div className="farming-panel farming-advanced-group">
            <div className="farming-panel-header"><h3 className="farming-panel-heading farming-panel-heading--sub"><Compass aria-hidden="true" />Smart Patrol</h3></div>
            <div className="farming-panel-body">
              {advancedCaps.map((c) => { const Icon = CAP_ICONS[c.name]; return (
                <div key={c.name} className="farming-setting-row">
                  <div className="farming-setting-text farming-setting-text--icon">{Icon && <Icon className="farming-cap-icon" aria-hidden="true" />}
                    <FieldLabel text={capLabel(c)} info={TIP.caps[c.name] ?? capLabel(c)} />{capDetail(c, ready)}</div>
                  <div className="farming-setting-control"><CapSwitch c={c} off={off} onSet={setCap} /></div>
                </div>); })}
            </div>
          </div>}
          <div className="farming-panel farming-advanced-group">
            <div className="farming-panel-header"><h3 className="farming-panel-heading farming-panel-heading--sub"><Crosshair aria-hidden="true" />Basic attack</h3></div>
            <div className="farming-panel-body"><CombatForm d={d} release={release} cs={cs} draft={farm} dirty={farmDirty} /></div>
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
    {cs ? <CombatSkillSection cs={cs} running={sp ? sp.running : true} mpPotion={sp ? sp.potion : null} mpRaw={d.combat_skill?.mp_potion} layout={place} /> : place(null)}
  </>);
}

/* M1: the page's frame - its own design-system scope, the owner's values and its title (the shell draws no title for
   Farming, App.tsx; the freshness pill and the Emergency stop stay in the shell's header). Also around the "data not
   available" note (screens/index.tsx), so the page never shows without its title. */
export function FarmingFrame({ children }: { children: ReactNode }) {
  return (
    <DsScope className="farming-scope km-editor">
      <div className="farming-page" data-cat="farm-panel">
        <header className="farming-page-header">
          <Swords className="farming-page-header__icon" aria-hidden="true" />
          <div className="farming-page-header__text"><h1 className="farming-page-title">Farming</h1>
            <p className="farming-page-subtitle">Configure your farming session.</p></div>
        </header>
        {children}
      </div>
    </DsScope>
  );
}

export function FarmingScreen({ d, release, openKeyboard }: { d: any; release?: boolean; openKeyboard?: () => void }) {
  const sp = normalizeSmartPatrol(d.smart_patrol);
  const cs = normalizeCombatSkill(d.combat_skill);
  return (
    <FarmingFrame>
      {sp ? <SpReadiness s={sp}>{(ready) => <FarmingBody d={d} release={release} sp={sp} cs={cs} ready={ready} openKeyboard={openKeyboard} />}</SpReadiness>
        : <FarmingBody d={d} release={release} sp={null} cs={cs} ready={null} openKeyboard={openKeyboard} />}
    </FarmingFrame>
  );
}
