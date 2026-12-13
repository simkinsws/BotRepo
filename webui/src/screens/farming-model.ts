/* F-13 completion: the Farming page's Smart Patrol settings (msbot/ui/page_data.py PageData.smart_patrol). Pure, so
   it is unit-tested. A payload that cannot be understood is dropped (null): the section is then not shown, never
   guessed. MP potions are never settable in this section: their switch is the Combat section's (0.1.6 settings); the
   line here is the app's own text (app_config.mp_text: "not authorized ..." unless an app run may use them). */

export interface SpCapability { name: string; label: string; on: boolean; approved: boolean }
export interface SpPotion { key: string; pct: number; attackKey: string; source: string; map: string; label: string; mpPct: number | null }
export interface SpSettings {
  minutes: number; minMinutes: number; maxMinutes: number; presets: number[]; capabilities: SpCapability[]; potion: SpPotion | null;
  potionKeys: string[]; mapRefusal: string | null; mp: string; running: boolean;
}

type Obj = Record<string, unknown>;
const isObj = (x: unknown): x is Obj => typeof x === "object" && x !== null && !Array.isArray(x);
const isNum = (x: unknown): x is number => typeof x === "number" && Number.isFinite(x);
const str = (x: unknown, d = "") => (typeof x === "string" ? x : d);
export const SP_NAMES = ["sp_combat", "sp_hp_potions", "sp_native", "sp_stand_jump_grab", "sp_located_walk"];
/* the fallback when the app sends no MP potion text: off, in app_config.mp_text()'s customer wording (0.1.6 Farming UI) */
export const MP_TEXT = "MP potions: not enabled in this build";

export function normalizeSmartPatrol(raw: unknown): SpSettings | null {
  if (!isObj(raw) || !isNum(raw.minutes) || !Array.isArray(raw.capabilities)) return null;
  const capabilities: SpCapability[] = [];
  for (const c of raw.capabilities) {
    // only the five known settings: an unknown name could never be set (settings.set refuses it) - dropped
    if (!isObj(c) || typeof c.name !== "string" || !SP_NAMES.includes(c.name) || capabilities.some((x) => x.name === c.name)) continue;
    capabilities.push({ name: c.name, label: str(c.label, c.name), on: c.on === true, approved: c.approved === true });
  }
  let potion: SpPotion | null = null;
  const p = raw.potion;
  if (isObj(p) && typeof p.key === "string" && isNum(p.pct) && typeof p.map === "string" && p.map) {
    potion = { key: p.key, pct: p.pct, attackKey: str(p.attack_key), source: str(p.source), map: p.map, label: str(p.label, p.map),
      mpPct: isNum(p.mp_pct) ? p.mp_pct : null };
  }
  // 0.1.6 D-1: 1-300 whole minutes (app_config); the presets are the app's ONE list (app_config.PRESET_MINUTES) - only
  // whole numbers inside the range, each once; without a list: none (the Custom box still works)
  const lo = isNum(raw.min_minutes) ? raw.min_minutes : 1, hi = isNum(raw.max_minutes) ? raw.max_minutes : 300;
  const presets = Array.isArray(raw.presets)
    ? raw.presets.filter((m, i, a): m is number => isNum(m) && Number.isInteger(m) && m >= lo && m <= hi && a.indexOf(m) === i) : [];
  return {
    minutes: raw.minutes, minMinutes: lo, maxMinutes: hi, presets, capabilities, potion,
    potionKeys: Array.isArray(raw.potion_keys) ? raw.potion_keys.filter((k): k is string => typeof k === "string") : [],
    mapRefusal: typeof raw.map_refusal === "string" && raw.map_refusal ? raw.map_refusal : null,
    // the app's own text; anything else (missing, empty, not text) reads as not authorized - never as in use
    mp: typeof raw.mp_potions === "string" && raw.mp_potions.trim() ? `MP potions: ${raw.mp_potions}` : MP_TEXT,
    // fails closed: anything but an explicit false counts as running (every change is then refused anyway)
    running: raw.running !== false,
  };
}

/* One capability's line: on, off by the user's choice, or not approved for the app (the Start then names it off). */
export function capabilityText(c: SpCapability): string {
  if (!c.approved) return "off - not approved for this app";
  return c.on ? "on" : "off (your setting)";
}

/* W1 C.4: a switched-on, approved capability's REAL readiness (the app's readiness report, dash.readiness's "caps": "On
   - ready", "On - NOT READY: <the part it needs>", "On - not verified yet"), next to its switch; warn when it needs
   action. Without a readiness answer for the current situation, or when it is off, the plain line above: nothing is
   composed or guessed. `ready`: the capability rows by app_config name (the setting's name without "sp_"). */
export interface CapLine { text: string; warn: boolean }
export function capabilityLine(c: SpCapability, ready: Record<string, { status: string; reason: string }> | null): CapLine {
  const r = c.on && c.approved && ready ? ready[c.name.replace(/^sp_/, "")] : undefined;
  if (!r || !/^On(?: |$)/.test(r.reason)) return { text: capabilityText(c), warn: false };
  return { text: `on${r.reason.slice(2)}`, warn: r.status === "action_required" };
}

/* The minutes the user typed, as the setting accepts it (a whole number in [min, max]); null = not acceptable. */
export function minutesValue(v: string, s: Pick<SpSettings, "minMinutes" | "maxMinutes">): number | null {
  if (!/^\s*\d+\s*$/.test(v)) return null;
  const n = Number(v);
  return n >= s.minMinutes && n <= s.maxMinutes ? n : null;
}

/* 0.1.6 D-1: a session length as the app's Start confirmation says it (app_config.duration_text): "5 minutes",
   "1 minute", "2 h", "4 h 15 min". */
export function durationText(minutes: number): string {
  if (!Number.isInteger(minutes) || minutes < 0) return `${minutes} minutes`;
  if (minutes < 60) return `${minutes} minute${minutes === 1 ? "" : "s"}`;
  const h = Math.floor(minutes / 60), m = minutes % 60;
  return m ? `${h} h ${m} min` : `${h} h`;
}

/* The session length choice: the app's presets, then Custom (a whole number of minutes in the range, typed). The saved
   length is its preset when it is one, otherwise Custom (the default 5 minutes is a custom value). */
export const CUSTOM_MINUTES = "custom";
export function durationOptions(s: Pick<SpSettings, "presets">): [string, string][] {
  return [...s.presets.map((m): [string, string] => [String(m), durationText(m)]), [CUSTOM_MINUTES, "Custom"]];
}
export function durationChoice(minutes: number, s: Pick<SpSettings, "presets">): string {
  return s.presets.includes(minutes) ? String(minutes) : CUSTOM_MINUTES;
}

/* The HP potion level the user typed (1-95 %, the bridge's own range); null = not acceptable. */
export function potionPct(v: string): number | null {
  if (!/^\s*\d+(\.\d+)?\s*$/.test(v)) return null;
  const n = Number(v);
  return n >= 1 && n <= 95 ? n : null;
}

/* ------------------------------------------------------------------------------------------ combat skill (0.1.6 C1)
   The Farming page's "Combat skill" control (msbot/ui/page_data.py PageData.combat_skill -> msbot/combat_config.page).
   Configuration only: no key is pressed for the skill in this version. Every range keeps the source label the app sends
   ("about 290 px (estimate)"); a payload that cannot be understood is dropped (null: no control), never guessed. */
export interface CsRange { level: number | null; text: string; source: string; note: string }
export interface CsChoice { id: string; name: string; label: string; passive: { name: string; max: number } | null; ranges: CsRange[] }
export interface CombatSkill {
  skill: string | null; enabled: boolean; passiveLevel: number | null; note: string | null; profileNote: string | null;
  state: string; text: string; choices: CsChoice[]; basic: { value: number; source: string } | null;
  /* 0.1.6 settings: the one jump attack switch (on by default) and the MP potion switch; null when the app did not send
     them (then their switches are not shown and a save leaves the saved ones unchanged - never switched off unseen) */
  jumpAttacks: boolean | null; jumpText: string; mpPotions: boolean | null; mpText: string;
  /* 0.1.6 Farming UI: what an app run does with the combat skill now (combat_config.page "skill_use_text"), sent with
     or without a saved skill; "" when the app did not send it */
  skillUseText: string;
  /* 0.1.6 key scope P2: the character's saved MP potion level (combat_config.page "mp_potion_pct"; null = none saved:
     a run uses the Smart Patrol map's level, SpPotion.mpPct, the fallback); mpLevelSent: the app sent the field (else
     no level control, and a save never carries it - the saved level is left unchanged) */
  mpLevel: number | null; mpLevelSent: boolean;
}
export const NO_SKILL = "none";                       // the select's value for "no combat skill" (Radix: never "")
export const LEVEL_UNSET = "unset";
const isLevel = (x: unknown): x is number => isNum(x) && Number.isInteger(x) && x >= 0;

function normalizeRange(r: unknown): CsRange | null {
  if (!isObj(r) || typeof r.text !== "string" || !r.text || typeof r.source !== "string") return null;
  if (r.level !== null && !isLevel(r.level)) return null;
  return { level: r.level, text: r.text, source: r.source, note: str(r.note) };
}

export function normalizeCombatSkill(raw: unknown): CombatSkill | null {
  if (!isObj(raw) || typeof raw.enabled !== "boolean" || !Array.isArray(raw.choices) || !isObj(raw.status)) return null;
  if (raw.skill !== null && typeof raw.skill !== "string") return null;
  if (raw.passive_level !== null && !isLevel(raw.passive_level)) return null;
  const choices: CsChoice[] = [];
  for (const c of raw.choices) {
    if (!isObj(c) || typeof c.id !== "string" || !c.id || c.id === NO_SKILL || typeof c.label !== "string" || !Array.isArray(c.ranges)) continue;
    if (choices.some((x) => x.id === c.id)) continue;
    const p = c.passive;
    const passive = isObj(p) && typeof p.name === "string" && isLevel(p.max) ? { name: p.name, max: p.max } : null;
    if (p != null && passive == null) continue;                     // a passive that cannot be read: no level selector guessed
    const ranges = c.ranges.map(normalizeRange).filter((r): r is CsRange => r != null);
    choices.push({ id: c.id, name: str(c.name, c.id), label: c.label, passive, ranges });
  }
  const b = raw.basic;
  const jumpAttacks = typeof raw.jump_attacks === "boolean" ? raw.jump_attacks : null;
  const mpLook = isObj(raw.mp_potion) ? str(raw.mp_potion.text) : "";
  return {
    skill: raw.skill, enabled: raw.enabled, passiveLevel: raw.passive_level,
    note: typeof raw.note === "string" && raw.note ? raw.note : null,
    profileNote: typeof raw.profile_note === "string" && raw.profile_note ? raw.profile_note : null,
    state: str(raw.status.state, "off"), text: str(raw.status.text), choices,
    basic: isObj(b) && isNum(b.value) && typeof b.source === "string" ? { value: b.value, source: b.source } : null,
    jumpAttacks, jumpText: jumpAttacks !== null ? str(raw.jump_text) : "",
    mpPotions: typeof raw.mp_potions === "boolean" ? raw.mp_potions : null,
    mpText: mpLook || str(raw.mp_use_text),
    skillUseText: str(raw.skill_use_text),
    mpLevel: isNum(raw.mp_potion_pct) && Number.isInteger(raw.mp_potion_pct) && raw.mp_potion_pct >= MP_LEVEL_MIN
      && raw.mp_potion_pct <= MP_LEVEL_MAX ? raw.mp_potion_pct : null,
    mpLevelSent: "mp_potion_pct" in raw,
  };
}

/* 0.1.6 key scope P2: the MP potion level the user typed, for combat.save. ok: false = not acceptable (a refusal on the
   page, nothing sent); value null = not sent (the app did not send the field, or none is saved and the box is left
   empty: the saved state - the map's level - stays). A saved level cannot be cleared (combat.json keeps it; the app's
   rule): an empty box then is not acceptable. The range is the app's own (combat_config.mp_pct_ok, FarmConfig.validate);
   round 4 N-i: whole numbers only, like Keyboard Mapping's HP level (combat_config.mp_pct_ok refuses any other). */
export const MP_LEVEL_MIN = 1, MP_LEVEL_MAX = 95;
export const MP_LEVEL_REFUSED = `Enter an MP potion level from ${MP_LEVEL_MIN} to ${MP_LEVEL_MAX} %, a whole number.`;
export function mpLevelArg(cs: CombatSkill, text: string): { ok: true; value: number | null } | { ok: false } {
  if (!cs.mpLevelSent) return { ok: true, value: null };
  if (!text.trim()) return cs.mpLevel == null ? { ok: true, value: null } : { ok: false };
  const n = /^\s*\d+\s*$/.test(text) ? potionPct(text) : null;
  return n == null ? { ok: false } : { ok: true, value: n };
}
/* the box's text of the saved level ("" when none is saved) */
export const mpLevelBox = (cs: CombatSkill) => (cs.mpLevel == null ? "" : String(cs.mpLevel));

/* 0.1.6 key scope P2: which MP potion level applies, said as the run's note says it (assembly.combat_extras: "your
   character's level" / "this map's level, none saved for your character"); a description of the SAVED setting, never a
   claim that MP potions are used (their switch and its state say that). */
export function mpLevelSourceText(cs: CombatSkill, potion: SpPotion | null): string {
  if (cs.mpLevel != null) return "Your character's level, the same on every map.";
  const map = potion && potion.mpPct != null ? `This map's level (${potion.mpPct} %)` : "This map's level";
  return `${map}: none saved for your character.${potion && potion.mpPct != null ? "" : " The map's settings are not available."}`;
}

/* 0.1.6 settings: the jump attack kinds (msbot/smart_patrol/jump_attack.KINDS), all sent when the one switch is on
   (internal: the page shows no kind). */
export const JUMP_KIND_IDS = ["in_place", "advance", "retreat"];

/* The ONE combat.save request of the Combat section: the skill, on / off and the passive level as before, plus the jump
   attack switch (on: every kind; off: []) and the MP potion switch - each only when the app sent its saved value - and
   (0.1.6 key scope P2) the MP potion level, mpLevelArg's value, only when there is one (never a guessed level). */
export function combatSaveArgs(cs: CombatSkill, skill: string, on: boolean, level: number | null, jump: boolean, mp: boolean,
  mpLevel: number | null = null): Record<string, unknown> {
  const none = skill === NO_SKILL;
  const choice = cs.choices.find((c) => c.id === skill) ?? null;
  const args: Record<string, unknown> = { skill: none ? null : skill, enabled: !none && on, passive_level: choice?.passive ? level : null };
  if (cs.jumpAttacks !== null) args.jump_attack = jump ? [...JUMP_KIND_IDS] : [];
  if (cs.mpPotions !== null) args.mp_potions = mp;
  if (cs.mpLevelSent && mpLevel != null) args.mp_potion_pct = mpLevel;
  return args;
}

/* 0.1.6 key scope P1 (display only): where the HP potion key and level shown on the page come from, by the source the
   app sends (page_data.smart_patrol "source"). The character's keys (Keyboard Mapping's keys file, "character keys") are
   used on every map: no map is named. Before the first save in Keyboard Mapping ("map settings") they are that map's
   saved keys until saved there. Any other source (an earlier version's set-up) keeps the former line. */
export const HP_FROM_CHARACTER = "Your character's key and level, used on every map. Set in Keyboard Mapping.";
export function hpSourceText(p: SpPotion): string {
  if (p.source === "character keys") return HP_FROM_CHARACTER;
  if (p.source === "map settings") return `From the settings of ${p.label} until you save your keys in Keyboard Mapping.`;
  return `For ${p.label} (${p.source}).`;
}

/* The MP potion level row of an app that sends no character level (CombatSkill.mpLevelSent false): the map's saved MP
   potion level, or why it is not shown. 0.1.6 key scope P2: otherwise the page shows the level control. */
export function mpLevelText(potion: SpPotion | null): string {
  return potion && potion.mpPct != null ? `below ${potion.mpPct} % MP` : "not shown (the map's settings are not available)";
}

/* The select's options: "None", then each skill the app offers ("Lucky Seven - key A"). */
export function skillOptions(cs: CombatSkill): [string, string][] {
  return [[NO_SKILL, "None"], ...cs.choices.map((c) => [c.id, c.label] as [string, string])];
}

/* The passive level selector's options: "Not set", then 0..max. */
export function levelOptions(c: CsChoice): [string, string][] {
  if (!c.passive) return [];
  return [[LEVEL_UNSET, "Not set"], ...Array.from({ length: c.passive.max + 1 }, (_, n) => [String(n), String(n)] as [string, string])];
}

/* The range shown for a choice at a level, exactly as the app labelled it; null when the app sent none. */
export function rangeFor(c: CsChoice | null, level: number | null): CsRange | null {
  if (!c) return null;
  return c.ranges.find((r) => r.level === (c.passive ? level : null)) ?? null;
}

/* Never a claim that the bot attacks: it may not press keys at all in this copy, or combat may be off. */
export const ATTACK_KEY_TEXT = "When the bot attacks, it uses your Attack key.";

/* The line under the control, for the SAVED setting: the app's own text (it never says the skill is pressed). */
export interface SkillLine { text: string; warn: boolean }
export function skillLine(cs: CombatSkill): SkillLine {
  if (cs.note) return { text: cs.note, warn: true };
  if (!cs.skill) {
    return { text: cs.choices.length ? `No combat skill chosen. ${ATTACK_KEY_TEXT}`
      : "No combat skill the bot knows is on a key. Put one on a key in Keyboard Mapping to choose it here.", warn: false };
  }
  if (!cs.enabled) return { text: `The combat skill is switched off. ${ATTACK_KEY_TEXT}`, warn: false };
  return { text: cs.text, warn: cs.state !== "ok" };
}

/* INV-79 (owner decision): in customer builds the basic attack's range is automatic (the bot's built-in value). */
export const RANGE_AUTOMATIC = "Range: automatic";
/* round 4 m7: the unit in words, not "px" (text only; the Settings page's row below is another workstream's) */
export function basicRangeNote(cs: CombatSkill | null): string {
  return cs?.basic ? `The basic attack is used on monsters within ${cs.basic.value} pixels.`
    : "The basic attack uses the bot's built-in range.";
}
/* The same on the Settings page (one row): the basic attack's range as the app sends it (settings "basic_range_px"). */
export function automaticRangeText(px: unknown): string {
  return isNum(px) && px > 0 ? `${RANGE_AUTOMATIC} (basic attack ${px} px)` : `${RANGE_AUTOMATIC} (the bot's built-in range)`;
}

/* combat.save's answer (its detail is the outcome as JSON, msbot/ui/combat_commands.py) in the page's words; ReplyNote
   adds "Not done: " to a refusal. Saved only on the app's "verified" (the file read back), never on a delay. */
export function saveReplyText(ok: boolean, detail: string): string {
  let o: Record<string, unknown> | null = null;
  try { const x = JSON.parse(detail); o = isObj(x) ? x : null; } catch { o = null; }
  if (!o) return detail;
  const why = str(o.reason);
  if (ok && o.outcome === "verified") return "Saved";
  if (o.outcome === "unverified") return `the save could not be confirmed - ${why}`;
  return why || detail;
}
