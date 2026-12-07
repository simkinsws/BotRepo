/* Keyboard Mapping prototype: profile JSON import / export, local image checks and the import-suggestion rules.
   Run: npm test. */
import "./keyboard-mapping.resolve.ts";
import { test } from "node:test";
import assert from "node:assert/strict";

const V = await import("../src/features/keyboard-mapping/state/keyboardMappingValidation.ts");
const F = await import("../src/features/keyboard-mapping/state/keyboardMappingFixtures.ts");
const I = await import("../src/features/keyboard-mapping/state/imageValidation.ts");
const R = await import("../src/features/keyboard-mapping/state/keyboardMappingReducer.ts");
import type { DetectedItem } from "../src/features/keyboard-mapping/keyboardMapping.types.ts";

const base = () => F.FIXTURE_PROFILES.find((p) => p.id === "default")!;
const doc = (profile: unknown, over: Record<string, unknown> = {}) =>
  JSON.stringify({ format: V.PROFILE_FORMAT, schemaVersion: 1, profile, ...over });
const err = (text: string) => { const r = V.parseProfileJson(text); assert.equal(r.ok, false, text.slice(0, 80)); return (r as { error: string }).error; };

/* ---------------------------------------------------------------- JSON */

test("export -> import round trip keeps exactly the configuration draft", () => {
  const text = V.exportProfileJson(base());
  for (const word of ["token", "password", "email", "uid", "C:", "\\\\", "log", "image"]) {
    assert.ok(!text.toLowerCase().includes(word.toLowerCase()), word);
  }
  const r = V.parseProfileJson(text);
  assert.ok(r.ok);
  if (!r.ok) return;
  assert.equal(r.profile.name, "Default Profile");
  assert.equal(r.profile.keys["move.up"], "KeyW");
  assert.equal(Object.keys(r.profile.keys).length, 20);
  assert.deepEqual(r.profile.conflicts, []);
});

test("import rejects malformed files with a useful message", () => {
  assert.match(err("{"), /not valid JSON/);
  assert.match(err("[]"), /object/);
  assert.match(err(JSON.stringify({ format: "other", schemaVersion: 1, profile: {} })), /format/);
  assert.match(err(doc({ name: "a", bindings: [] }, { schemaVersion: 2 })), /schema version 2/);
  assert.match(err(doc({ name: "a", bindings: [] }, { schemaVersion: "1" })), /schema version is missing/);
  assert.match(err(doc(null)), /profile object/);
  assert.match(err(doc({ name: 5, bindings: [] })), /name must be text/);
  assert.match(err(doc({ name: "  ", bindings: [] })), /empty/);
  assert.match(err(doc({ name: "n".repeat(61), bindings: [] })), /60/);
  assert.match(err(doc({ name: "a", description: 3, bindings: [] })), /description must be text/);
  assert.match(err(doc({ name: "a", tags: "x", bindings: [] })), /Tags/);
  assert.match(err(doc({ name: "a", bindings: {} })), /must be a list/);
});

test("import rejects unknown actions, duplicates, wrong types, unknown and reserved keys, oversize files", () => {
  assert.match(err(doc({ name: "a", bindings: ["x"] })), /Binding 1 is not an object/);
  assert.match(err(doc({ name: "a", bindings: [{ action: 1, key: "KeyQ" }] })), /action must be text/);
  assert.match(err(doc({ name: "a", bindings: [{ action: "future.teleport", key: "KeyQ" }] })), /unknown or unsupported action/);
  assert.match(err(doc({ name: "a", bindings: [{ action: "skill.1", key: "KeyQ" }, { action: "skill.1", key: "KeyE" }] })),
    /Binding 2: "Skill Slot 1" appears more than once/);
  assert.match(err(doc({ name: "a", bindings: [{ action: "skill.1", key: 81 }] })), /key must be text or null/);
  assert.match(err(doc({ name: "a", bindings: [{ action: "skill.1", key: "Q" }] })), /unknown key "Q"/);
  assert.match(err(doc({ name: "a", bindings: [{ action: "app.settings", key: "F12" }] })), /emergency stop/);
  const big = doc({ name: "a", description: "", bindings: [], pad: "x".repeat(V.PROFILE_JSON_MAX_BYTES) });
  assert.match(err(big), /larger than 64 KiB/);
});

test("import keeps strings as data and reports shared keys for review instead of applying anything", () => {
  const r = V.parseProfileJson(doc({ name: "<img src=x onerror=alert(1)>", bindings: [
    { action: "skill.1", key: "KeyQ" }, { action: "skill.2", key: "KeyQ" }, { action: "skill.3", key: null }] }));
  assert.ok(r.ok);
  if (!r.ok) return;
  assert.equal(r.profile.name, "<img src=x onerror=alert(1)>");
  assert.deepEqual(r.profile.conflicts, [{ keyCode: "KeyQ", actionIds: ["skill.1", "skill.2"] }]);
  assert.equal(r.profile.keys["skill.3"], null);
  // nothing changes until the user imports it under a valid, unique name
  let s = R.initialState();
  const before = s.savedProfiles.length;
  s = R.reducer(s, { type: "importProfile", profile: r.profile, name: "Default Profile" });
  assert.equal(s.savedProfiles.length, before);
  s = R.reducer(s, { type: "importProfile", profile: r.profile, name: "Imported" });
  assert.equal(s.savedProfiles.length, before + 1);
});

/* ---------------------------------------------------------------- images */

const png = (w: number, h: number) => {
  const b = new Uint8Array(33);
  b.set([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0, 0, 0, 13, 0x49, 0x48, 0x44, 0x52]);
  new DataView(b.buffer).setUint32(16, w); new DataView(b.buffer).setUint32(20, h);
  return b;
};
const jpeg = (w: number, h: number) => new Uint8Array([0xff, 0xd8, 0xff, 0xe0, 0x00, 0x04, 0x00, 0x00,
  0xff, 0xc0, 0x00, 0x11, 0x08, h >> 8, h & 255, w >> 8, w & 255, 0x03, 0, 0, 0, 0]);
const webpX = (w: number, h: number) => {
  const b = new Uint8Array(30); const t = new TextEncoder();
  b.set(t.encode("RIFF"), 0); b.set(t.encode("WEBP"), 8); b.set(t.encode("VP8X"), 12);
  b.set([(w - 1) & 255, ((w - 1) >> 8) & 255, (w - 1) >> 16], 24); b.set([(h - 1) & 255, ((h - 1) >> 8) & 255, (h - 1) >> 16], 27);
  return b;
};
const webpL = (w: number, h: number) => {
  const b = new Uint8Array(30); const t = new TextEncoder();
  b.set(t.encode("RIFF"), 0); b.set(t.encode("WEBP"), 8); b.set(t.encode("VP8L"), 12);
  const W = w - 1, H = h - 1;
  b[20] = 0x2f; b[21] = W & 255; b[22] = ((W >> 8) & 0x3f) | ((H & 3) << 6); b[23] = (H >> 2) & 255; b[24] = (H >> 10) & 0x0f;
  return b;
};
const webpLossy = (w: number, h: number) => {
  const b = new Uint8Array(30); const t = new TextEncoder();
  b.set(t.encode("RIFF"), 0); b.set(t.encode("WEBP"), 8); b.set(t.encode("VP8 "), 12);
  b.set([0x9d, 0x01, 0x2a, w & 255, w >> 8, h & 255, h >> 8], 23);
  return b;
};

test("image type comes from the magic bytes, never the name; BMP and others are refused", () => {
  assert.equal(I.sniffImage(png(1, 1)), "png");
  assert.equal(I.sniffImage(jpeg(1, 1)), "jpeg");
  assert.equal(I.sniffImage(webpX(1, 1)), "webp");
  assert.equal(I.sniffImage(new TextEncoder().encode("BM6\0\0\0")), "bmp");
  assert.equal(I.sniffImage(new TextEncoder().encode("GIF89a")), null);
  assert.match((I.checkImageBytes(100, new TextEncoder().encode("BM6\0\0\0")) as { error: string }).error, /BMP/);
  assert.match((I.checkImageBytes(100, new TextEncoder().encode("<svg xmlns")) as { error: string }).error, /Unsupported/);
});

test("header dimensions for PNG, JPEG and the three WebP forms", () => {
  assert.deepEqual(I.headerDimensions(png(1366, 768), "png"), { width: 1366, height: 768 });
  assert.deepEqual(I.headerDimensions(jpeg(800, 600), "jpeg"), { width: 800, height: 600 });
  assert.deepEqual(I.headerDimensions(webpX(4096, 300), "webp"), { width: 4096, height: 300 });
  assert.deepEqual(I.headerDimensions(webpL(1000, 1234), "webp"), { width: 1000, height: 1234 });
  assert.deepEqual(I.headerDimensions(webpLossy(640, 480), "webp"), { width: 640, height: 480 });
  assert.equal(I.headerDimensions(png(1, 1).subarray(0, 20), "png"), null);            // truncated
  assert.equal(I.headerDimensions(new Uint8Array([0xff, 0xd8, 0xff, 0xda, 0, 2]), "jpeg"), null);
});

test("size and dimension limits: 10 MiB, 4096 x 4096, checked before and after decoding", () => {
  assert.deepEqual(I.checkImageBytes(1000, png(4096, 4096)), { ok: true, kind: "png", width: 4096, height: 4096 });
  assert.match((I.checkImageBytes(I.IMAGE_MAX_BYTES + 1, png(10, 10)) as { error: string }).error, /10 MiB/);
  assert.equal(I.checkImageBytes(I.IMAGE_MAX_BYTES, png(10, 10)).ok, true);
  assert.match((I.checkImageBytes(0, png(10, 10)) as { error: string }).error, /empty/);
  assert.match((I.checkImageBytes(1000, png(4097, 10)) as { error: string }).error, /4097 × 10/);
  assert.match((I.checkImageBytes(1000, jpeg(10, 5000)) as { error: string }).error, /maximum/);
  assert.match((I.checkImageBytes(1000, png(0, 10)) as { error: string }).error, /no pixels/);
  assert.equal(I.checkDecoded({ width: 800, height: 600 }, { width: 800, height: 600 }), null);
  assert.equal(I.checkDecoded({ width: 800, height: 600 }, { width: 600, height: 800 }), null);   // EXIF rotation
  assert.match(I.checkDecoded({ width: 800, height: 600 }, { width: 5000, height: 600 })!, /maximum/);
  assert.match(I.checkDecoded({ width: 800, height: 600 }, { width: 801, height: 600 })!, /does not match/);
});

/* ---------------------------------------------------------------- suggestions */

const items = (over: Partial<Record<number, Partial<DetectedItem>>> = {}) =>
  F.DEMO_DETECTED.map((x) => ({ ...x, ...(over[x.slot] ?? {}) }));
const stateOf = (s: { item: DetectedItem; state: string }[], slot: number) => s.find((x) => x.item.slot === slot)!.state;

test("suggestions: nothing applies until the user confirms; unknown stays unknown; empty slots never apply", () => {
  const s = V.evaluateSuggestions(items(), base().bindings);
  assert.equal(stateOf(s, 1), "review");
  assert.equal(stateOf(s, 8), "unknown");
  assert.equal(stateOf(s, 0), "empty");
  assert.deepEqual(V.selectedSuggestions(s), []);
  assert.deepEqual(V.applySuggestions(base().bindings, s), base().bindings);
});

test("suggestions: a confirmed change applies and preserves unrelated assignments", () => {
  const s = V.evaluateSuggestions(items({ 1: { review: "confirmed" }, 9: { review: "confirmed" } }), base().bindings);
  assert.equal(stateOf(s, 1), "unchanged");
  assert.equal(stateOf(s, 9), "ok");                       // Skill Slot 4: 8 -> 9 (9 is free)
  const after = V.applySuggestions(base().bindings, s);
  assert.deepEqual(V.changedActions(base().bindings, after), ["skill.4"]);
  assert.equal(after.find((b) => b.actionId === "skill.4")!.keyCode, "Digit9");
  // excluded = not applied
  const off = V.evaluateSuggestions(items({ 9: { review: "confirmed", include: false } }), base().bindings);
  assert.deepEqual(V.selectedSuggestions(off), []);
});

test("suggestions: no reserved key, no silent overwrite, no unsupported action, no key from a slot position", () => {
  const reserved = V.evaluateSuggestions(items({ 9: { review: "confirmed", keyCode: "F12" } }), base().bindings);
  assert.equal(stateOf(reserved, 9), "reserved");
  // Digit5 belongs to Skill Slot 1: moving Skill Slot 4 there would overwrite it -> conflict, not applied
  const taken = V.evaluateSuggestions(items({ 9: { review: "confirmed", keyCode: "Digit5" } }), base().bindings);
  assert.equal(stateOf(taken, 9), "conflict");
  assert.deepEqual(taken.find((x) => x.item.slot === 9)!.conflictsWith, ["Skill Slot 1"]);
  assert.deepEqual(V.selectedSuggestions(taken), []);
  // ... unless the other action moves away in the same reviewed set (a swap)
  const swap = V.evaluateSuggestions(items({ 9: { review: "confirmed", keyCode: "Digit5" },
    5: { review: "confirmed", keyCode: "Digit8" } }), base().bindings);
  assert.equal(stateOf(swap, 9), "ok");
  assert.equal(stateOf(swap, 5), "ok");
  // a dropped conflicting suggestion cannot leave another one on a shared key (fixpoint)
  const chain = V.evaluateSuggestions(items({ 5: { review: "confirmed", keyCode: "Digit1" },
    9: { review: "confirmed", keyCode: "Digit5" } }), base().bindings);
  assert.equal(stateOf(chain, 5), "conflict");             // 1 is HP Potion's
  assert.equal(stateOf(chain, 9), "conflict");             // so Skill Slot 1 stays on 5
  const after = V.applySuggestions(base().bindings, chain);
  assert.deepEqual(V.findConflicts(after), []);
  // unsupported or unknown classification, no key
  assert.equal(stateOf(V.evaluateSuggestions(items({ 9: { review: "confirmed", actionId: "future.x" } }), base().bindings), 9), "unsupported");
  assert.equal(stateOf(V.evaluateSuggestions(items({ 9: { review: "confirmed", keyCode: null } }), base().bindings), 9), "no-key");
  assert.equal(stateOf(V.evaluateSuggestions(items({ 8: { review: "confirmed" } }), base().bindings), 8), "unknown");
  // the same action proposed twice: ambiguous, neither applies
  const twice = V.evaluateSuggestions(items({ 9: { review: "confirmed" }, 7: { review: "confirmed", actionId: "skill.4", keyCode: "KeyQ" } }), base().bindings);
  assert.equal(stateOf(twice, 9), "conflict");
  assert.equal(stateOf(twice, 7), "conflict");
});

test("reducer: an edited classification needs a new confirmation; apply changes only the draft", () => {
  let s = R.initialState();
  const run = (a: Parameters<typeof R.reducer>[1]) => { s = R.reducer(s, a); return s; };
  run({ type: "detected/load" });
  run({ type: "detected/update", slot: 8, patch: { actionId: "combat.loot" } });
  assert.equal(s.detected.find((x) => x.slot === 8)!.review, "unreviewed");       // classified, not confirmed
  run({ type: "detected/update", slot: 9, patch: { review: "confirmed" } });
  run({ type: "detected/update", slot: 9, patch: { actionId: "skill.3" } });
  assert.equal(s.detected.find((x) => x.slot === 9)!.review, "unreviewed");       // a changed classification resets it
  run({ type: "detected/update", slot: 9, patch: { actionId: "skill.4", review: "confirmed" } });
  run({ type: "suggestions/apply" });
  assert.equal(s.draftProfile!.bindings.find((b) => b.actionId === "skill.4")!.keyCode, "Digit9");
  assert.equal(R.savedOf(s)!.bindings.find((b) => b.actionId === "skill.4")!.keyCode, "Digit8");   // not saved
  run({ type: "detected/update", slot: 8, patch: { actionId: null } });
  assert.equal(s.detected.find((x) => x.slot === 8)!.review, "unknown");
});
