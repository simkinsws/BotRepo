/* v0.1.7 Restricted Patrol Area step 3: the Patrol area editor's page side (src/screens/patrol-area). The model: the
   pointer -> map conversion at several zooms, drawing / moving / resizing clamped to the map as msbot/patrol_area.py
   clamps (reference values computed by Python's clamp_to_map on the synthetic map of tests/test_patrol_area.py), the
   unsaved-change rule, the replies read as the app sends them, the outcome texts (never "saved" unless the app read the
   file back). The dialog's static states: what each shows, and no coordinate, code, pin or path in any text. Run: npm test. */
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import * as M from "../src/screens/patrol-area/model.ts";

const dec = (h: string) => h.replace(/&#x27;/g, "'").replace(/&amp;/g, "&").replace(/&quot;/g, "\"");
const text = (h: string) => dec(h).replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();
const src = (p: string) => readFileSync(new URL(p, import.meta.url), "utf8").replace(/\r\n/g, "\n");
const count = (h: string, re: RegExp) => (h.match(re) ?? []).length;
const between = (h: string, a: string, b?: string) => { const i = h.indexOf(a); assert.ok(i >= 0, a); const j = b ? h.indexOf(b, i) : h.length; return h.slice(i, j < 0 ? h.length : j); };

async function render(): Promise<Record<string, string>> {
  const { renderCases } = await import("./design-system/render.mjs");
  return (await renderCases(undefined, "../patrol-area/cases.tsx")) as Record<string, string>;
}

const G: M.GeometryInfo = { extent: [0, 0, 100, 60], min: [4, 1], floorPlatform: [0, 1, 2, 3] };
const close = (a: number[], b: number[], eps = 1e-9) => a.length === b.length && a.every((v, i) => Math.abs(v - b[i]) <= eps);

// ================================================================================================ pointer -> map
test("pointer -> map: the inverse of the SVG's screen matrix, exact at every zoom, scroll and offset", () => {
  for (const zoom of [0.25, 0.5, 1, 1.25, 2.5, 8, 16]) {
    for (const [ox, oy] of [[0, 0], [212.5, 87], [-430, -1290.25]]) {       // the canvas's place on screen, scrolled
      const m: M.Mat = { a: zoom, b: 0, c: 0, d: zoom, e: ox, f: oy };
      for (const [x, y] of [[0, 0], [15, 25], [99.99, 59.99], [33.333, 7.125]]) {
        const [cx, cy] = M.apply(m, x, y);
        const p = M.toMap(m, cx, cy)!;
        assert.ok(close(p, [x, y], 1e-9), `zoom ${zoom} offset ${ox},${oy}: ${p} vs ${x},${y}`);
      }
    }
  }
  // a matrix with rotation / skew (the inverse is the full affine inverse, not a division by the zoom)
  const m: M.Mat = { a: 2, b: 0.5, c: -0.25, d: 3, e: 40, f: -7 };
  const p = M.toMap(m, ...M.apply(m, 12.5, 41));
  assert.ok(close(p!, [12.5, 41], 1e-9));
  assert.equal(M.toMap({ a: 0, b: 0, c: 0, d: 0, e: 1, f: 1 }, 5, 5), null);          // degenerate: no position
});

// ================================================================================================ the rectangle
test("clampToMap mirrors patrol_area.clamp_to_map (values from Python on the same map)", () => {
  const cases: [M.Rect, boolean, M.Rect][] = [
    [[15, 25, 60, 55], false, [15, 25, 60, 55]], [[-20, 25, 60, 55], false, [0, 25, 60, 55]], [[60, 55, 15, 25], false, [15, 25, 60, 55]],
    [[10, 10, 11, 10.5], false, [8.5, 9.75, 12.5, 10.75]], [[-5, -5, -1, -1], false, [0, 0, 4, 1]], [[98, 59, 99, 60], false, [96, 59, 100, 60]],
    [[90, 50, 130, 70], true, [60, 40, 100, 60]], [[-30, -10, 10, 5], true, [0, 0, 40, 15]], [[0, 0, 300, 200], true, [0, 0, 100, 60]],
    [[12.345, 1.111, 40.006, 9.999], false, [12.35, 1.11, 40.01, 10]],
  ];
  for (const [r, keep, want] of cases) assert.deepEqual(M.clampToMap(r, G, keep), want, `${r} ${keep}`);
});

test("draw, move and resize stay on the map and never below the minimum size", () => {
  assert.deepEqual(M.drawRect([80, 50], [10, 5], G), [10, 5, 80, 50]);                    // dragged up-left
  assert.deepEqual(M.drawRect([90, 50], [140, 90], G), [90, 50, 100, 60]);                // clipped to the picture
  assert.deepEqual(M.drawRect([50, 30], [50.5, 30], G), [48.25, 29.5, 52.25, 30.5]);      // grown to 4 x 1 round its centre
  assert.deepEqual(M.moveRect([15, 25, 60, 55], 70, 30, G), [55, 30, 100, 60]);          // kept whole, size kept
  assert.deepEqual(M.moveRect([15, 25, 60, 55], -40, -40, G), [0, 0, 45, 30]);
  const r: M.Rect = [20, 20, 60, 40];
  assert.deepEqual(M.resizeRect(r, "se", [80, 55], G), [20, 20, 80, 55]);
  assert.deepEqual(M.resizeRect(r, "nw", [-10, -10], G), [0, 0, 60, 40]);                 // the dragged corner stops at the picture
  assert.deepEqual(M.resizeRect(r, "e", [5, 99], G), [20, 20, 24, 40]);                   // past the other edge: stops at 4 px
  assert.deepEqual(M.resizeRect(r, "n", [0, 45], G), [20, 39, 60, 40]);                   // 1 px high at least, the bottom stays
  assert.deepEqual(M.resizeRect(r, "s", [999, 50], G), [20, 20, 60, 50]);                 // an edge handle moves one edge only
  for (const h of M.HANDLES) {
    const out = M.resizeRect(r, h, [-500, 900], G);
    assert.ok(out[0] >= 0 && out[1] >= 0 && out[2] <= 100 && out[3] <= 60 && out[2] - out[0] >= 4 && out[3] - out[1] >= 1, `${h}: ${out}`);
  }
});

test("handles: eight, at the corners and edge middles; a press grabs the nearest within reach, else inside or nothing", () => {
  const r: M.Rect = [20, 20, 60, 40];
  assert.deepEqual(M.HANDLES.map((h) => M.handlePoint(r, h)), [[20, 20], [40, 20], [60, 20], [60, 30], [60, 40], [40, 40], [20, 40], [20, 30]]);
  assert.equal(M.grabAt(r, [21, 19], 2), "nw");
  assert.equal(M.grabAt(r, [59, 31], 2), "e");
  assert.equal(M.grabAt(r, [40, 30], 2), "inside");
  assert.equal(M.grabAt(r, [70, 30], 2), null);
  assert.equal(M.grabAt(null, [40, 30], 2), null);
  // at a low zoom the reach (8 CSS px) is many map px: the nearest handle wins
  assert.equal(M.grabAt([20, 20, 24, 21], [23.9, 21], 8 / 0.5), "se");
});

test("Select platform: the nearest walkable floor within reach (walls are skipped), and its platform's floors", () => {
  const floors = [[0, 50, 100, 50], [20, 30, 50, 30], [70, 40, 72, 40], [55, 20, 80, 25], [10, 0, 10, 60]];
  assert.equal(M.nearestFloor(floors, [30, 31], 2), 1);
  assert.equal(M.nearestFloor(floors, [67.5, 23], 1), 3);                                 // on the slope
  assert.equal(M.nearestFloor(floors, [10, 20], 3), null);                                // only a wall there
  assert.equal(M.nearestFloor(floors, [30, 40], 2), null);
  const g = { ...G, floorPlatform: [0, 1, 2, 3, 0] };
  assert.deepEqual([...M.platformFloors(g, 0, 5)], [0, 4]);
  assert.deepEqual([...M.platformFloors(g, 0, 4)], []);                                   // another floor list: nothing guessed
  const v: M.Validation = { status: "ok", rect: [0, 0, 1, 1], findings: [], platforms: [{ id: 1, state: "full" }, { id: 3, state: "partial" }] };
  assert.deepEqual(M.floorStates(G, v, 4), [null, "full", null, "partial"]);
  assert.deepEqual(M.floorStates(G, null, 4), [null, null, null, null]);
  assert.deepEqual(M.floorStates(G, v, 5), [null, null, null, null, null]);
});

// ================================================================================================ saved vs edited
test("unsaved changes: any difference from the saved area (none on both sides is no change)", () => {
  assert.equal(M.isDirty(null, null), false);
  assert.equal(M.isDirty(null, [1, 2, 3, 4]), true);
  assert.equal(M.isDirty([1, 2, 3, 4], null), true);
  assert.equal(M.isDirty([1, 2, 3, 4], [1, 2, 3, 4.001]), false);                        // below the stored precision
  assert.equal(M.isDirty([1, 2, 3, 4], [1, 2, 3, 4.01]), true);
});

test("Save and Clear: when they are possible, and the reason when not", () => {
  const L = (over: Partial<M.Loaded> = {}): M.Loaded => ({ state: "none", note: null, rect: null, validation: null, review: false, running: false, geometry: G, used: false, ...over });
  const R: M.Rect = [15, 25, 60, 55];
  const ok: M.Validation = { status: "ok", rect: R, findings: [], platforms: [] };
  const err: M.Validation = { status: "error", rect: R, findings: [{ level: "error", code: "no_platform", text: "No platform is inside the rectangle." }], platforms: [] };
  assert.equal(M.saveReason(L(), true, R, ok, R), null);
  assert.equal(M.saveReason(L(), true, R, null, null), null);                             // not checked yet: Python checks at Save
  assert.match(M.saveReason(L(), true, null, null, null)!, /^Draw an area first/);
  assert.equal(M.saveReason(L({ state: "ok", rect: R }), true, R, ok, R), "There are no changes to save.");
  assert.equal(M.saveReason(L({ state: "ok", rect: R, review: true }), true, R, ok, R), null);   // map data changed: save again
  assert.equal(M.saveReason(L(), true, R, err, R), "The area cannot be saved yet. No platform is inside the rectangle.");
  assert.equal(M.saveReason(L(), true, R, err, [1, 1, 9, 9]), null);                       // an older check does not block
  assert.equal(M.saveReason(L({ running: true }), true, R, ok, R), M.RUNNING_TEXT);
  assert.equal(M.saveReason(L({ state: "other_schema" }), true, R, ok, R), M.READ_ONLY);
  assert.equal(M.saveReason(L(), false, R, ok, R), M.NO_PICTURE);
  assert.equal(M.saveReason(L({ state: "no_geometry", geometry: null }), true, R, ok, R), "A patrol area cannot be used on this map.");
  assert.equal(M.saveReason(null, true, R, ok, R), M.LOADING);
  assert.equal(M.canClear(L(), true, null), false);
  assert.equal(M.canClear(L(), true, R), true);
  assert.equal(M.canClear(L({ state: "ok", rect: R }), true, null), true);
  assert.equal(M.canClear(L({ state: "unreadable" }), true, null), true);
  assert.equal(M.canClear(L({ state: "other_schema" }), true, null), false);
  assert.equal(M.canClear(L({ state: "ok", rect: R, running: true }), true, R), false);
});

// ================================================================================================ replies
test("the get reply is read as the app sends it; a state that needs geometry without it is no geometry", () => {
  const geometry = { extent: [0, 0, 100, 60], min: [4, 1], floor_platform: [0, 1, 2, 3] };
  const v = { status: "ok", findings: [{ level: "ok", code: "platforms_inside", text: "1 platform is inside." }], rect: [1, 2, 30, 40], platforms: [{ id: 1, state: "full" }] };
  const l = M.asLoaded({ state: "ok", note: null, rect: [1, 2, 30, 40], validation: v, review: true, running: false, geometry })!;
  assert.deepEqual(l, { state: "ok", note: null, rect: [1, 2, 30, 40], review: true, running: false, used: false,
    validation: { status: "ok", findings: v.findings, rect: [1, 2, 30, 40], platforms: [{ id: 1, state: "full" }] }, geometry: G });
  assert.equal(M.asLoaded({ state: "none", geometry, used: true })!.used, true);
  for (const u of [undefined, "yes", 1, null]) assert.equal(M.asLoaded({ state: "none", geometry, used: u })!.used, false, String(u));
  assert.equal(M.asLoaded({ state: "none", geometry: null })!.state, "no_geometry");
  assert.equal(M.asLoaded({ state: "unreadable", note: "x", rect: [1, 2, 3, 4], geometry })!.rect, null);   // only a loaded area has one
  for (const bad of [null, [], "x", { state: "deleted", geometry }, { geometry }]) assert.equal(M.asLoaded(bad), null, JSON.stringify(bad));
  assert.equal(M.parseDetail("open a map first"), null);
  assert.equal(M.parseDetail("{ broken"), null);
  assert.deepEqual(M.parseDetail('{"outcome": "verified"}'), { outcome: "verified" });
  assert.equal(M.asValidation({ status: "fine", findings: [], platforms: [] }), null);
  assert.deepEqual(M.asValidation({ status: "error", findings: [{ level: "bad" }, { level: "error", code: "x", text: "t" }], platforms: [{ id: "1" }], rect: null }),
    { status: "error", findings: [{ level: "error", code: "x", text: "t" }], platforms: [], rect: null });
});

test("Save / Clear outcomes: 'saved' only when the app read the file back; every failure says what is known", () => {
  const j = (o: unknown) => JSON.stringify(o);
  assert.deepEqual(M.outcomeMessage(true, j({ outcome: "verified", state: "ok" }), "save"), { tone: "success", text: "Saved. Smart Patrol does not use the area yet." });
  assert.deepEqual(M.outcomeMessage(true, j({ outcome: "verified", state: "cleared" }), "clear"),
    { tone: "success", text: "The patrol area is removed. Smart Patrol uses the whole map." });
  const ns = M.outcomeMessage(false, j({ outcome: "not_saved", reason: "Not saved: the patrol area could not be written. The saved area is unchanged." }), "save");
  assert.deepEqual(ns, { tone: "danger", text: "Not saved: the patrol area could not be written. The saved area is unchanged." });
  assert.equal(M.outcomeMessage(false, j({ outcome: "unverified", reason: "Not confirmed: x" }), "save").text, "Not confirmed: x");
  assert.deepEqual(M.outcomeMessage(false, j({ outcome: "refused", code: "running", reason: "Smart Patrol is running. Stop it first." }), "save"),
    { tone: "warning", text: "Not saved. Smart Patrol is running. Stop it first." });
  for (const d of ["no reply from the app", "a question is open", "too many commands", ""]) {
    for (const what of ["save", "clear"] as const) {
      const m = M.outcomeMessage(false, d, what);
      assert.equal(m.tone, "danger");
      assert.match(m.text, /^No answer from the app: the area may not be (saved|removed)\. Open this window again to check\.$/);
    }
  }
  // an "ok" without a verified outcome is not a save
  assert.equal(M.outcomeMessage(true, j({ outcome: "unverified" }), "save").tone, "danger");
  for (const t of [ns.text, M.NOT_USED, M.WHOLE_MAP_TEXT, M.REVIEW_TEXT]) assert.doesNotMatch(t, /\d|\.json|pin|code/);
});

test("a saved but unused file is never described as 'no area is saved'", () => {
  assert.equal(M.areaLines(null, null, null)[0].text, M.WHOLE_MAP_TEXT);
  assert.equal(M.areaLines(null, null, null, false, "none")[0].text, M.WHOLE_MAP_TEXT);
  for (const s of ["unreadable", "other_schema"] as const) {
    const t = M.areaLines(null, null, null, false, s)[0].text;
    assert.doesNotMatch(t, /No patrol area is saved/);
    assert.match(t, /whole map/);
    assert.doesNotMatch(t, /\d|\.json|pin|code/);
  }
});

test("the Farming row's line and the state banners say what is true for each state", () => {
  const L = (over: Partial<M.Loaded>): M.Loaded => ({ state: "none", note: null, rect: null, validation: null, review: false, running: false, geometry: G, used: false, ...over });
  assert.deepEqual(M.entrySummary(L({}), false), { text: "Whole map.", tone: null });
  assert.deepEqual(M.entrySummary(L({ state: "cleared" }), false), { text: "Whole map.", tone: null });
  assert.deepEqual(M.entrySummary(L({ state: "ok", rect: [1, 1, 9, 9] }), false), { text: "Area saved - not used by Smart Patrol yet.", tone: "success" });
  assert.equal(M.entrySummary(L({ state: "ok", rect: [1, 1, 9, 9], review: true }), false).text, "Map data changed - review the area.");
  assert.equal(M.entrySummary(L({ state: "unreadable" }), false).text, "The saved area cannot be read - the whole map is used.");
  assert.equal(M.entrySummary(L({ state: "other_schema" }), false).text, "Saved by a newer version - the whole map is used.");
  assert.equal(M.entrySummary(L({ state: "no_geometry", geometry: null }), false).text, "Not available for this map.");
  assert.equal(M.entrySummary(null, true).text, "Not available right now.");
  assert.equal(M.stateBanner(L({})), null);
  assert.equal(M.stateBanner(L({ state: "ok", rect: [1, 1, 9, 9] })), null);
  assert.equal(M.stateBanner(L({ state: "ok", rect: [1, 1, 9, 9], review: true }))!.title, "Map data changed - review the area");
  assert.match(M.stateBanner(L({ state: "other_schema", note: "Saved by a newer version." }))!.text, /cannot be changed in this version/);
});

test("once Smart Patrol uses the area: the texts say so, and a file it cannot use stops the Start (OD-3, OD-9)", () => {
  const L = (over: Partial<M.Loaded>): M.Loaded => ({ state: "none", note: null, rect: null, validation: null, review: false, running: false, geometry: G, used: true, ...over });
  const j = (o: unknown) => JSON.stringify(o);
  assert.equal(M.notice(L({})), M.USED);
  assert.equal(M.notice(L({ used: false })), M.NOT_USED);
  assert.equal(M.notice(null), M.NOT_USED);
  assert.deepEqual(M.entrySummary(L({}), false), { text: "Whole map.", tone: null });
  assert.deepEqual(M.entrySummary(L({ state: "ok", rect: [1, 1, 9, 9] }), false), { text: "Area saved - Smart Patrol farms inside it.", tone: "success" });
  assert.equal(M.entrySummary(L({ state: "ok", rect: [1, 1, 9, 9], review: true }), false).text, "Map data changed - review and save the area again.");
  assert.equal(M.entrySummary(L({ state: "unreadable" }), false).text, "The saved area cannot be read - Smart Patrol does not start until you fix it.");
  assert.equal(M.entrySummary(L({ state: "other_schema" }), false).text, "Saved by a newer version - Smart Patrol does not start on this map.");
  assert.equal(M.stateBanner(L({ state: "ok", rect: [1, 1, 9, 9], review: true }))!.text, `${M.REVIEW_TEXT} Until then Smart Patrol does not start on this map.`);
  const newer = "The patrol area for this map was saved by a newer version of the bot. It is kept unchanged, and Smart Patrol does not start on this map until the newer version changes or clears it.";
  const nb = M.stateBanner(L({ state: "other_schema", note: newer }))!;
  assert.equal(nb.text, `${newer} ${M.READ_ONLY}`);                       // one message (review M4), never "ignores"
  assert.equal(nb.tone, "warning");
  assert.match(M.USED_FILE_TEXT.other_schema!, /kept unchanged, so Smart Patrol does not start on this map until the newer version changes or clears it\./);
  assert.deepEqual(M.outcomeMessage(true, j({ outcome: "verified", state: "ok" }), "save", true),
    { tone: "success", text: "Saved. Smart Patrol farms inside this area from the next Start." });
  assert.deepEqual(M.outcomeMessage(true, j({ outcome: "verified", state: "cleared" }), "clear", true),
    { tone: "success", text: "The patrol area is removed. Smart Patrol uses the whole map." });
  assert.equal(M.areaLines(null, null, null, false, "none", true)[0].text, M.WHOLE_MAP_TEXT);
  for (const s of ["unreadable", "other_schema"] as const) {
    const t = M.areaLines(null, null, null, false, s, true)[0].text;
    assert.match(t, /does not start on this map/);
    assert.doesNotMatch(t, /whole map|No patrol area is saved|\d|\.json|pin|code/);
  }
  for (const t of [M.USED, ...Object.values(M.USED_FILE_TEXT)]) assert.doesNotMatch(t!, /\d|\.json|pin|code/);
});

test("zoom: fit, steps between the fitted zoom and 16x", () => {
  assert.equal(M.fitZoom(600, 360, 100, 60), 6);
  assert.equal(M.fitZoom(600, 360, 246, 100), 600 / 246);
  assert.equal(M.fitZoom(0, 0, 100, 60), 1);
  assert.equal(M.zoomStep(6, 1, 6), 7.5);
  assert.equal(M.zoomStep(15, 1, 6), 16);
  assert.equal(M.zoomStep(1.1, -1, 6), 1);                                                 // never below 1 or the fit, whichever is smaller
  assert.equal(M.zoomStep(0.5, -1, 0.4), 0.4);
  assert.equal(M.zoomLabel(2.4390243), "244 %");
});

// ================================================================================================ the dialog's states
const INTERNAL = /g1:|\.json|patrol_area|map_settings|\b(pin_changed|platforms_inside|platform_sliver|too_small|other_schema|no_geometry|not_saved|unverified)\b|\[|\d+\.\d+|\b(15|25|60|55|40|90|45)\b/;
/** the opening tag of the one button whose visible name is `label` */
function button(h: string, label: string): string {
  const all = [...h.matchAll(/(<button\b[^>]*>)([^]*?)<\/button>/g)]
    .filter((m) => text(m[2].replace(/<span[^>]*hidden=""[^>]*>[^<]*<\/span>/g, "")) === label);
  assert.equal(all.length, 1, `one "${label}" button`);
  return all[0][1];
}
const pressed = (h: string, label: string) => /aria-pressed="true"/.test(button(h, label));
const disabledBtn = (h: string, label: string) => /aria-disabled="true"|\sdisabled=""/.test(button(h, label));

test("every state: the runtime notice, a title, and no coordinate, code, pin or path in any text", async () => {
  const c = await render();
  for (const [k, h] of Object.entries(c)) {
    if (k.startsWith("entry")) continue;
    const t = text(h);
    assert.ok(t.startsWith("Patrol area Synthetic Forest"), `${k}: ${t.slice(0, 60)}`);
    assert.ok(t.includes(k.startsWith("used") ? M.USED : M.NOT_USED), `${k}: the runtime notice`);
    assert.ok(!t.includes(k.startsWith("used") ? M.NOT_USED : M.USED), `${k}: one notice only`);
    assert.doesNotMatch(t.replace(/\d+ %/, ""), INTERNAL, k);
    assert.doesNotMatch(h, /data-ds-tip="[^"]*(?:\d+\.\d+|\[)[^"]*"/, `${k}: a tooltip with coordinates`);
  }
});

test("no area: whole map, Draw selected, Save waits for an area", async () => {
  const h = (await render())["no area"];
  assert.match(text(h), /Selected area Whole map No patrol area is saved, so Smart Patrol uses the whole map\./);
  assert.ok(pressed(h, "Draw"));
  assert.ok(disabledBtn(h, "Save area") && disabledBtn(h, "Clear area"));
  assert.match(h, /<svg[^>]*class="patrol-area-map"[^>]*data-mode="draw"/);
  assert.equal(count(h, /class="patrol-area-rect"/g), 1);                                  // the legend's only
  assert.equal(count(h, /class="patrol-area-handle"/g), 0);
  assert.doesNotMatch(h, /Unsaved changes/);
  assert.match(h, />Close</);
});

test("a saved area: Saved, Python's findings, platforms fully / partly inside, eight handles, Save waits for a change", async () => {
  const h = (await render())["saved area"];
  assert.match(text(h), /Selected area Saved 2 platforms are inside \(1 of them only partly\)\./);
  const map = between(h, 'class="patrol-area-map"', "</svg>");
  assert.deepEqual([...map.matchAll(/class="patrol-area-floor" data-state="([a-z]+)"/g)].map((m) => m[1]), ["partial", "full", "out", "out"]);
  assert.equal(count(map, /class="patrol-area-handle"/g), 8);
  assert.equal(count(map, /class="patrol-area-rect"/g), 1);
  assert.equal(count(map, /class="patrol-area-shade"/g), 1);
  assert.ok(pressed(h, "Move"));
  assert.ok(disabledBtn(h, "Save area"));
  assert.match(h, /data-ds-tip="There are no changes to save\."/);
  assert.ok(!disabledBtn(h, "Clear area"));
});

test("a drawn area: Unsaved changes, Cancel, Save enabled; a stale check shows 'Checking', never the old findings", async () => {
  const c = await render();
  const h = c["drawn, unsaved, partly inside"];
  assert.match(text(h), /Selected area Not saved yet 3 platforms are inside \(2 of them only partly\)\. Only a small piece of 1 platform is inside\./);
  assert.match(between(h, "ds-dialog__foot"), /Unsaved changes/);
  assert.match(between(h, "ds-dialog__foot"), />Cancel</);
  assert.ok(!disabledBtn(h, "Save area"));
  const stale = c["drawn, still checking"];
  assert.match(text(stale), /Not saved yet Checking the area\.\.\./);
  assert.doesNotMatch(text(stale), /platforms are inside/);
  assert.equal(count(between(stale, 'class="patrol-area-map"', "</svg>"), /data-state="(?:full|partial)"/g), 0);
  const small = c["drawn, too small"];
  assert.ok(disabledBtn(small, "Save area"));
  assert.match(small, /data-ds-tip="The area cannot be saved yet\. The rectangle is too small\./);
});

test("Select platform: the tool pressed, the hovered platform's floors marked, no handles", async () => {
  const h = (await render())["select platform"];
  assert.ok(pressed(h, "Select platform"));
  const map = between(h, 'class="patrol-area-map"', "</svg>");
  assert.match(map, /data-mode="select"/);
  assert.deepEqual([...map.matchAll(/data-state="([a-z]+)"( data-hover="")?/g)].map((m) => m[1] + (m[2] ? "+hover" : "")), ["out", "full", "out", "out+hover"]);
  assert.equal(count(map, /class="patrol-area-handle"/g), 0);
  assert.match(text(h), /Click a platform to make the area just that platform\./);
});

test("map data changed: the review banner, and Save is possible without another change", async () => {
  const h = (await render())["map data changed"];
  assert.match(text(h), /Map data changed - review the area\. The map's data was updated after this area was saved\./);
  assert.match(text(h), /Review needed/);
  assert.ok(!disabledBtn(h, "Save area"));
});

test("unreadable, newer version, no geometry, running, loading, no picture: honest and (where needed) read only", async () => {
  const c = await render();
  assert.match(text(c["unreadable"]), /The saved area cannot be read\. The saved patrol area for this map cannot be read, so it is ignored and the whole map is used\./);
  assert.ok(!disabledBtn(c["unreadable"], "Clear area"));
  const nv = c["newer version"];
  assert.match(text(nv), /Saved by a newer version\. The patrol area was saved by a newer version of the bot; this version does not overwrite it\. You can look at the map, but this area cannot be changed in this version\./);
  for (const b of ["Draw", "Move", "Select platform", "Save area", "Clear area"]) assert.ok(disabledBtn(nv, b), `newer version: ${b}`);
  assert.match(nv, /data-mode="view"/);
  const ng = c["no geometry"];
  assert.match(text(ng), /Not available for this map\. This map has no map geometry, so a patrol area cannot be used on it\./);
  assert.doesNotMatch(ng, /class="patrol-area-map"/);
  assert.ok(disabledBtn(ng, "Save area"));
  const run = c["running"];
  assert.match(text(run), /Smart Patrol is running - stop it to change the patrol area\./);
  for (const b of ["Draw", "Save area", "Clear area"]) assert.ok(disabledBtn(run, b), `running: ${b}`);
  assert.equal(count(run, /class="patrol-area-handle"/g), 0);
  assert.match(text(c["loading"]), /Loading the map\.\.\./);
  assert.match(text(c["no picture"]), /Loading the map\.\.\./);
});

test("outcome messages are shown as status; zoom sizes the map; the Farming row", async () => {
  const c = await render();
  assert.match(c["save not written"], /class="patrol-area-msg" data-tone="danger" role="status"[^]*Not saved: the patrol area could not be written\. The saved area is unchanged\./);
  assert.match(c["saved message"], /data-tone="success" role="status"[^]*Saved\. Smart Patrol does not use the area yet\./);
  assert.match(c["zoomed"], /class="patrol-area-map" viewBox="0 0 100 60" style="width:800px;height:480px"/);
  assert.match(text(c["zoomed"]), /800 %/);
  assert.match(c["no area"], /style="width:573\.33+\d*px;height:344px"/);                  // fitted into the box minus its room
  assert.match(text(c["no area"]), /573 %/);
  assert.match(text(c["entry"]), /Patrol area Where Smart Patrol may farm on this map\. Loading\.\.\. Edit patrol area/);
  assert.match(c["entry"], /role="status"/);
  assert.ok(disabledBtn(c["entry, no map"], "Edit patrol area"));
  assert.match(text(c["entry, no map"]), /Choose your map first\./);
});

test("the dialog is a portal in its own scope with its own tooltip layer, no animation, tokens only (design-system guard)", () => {
  const s = src("../src/screens/patrol-area/PatrolAreaDialog.tsx");
  assert.match(s, /createPortal\(\s*<DsContext\.Provider value=\{false\}>\s*<DsScope className="km-editor patrol-area-scope">/);
  const css = src("../src/screens/patrol-area/patrolArea.css");
  assert.match(css, /\.patrol-area-scope \.ds-dialog,\n\.patrol-area-scope \.ds-dialog-backdrop \{ animation: none; \}/);
  assert.doesNotMatch(css, /backdrop-filter|blur\(|@keyframes|transition/);
  // the farming page mounts the row in its Session panel with its own field label
  assert.match(src("../src/screens/farming.tsx"), /<PatrolAreaEntry map=\{d\.values_for \?\? null\} label=\{<FieldLabel text="Patrol area" info=\{TIP\.patrolArea\} \/>\} \/>/);
});
