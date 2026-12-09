/* Backend key names <-> layout key ids (spec revision 3.3, 5.3; C-1). Pure data.
   The backend names are the 38 keys the bot's input layer can press (the SCAN table of msbot/farm/input.py; a test
   pins it); the character's key set stores its roles by these names. The layout ids are KeyboardEvent.code values
   (keyboardLayout.ts). The scan codes of "ctrl", "alt" and "shift" are the LEFT keys (0x1D, 0x38, 0x2A), so they map
   to the left layout keys. Python sends the same table with `keys.catalog` (character_keys.BACKEND_CODE); if the
   received one differs in any entry, the page is out of date and Save is disabled (backendTableProblems). */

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

const own = (o: object, k: string): boolean => Object.prototype.hasOwnProperty.call(o, k);

/** The received backend name table (`keys.catalog` "codes") against this page's: every name with the same code, no
    name more or less. Empty = the same table. */
export function backendTableProblems(received: Readonly<Record<string, string>>): string[] {
  const out: string[] = [];
  for (const [name, code] of Object.entries(received)) {
    const mine = own(BACKEND_TO_CODE, name) ? BACKEND_TO_CODE[name] : undefined;
    if (mine === undefined) out.push(`the key name ${name} is not known to this page`);
    else if (mine !== code) out.push(`the key name ${name} is ${code} for the bot but ${mine} on this page`);
  }
  for (const name of PRESSABLE_NAMES) if (!own(received, name)) out.push(`the key name ${name} is missing from the bot's table`);
  return out;
}
