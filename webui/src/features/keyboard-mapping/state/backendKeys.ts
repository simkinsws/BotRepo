/* Backend key names <-> layout key ids (spec revision 2, C-1). PREVIEW: pure data, nothing here is wired to the bridge.
   The backend names are the 38 keys the bot's input layer can press (the SCAN table of msbot/farm/input.py at 6c2a34f);
   FarmConfig stores roles by these names. The layout ids are KeyboardEvent.code values (keyboardLayout.ts). The
   scan codes of "ctrl", "alt" and "shift" are the LEFT keys (0x1D, 0x38, 0x2A), so they map to the left layout keys. */

const LETTERS = "zxcasdqwerfgvb";

export const BACKEND_TO_CODE: Readonly<Record<string, string>> = {
  left: "ArrowLeft", right: "ArrowRight", up: "ArrowUp", down: "ArrowDown",
  ctrl: "ControlLeft", alt: "AltLeft", shift: "ShiftLeft", space: "Space",
  ...Object.fromEntries([...LETTERS].map((c) => [c, `Key${c.toUpperCase()}`])),
  ...Object.fromEntries([..."1234567890"].map((d) => [d, `Digit${d}`])),
  insert: "Insert", delete: "Delete", home: "Home", end: "End", pageup: "PageUp", pagedown: "PageDown",
};

export const CODE_TO_BACKEND: Readonly<Record<string, string>> =
  Object.fromEntries(Object.entries(BACKEND_TO_CODE).map(([name, code]) => [code, name]));

/** every backend name the bot can press, in table order */
export const PRESSABLE_NAMES: readonly string[] = Object.keys(BACKEND_TO_CODE);

/** the layout id of a backend name ("" = no key: null) */
export const codeOf = (name: string): string | null => (name ? BACKEND_TO_CODE[name] ?? null : null);
/** the backend name of a layout id, or null when the bot cannot press that key */
export const backendOf = (code: string | null): string | null => (code ? CODE_TO_BACKEND[code] ?? null : null);
