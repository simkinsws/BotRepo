/* Test helper (not a test): the onboarding state as msbot/ui/onboarding_commands.py build_state() pushes it, built
   from a readiness report (msbot/readiness.py item shape). Used by tests/onboarding.test.ts and the render cases. */
import { STEP_IDS, STEP_TITLES, type StepId } from "../../src/screens/onboarding/model.ts";

export interface RawItem { id: string; label: string; level: string; status: string; reason: string; evidence: string; fix: string | null; scope?: string }

export const item = (id: string, label: string, level: string, status: string, fix: string | null, reason = ""): RawItem =>
  ({ id, label, level, status, reason, evidence: "checked", fix });

/** A new user's report: no head, no feet, no name tag; the rest ready. */
export function report(over: Record<string, Partial<RawItem>> = {}): RawItem[] {
  const base = [
    item("connection", "Game connection", "mandatory", "ready", "connection"),
    item("map", "Map", "mandatory", "ready", "map"),
    item("minimap", "Minimap", "mandatory", "ready", "map"),
    item("character_head", "Character head", "mandatory", "action_required", "appearance", "No head template - calibrate your character's head"),
    item("character_feet", "Character feet", "mandatory", "action_required", "feet", "Feet offset not set"),
    item("character_name", "Name tag", "recommended", "action_required", "name", "No name tag (recommended)"),
    item("hp_bar", "HP bar", "mandatory", "ready", "bars"),
    item("mp_bar", "MP bar", "mandatory", "ready", "bars"),
    item("keys", "Keys", "mandatory", "ready", "keys"),
    item("monster_data", "Monster pictures", "optional", "not_verified", null),
  ];
  return base.map((i) => ({ ...i, ...(over[i.id] ?? {}) }));
}

const ITEMS: Record<StepId, string[]> = {
  welcome: [], connection: ["connection"], map: ["map", "minimap"], appearance: ["character_head"], feet: ["character_feet"],
  name: ["character_name"], bars: ["hp_bar", "mp_bar"], keys: ["keys"], final: [],
};
const PRE = ["welcome", "connection", "map"];

/** build_state's payload (the step states derived as steps_of does, simplified: failing / done / recommended / todo). */
export function state(o: {
  phase?: "main" | "pre_main"; items?: RawItem[]; done?: StepId[]; completed?: boolean; start?: StepId; startNote?: string | null;
  autoOpen?: boolean; request?: unknown; scope?: string; error?: string | null;
} = {}): Record<string, unknown> {
  const items = o.items ?? report();
  const done = o.done ?? [];
  const by = Object.fromEntries(items.map((i) => [i.id, i]));
  const steps = STEP_IDS.map((id) => {
    const its = ITEMS[id].map((x) => by[x]).filter(Boolean);
    const failing = its.some((i) => i.level === "mandatory" && i.status === "action_required");
    const advised = its.some((i) => i.level === "recommended" && i.status === "action_required");
    const valid = its.length > 0 && its.every((i) => i.status === "ready");
    const st = failing ? "failing" : valid ? "done" : advised ? (done.includes(id) ? "skipped" : "recommended") : done.includes(id) ? "done" : "todo";
    const level = id === "welcome" || id === "final" ? null : id === "name" ? "recommended" : "required";
    return { id, title: STEP_TITLES[id], level, needs_main: !PRE.includes(id), items: its.map((i) => i.id), state: st };
  });
  const phase = o.phase ?? "main";
  const scope = o.scope ?? (phase === "main" ? "full" : "profile");
  const still = items.filter((i) => i.level === "mandatory" && i.status !== "ready");
  const canFinish = scope === "full" && !o.error && still.length === 0;
  return {
    phase, steps, done, completed: !!o.completed, redo: [], start: o.start ?? "appearance", start_note: o.startNote ?? null,
    auto_open: o.autoOpen ?? true, can_finish: canFinish, finish_blocking: scope === "full" ? still.map((i) => i.id) : [],
    finish_note: scope === "full" ? null : "The final check needs your map open and the game connected.",
    report: { items, start_ok: null, blocking: [], scope }, seq: 7,
    client: { client: "cosmic", source: "automatic", choice: "auto", size: [800, 600], variant: "cosmic", label: "Cosmic" },
    error: o.error ?? null, request: o.request ?? null,
  };
}

/** Everything ready (a valid, completed setup). */
export const ready = () => report({ character_head: { status: "ready" }, character_feet: { status: "ready" }, character_name: { status: "ready" } });
