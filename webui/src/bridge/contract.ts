/* Checks of the payloads Python pushes on the v1 channels (pure; unit-tested). A payload that cannot be understood is
   dropped (null), never guessed into something the user could act on. */
import type { AppInfo, AppMap, AppMapKind, AppPhase, ButtonRole, MapFact, Notify, NotifyLevel, Prompt, PromptButton, PromptClosed, PromptId, PromptKind } from "./types";

type Obj = Record<string, unknown>;
const isObj = (x: unknown): x is Obj => typeof x === "object" && x !== null && !Array.isArray(x);
const str = (x: unknown, d = "") => (typeof x === "string" ? x : d);
const isId = (x: unknown): x is PromptId => (typeof x === "string" && x.length > 0) || (typeof x === "number" && Number.isFinite(x));

const KINDS: PromptKind[] = ["info", "warning", "error", "confirm", "choice", "text"];
const ROLES: ButtonRole[] = ["primary", "secondary", "destructive", "cancel"];
const LEVELS: NotifyLevel[] = ["info", "success", "warning", "error"];
const PHASES: AppPhase[] = ["account", "choose_map", "main"];
export const INPUT_MAX_LEN = 10000;

/** channel "prompt". An unknown kind shows as "info"; an unknown role as "secondary" (never primary or destructive). */
export function normalizePrompt(raw: unknown): Prompt | null {
  if (!isObj(raw) || !isId(raw.id)) return null;
  const kind = KINDS.includes(raw.kind as PromptKind) ? (raw.kind as PromptKind) : "info";
  const buttons: PromptButton[] = [];
  for (const b of Array.isArray(raw.buttons) ? raw.buttons : []) {
    if (!isObj(b) || typeof b.key !== "string" || !b.key || buttons.some((x) => x.key === b.key)) continue;
    buttons.push({ key: b.key, label: str(b.label, b.key), role: ROLES.includes(b.role as ButtonRole) ? (b.role as ButtonRole) : "secondary" });
  }
  let input: Prompt["input"] = null;
  if (isObj(raw.input)) {
    const m = typeof raw.input.max_len === "number" && raw.input.max_len > 0 ? Math.min(Math.floor(raw.input.max_len), INPUT_MAX_LEN) : 200;
    input = { label: str(raw.input.label), value: str(raw.input.value).slice(0, m), max_len: m };
  }
  const t = raw.timeout_s;
  return {
    id: raw.id, kind, title: str(raw.title), text: str(raw.text), buttons,
    default_key: typeof raw.default_key === "string" ? raw.default_key : null, input,
    timeout_s: typeof t === "number" && Number.isFinite(t) && t > 0 ? t : null,
  };
}

/** channel "prompt_closed" */
export function normalizePromptClosed(raw: unknown): PromptClosed | null {
  if (!isObj(raw) || !isId(raw.id)) return null;
  return { id: raw.id, state: str(raw.state) };
}

/** channel "notify" */
export function normalizeNotify(raw: unknown): Notify | null {
  if (!isObj(raw)) return null;
  const n = { level: LEVELS.includes(raw.level as NotifyLevel) ? (raw.level as NotifyLevel) : "info", title: str(raw.title), text: str(raw.text) };
  return n.title || n.text ? n : null;
}

const KINDS_MAP: AppMapKind[] = ["pack", "catalog", "unknown"];
const optStr = (x: unknown) => (typeof x === "string" && x ? x : null);

/** 0.1.3: a catalog map's facts, each in words. A fact without a key or text is dropped; ok only when explicitly true
    (never shown as available by a guess). */
function normalizeFacts(raw: unknown): MapFact[] {
  const out: MapFact[] = [];
  for (const f of Array.isArray(raw) ? raw : []) {
    if (!isObj(f) || typeof f.key !== "string" || !f.key || typeof f.text !== "string" || !f.text) continue;
    if (out.some((x) => x.key === f.key)) continue;
    out.push({ key: f.key, ok: f.ok === true, text: f.text });
  }
  return out;
}

/** channel "app". phase: "account" | "choose_map" | "main" (anything else: dropped). current_map: a map id; an object
    with an id is reduced to that id. A map's kind defaults to "pack" (the setups' chooser). */
export function normalizeApp(raw: unknown): AppInfo | null {
  if (!isObj(raw) || !PHASES.includes(raw.phase as AppPhase)) return null;
  const maps: AppMap[] = [];
  for (const m of Array.isArray(raw.maps) ? raw.maps : []) {
    if (!isObj(m) || typeof m.id !== "string" || !m.id || maps.some((x) => x.id === m.id)) continue;
    maps.push({ id: m.id, name: str(m.name, m.id), region: str(m.region), draft: m.draft === true,
                picture: typeof m.picture === "string" && m.picture.startsWith("data:image/") ? m.picture : null,
                detected: m.detected === true,
                kind: KINDS_MAP.includes(m.kind as AppMapKind) ? (m.kind as AppMapKind) : "pack",
                facts: normalizeFacts(m.facts), note: optStr(m.note) });
  }
  const cm = raw.current_map;
  const current = typeof cm === "string" && cm ? cm : isObj(cm) && typeof cm.id === "string" && cm.id ? cm.id : null;
  // release fails closed (F-13 review minor 2): only an explicit false (development / lab) is not the customer build
  const release = raw.release !== false;
  const customerPresentation = typeof raw.customerPresentation === "boolean" ? raw.customerPresentation : release;
  return { phase: raw.phase as AppPhase, title: str(raw.title), version: str(raw.version), lab: raw.lab === true,
           release, customerPresentation, maps, current_map: current, note: optStr(raw.note),
           summary: optStr(raw.summary), no_game: raw.no_game === true };
}
