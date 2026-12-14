/* The Patrol area editor's page-side model (v0.1.7 Restricted Patrol Area, step 3): the replies of the patrol_area.*
   commands (msbot/ui/patrol_area_commands.py), the pointer -> map conversion, drawing / moving / resizing the ONE
   rectangle on the map picture, the platform hit test, zoom, the unsaved-change rule and every text the dialog shows.
   Pure (no React, no bridge): unit-tested in webui/tests/patrol-area.test.ts.
   Coordinates: catalog geometry px, the map picture's own pixels (the MapPreviewCard's SVG space; msbot/patrol_area.py).
   They are data for drawing only and never appear in a text. Python's validation is authoritative: the page mirrors
   patrol_area.clamp_to_map only so a drag follows the pointer smoothly; what counts and what is saved is Python's. */

export type Rect = [number, number, number, number];
export type Pt = [number, number];
export type Level = "ok" | "warning" | "error";

export interface Finding { level: Level; code: string; text: string }
export interface PlatformState { id: number; state: "full" | "partial" }
export interface Validation { status: Level; findings: Finding[]; rect: Rect | null; platforms: PlatformState[] }
export interface GeometryInfo { extent: Rect; min: [number, number]; floorPlatform: number[] }
/** none / cleared: no area (the whole map); ok: a saved area; unreadable / other_schema: a saved file that is not used;
    no_geometry: the map cannot have an area */
export type SavedState = "none" | "cleared" | "ok" | "unreadable" | "other_schema" | "no_geometry";
export interface Loaded {
  state: SavedState; note: string | null; rect: Rect | null; validation: Validation | null; review: boolean; running: boolean;
  geometry: GeometryInfo | null;
  /** Smart Patrol uses a saved area in this build (the app's APP_PATROL_AREA_APPROVED); the texts follow it */
  used: boolean;
}
export type Mode = "draw" | "move" | "select";
export type Handle = "n" | "s" | "e" | "w" | "ne" | "nw" | "se" | "sw";
export type Tone = "success" | "info" | "warning" | "danger";
export interface Message { tone: Tone; text: string }

/* ------------------------------------------------------------------------------------------------ replies */
const isObj = (x: unknown): x is Record<string, unknown> => typeof x === "object" && x !== null && !Array.isArray(x);
const isNum = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
const LEVELS: Level[] = ["ok", "warning", "error"];
const STATES: SavedState[] = ["none", "cleared", "ok", "unreadable", "other_schema", "no_geometry"];

/** A reply's text as the JSON object the patrol_area commands always send, or null (e.g. the bridge's own refusal). */
export function parseDetail(detail: string): Record<string, unknown> | null {
  if (!detail.trim().startsWith("{")) return null;
  try { const x = JSON.parse(detail); return isObj(x) ? x : null; } catch { return null; }
}

export function asRect(x: unknown): Rect | null {
  return Array.isArray(x) && x.length === 4 && x.every(isNum) ? [x[0], x[1], x[2], x[3]] : null;
}

export function asValidation(x: unknown): Validation | null {
  if (!isObj(x) || !LEVELS.includes(x.status as Level) || !Array.isArray(x.findings) || !Array.isArray(x.platforms)) return null;
  const findings = x.findings.filter((f): f is Finding => isObj(f) && LEVELS.includes(f.level as Level) && typeof f.code === "string"
    && typeof f.text === "string");
  const platforms = x.platforms.filter((p): p is PlatformState => isObj(p) && Number.isInteger(p.id) && (p.state === "full" || p.state === "partial"));
  return { status: x.status as Level, findings, rect: asRect(x.rect), platforms };
}

function asGeometry(x: unknown): GeometryInfo | null {
  if (!isObj(x)) return null;
  const extent = asRect(x.extent);
  const min = Array.isArray(x.min) && x.min.length === 2 && x.min.every(isNum) ? [x.min[0], x.min[1]] as [number, number] : null;
  const fp = Array.isArray(x.floor_platform) && x.floor_platform.every((v) => Number.isInteger(v)) ? x.floor_platform as number[] : null;
  return extent && min && fp ? { extent, min, floorPlatform: fp } : null;
}

/** The get reply, or null when it is not one. A state that needs geometry without it is read as no_geometry. */
export function asLoaded(x: unknown): Loaded | null {
  if (!isObj(x) || !STATES.includes(x.state as SavedState)) return null;
  const geometry = asGeometry(x.geometry);
  const state = geometry ? x.state as SavedState : "no_geometry";
  return { state, note: typeof x.note === "string" ? x.note : null, rect: state === "ok" ? asRect(x.rect) : null,
    validation: state === "ok" ? asValidation(x.validation) : null, review: state === "ok" && x.review === true,
    running: x.running === true, geometry, used: x.used === true };
}

/* ------------------------------------------------------------------------------------------------ pointer -> map */
/** An SVG/DOM matrix (getScreenCTM: map px -> window px). */
export interface Mat { a: number; b: number; c: number; d: number; e: number; f: number }

export function invert(m: Mat): Mat | null {
  const det = m.a * m.d - m.b * m.c;
  if (!Number.isFinite(det) || Math.abs(det) < 1e-12) return null;
  return { a: m.d / det, b: -m.b / det, c: -m.c / det, d: m.a / det, e: (m.c * m.f - m.d * m.e) / det, f: (m.b * m.e - m.a * m.f) / det };
}

export const apply = (m: Mat, x: number, y: number): Pt => [m.a * x + m.c * y + m.e, m.b * x + m.d * y + m.f];

/** A pointer's window position in map px, through the inverse of the SVG's screen matrix (exact at every zoom and scroll
    position: the matrix carries both); null for a degenerate matrix. */
export function toMap(screenCtm: Mat, clientX: number, clientY: number): Pt | null {
  const inv = invert(screenCtm);
  return inv ? apply(inv, clientX, clientY) : null;
}

/* ------------------------------------------------------------------------------------------------ the rectangle */
/** two decimals from the number's exact value, as Python's round(v, 2) (it differs only on an exact binary half) */
export const round2 = (v: number) => Number(v.toFixed(2)) + 0;

/** corners in any order -> x0 <= x1, y0 <= y1, rounded to 0.01 px (patrol_area.normalize) */
export function norm(r: Rect): Rect {
  const [a, b, c, d] = r.map(round2);
  return [Math.min(a, c), Math.min(b, d), Math.max(a, c), Math.max(b, d)];
}

function grow(a: number, b: number, size: number, lo: number, hi: number): [number, number] {
  if (b - a < size) { const c = (a + b) / 2; a = c - size / 2; b = c + size / 2; }
  if (a < lo) { b = lo + (b - a); a = lo; }
  if (b > hi) { a = hi - (b - a); b = hi; }
  return [a, b];
}

/** patrol_area.clamp_to_map: keepSize false (draw, resize) clips to the picture and grows to the minimum size around the
    centre; keepSize true (move) shifts it back onto the picture with its size kept (capped at the picture's). */
export function clampToMap(r: Rect, g: GeometryInfo, keepSize: boolean): Rect {
  const [ex0, ey0, ex1, ey1] = g.extent, ew = ex1 - ex0, eh = ey1 - ey0;
  const [x0, y0, x1, y1] = norm(r);
  if (keepSize) {
    const w = Math.min(x1 - x0, ew), h = Math.min(y1 - y0, eh);
    const nx = Math.min(Math.max(x0, ex0), ex1 - w), ny = Math.min(Math.max(y0, ey0), ey1 - h);
    return norm([nx, ny, nx + w, ny + h]);
  }
  let a = Math.max(x0, ex0), b = Math.max(y0, ey0), c = Math.min(x1, ex1), d = Math.min(y1, ey1);
  if (a > c || b > d) { a = c = Math.min(Math.max(x0, ex0), ex1); b = d = Math.min(Math.max(y0, ey0), ey1); }
  [a, c] = grow(a, c, Math.min(g.min[0], ew), ex0, ex1);
  [b, d] = grow(b, d, Math.min(g.min[1], eh), ey0, ey1);
  return norm([a, b, c, d]);
}

/** a drawn rectangle from the press point to the pointer */
export const drawRect = (from: Pt, to: Pt, g: GeometryInfo): Rect => clampToMap([from[0], from[1], to[0], to[1]], g, false);

/** the rectangle moved by (dx, dy), kept on the picture with its size */
export const moveRect = (r: Rect, dx: number, dy: number, g: GeometryInfo): Rect => clampToMap([r[0] + dx, r[1] + dy, r[2] + dx, r[3] + dy], g, true);

/** One handle dragged to p: its edges follow the pointer, the opposite edges stay; never smaller than the minimum (the
    dragged edge stops there) and kept on the picture. */
export function resizeRect(r: Rect, h: Handle, p: Pt, g: GeometryInfo): Rect {
  let [x0, y0, x1, y1] = r;
  const [mw, mh] = g.min;
  if (h.includes("w")) x0 = Math.min(p[0], x1 - mw);
  if (h.includes("e")) x1 = Math.max(p[0], x0 + mw);
  if (h.includes("n")) y0 = Math.min(p[1], y1 - mh);
  if (h.includes("s")) y1 = Math.max(p[1], y0 + mh);
  return clampToMap([x0, y0, x1, y1], g, false);
}

export const HANDLES: Handle[] = ["nw", "n", "ne", "e", "se", "s", "sw", "w"];

/** a handle's centre on the rectangle */
export function handlePoint(r: Rect, h: Handle): Pt {
  const x = h.includes("w") ? r[0] : h.includes("e") ? r[2] : (r[0] + r[2]) / 2;
  const y = h.includes("n") ? r[1] : h.includes("s") ? r[3] : (r[1] + r[3]) / 2;
  return [x, y];
}

/** What a press at p (map px) grabs: a handle within tol (map px; the nearest one), "inside" the rectangle, or null. */
export function grabAt(r: Rect | null, p: Pt, tol: number): Handle | "inside" | null {
  if (!r) return null;
  let best: Handle | null = null, bd = Infinity;
  for (const h of HANDLES) {
    const [hx, hy] = handlePoint(r, h);
    const d = Math.max(Math.abs(p[0] - hx), Math.abs(p[1] - hy));
    if (d <= tol && d < bd) { best = h; bd = d; }
  }
  if (best) return best;
  return p[0] >= r[0] && p[0] <= r[2] && p[1] >= r[1] && p[1] <= r[3] ? "inside" : null;
}

/** The floor (index) nearest to p within tol map px: walkable floors only (not vertical walls), or null. */
export function nearestFloor(floors: number[][], p: Pt, tol: number): number | null {
  let best: number | null = null, bd = Infinity;
  floors.forEach((f, i) => {
    const [x1, y1, x2, y2] = f;
    if (x1 === x2) return;
    const dx = x2 - x1, dy = y2 - y1;
    const t = Math.min(1, Math.max(0, ((p[0] - x1) * dx + (p[1] - y1) * dy) / (dx * dx + dy * dy)));
    const d = Math.hypot(p[0] - (x1 + t * dx), p[1] - (y1 + t * dy));
    if (d <= tol && d < bd) { best = i; bd = d; }
  });
  return best;
}

/** each floor's highlight from the validation's counted platforms: "full", "partial" or null (not counted) */
export function floorStates(g: GeometryInfo | null, v: Validation | null, floorCount: number): ("full" | "partial" | null)[] {
  const by = new Map((v?.platforms ?? []).map((p) => [p.id, p.state]));
  const fp = g && g.floorPlatform.length === floorCount ? g.floorPlatform : null;
  return Array.from({ length: floorCount }, (_, i) => (fp ? by.get(fp[i]) ?? null : null));
}

/** the floors of one platform (the hover in Select platform) */
export function platformFloors(g: GeometryInfo | null, platform: number | null, floorCount: number): Set<number> {
  const out = new Set<number>();
  if (!g || platform == null || g.floorPlatform.length !== floorCount) return out;
  g.floorPlatform.forEach((p, i) => { if (p === platform) out.add(i); });
  return out;
}

/* ------------------------------------------------------------------------------------------------ saved vs edited */
const EPS = 0.005;
export function sameRect(a: Rect | null, b: Rect | null): boolean {
  if (!a || !b) return a === b;
  return a.every((v, i) => Math.abs(v - b[i]) <= EPS);
}

/** The edited area differs from the saved one (no area = null on both sides). */
export const isDirty = (saved: Rect | null, edited: Rect | null) => !sameRect(saved, edited);

/** Whether the map can be edited at all: a picture and geometry, a file this version may write, no run. */
export function editable(l: Loaded | null, picture: boolean): boolean {
  return !!l && !!l.geometry && picture && l.state !== "other_schema" && l.state !== "no_geometry" && !l.running;
}

/** Why Save is not possible now, or null. Save needs an editable map, an area, a change (or a saved area that needs review:
    "check it and save it again") and no error in the latest check of THIS rectangle (Python checks it again at Save). */
export function saveReason(l: Loaded | null, picture: boolean, edited: Rect | null, v: Validation | null, vFor: Rect | null): string | null {
  const blocked = viewReason(l, picture);
  if (blocked) return blocked;
  if (!edited) return "Draw an area first. To farm on the whole map, use Clear area.";
  if (!isDirty(l!.rect, edited) && !l!.review) return "There are no changes to save.";
  const err = v && sameRect(vFor, edited) ? v.findings.find((f) => f.level === "error") : undefined;
  return err ? `The area cannot be saved yet. ${err.text}` : null;
}
export const canSave = (l: Loaded | null, picture: boolean, edited: Rect | null, v: Validation | null, vFor: Rect | null) =>
  saveReason(l, picture, edited, v, vFor) === null;

/** Why the map cannot be edited now (the editing tools are disabled), or null. */
export function viewReason(l: Loaded | null, picture: boolean): string | null {
  if (!l) return LOADING;
  if (!l.geometry || l.state === "no_geometry") return "A patrol area cannot be used on this map.";
  if (l.state === "other_schema") return READ_ONLY;
  if (l.running) return RUNNING_TEXT;
  if (!picture) return NO_PICTURE;
  return null;
}

/** Clear: there is something to remove (a saved area, a drawn one, or a saved file that cannot be read). */
export const canClear = (l: Loaded | null, picture: boolean, edited: Rect | null) =>
  editable(l, picture) && (!!edited || !!l!.rect || l!.state === "unreadable");

/** The badge beside "Selected area". */
export function areaBadge(l: Loaded | null, dirty: boolean): { tone: "success" | "warning" | "info" | "neutral"; text: string } | null {
  if (!l) return null;
  if (dirty) return { tone: "warning", text: "Not saved yet" };          // the footer says "Unsaved changes"
  switch (l.state) {
    case "ok": return l.review ? { tone: "warning", text: "Review needed" } : { tone: "success", text: "Saved" };
    case "unreadable": return { tone: "warning", text: "Not used" };
    case "other_schema": return { tone: "info", text: "Read only" };
    case "no_geometry": return { tone: "neutral", text: "Not available" };
    default: return { tone: "neutral", text: WHOLE_MAP };
  }
}

/** The map's shading outside the area: the whole picture with the area cut out (fill-rule evenodd). */
export const shadePath = (w: number, h: number, r: Rect) =>
  `M0 0H${w}V${h}H0Z M${r[0]} ${r[1]}H${r[2]}V${r[3]}H${r[0]}Z`;

/* ------------------------------------------------------------------------------------------------ zoom */
export const ZOOM_MAX = 16;
export const ZOOM_STEP = 1.25;
/** the zoom (CSS px per map px) that fits the picture into the box, never below a tenth */
export const fitZoom = (boxW: number, boxH: number, w: number, h: number) =>
  (w > 0 && h > 0 && boxW > 0 && boxH > 0 ? Math.max(0.1, Math.min(boxW / w, boxH / h)) : 1);
/** one zoom step in (dir 1) or out (-1), between the fitted zoom (or 1, whichever is smaller) and ZOOM_MAX */
export function zoomStep(z: number, dir: 1 | -1, fit: number): number {
  const lo = Math.min(1, fit);
  return Math.min(ZOOM_MAX, Math.max(lo, dir > 0 ? z * ZOOM_STEP : z / ZOOM_STEP));
}
export const zoomLabel = (z: number) => `${Math.round(z * 100)} %`;

/* ------------------------------------------------------------------------------------------------ texts */
export const TITLE = "Patrol area";
/** The runtime notice (owner: the dialog says clearly that Smart Patrol does not use the area yet). */
export const NOT_USED = "Not used by Smart Patrol yet. A saved area is kept for a later version; until then Smart Patrol patrols the whole map.";
/** ... once it does (owner OD-2 / OD-9: other platforms are only crossed on the way; outside the area it returns first). */
export const USED = "Smart Patrol farms only inside the saved area. Other platforms are only crossed on the way, and outside the area it returns first. Without a saved area it uses the whole map.";
export const notice = (l: Loaded | null) => (l?.used ? USED : NOT_USED);
export const WHOLE_MAP = "Whole map";
export const WHOLE_MAP_TEXT = "No patrol area is saved, so Smart Patrol uses the whole map.";
/** A saved file exists but is not used (never "no area is saved" for it). */
export const NOT_USED_FILE_TEXT: Partial<Record<SavedState, string>> = {
  unreadable: "The saved area cannot be read, so Smart Patrol uses the whole map.",
  other_schema: "An area saved by a newer version is kept but not used here, so Smart Patrol uses the whole map.",
};
/** ... once Smart Patrol uses the area (owner OD-3: such a file stops the Start, never the whole map in its place). */
export const USED_FILE_TEXT: Partial<Record<SavedState, string>> = {
  unreadable: "The saved area cannot be read, so Smart Patrol does not start on this map. Save an area again or clear it.",
  other_schema: "An area saved by a newer version is kept, so Smart Patrol does not start on this map in this version.",
};
const NOT_STARTING = "Until then Smart Patrol does not start on this map.";
const NEWER_NOT_STARTING = "Smart Patrol does not start on this map in this version.";
export const REVIEW_TITLE = "Map data changed - review the area";
export const REVIEW_TEXT = "The map's data was updated after this area was saved. Check which platforms are inside and save the area again.";
export const RUNNING_TEXT = "Smart Patrol is running - stop it to change the patrol area.";
export const NO_PICTURE = "The map picture is not available, so the area cannot be edited here.";
export const READ_ONLY = "You can look at the map, but this area cannot be changed in this version.";
export const LOADING = "Loading the map...";
export const NOT_LOADED = "The patrol area could not be loaded. Close this window and open it again.";
export const CHECKING = "Checking the area...";
export const CHECK_FAILED = "The area could not be checked right now. It is checked again when you save.";
export const UNSAVED = "Unsaved changes";
export const DISCARD = { title: "Discard your changes?", text: "Your changes to the patrol area are not saved. Close without saving them?", confirm: "Discard" };
export const CLEAR = { title: "Remove the patrol area?", text: "The area is removed and the map is saved without a patrol area, so Smart Patrol uses the whole map.", confirm: "Remove area" };
export const MODE_HELP: Record<Mode, string> = {
  draw: "Drag on the map to draw the area. Drag a handle to resize it.",
  move: "Drag the area to move it. Drag a handle to resize it.",
  select: "Click a platform to make the area just that platform.",
};
export const NO_AREA_DRAWN = "No area drawn. Draw one, or click a platform in Select platform.";

/** The banner of the saved state (null: nothing to say beyond the summary). */
export function stateBanner(l: Loaded): { tone: Tone; title: string; text: string } | null {
  switch (l.state) {
    case "no_geometry": return { tone: "warning", title: "Not available for this map", text: l.note ?? "This map has no map geometry, so a patrol area cannot be used on it." };
    case "unreadable": return { tone: "warning", title: "The saved area cannot be read", text: l.note ?? "The saved patrol area cannot be read, so it is ignored." };
    case "other_schema": return { tone: l.used ? "warning" : "info", title: "Saved by a newer version",
      text: `${l.note ?? "The patrol area was saved by a newer version of the bot."} ${l.used ? `${NEWER_NOT_STARTING} ` : ""}${READ_ONLY}` };
    case "ok": return l.review ? { tone: "warning", title: REVIEW_TITLE, text: l.used ? `${REVIEW_TEXT} ${NOT_STARTING}` : REVIEW_TEXT } : null;
    default: return null;
  }
}

/** One line for the Farming page's entry row. */
export function entrySummary(l: Loaded | null, failed: boolean): { text: string; tone: Tone | null } {
  if (failed) return { text: "Not available right now.", tone: "warning" };
  if (!l) return { text: "Loading...", tone: null };
  switch (l.state) {
    case "no_geometry": return { text: "Not available for this map.", tone: null };
    case "unreadable": return l.used ? { text: "The saved area cannot be read - Smart Patrol does not start until you fix it.", tone: "warning" }
      : { text: "The saved area cannot be read - the whole map is used.", tone: "warning" };
    case "other_schema": return l.used ? { text: "Saved by a newer version - Smart Patrol does not start on this map.", tone: "warning" }
      : { text: "Saved by a newer version - the whole map is used.", tone: "info" };
    case "ok": return l.review ? { text: l.used ? "Map data changed - review and save the area again." : "Map data changed - review the area.", tone: "warning" }
      : { text: l.used ? "Area saved - Smart Patrol farms inside it." : "Area saved - not used by Smart Patrol yet.", tone: "success" };
    default: return { text: "Whole map.", tone: null };
  }
}

/** The status of the edited area beside the map: the validation's findings (Python's words), or the whole-map text. */
export function areaLines(edited: Rect | null, v: Validation | null, vFor: Rect | null, checkFailed = false,
                          state: SavedState | null = null, used = false): { level: Level | "info"; text: string }[] {
  if (!edited) return [{ level: "info", text: (state && (used ? USED_FILE_TEXT : NOT_USED_FILE_TEXT)[state]) || WHOLE_MAP_TEXT }];
  if (!v || !sameRect(vFor, edited)) return [{ level: "info", text: checkFailed ? CHECK_FAILED : CHECKING }];
  return v.findings.map((f) => ({ level: f.level, text: f.text }));
}

/** The answer to Save / Clear in plain words (never "saved" unless the app read the file back). */
export function outcomeMessage(ok: boolean, detail: string, what: "save" | "clear", used = false): Message {
  const d = parseDetail(detail);
  if (ok && d?.outcome === "verified") {
    return what === "save" ? { tone: "success", text: used ? "Saved. Smart Patrol farms inside this area from the next Start." : "Saved. Smart Patrol does not use the area yet." }
      : { tone: "success", text: "The patrol area is removed. Smart Patrol uses the whole map." };
  }
  const reason = typeof d?.reason === "string" && d.reason ? d.reason : null;
  if (d?.outcome === "unverified") return { tone: "danger", text: reason ?? "Not confirmed: open this window again to see what is saved." };
  if (d?.outcome === "not_saved") return { tone: "danger", text: reason ?? "Not saved. The saved area is unchanged." };
  if (d?.outcome === "refused") return { tone: "warning", text: `Not saved. ${reason ?? ""}`.trim() };
  /* no JSON: the bridge's own refusal (a question is open, too many commands) or no answer - nothing is known */
  return { tone: "danger", text: what === "save" ? "No answer from the app: the area may not be saved. Open this window again to check."
    : "No answer from the app: the area may not be removed. Open this window again to check." };
}
