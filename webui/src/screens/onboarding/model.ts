/* The onboarding wizard's page-side model (release 0.1.3, package W2): the state Python pushes on the channel
   "onboarding" (msbot/ui/onboarding_commands.py), the first-run rule as the page applies it, the step navigation, the
   annotated examples (webui/public/onboarding, package W1), the head box rules and the readers of the calibration
   results the character steps show. Pure (no React, no bridge): unit-tested in webui/tests/onboarding.test.ts.

   Every decision stays in Python: readiness (msbot/readiness.py) says what is ready, the calibration flow checks every
   selection, onboarding.complete records completion only under the Finish rule (readiness's start_ok and the head, feet,
   HP and MP bar items ready). The page only shows the state, moves between steps and sends the existing commands; its
   Finish button follows the same rule from the same report (finishOpen). */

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
  /** an informational note (the Keys item's recalibration advisory, Keyboard Mapping spec 4.3 item 3). Never changes
      the status, fixOf, a step's state or Finish. */
  advisory: string | null;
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
  /** the readiness report's own verdict (evaluate's start_ok, true only when explicit) and its Start blockers */
  startOk: boolean; blocking: string[];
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
    fix: isStepId(x.fix) ? x.fix : null, scope: strOrNull(x.scope), advisory: strOrNull(x.advisory) };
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
    startOk: report.start_ok === true,
    blocking: Array.isArray(report.blocking) ? report.blocking.filter((i): i is string => typeof i === "string") : [],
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
      // owner S2 UX item 2: the Welcome screen shows no step's warning (e.g. "Character head needs your map open"):
      // the readiness blockers belong to the later steps, which show them with their own items
      return { ...nav, open: true, step: l.step, note: l.step === "welcome" && s ? null : note };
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

/** the calibration items Finish needs ready (onboarding_commands.FINISH_ITEMS) */
export const FINISH_ITEMS = ["character_head", "character_feet", "hp_bar", "mp_bar"];

/** The Finish rule (onboarding_commands.finish_open), read from the readiness report the page already has: the items
    that keep Finish closed, in report order - the report's own Start blockers ("blocking": a mandatory item that needs
    action) and the calibration items FINISH_ITEMS that are not ready. Any other not-verified item never blocks. A
    calibration item missing from the report counts as not ready. finishBlocked adds start_ok itself. */
export function finishOpen(s: ObState): { id: string; label: string }[] {
  const open = s.items.filter((i) => s.blocking.includes(i.id) || (FINISH_ITEMS.includes(i.id) && i.status !== "ready"));
  const missing = FINISH_ITEMS.filter((id) => !s.items.some((i) => i.id === id));
  return [...open.map((i) => ({ id: i.id, label: i.label })), ...missing.map((id) => ({ id, label: id }))];
}

/** Finish: possible only on the full report (the open map), when start_ok holds and nothing is open (finishOpen), and
    Python agrees (can_finish); else the reason. */
export function finishBlocked(s: ObState | null): string | null {
  if (!s) return "The setup state is not available yet.";
  if (s.phase !== "main") return "Open your map first: the final check needs the open map and the game.";
  if (s.reportScope !== "full") return s.finishNote ?? "The final check needs your map open and the game connected.";
  const open = finishOpen(s);
  if (open.length) return `Not ready yet: ${open.map((i) => i.label).join(", ")}.`;
  if (!s.startOk) return "Smart Patrol cannot start yet.";
  return s.canFinish ? null : s.finishNote ?? "Not every required part is ready yet.";
}

/** What the user can do about an item: open the step that fixes it, or nothing the setup can change. */
export const fixOf = (i: Item): StepId | null => (i.status === "ready" ? null : i.fix);

export const STATUS_TEXT: Record<ItemStatus, string> = {
  ready: "Ready", action_required: "Action needed", unavailable: "Unavailable", not_verified: "Not checked yet",
};
export const STATE_TEXT: Record<StepState, string> = {
  done: "Done", failing: "Needs attention", recommended: "Not set yet", skipped: "Skipped", todo: "Not done yet",
};

/** INV-71: the Character feet step's technical line (the session's feet_text(): the character's and every monster's
    feet offset in px) is diagnostic information, shown in development builds only. Fail closed like the app's other
    developer-only parts (App.tsx): hidden unless the app info says development (release false). */
export const showFeetDetails = (app: { release?: boolean; customerPresentation?: boolean } | null | undefined): boolean =>
    app?.customerPresentation === false && app?.release === false;

/** The Map step's identity line (owner S2 UX item 4): plain words for the snapshot's map_identity (main_window
    map_identity: an id only when the minimap title check VERIFIED it, or the start-up identity). Development builds
    (release false, as showFeetDetails) keep the title check's technical reason after it, as it was shown before
    (msbot/title_check.py, e.g. "title 1.00, confirmed 15x"). null: nothing to show. */
export function mapIdentityText(ident: { id?: string | null; label?: string | null; status?: string; reason?: string; basis?: string | null } | null | undefined,
  dev: boolean): string | null {
  if (!ident) return null;
  const name = ident.label || ident.id || null;
  const startup = ident.basis === "startup";
  const plain = startup && name ? `${name} - ${ident.reason || "recognised when the bot started, not observed live"}`
    : ident.id && name ? `Map recognised: ${name}`
    : ident.status === "PENDING" ? "Recognising the map..." : "Map not recognised yet";
  return dev && !startup && ident.reason ? `${plain} - ${ident.reason}` : plain;
}

/* Owner S2 UX item 5: the calibration flow's confirmations in plain words for the wizard. The texts come from
   msbot/calibration_flow.py; they are not changed there, because the flow must reproduce the pre-refactor dialog's
   step logs exactly (tests/test_calibration_flow.py GOLDEN). Development builds (release false) keep the flow's own
   text; a text not listed here is shown as it is (nothing is hidden). */
const CALIB_PLAIN: [RegExp, (m: RegExpMatchArray) => string][] = [
  [/^character_right = mirrored character_left\. Verify it in game if the sprite is not symmetric\.$/,
    () => "Right-facing picture: made automatically from the left one. If your character looks different facing right, "
      + "use \"Select facing right myself\"."],
  [/^Character (left|right) template set \(\d+x\d+\)\. Now set the feet point\.$/, (m) => `Facing ${m[1]}: head picture set.`],
  [/^Character feet offset = -?\d+px below the head template\.( The name tag keeps its place \([+-]\d+ px from the new feet\)\.)?$/,
    (m) => `Feet point set.${m[1] ? " The name tag keeps its place." : ""}`],
  // 0.1.7 C1: another client's values end in " for the <Client> client" (calibration_flow._for_text); kept in plain words
  [/^(HP|MP) bar region set to \(.*?\)( for the \w+ client)?\.$/, (m) => `${m[1]} bar area set${m[2] ?? ""}.`],
  [/^Manual minimap rectangle \(.*?\)( for the \w+ client)?; minimap mode switched to manual\.$/,
    (m) => `Minimap area set by hand${m[1] ?? ""}.`],
  [/^Minimap fixed to \(.*\) \(manual mode\)\. Check the dashed box covers exactly the map picture\.$/,
    () => "Minimap area set from the detected rectangle. Check that the dashed box covers exactly the map picture."],
  // review minor: the marker's colour figures and the name tag's size are diagnostic detail
  [/^Marker colour HSV \d+,\d+,\d+ -> range \(.*\)\.\.\(.*\)$/, () => "Marker colour set."],
  [/^Name tag set \(\d+x\d+ px, text only\); (it is used only when the head is not found or tracking disagrees\.)$/,
    () => "Name tag set (only its letters are kept, not the background). The bot lines your character up with ropes "
      + "from it, and uses it when your head is hidden."],   // INV-78: the flow's own text predates the rope use
];
export function calibText(text: string, dev: boolean): string {
  if (dev) return text;
  for (const [re, plain] of CALIB_PLAIN) {
    const m = text.match(re);
    if (m) return plain(m);
  }
  return text;
}

/** The calibration steps' own Save (it stays on the step; the footer's "Save and continue" saves and goes on). Owner
    decision (S2 UX item 7): "prefer clear labels: "Save (stay here)" and "Save and continue". No structural redesign." */
export const SAVE_STAY = "Save (stay here)";

/** The Game connection step's picture badge, by the status freshness kind (components/status freshness). Owner S2 UX
    item 3: none while the game is not connected - the connection badge beside it already says "Not connected". */
export const FRESH_TEXT: Record<string, string> = { live: "Live picture", stale: "Stale picture", silent: "No update", not_connected: "Not connected", no_data: "Waiting for a picture" };
export const pictureBadge = (kind: string | null | undefined): string | null =>
  !kind || kind === "not_connected" ? null : FRESH_TEXT[kind] ?? kind;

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
  ["name_bad_whole_character", false, "The whole character: the box must hold only your name tag, not your body"],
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
    return /80x80|between 4x4/.test(text) ? "head_bad_whole_character" : null;   // another refusal: no example looks like it
  }
  if (target === "char_name") {
    if (/set the feet point first/i.test(text)) return null;                 // not a wrong selection: the feet come first
    return kind === "name_window" ? "name_bad_whole_character" : /no white name text/i.test(text) ? "name_bad_below_tag" : "name_bad_whole_character";
  }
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

/** What a check found, drawn over the picture (CalibFrame). */
export interface Overlay {
  head?: Rect | null;          // the head the check found
  line?: number | null;        // a vertical line at this x (the head's centre)
  feet?: Pt | null;            // the feet mark (x, feet y)
  name?: Rect | null;          // the name tag the check found
  ok?: boolean;                // the check passed (colours of the marks)
  frame?: number | null;       // the picture it belongs to (raw frame id): not drawn on another picture
}
/** The sizes of the session's templates (calib state "templates": character_left / character_right / character_name). */
export type Sizes = Partial<Record<"left" | "right" | "name", [number, number]>>;
export function templateSizes(templates: { key: string; width: number; height: number }[] | undefined): Sizes {
  const out: Sizes = {};
  for (const t of templates ?? []) {
    const k = t.key === "character_left" ? "left" : t.key === "character_right" ? "right" : t.key === "character_name" ? "name" : null;
    if (k && isNum(t.width) && isNum(t.height)) out[k] = [t.width, t.height];
  }
  return out;
}

/** The marks of a Test result: the head box (the template's size at the found top / centre), the vertical line
    through the head's centre, the feet mark and the name tag. null when no character was found. */
export function overlayOf(r: TestResult | null, sizes: Sizes, ok: boolean, frame: number | null = null): Overlay | null {
  const p = r?.player;
  if (!p) return null;
  const [w, h] = (p.facing === "right" ? sizes.right : sizes.left) ?? sizes.left ?? sizes.right ?? [HEAD_DEFAULT, HEAD_DEFAULT];
  const nm = r?.name;
  const [nw, nh] = sizes.name ?? [32, 9];
  return {
    head: [p.x - w / 2, p.top, p.x + w / 2, p.top + h], line: p.x, feet: [p.x, p.feetY],
    name: nm ? [nm.x - nw / 2, nm.y - nh / 2, nm.x + nw / 2, nm.y + nh / 2] : null, ok, frame,
  };
}

/** The feet check: the character must be found; whether the mark sits at the feet is for the user to see. */
export function feetVerdict(r: TestResult | null): Verdict {
  if (!r) return { ok: false, text: "No check result yet." };
  if (!r.player) return { ok: false, text: "Your character was not found on this picture, so the feet cannot be shown. Take a new picture and check again." };
  return { ok: true, text: "Found. The short line must sit where your feet touch the ground. If it does not, click the right point and use it again." };
}

/** The name tag check: found by the engine's own name test on this picture, or not. */
export function nameVerdict(r: TestResult | null): Verdict {
  if (!r) return { ok: false, text: "No check result yet." };
  if (!r.player) return { ok: false, text: "Your character was not found on this picture. Take a new picture and check again." };
  if (!r.name) return { ok: false, text: "Your name tag was not found on this picture. Retry with a box around the name tag only." };
  return { ok: true, text: "Your name tag was found (the box under your character)." };
}

const BAR_WHY: Record<string, string> = {
  ERROR: "the bar could not be read (see the details)",
  EMPTY_OR_MISALIGNED: "no coloured bar from the left edge of the box: cover only the coloured bar, without the label or the numbers",
  OUT_OF_FRAME: "the box is outside the picture or too small",
  NOT_CONFIGURED: "not set yet",
};
/** An HP / MP reading of the Test: read (with its percent), not read (why), or not set. */
export function barVerdict(v: TestResult["hp"], name: "HP" | "MP"): Verdict & { set: boolean } {
  if (!v) return { ok: false, set: false, text: `${name} bar: not set yet.` };
  if (v.status === "OK") return { ok: true, set: true, text: `${name} bar read: ${v.percent != null ? `${Math.round(v.percent)} %` : "OK"}.` };
  return { ok: false, set: true, text: `${name} bar not read: ${BAR_WHY[v.status] ?? v.status}.` };
}

export type Part = "feet" | "name" | "bars";
/** The verdicts of one Test for a step's part. */
export function partVerdicts(part: Part, r: TestResult | null): Verdict[] {
  if (part === "feet") return [feetVerdict(r)];
  if (part === "name") return [nameVerdict(r)];
  if (!r) return [{ ok: false, text: "No check result yet." }];
  return [barVerdict(r.hp, "HP"), barVerdict(r.mp, "MP")];
}

// ------------------------------------------------------------------------------------------------ the live check
/* Contract of W2 part 2a (msbot/ui/calibration_commands.py calib_live / calib_live_done, branch ms/013-calib-checks):
   calib.live {reset?} reads what the running engine ALREADY computed (no capture, no picture) and pushes it on the
   channel "calib_live" with the app's own counts since the check began ("check": frames seen with the SAVED
   templates; found_left / found_right = a direct head match in that facing). calib.live_done {} writes those counts
   as one log line (the name-tag offsets per facing are recorded there, never judged) and pushes {recorded: true}.
   The app has no pass / fail; the page's "recognised in both facings" is a display rule only and blocks nothing. */
export const LIVE_CHANNEL = "calib_live";
export const LIVE_CMD = "calib.live";
export const LIVE_DONE_CMD = "calib.live_done";
export const LIVE_POLL_MS = 333;                  // about 3 Hz, only while the panel shows and runs
export const LIVE_PASS_FRAMES = 3;                // a direct head match on this many pictures per facing (display only)
export const LIVE_OLD_MS = 1500;                  // an older reading is shown as old
export const LIVE_TEXT = "This short check shows the bot can find your character now. It cannot guarantee perfect positioning in every situation.";
export const LIVE_HOW = "Walk a few steps left and right yourself; the bot sends no key.";

export interface LiveCounts { frames: number; left: number; right: number; other: number; ambiguous: number; nameLeft: number; nameRight: number }
export const NO_COUNTS: LiveCounts = { frames: 0, left: 0, right: 0, other: 0, ambiguous: 0, nameLeft: 0, nameRight: 0 };
export interface Live {
  connected: boolean; frameId: number | null; ageMs: number | null; status: string; player: Player | null;
  name: TestResult["name"]; current: boolean; counts: LiveCounts; recorded: boolean;
}
const count = (x: unknown) => (isNum(x) && x >= 0 ? Math.floor(x) : 0);
export function readCounts(x: unknown): LiveCounts {
  if (!isObj(x)) return NO_COUNTS;
  return { frames: count(x.frames), left: count(x.found_left), right: count(x.found_right), other: count(x.other),
    ambiguous: count(x.ambiguous), nameLeft: count(x.name_left), nameRight: count(x.name_right) };
}
/** One push of "calib_live" (a reading, or {recorded: true} after calib.live_done), or null. */
export function readLive(raw: unknown): Live | null {
  if (!isObj(raw)) return null;
  return {
    connected: raw.connected === true, frameId: isNum(raw.frame_id) ? raw.frame_id : null, ageMs: isNum(raw.age_ms) ? raw.age_ms : null,
    status: str(raw.status), player: player(raw.player), name: nameOf(raw.name), current: raw.templates_current === true,
    counts: readCounts(raw.check), recorded: raw.recorded === true,
  };
}
export const livePass = (c: LiveCounts) => c.left >= LIVE_PASS_FRAMES && c.right >= LIVE_PASS_FRAMES;

/** The panel's plain-language lines for the counts. */
export function liveLines(c: LiveCounts): string[] {
  const pics = (n: number) => `${n} picture${n === 1 ? "" : "s"}`;
  const out = [`Head found facing left on ${pics(c.left)}, facing right on ${pics(c.right)} (of ${pics(c.frames)} checked).`];
  if (c.ambiguous) out.push(`Confused with something else on ${pics(c.ambiguous)}.`);
  if (c.other) out.push(`Followed without a direct head match (tracking or the name tag) on ${pics(c.other)}.`);
  out.push(`Name tag found: facing left on ${pics(c.nameLeft)}, facing right on ${pics(c.nameRight)}.`);
  return out;
}
/** Where the panel stands: waiting for the bot to use the saved setup, still looking, or recognised in both facings. */
export function liveState(l: Live | null): { tone: "neutral" | "info" | "success" | "warning"; text: string } {
  if (!l) return { tone: "neutral", text: "Starting..." };
  if (l.recorded) return { tone: "info", text: "Recorded in the app log." };
  if (!l.connected) return { tone: "warning", text: "The game is not connected." };
  if (!l.current) return { tone: "info", text: "Waiting for the bot to use your saved setup..." };
  if (livePass(l.counts)) return { tone: "success", text: "Recognised in both facings." };
  const need = [l.counts.left < LIVE_PASS_FRAMES && "left", l.counts.right < LIVE_PASS_FRAMES && "right"].filter(Boolean).join(" and ");
  return { tone: "neutral", text: `Not yet recognised facing ${need}. Keep walking.` };
}

// ------------------------------------------------------------------------------------------------ keys
export const F12_RESERVED = "F12 is the emergency stop: it is reserved and never used for anything else.";
/* G-K4 (W1): the Keys step's own "Keys are your character's and are used on every map" note is gone - the Keyboard
   Mapping editor's lead line says it (one keys sentence). */

// ------------------------------------------------------------------------------------------------ final check wording
/* W1 fix round item 5: the minimap item's reason when the minimap or the marker was NOT FOUND on a current picture
   (msbot/readiness.py _minimap); the Map step offers the manual minimap card for this reason only. */
export const MINIMAP_NOT_FOUND = /^Minimap or marker not found on the latest picture/;
export const CLASSIC_RECOGNITION_NOTE = "Classic minimap and marker checking is limited by the supplied references; red and orange dots are other players and are not your marker.";
export const CLASSIC_KEY_IMPORT_NOTE = "Classic automatic Key Import is not available yet; the manual key configuration remains usable.";

/* U-5 (W1): the Final check's Optional rows in customer words, never a developer term. Only the label and the "not
   approved" / fault reasons are reworded: every status, level, fix and Finish rule stays the app's, so nothing claims
   a capability that is not in effect. */
export const CAP_LABELS: Record<string, string> = {
  cap_native: "Faster monster recognition",
  cap_stand_jump_grab: "Jump to high ropes and ladders",
  cap_located_walk: "Keep walking when your character is hidden",
};
const CAP_REASONS: Record<string, string> = {
  "Off (not approved for the app)": "Not available in this version",
  "Off: a native recognition fault happened - restart the application": "Off: a recognition error happened - restart the application",
};
export function customerItem(i: Item): Item {
  if (!i.id.startsWith("cap_")) return i;
  return { ...i, label: CAP_LABELS[i.id] ?? i.label, reason: CAP_REASONS[i.reason] ?? i.reason };
}
