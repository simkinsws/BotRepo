/* The onboarding wizard's page-side model (release 0.1.3, package W2): the state Python pushes on the channel
   "onboarding" (msbot/ui/onboarding_commands.py), the first-run rule as the page applies it, the step navigation, the
   annotated examples (webui/public/onboarding, package W1), the head box rules and the readers of the calibration
   results the character steps show. Pure (no React, no bridge): unit-tested in webui/tests/onboarding.test.ts.

   Every decision stays in Python: readiness (msbot/readiness.py) says what is ready, the calibration flow checks every
   selection, onboarding.complete records completion only when every mandatory item is ready. The page only shows the
   state, moves between steps and sends the existing commands. */

export type StepId = "welcome" | "connection" | "map" | "appearance" | "feet" | "name" | "bars" | "keys" | "final";
/** readiness.STEPS, in wizard order */
export const STEP_IDS: StepId[] = ["welcome", "connection", "map", "appearance", "feet", "name", "bars", "keys", "final"];
/** the steps that also work while the map chooser shows (onboarding_commands.PRE_STEPS) */
export const PRE_STEPS: StepId[] = ["welcome", "connection", "map"];
/** readiness.STEP_TITLES (the page's copy for a payload without titles) */
export const STEP_TITLES: Record<StepId, string> = {
  welcome: "Welcome", connection: "Game connection", map: "Map", appearance: "Character head", feet: "Character feet",
  name: "Name tag", bars: "HP and MP bars", keys: "Keys", final: "Final check",
};
export const isStepId = (x: unknown): x is StepId => typeof x === "string" && (STEP_IDS as string[]).includes(x);

export type StepState = "failing" | "done" | "recommended" | "skipped" | "todo";
export type Level = "mandatory" | "recommended" | "optional";
export type ItemStatus = "ready" | "action_required" | "unavailable" | "not_verified";
export type Phase = "main" | "pre_main";

export interface Item {
  id: string; label: string; level: Level; status: ItemStatus; reason: string; evidence: string; fix: StepId | null;
  /** "profile": judged on the saved profile only (outside the open map) */
  scope: string | null;
}
export interface Step {
  id: StepId; title: string; level: "required" | "recommended" | null; needsMain: boolean; items: string[]; state: StepState;
}
export interface ClientInfo { client: string | null; source: string | null; choice: string | null; size: [number, number] | null; label: string }
export interface OpenRequest { id: number; step: StepId; note: string | null }
export interface ObState {
  seq: number; phase: Phase; steps: Step[]; done: StepId[]; completed: boolean; redo: StepId[]; start: StepId;
  startNote: string | null; autoOpen: boolean; canFinish: boolean; finishBlocking: string[]; finishNote: string | null;
  items: Item[]; reportScope: string | null; client: ClientInfo | null; error: string | null; request: OpenRequest | null;
}

type Obj = Record<string, unknown>;
const isObj = (x: unknown): x is Obj => typeof x === "object" && x !== null && !Array.isArray(x);
const isNum = (x: unknown): x is number => typeof x === "number" && Number.isFinite(x);
const str = (x: unknown, d = ""): string => (typeof x === "string" ? x : d);
const strOrNull = (x: unknown): string | null => (typeof x === "string" && x ? x : null);
const LEVELS: Level[] = ["mandatory", "recommended", "optional"];
const STATUSES: ItemStatus[] = ["ready", "action_required", "unavailable", "not_verified"];
const STATES: StepState[] = ["failing", "done", "recommended", "skipped", "todo"];
const stepIds = (x: unknown): StepId[] => (Array.isArray(x) ? x.filter(isStepId) : []);

function item(x: unknown): Item | null {
  if (!isObj(x) || typeof x.id !== "string" || !x.id) return null;
  // fails closed: an unknown level counts as mandatory, an unknown status as not ready
  const level = LEVELS.includes(x.level as Level) ? (x.level as Level) : "mandatory";
  const status = STATUSES.includes(x.status as ItemStatus) ? (x.status as ItemStatus) : "action_required";
  return { id: x.id, label: str(x.label, x.id), level, status, reason: str(x.reason), evidence: str(x.evidence),
    fix: isStepId(x.fix) ? x.fix : null, scope: strOrNull(x.scope) };
}

function step(x: unknown): Step | null {
  if (!isObj(x) || !isStepId(x.id)) return null;
  const level = x.level === "required" || x.level === "recommended" ? x.level : null;
  return { id: x.id, title: str(x.title, STEP_TITLES[x.id]), level, needsMain: x.needs_main === true,
    items: Array.isArray(x.items) ? x.items.filter((i): i is string => typeof i === "string") : [],
    state: STATES.includes(x.state as StepState) ? (x.state as StepState) : "todo" };
}

/** The pushed state as the page uses it, or null when it cannot be understood (the wizard then shows the error). The
    nine steps must all be there, in order. Finish is possible only on an explicit can_finish true. */
export function normalize(raw: unknown): ObState | null {
  if (!isObj(raw) || !Array.isArray(raw.steps)) return null;
  const steps = raw.steps.map(step);
  if (steps.length !== STEP_IDS.length || steps.some((s, i) => s === null || s.id !== STEP_IDS[i])) return null;
  const report = isObj(raw.report) ? raw.report : {};
  const items = Array.isArray(report.items) ? report.items.map(item).filter((i): i is Item => i !== null) : [];
  const c = raw.client;
  const client: ClientInfo | null = isObj(c) ? {
    client: strOrNull(c.client), source: strOrNull(c.source), choice: strOrNull(c.choice),
    size: Array.isArray(c.size) && c.size.length === 2 && c.size.every(isNum) ? [c.size[0] as number, c.size[1] as number] : null,
    label: str(c.label, "Not identified yet"),
  } : null;
  const r = raw.request;
  const request = isObj(r) && isNum(r.id) && isStepId(r.step) ? { id: r.id, step: r.step, note: strOrNull(r.note) } : null;
  return {
    seq: isNum(raw.seq) ? raw.seq : 0, phase: raw.phase === "main" ? "main" : "pre_main", steps: steps as Step[],
    done: stepIds(raw.done), completed: raw.completed === true, redo: stepIds(raw.redo),
    start: isStepId(raw.start) ? raw.start : "welcome", startNote: strOrNull(raw.start_note), autoOpen: raw.auto_open === true,
    canFinish: raw.can_finish === true && raw.phase === "main",
    finishBlocking: Array.isArray(raw.finish_blocking) ? raw.finish_blocking.filter((i): i is string => typeof i === "string") : [],
    finishNote: strOrNull(raw.finish_note), items, reportScope: strOrNull(report.scope), client,
    error: strOrNull(raw.error), request,
  };
}

// ------------------------------------------------------------------------------------------------ the first-run rule
/** The app's phase (channel "app"): the wizard never shows while the account screens do (no session allowed yet). */
export type AppPhase = "account" | "choose_map" | "main" | null | undefined;
export const sessionAllowed = (phase: AppPhase): boolean => phase === "choose_map" || phase === "main";

/** Open by itself (the first-run rule): the account allows a session, Python's rule says so (a mandatory setup item is
    action_required, or completion is not recorded for a profile that is not valid; never for a valid setup), and the
    user has not closed it in this window. */
export function shouldAutoOpen(s: ObState | null, phase: AppPhase, dismissed: boolean): boolean {
  return !!s && !dismissed && sessionAllowed(phase) && s.autoOpen;
}

/** An "open at" request (Fix this, Settings' Open setup) the page has not handled yet. */
export const newRequest = (s: ObState | null, handled: number): OpenRequest | null =>
  s?.request && s.request.id > handled ? s.request : null;

// ------------------------------------------------------------------------------------------------ navigation
export interface Nav { open: boolean; step: StepId; note: string | null; dismissed: boolean }
export const CLOSED: Nav = { open: false, step: "welcome", note: null, dismissed: false };

const stepOf = (s: ObState | null, id: StepId): Step | undefined => s?.steps.find((x) => x.id === id);
export const NEEDS_MAP_NOTE = "This step needs your map open: choose your map in the Map step first.";

/** Whether a step can be shown now: the steps after Map need the open map (calibration grabs from the connected game). */
export function reachable(s: ObState | null, id: StepId): { ok: boolean; why: string | null } {
  if (!s) return { ok: id === "welcome", why: id === "welcome" ? null : "The setup state is not available yet." };
  const st = stepOf(s, id);
  if (s.phase !== "main" && (st?.needsMain ?? !PRE_STEPS.includes(id))) return { ok: false, why: NEEDS_MAP_NOTE };
  return { ok: true, why: null };
}

/** Where a wanted step can be opened in this phase: itself, or the Map step with the reason. */
export function landing(s: ObState | null, want: StepId): { step: StepId; note: string | null } {
  const r = reachable(s, want);
  if (r.ok) return { step: want, note: null };
  return s ? { step: "map", note: `${STEP_TITLES[want]}: ${NEEDS_MAP_NOTE}` } : { step: "welcome", note: r.why };
}

export const indexOf = (id: StepId) => STEP_IDS.indexOf(id);
export const nextOf = (id: StepId): StepId | null => STEP_IDS[indexOf(id) + 1] ?? null;
export const prevOf = (id: StepId): StepId | null => (indexOf(id) > 0 ? STEP_IDS[indexOf(id) - 1] : null);

export type NavAction =
  | { type: "open"; step?: StepId; note?: string | null }       // auto-open, a request, Open setup
  | { type: "go"; step: StepId }                                // the step list, Fix this
  | { type: "next" } | { type: "back" } | { type: "close" };

/** The wizard's navigation (pure). "open" without a step starts where Python says (the first failing step, else the
    first one still to do). A step that cannot be shown in this phase lands on the Map step with the reason. Closing
    remembers that the user closed it, so the first-run rule does not open it again in this window. */
export function navigate(nav: Nav, a: NavAction, s: ObState | null): Nav {
  switch (a.type) {
    case "open": {
      const want = a.step ?? s?.start ?? "welcome";
      const l = landing(s, want);
      const note = a.note ?? (a.step === undefined ? s?.startNote ?? null : null) ?? l.note;
      return { ...nav, open: true, step: l.step, note };
    }
    case "go": {
      const l = landing(s, a.step);
      return { ...nav, step: l.step, note: l.note };
    }
    case "next": {
      const n = nextOf(nav.step);
      return n && reachable(s, n).ok ? { ...nav, step: n, note: null } : nav;
    }
    case "back": {
      const p = prevOf(nav.step);
      return p ? { ...nav, step: p, note: null } : nav;
    }
    case "close":
      return { ...nav, open: false, note: null, dismissed: true };
  }
}

/** Why Next is not possible from this step now (null = it is). */
export function nextBlocked(s: ObState | null, id: StepId): string | null {
  const n = nextOf(id);
  if (!n) return "This is the last step.";
  const r = reachable(s, n);
  return r.ok ? null : "Choose your map and open the bot with it first.";
}

/** The items a step shows (its readiness items, in report order). */
export const itemsOf = (s: ObState | null, id: StepId): Item[] => {
  const st = stepOf(s, id);
  return st && s ? s.items.filter((i) => st.items.includes(i.id)) : [];
};

/** Finish: possible only when Python says every mandatory item is ready (can_finish); else the reason. */
export function finishBlocked(s: ObState | null): string | null {
  if (!s) return "The setup state is not available yet.";
  if (s.phase !== "main") return "Open your map first: the final check needs the open map and the game.";
  if (s.canFinish) return null;
  if (s.finishNote) return s.finishNote;
  const labels = s.finishBlocking.map((id) => s.items.find((i) => i.id === id)?.label ?? id);
  return labels.length ? `Not ready yet: ${labels.join(", ")}.` : "Not every required part is ready yet.";
}

/** What the user can do about an item: open the step that fixes it, or nothing the setup can change. */
export const fixOf = (i: Item): StepId | null => (i.status === "ready" ? null : i.fix);

export const STATUS_TEXT: Record<ItemStatus, string> = {
  ready: "Ready", action_required: "Action needed", unavailable: "Unavailable", not_verified: "Not checked yet",
};
export const STATE_TEXT: Record<StepState, string> = {
  done: "Done", failing: "Needs attention", recommended: "Not set yet", skipped: "Skipped", todo: "Not done yet",
};

// ------------------------------------------------------------------------------------------------ examples (W1)
export interface Example { id: string; ok: boolean; caption: string }
/** the page path of an example (Vite copies webui/public/onboarding to the build; GAME IMAGES, see ASSETS.md) */
export const exampleSrc = (id: string) => `./onboarding/${id}.png`;
export const EXAMPLES: Record<string, Example> = Object.fromEntries(([
  ["map_title_ok", true, "The minimap is open and its title is readable"],
  ["head_left_ok", true, "A small box (about 15 x 15) on the hair, above the eyes, facing left"],
  ["head_right_ok", true, "The same part of the head, facing right"],
  ["head_bad_eyes", false, "On the eyes: they blink, so the bot loses the head"],
  ["head_bad_whole_character", false, "The whole character: far too big (80 px at most)"],
  ["head_bad_wrong_facing", false, "A left-facing head saved as facing right: never found"],
  ["feet_ok", true, "Click where the feet touch the ground"],
  ["feet_bad_head", false, "At the head: the feet would be read far too high"],
  ["feet_bad_below", false, "Below the feet: monsters on your level look lower"],
  ["name_ok", true, "A box around YOUR name tag under the character"],
  ["name_bad_whole_character", false, "The whole character: only the eyes would be kept"],
  ["name_bad_below_tag", false, "Below the tag: there is no name text inside"],
  ["hp_ok", true, "Exactly over the red HP bar"],
  ["hp_bad_label_and_numbers", false, "With the HP label and the numbers"],
  ["hp_bad_mp_bar", false, "The MP bar chosen as the HP bar"],
  ["mp_ok", true, "Exactly over the blue MP bar"],
  ["mp_bad_label_and_numbers", false, "With the MP label and the numbers"],
  ["minimap_ok", true, "The whole map picture of the minimap"],
  ["minimap_bad_part", false, "Only part of the minimap"],
  ["marker_ok", true, "Click your yellow dot on the minimap"],
  ["marker_bad_map_art", false, "A spot of the map art, not your dot"],
] as [string, boolean, string][]).map(([id, ok, caption]) => [id, { id, ok, caption }]));

/** The examples each part shows (correct first). */
export const PART_EXAMPLES: Record<string, string[]> = {
  map: ["map_title_ok"],
  head: ["head_left_ok", "head_right_ok", "head_bad_eyes", "head_bad_whole_character", "head_bad_wrong_facing"],
  feet: ["feet_ok", "feet_bad_head", "feet_bad_below"],
  name: ["name_ok", "name_bad_whole_character", "name_bad_below_tag"],
  hp: ["hp_ok", "hp_bad_label_and_numbers", "hp_bad_mp_bar"],
  mp: ["mp_ok", "mp_bad_label_and_numbers"],
  minimap: ["minimap_ok", "minimap_bad_part"],
  marker: ["marker_ok", "marker_bad_map_art"],
};

// ------------------------------------------------------------------------------------------------ the head box
export type Rect = [number, number, number, number];
export type Pt = [number, number];
/** the recommended head box (calibration_flow TARGET_HOW): a recommendation, never a requirement */
export const HEAD_DEFAULT = 15;
/** the calibration flow's size rule for a head template (calibration_flow.apply: 4..80 px each way) */
export const HEAD_MIN = 4, HEAD_MAX = 80;
const clamp = (v: number, lo: number, hi: number) => Math.min(Math.max(v, lo), hi);

/** A box of w x h centred on (cx, cy), kept inside the W x H frame, with whole-pixel corners. */
export function boxAt(cx: number, cy: number, w: number, h: number, W: number, H: number): Rect {
  const bw = clamp(Math.round(w), HEAD_MIN, Math.min(HEAD_MAX, W)), bh = clamp(Math.round(h), HEAD_MIN, Math.min(HEAD_MAX, H));
  const x = clamp(Math.round(cx - bw / 2), 0, W - bw), y = clamp(Math.round(cy - bh / 2), 0, H - bh);
  return [x, y, x + bw, y + bh];
}
/** The starting head box: 15 x 15 near the middle of the picture (the game keeps the character near it). */
export const defaultHeadBox = (W: number, H: number): Rect => boxAt(W / 2, H / 2 - 20, HEAD_DEFAULT, HEAD_DEFAULT, W, H);
/** The box moved by (dx, dy), kept inside the frame. */
export const moveBox = (r: Rect, dx: number, dy: number, W: number, H: number): Rect =>
  boxAt((r[0] + r[2]) / 2 + dx, (r[1] + r[3]) / 2 + dy, r[2] - r[0], r[3] - r[1], W, H);
/** The box resized from its top-left corner to w x h (4..80, inside the frame). */
export function resizeBox(r: Rect, w: number, h: number, W: number, H: number): Rect {
  const bw = clamp(Math.round(w), HEAD_MIN, Math.min(HEAD_MAX, W - r[0])), bh = clamp(Math.round(h), HEAD_MIN, Math.min(HEAD_MAX, H - r[1]));
  return [r[0], r[1], r[0] + bw, r[1] + bh];
}
export const boxSize = (r: Rect): [number, number] => [r[2] - r[0], r[3] - r[1]];
export const boxText = (r: Rect) => {
  const [w, h] = boxSize(r);
  return `${w} x ${h} px${w === HEAD_DEFAULT && h === HEAD_DEFAULT ? " (recommended size)" : ""}`;
};

// ------------------------------------------------------------------------------------------------ calibration results
/* Contract of package W2 part 2a (msbot/calibration_flow.py, branch ms/013-calib-checks): the calibration screen's
   message carries "check" on a refused selection and "result" after 'Test on this frame'. */
export interface Player { facing: string; x: number; top: number; feetY: number; confidence: number; status: string }
export interface TestResult {
  status: string | null; player: Player | null; name: { x: number; y: number; dx: number | null } | null;
  hp: { percent: number | null; status: string } | null; mp: { percent: number | null; status: string } | null;
  frameSize: [number, number] | null;
}

function player(x: unknown): Player | null {
  if (!isObj(x) || !isNum(x.x) || !isNum(x.top) || !isNum(x.feet_y)) return null;
  return { facing: str(x.facing), x: x.x, top: x.top, feetY: x.feet_y, confidence: isNum(x.confidence) ? x.confidence : 0, status: str(x.status) };
}
function vital(x: unknown): TestResult["hp"] {
  return isObj(x) && typeof x.status === "string" ? { percent: isNum(x.percent) ? x.percent : null, status: x.status } : null;
}
const nameOf = (x: unknown): TestResult["name"] =>
  isObj(x) && isNum(x.x) && isNum(x.y) ? { x: x.x, y: x.y, dx: isNum(x.dx) ? x.dx : null } : null;

/** The Test result of a calibration message, or null (an older app without it, or not a Test message). */
export function readResult(msg: unknown): TestResult | null {
  if (!isObj(msg) || !isObj(msg.result)) return null;
  const r = msg.result;
  const fs = Array.isArray(r.frame_size) && r.frame_size.length === 2 && r.frame_size.every(isNum) ? [r.frame_size[0], r.frame_size[1]] as [number, number] : null;
  return { status: strOrNull(r.status), player: player(r.player), name: nameOf(r.name), hp: vital(r.hp), mp: vital(r.mp), frameSize: fs };
}

/** The message of 'Test on this picture' (its data, or its text "Capture: ..."): shown by the check, not as a note. */
export const isTestMessage = (msg: unknown): boolean => !!readResult(msg) || (isObj(msg) && /^Capture:/.test(str(msg.text)));

/** A refused selection's check (its kind and numbers), or null. */
export function readCheck(msg: unknown): { kind: string; [k: string]: unknown } | null {
  if (!isObj(msg) || !isObj(msg.check) || typeof msg.check.kind !== "string") return null;
  return msg.check as { kind: string };
}

/** The incorrect example that matches a refused selection (shown next to the message), or null. */
export function refusalExample(target: string | undefined, msg: unknown): string | null {
  const kind = readCheck(msg)?.kind;
  const text = isObj(msg) ? str(msg.text) : "";
  if (target === "char_left" || target === "char_right") {
    if (kind === "head_alike" || kind === "head_flat") return "head_bad_eyes";
    return /80x80|between 4x4/.test(text) ? "head_bad_whole_character" : "head_bad_eyes";
  }
  if (target === "char_name") return kind === "name_window" ? "name_bad_whole_character" : /no white name text/i.test(text) ? "name_bad_below_tag" : "name_bad_whole_character";
  if (target === "char_feet") return "feet_bad_head";
  if (target === "marker") return "marker_bad_map_art";
  return null;
}

export type Facing = "left" | "right";
export interface Verdict { ok: boolean; text: string }
export const LINE_TEXT = "The line must run through the middle of your head in BOTH facings. If it sits on the face side or flips "
  + "sides when you turn, redo the head box (Retry).";

/** "Check facing left / right": the engine must find the character, facing that way, on the new picture. */
export function facingVerdict(r: TestResult | null, want: Facing): Verdict {
  if (!r) return { ok: false, text: "No check result yet. Grab a picture and check again." };
  const p = r.player;
  if (!p) {
    return r.status === "AMBIGUOUS" || r.status === "TOO_MANY"
      ? { ok: false, text: "Your head box matches several places in the picture, so the bot cannot tell which one is you. Retry with a box on the hair." }
      : { ok: false, text: `Your character was not found facing ${want}. Turn your character ${want} in the game, stand still, and check again. If it still fails, redo the head box (Retry).` };
  }
  if (p.facing !== want) return { ok: false, text: `Found facing ${p.facing || "the other way"}, not ${want}. Turn your character ${want} in the game and check again.` };
  return { ok: true, text: `Found facing ${want}.` };
}

// ------------------------------------------------------------------------------------------------ the live check
/* Contract assumption (W2 part 2a's calib.live is not on a branch yet): calib.live {} asks for one reading; the reading
   arrives on the channel LIVE_CHANNEL; calib.live_done {summary} writes one log line. Isolated here. */
export const LIVE_CHANNEL = "calib_live";
export const LIVE_CMD = "calib.live";
export const LIVE_DONE_CMD = "calib.live_done";
export const LIVE_POLL_MS = 333;                  // about 3 Hz, only while the panel shows
export const LIVE_PASS_FRAMES = 3;                // recognised on this many different pictures per facing
export const LIVE_FRESH_MS = 1500;                // an older picture is not counted
export const LIVE_TEXT = "This short check shows the bot can find your character now. It cannot guarantee perfect positioning in every situation.";
export const LIVE_HOW = "Walk a few steps left and right yourself; the bot sends no key.";

export interface Live {
  connected: boolean; frameId: number | null; ageMs: number | null; status: string; player: Player | null;
  name: TestResult["name"]; learned: { left: number | null; right: number | null; nLeft: number; nRight: number } | null;
}
export function readLive(raw: unknown): Live | null {
  if (!isObj(raw)) return null;
  const l = raw.name_dx_learned;
  return {
    connected: raw.connected === true, frameId: isNum(raw.frame_id) ? raw.frame_id : null, ageMs: isNum(raw.age_ms) ? raw.age_ms : null,
    status: str(raw.status), player: player(raw.player), name: nameOf(raw.name),
    learned: isObj(l) ? { left: isNum(l.left) ? l.left : null, right: isNum(l.right) ? l.right : null,
      nLeft: isNum(l.n_left) ? l.n_left : 0, nRight: isNum(l.n_right) ? l.n_right : 0 } : null,
  };
}

export interface Tally { frames: number; left: number; right: number; ambiguous: number; missed: number; nameLeft: number; nameRight: number; last: number | null }
export const EMPTY_TALLY: Tally = { frames: 0, left: 0, right: 0, ambiguous: 0, missed: 0, nameLeft: 0, nameRight: 0, last: null };

/** One live reading counted: each picture once (frame id), only a fresh picture of a connected game. */
export function tally(t: Tally, l: Live | null): Tally {
  if (!l || !l.connected || l.frameId === null || l.frameId === t.last || (l.ageMs !== null && l.ageMs > LIVE_FRESH_MS)) return t;
  const n = { ...t, frames: t.frames + 1, last: l.frameId };
  if (l.player?.facing === "left") n.left++;
  else if (l.player?.facing === "right") n.right++;
  else if (l.status === "AMBIGUOUS" || l.status === "TOO_MANY") n.ambiguous++;
  else n.missed++;
  if (l.player && l.name) { if (l.player.facing === "left") n.nameLeft++; else if (l.player.facing === "right") n.nameRight++; }
  return n;
}
export const livePass = (t: Tally) => t.left >= LIVE_PASS_FRAMES && t.right >= LIVE_PASS_FRAMES;

/** The one log line of calib.live_done: counts only; the name-tag offsets per facing are recorded, never judged. */
export function liveSummary(t: Tally, l: Live | null): string {
  const g = l?.learned;
  const dx = g ? ` name_dx left ${g.left ?? "-"} (${g.nLeft}) right ${g.right ?? "-"} (${g.nRight})` : "";
  return `${livePass(t) ? "pass" : "not passed"}: ${t.frames} pictures, left ${t.left}, right ${t.right}, `
    + `confused ${t.ambiguous}, not found ${t.missed}, name left ${t.nameLeft} right ${t.nameRight}${dx}`;
}

// ------------------------------------------------------------------------------------------------ keys
export const F12_RESERVED = "F12 is the emergency stop: it is reserved and never used for anything else.";
export const keysNote = (mapLabel: string | null) =>
  `Keys are saved for ${mapLabel ? `this map (${mapLabel})` : "the open map"}. Another map uses its own keys, or the defaults until you set them there.`;
