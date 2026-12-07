/* Calibration / Monster Wizard screens: state merging, frame-pixel mapping, number boxes, the safe <b> / <br> reading.
   Run: npm test. */
import { test } from "node:test";
import assert from "node:assert/strict";
import { clickPoint, dragRect, incomplete, merge, richParts, spinInput, toFrame, type CalibState, type WizardState }
  from "../src/screens/calibration/model.ts";

const closed: CalibState = { open: false };

test("merge: a full push replaces, a partial one merges key by key, a closing one closes", () => {
  const full = { open: true, seq: 1, target: "char_left", targets: [], frame: { id: 1 }, templates: [], busy: false };
  let s = merge<CalibState>("calib", closed, full);
  assert.equal(s.target, "char_left");
  s = merge<CalibState>("calib", s, { open: true, seq: 2, target: "hp", busy: true });
  assert.equal(s.target, "hp"); assert.equal(s.busy, true);
  assert.deepEqual(s.frame, { id: 1 });                                   // unchanged parts are kept
  assert.deepEqual(s.targets, []);
  s = merge<CalibState>("calib", s, { open: false, saved: true, message: { id: 3, text: "saved", error: false } });
  assert.deepEqual(s, { open: false, saved: true, message: { id: 3, text: "saved", error: false } });
  s = merge<CalibState>("calib", { ...full }, { open: true, seq: 5, targets: [{ key: "hp" }] });  // a new full push
  assert.equal(s.frame, undefined);
});

test("merge: anything but an open object closes (the hub's clear included)", () => {
  const open = merge<WizardState>("monster", { open: false }, { open: true, steps: ["select"], step: 0 });
  for (const p of [undefined, null, "x", 5, [], { open: "true" }, {}]) assert.equal(merge("monster", open, p).open, false);
});

test("incomplete: a partial push without a full one first (page reloaded) asks for the state", () => {
  const s = merge<CalibState>("calib", closed, { open: true, seq: 9, busy: false });
  assert.equal(incomplete("calib", s), true);
  assert.equal(incomplete("calib", merge<CalibState>("calib", s, { open: true, seq: 10, targets: [] })), false);
  assert.equal(incomplete("monster", { open: true, steps: [] } as WizardState), false);
  assert.equal(incomplete("monster", { open: false }), false);
});

test("toFrame: frame pixels from the shown box, clamped to 0..W / 0..H, floored (ImageView.to_frame)", () => {
  assert.deepEqual(toFrame(0, 0, 400, 300, 800, 600), [0, 0]);
  assert.deepEqual(toFrame(100.4, 50.9, 400, 300, 800, 600), [200, 101]);
  assert.deepEqual(toFrame(-5, 999, 400, 300, 800, 600), [0, 600]);
  assert.deepEqual(toFrame(400, 300, 400, 300, 800, 600), [800, 600]);
  assert.deepEqual(toFrame(10, 10, 0, 0, 800, 600), [0, 0]);              // not laid out yet
});

test("dragRect / clickPoint: >= 2 x 2 is a rectangle (either direction), else a point inside the frame", () => {
  assert.deepEqual(dragRect([10, 20], [12, 22]), [10, 20, 12, 22]);
  assert.deepEqual(dragRect([50, 40], [10, 5]), [10, 5, 50, 40]);
  assert.equal(dragRect([10, 20], [11, 40]), null);
  assert.equal(dragRect([10, 20], [10, 20]), null);
  assert.deepEqual(clickPoint([800, 600], 800, 600), [799, 599]);
  assert.deepEqual(clickPoint([3, 4], 800, 600), [3, 4]);
});

test("spinInput: only a plain finite number inside the box's range", () => {
  const spin: [number, number, number, number] = [0.5, 1, 0.005, 4];
  assert.equal(spinInput("0.85", spin), 0.85);
  assert.equal(spinInput(" 1 ", spin), 1);
  assert.equal(spinInput(".5", spin), 0.5);
  for (const t of ["", "abc", "0.4", "1.01", "NaN", "Infinity", "1e0", "0x1", "0.8.5", "-0.6"]) assert.equal(spinInput(t, spin), null, t);
});

test("richParts: only <b>, </b> and <br> are markup; everything else stays text", () => {
  assert.deepEqual(richParts("<b>pig</b>: 2 picture(s).<br><br>Press <b>Save</b>."), [
    { text: "pig", bold: true }, { text: ": 2 picture(s).", bold: false }, { br: true }, { br: true },
    { text: "Press ", bold: false }, { text: "Save", bold: true }, { text: ".", bold: false }]);
  const evil = "<img src=x onerror=alert(1)><script>x</script><b>a</b>";
  const parts = richParts(evil);
  assert.deepEqual(parts.at(-1), { text: "a", bold: true });
  assert.equal(parts.filter((p) => "text" in p).map((p) => ("text" in p ? p.text : "")).join(""), "<img src=x onerror=alert(1)><script>x</script>a");
  assert.deepEqual(richParts(""), []);
  assert.deepEqual(richParts("a<BR/>b"), [{ text: "a", bold: false }, { br: true }, { text: "b", bold: false }]);
});
