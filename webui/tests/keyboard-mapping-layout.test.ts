/* Keyboard Mapping prototype: the 104-key ANSI layout (spec 7.3). Run: npm test. */
import "./keyboard-mapping.resolve.ts";
import { test } from "node:test";
import assert from "node:assert/strict";

const L = await import("../src/features/keyboard-mapping/state/keyboardLayout.ts");
const { KEYS, KEY_BY_ID, SECTION_UNITS, SECTION_ROWS, HOTBAR_KEYS, RESERVED_KEYS, isReserved, displayKey } = L;

test("104 keys, every id unique", () => {
  assert.equal(KEYS.length, 104);
  assert.equal(new Set(KEYS.map((k) => k.id)).size, 104);
  assert.equal(KEY_BY_ID.size, 104);
  const per = { main: 0, nav: 0, numpad: 0 } as Record<string, number>;
  for (const k of KEYS) per[k.section]++;
  // main: Esc + F1-F12 + 61 alphanumeric; navigation: PrtSc / ScrLk / Pause + 6 + 4 arrows; keypad 17
  assert.deepEqual(per, { main: 74, nav: 13, numpad: 17 });
});

test("left / right modifiers, Enter / Numpad Enter and digits / numpad digits have distinct identities", () => {
  for (const id of ["ShiftLeft", "ShiftRight", "ControlLeft", "ControlRight", "AltLeft", "AltRight", "MetaLeft",
    "MetaRight", "ContextMenu", "Enter", "NumpadEnter", "Escape", "PrintScreen", "ScrollLock", "Pause", "Insert", "Home",
    "PageUp", "Delete", "End", "PageDown", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "NumLock", "Space",
    "Backspace", "Tab", "CapsLock"]) assert.ok(KEY_BY_ID.has(id), id);
  for (let d = 0; d <= 9; d++) {
    assert.equal(KEY_BY_ID.get(`Digit${d}`)!.section, "main");
    assert.equal(KEY_BY_ID.get(`Numpad${d}`)!.section, "numpad");
    assert.notEqual(KEY_BY_ID.get(`Digit${d}`)!.display, KEY_BY_ID.get(`Numpad${d}`)!.display);
  }
  for (let f = 1; f <= 12; f++) assert.ok(KEY_BY_ID.has(`F${f}`));
  for (const c of "ABCDEFGHIJKLMNOPQRSTUVWXYZ") assert.ok(KEY_BY_ID.has(`Key${c}`), c);
  // the same legend on different keys never shares an id
  assert.equal(KEY_BY_ID.get("ShiftLeft")!.label, KEY_BY_ID.get("ShiftRight")!.label);
  assert.notEqual(KEY_BY_ID.get("ShiftLeft")!.display, KEY_BY_ID.get("ShiftRight")!.display);
  assert.equal(displayKey("NumpadEnter"), "Num Enter");
  assert.equal(displayKey("Enter"), "Enter");
});

test("unit widths follow the spec table", () => {
  const w = (id: string) => KEY_BY_ID.get(id)!.w;
  assert.equal(w("KeyQ"), 1);
  assert.equal(w("Tab"), 1.5);
  assert.equal(w("Backslash"), 1.5);
  assert.equal(w("CapsLock"), 1.75);
  assert.equal(w("Backspace"), 2);
  assert.equal(w("Enter"), 2.25);
  assert.equal(w("ShiftLeft"), 2.25);
  assert.equal(w("ShiftRight"), 2.75);
  for (const id of ["ControlLeft", "ControlRight", "AltLeft", "AltRight", "MetaLeft", "MetaRight", "ContextMenu"]) assert.equal(w(id), 1.25, id);
  assert.equal(w("Space"), 6.25);
  assert.equal(w("Numpad0"), 2);
  assert.equal(KEY_BY_ID.get("NumpadEnter")!.h, 2);
  assert.equal(KEY_BY_ID.get("NumpadAdd")!.h, 2);
});

test("every alphanumeric row is exactly 15 units; sections hold their keys without overlap", () => {
  for (let y = 1; y <= 5; y++) {
    const row = KEYS.filter((k) => k.section === "main" && k.y === y);
    assert.equal(row.reduce((s, k) => s + k.w, 0), 15, `row ${y}`);
  }
  const fn = KEYS.filter((k) => k.section === "main" && k.y === 0);
  assert.equal(Math.max(...fn.map((k) => k.x + k.w)), 15);
  for (const section of ["main", "nav", "numpad"] as const) {
    const cells = new Set<string>();
    for (const k of KEYS.filter((x) => x.section === section)) {
      assert.ok(k.x >= 0 && k.x + k.w <= SECTION_UNITS[section], `${k.id} inside ${section}`);
      assert.ok(k.y >= 0 && k.y + k.h <= SECTION_ROWS, `${k.id} rows`);
      assert.equal((k.x * 4) % 1, 0, `${k.id} on the quarter-unit grid`);
      for (let q = k.x * 4; q < (k.x + k.w) * 4; q++) {
        for (let r = k.y; r < k.y + k.h; r++) {
          const c = `${q}:${r}`;
          assert.ok(!cells.has(c), `${k.id} overlaps at ${c}`);
          cells.add(c);
        }
      }
    }
  }
});

test("F12 is reserved; the hotbar preview uses keys 1..9, 0", () => {
  assert.ok(isReserved("F12"));
  assert.ok("F12" in RESERVED_KEYS);
  assert.ok(!isReserved("F11"));
  assert.ok(!isReserved(null));
  assert.deepEqual(HOTBAR_KEYS.map((k) => KEY_BY_ID.get(k)!.label), ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0"]);
});
