/* The standard ANSI 104-key layout (spec 7.3). Every key's id is its KeyboardEvent.code, so left / right modifiers,
   Enter / Numpad Enter and digits / numpad digits never share an identity. Positions are in keyboard units (x, w) and
   rows (y, h) inside three physically separated sections: main 15 units, navigation 3, numeric keypad 4. Row 0 is the
   function row; the CSS adds the gap below it. Pure data, no imports, so node tests load it directly. */
import type { KeyDef, KeySection } from "../keyboardMapping.types";

export const SECTION_UNITS: Record<KeySection, number> = { main: 15, nav: 3, numpad: 4 };
export const SECTION_ROWS = 6;

type Spec = [id: string, label: string, w?: number, extra?: { sub?: string; display?: string; name?: string; h?: number }];

/* One row: keys placed left to right from x0; a number is a gap of that many units. */
function row(section: KeySection, y: number, items: (Spec | number)[], x0 = 0): KeyDef[] {
  const out: KeyDef[] = [];
  let x = x0;
  for (const it of items) {
    if (typeof it === "number") { x += it; continue; }
    const [id, label, w = 1, extra = {}] = it;
    out.push({ id, label, sub: extra.sub, display: extra.display ?? label, name: extra.name ?? extra.display ?? label,
      section, x, y, w, h: extra.h ?? 1 });
    x += w;
  }
  return out;
}

const letters = (s: string): Spec[] => [...s].map((c) => [`Key${c}`, c] as Spec);
const sym = (id: string, base: string, shifted: string, name: string): Spec =>
  [id, shifted, 1, { sub: base, display: base, name }];
const num = (n: string): Spec => [`Numpad${n}`, n, 1, { display: `Num ${n}`, name: `Numpad ${n}` }];

export const KEYS: readonly KeyDef[] = [
  // main block
  ...row("main", 0, [["Escape", "Esc", 1, { name: "Escape" }], 1,
    ["F1", "F1"], ["F2", "F2"], ["F3", "F3"], ["F4", "F4"], 0.5,
    ["F5", "F5"], ["F6", "F6"], ["F7", "F7"], ["F8", "F8"], 0.5,
    ["F9", "F9"], ["F10", "F10"], ["F11", "F11"], ["F12", "F12"]]),
  ...row("main", 1, [sym("Backquote", "`", "~", "Backquote"),
    ...[..."1234567890"].map((d) => [`Digit${d}`, d] as Spec),
    sym("Minus", "-", "_", "Minus"), sym("Equal", "=", "+", "Equals"),
    ["Backspace", "Backspace", 2]]),
  ...row("main", 2, [["Tab", "Tab", 1.5], ...letters("QWERTYUIOP"),
    sym("BracketLeft", "[", "{", "Left bracket"), sym("BracketRight", "]", "}", "Right bracket"),
    ["Backslash", "|", 1.5, { sub: "\\", display: "\\", name: "Backslash" }]]),
  ...row("main", 3, [["CapsLock", "Caps", 1.75, { display: "Caps Lock", name: "Caps Lock" }], ...letters("ASDFGHJKL"),
    sym("Semicolon", ";", ":", "Semicolon"), sym("Quote", "'", "\"", "Quote"),
    ["Enter", "Enter", 2.25]]),
  ...row("main", 4, [["ShiftLeft", "Shift", 2.25, { display: "L Shift", name: "Left Shift" }], ...letters("ZXCVBNM"),
    sym("Comma", ",", "<", "Comma"), sym("Period", ".", ">", "Period"), sym("Slash", "/", "?", "Slash"),
    ["ShiftRight", "Shift", 2.75, { display: "R Shift", name: "Right Shift" }]]),
  ...row("main", 5, [["ControlLeft", "Ctrl", 1.25, { display: "L Ctrl", name: "Left Ctrl" }],
    ["MetaLeft", "Win", 1.25, { display: "L Win", name: "Left Windows" }],
    ["AltLeft", "Alt", 1.25, { display: "L Alt", name: "Left Alt" }],
    ["Space", "Space", 6.25],
    ["AltRight", "Alt", 1.25, { display: "R Alt", name: "Right Alt" }],
    ["MetaRight", "Win", 1.25, { display: "R Win", name: "Right Windows" }],
    ["ContextMenu", "Menu", 1.25, { name: "Menu" }],
    ["ControlRight", "Ctrl", 1.25, { display: "R Ctrl", name: "Right Ctrl" }]]),
  // navigation cluster
  ...row("nav", 0, [["PrintScreen", "PrtSc", 1, { sub: "SysRq", display: "PrtSc", name: "Print Screen" }],
    ["ScrollLock", "Scroll", 1, { sub: "Lock", display: "ScrLk", name: "Scroll Lock" }],
    ["Pause", "Pause", 1, { sub: "Break", name: "Pause" }]]),
  ...row("nav", 1, [["Insert", "Ins", 1, { display: "Insert", name: "Insert" }], ["Home", "Home"],
    ["PageUp", "PgUp", 1, { display: "Page Up", name: "Page Up" }]]),
  ...row("nav", 2, [["Delete", "Del", 1, { display: "Delete", name: "Delete" }], ["End", "End"],
    ["PageDown", "PgDn", 1, { display: "Page Down", name: "Page Down" }]]),
  ...row("nav", 4, [["ArrowUp", "↑", 1, { display: "Up", name: "Up arrow" }]], 1),
  ...row("nav", 5, [["ArrowLeft", "←", 1, { display: "Left", name: "Left arrow" }],
    ["ArrowDown", "↓", 1, { display: "Down", name: "Down arrow" }],
    ["ArrowRight", "→", 1, { display: "Right", name: "Right arrow" }]]),
  // numeric keypad
  ...row("numpad", 1, [["NumLock", "Num", 1, { sub: "Lock", display: "Num Lock", name: "Num Lock" }],
    ["NumpadDivide", "/", 1, { display: "Num /", name: "Numpad divide" }],
    ["NumpadMultiply", "*", 1, { display: "Num *", name: "Numpad multiply" }],
    ["NumpadSubtract", "-", 1, { display: "Num -", name: "Numpad subtract" }]]),
  ...row("numpad", 2, [num("7"), num("8"), num("9"), ["NumpadAdd", "+", 1, { display: "Num +", name: "Numpad add", h: 2 }]]),
  ...row("numpad", 3, [num("4"), num("5"), num("6")]),
  ...row("numpad", 4, [num("1"), num("2"), num("3"),
    ["NumpadEnter", "Enter", 1, { display: "Num Enter", name: "Numpad Enter", h: 2 }]]),
  ...row("numpad", 5, [["Numpad0", "0", 2, { display: "Num 0", name: "Numpad 0" }],
    ["NumpadDecimal", ".", 1, { display: "Num .", name: "Numpad decimal" }]]),
];

export const KEY_BY_ID: ReadonlyMap<string, KeyDef> = new Map(KEYS.map((k) => [k.id, k]));

export const keysIn = (section: KeySection): KeyDef[] => KEYS.filter((k) => k.section === section);

/** the pill / list text for a key id ("—" never: callers show their own empty state) */
export const displayKey = (id: string | null): string | null => (id ? KEY_BY_ID.get(id)?.display ?? id : null);

/** Keys that can never be assigned. F12 is the emergency stop (the app's own shortcut; the page never intercepts it). */
export const RESERVED_KEYS: Readonly<Record<string, string>> = {
  F12: "F12 is reserved for the emergency stop. It can never be assigned or intercepted.",
};
export const isReserved = (id: string | null): boolean => !!id && id in RESERVED_KEYS;

/** The ten hotbar preview slots, in game order 1..9, 0 (spec 7.8). */
export const HOTBAR_KEYS: readonly string[] = ["Digit1", "Digit2", "Digit3", "Digit4", "Digit5", "Digit6", "Digit7",
  "Digit8", "Digit9", "Digit0"];
