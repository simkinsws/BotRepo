/* F-13 completion: the Farming page's Smart Patrol settings (msbot/ui/page_data.py PageData.smart_patrol). Pure, so
   it is unit-tested. A payload that cannot be understood is dropped (null): the section is then not shown, never
   guessed. MP potions are never settable here (not authorized - an outstanding V1 requirement). */

export interface SpCapability { name: string; label: string; on: boolean; approved: boolean }
export interface SpPotion { key: string; pct: number; attackKey: string; source: string; map: string; label: string }
export interface SpSettings {
  minutes: number; minMinutes: number; maxMinutes: number; capabilities: SpCapability[]; potion: SpPotion | null;
  potionKeys: string[]; mapRefusal: string | null; mp: string; running: boolean;
}

type Obj = Record<string, unknown>;
const isObj = (x: unknown): x is Obj => typeof x === "object" && x !== null && !Array.isArray(x);
const isNum = (x: unknown): x is number => typeof x === "number" && Number.isFinite(x);
const str = (x: unknown, d = "") => (typeof x === "string" ? x : d);
export const SP_NAMES = ["sp_combat", "sp_hp_potions", "sp_native", "sp_stand_jump_grab", "sp_located_walk"];
export const MP_TEXT = "MP potions: not authorized (outstanding V1 requirement)";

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
    potion = { key: p.key, pct: p.pct, attackKey: str(p.attack_key), source: str(p.source), map: p.map, label: str(p.label, p.map) };
  }
  const lo = isNum(raw.min_minutes) ? raw.min_minutes : 1, hi = isNum(raw.max_minutes) ? raw.max_minutes : 40;
  return {
    minutes: raw.minutes, minMinutes: lo, maxMinutes: hi, capabilities, potion,
    potionKeys: Array.isArray(raw.potion_keys) ? raw.potion_keys.filter((k): k is string => typeof k === "string") : [],
    mapRefusal: typeof raw.map_refusal === "string" && raw.map_refusal ? raw.map_refusal : null,
    mp: MP_TEXT,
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

/* The HP potion level the user typed (1-95 %, the bridge's own range); null = not acceptable. */
export function potionPct(v: string): number | null {
  if (!/^\s*\d+(\.\d+)?\s*$/.test(v)) return null;
  const n = Number(v);
  return n >= 1 && n <= 95 ? n : null;
}
