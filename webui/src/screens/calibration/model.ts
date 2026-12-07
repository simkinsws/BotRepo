/* The calibration / Monster Wizard screens' page-side model: the state payloads Python pushes on the channels "calib"
   and "monster" (msbot/ui/calibration_commands.py), how partial pushes merge, the frame-pixel mapping of a drag or a
   click, and the safe reading of the wizard's <b> / <br> texts. Pure (no React, no bridge): unit-tested in
   webui/tests/calibration.test.ts. Every decision stays in Python; the page only shows the state and sends commands. */

export interface Msg { id: number; text: string; error: boolean }
export interface Frame { id: number; width: number; height: number; scale: number; src: string; raw?: boolean }
export interface Template { key: string; label: string; width: number; height: number; src: string }
export interface Target { key: string; label: string; short: string; how: string; kind: "rect" | "point" }
export type Spin = [lo: number, hi: number, step: number, decimals: number];
export interface CalibSettings {
  method: string; char_threshold: number; monster_threshold: number; interval: number; minimap_mode: string;
}
export type Rect = [number, number, number, number];
export type Pt = [number, number];

export interface CalibState {
  open: boolean; seq?: number; busy?: boolean; profile?: string; target?: string; monsters?: string[];
  monster?: string | null; selection?: Rect | null; point?: Pt | null; marked?: Rect | null; selection_text?: string;
  settings?: CalibSettings; monster_threshold_enabled?: boolean; feet?: string; undo?: boolean; can_grab?: boolean;
  message?: Msg | null;
  // full pushes only
  tip?: string; add_prompt?: string; name_max?: number; targets?: Target[];
  options?: { methods: [string, string][]; minimap_modes: [string, string][]; spins: Record<string, Spin> };
  // when changed
  frame?: Frame; templates?: Template[];
  // closing push
  saved?: boolean;
}

export interface Review { title: string; text: string; question: string; yes: string; no: string; image: string | null }
export interface Result { ok: boolean; text: string; image: string | null }
export interface WizardState {
  open: boolean; seq?: number; busy?: boolean; step?: number; step_name?: string; box?: Rect | null; name?: string;
  sel_info?: string; can_continue?: boolean; recording?: boolean; rec_value?: number; rec_info?: string;
  analysing?: boolean; an_value?: number; an_info?: string; message?: Msg | null;
  record_s?: number; steps?: string[]; name_max?: number;                                  // full pushes only
  frame?: Frame | null; review?: Review | null; result?: Result | null;                     // when changed
  saved?: boolean;
}

export type Kind = "calib" | "monster";
/** the key only a full push carries (open / X.state): the page's copy starts again from it */
export const FULL_KEY: Record<Kind, string> = { calib: "targets", monster: "steps" };

const isObj = (x: unknown): x is Record<string, unknown> => typeof x === "object" && x !== null && !Array.isArray(x);

/** The page's copy after one push: a full push or a closing one replaces it, anything else merges key by key (Python
    sends only what changed). Not an object (or the hub's clear) = closed. */
export function merge<T extends { open: boolean }>(kind: Kind, prev: T, payload: unknown): T {
  if (!isObj(payload) || payload.open !== true) return { ...(isObj(payload) ? payload : {}), open: false } as T;
  if (FULL_KEY[kind] in payload || !prev.open) return payload as unknown as T;
  return { ...prev, ...payload } as T;
}

/** Open, but some of the state is missing (the page loaded or reloaded after the full push): ask for the full state. */
export const incomplete = (kind: Kind, s: { open: boolean }) => s.open && !(FULL_KEY[kind] in s);

/** A pointer position (relative to the shown picture's box, in CSS px) in frame pixels, clamped to 0..W / 0..H, as
    the developer window's ImageView.to_frame (int() of a non-negative value = floor). */
export function toFrame(px: number, py: number, boxW: number, boxH: number, W: number, H: number): Pt {
  const x = boxW > 0 ? (px / boxW) * W : 0, y = boxH > 0 ? (py / boxH) * H : 0;
  return [Math.floor(Math.min(Math.max(x, 0), W)), Math.floor(Math.min(Math.max(y, 0), H))];
}

/** The drag as the selection rectangle, when it is at least 2 x 2 frame pixels (ImageView's rule). */
export function dragRect(a: Pt, b: Pt): Rect | null {
  const r: Rect = [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[0], b[0]), Math.max(a[1], b[1])];
  return r[2] - r[0] >= 2 && r[3] - r[1] >= 2 ? r : null;
}

/** A click: the press position as a point inside the frame (0..W-1, 0..H-1; the commands refuse W or H). */
export const clickPoint = (a: Pt, W: number, H: number): Pt => [Math.min(a[0], W - 1), Math.min(a[1], H - 1)];

/** A typed number for a settings box: finite and within the box's range, else null (the box shows the app's value
    again). The app rounds it to the box's decimals. */
export function spinInput(text: string, spin: Spin): number | null {
  const t = text.trim();
  if (!/^[+-]?(\d+\.?\d*|\.\d+)$/.test(t)) return null;
  const v = Number(t);
  return Number.isFinite(v) && v >= spin[0] && v <= spin[1] ? v : null;
}

export type RichPart = { text: string; bold: boolean } | { br: true };

/** The wizard's texts carry only <b>, </b> and <br> (msbot/monster_flow.py). Those become bold / line breaks; anything
    else, a typed monster name included, stays plain text (never parsed as markup). */
export function richParts(text: string): RichPart[] {
  const out: RichPart[] = [];
  let bold = false;
  for (const p of text.split(/(<\/?b>|<br\s*\/?>)/i)) {
    const t = p.toLowerCase();
    if (t === "<b>") bold = true;
    else if (t === "</b>") bold = false;
    else if (/^<br\s*\/?>$/.test(t)) out.push({ br: true });
    else if (p) out.push({ text: p, bold });
  }
  return out;
}

/** The Monster Wizard's step titles (the developer window's texts). */
export const WIZARD_TITLES = ["Step 1 of 4 - Choose the monster", "Step 2 of 4 - Fight it for 45 seconds",
  "Step 3 of 4 - Analysing (about a minute)", "Step 4 of 4 - Check the suggestion", "Result"];
