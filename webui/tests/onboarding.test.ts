/* The onboarding wizard (0.1.3 W2): the state reader, the first-run rule, the step navigation, Finish, Fix this, the
   head box rules, and the rendered frame (Finish disabled until ready, Fix this, Desktop and Compact layouts) on mocked
   payloads (tests/onboarding/fixtures.ts mirrors msbot/ui/onboarding_commands.py build_state). Run: npm test. */
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  CLOSED, HEAD_DEFAULT, HEAD_MAX, HEAD_MIN, NEEDS_MAP_NOTE, STEP_IDS, boxAt, boxSize, defaultHeadBox, finishBlocked, fixOf,
  itemsOf, moveBox, navigate, newRequest, nextBlocked, normalize, reachable, resizeBox, shouldAutoOpen, type Nav, type ObState,
} from "../src/screens/onboarding/model.ts";
import {
  LINE_TEXT, LIVE_CMD, LIVE_DONE_CMD, LIVE_CHANNEL, LIVE_HOW, LIVE_PASS_FRAMES, LIVE_TEXT, NO_COUNTS, barVerdict, facingVerdict, liveLines,
  livePass, liveState, overlayOf, partVerdicts, readLive, readResult, refusalExample, templateSizes,
} from "../src/screens/onboarding/model.ts";
import { counts, item, livePush, playerRaw, ready, recordedPush, report, state, testMessage } from "./onboarding/fixtures.ts";
import { readFileSync, readdirSync } from "node:fs";
import { CAP_LABELS, MINIMAP_NOT_FOUND, SAVE_STAY, calibText, customerItem, mapIdentityText, pictureBadge, showFeetDetails } from "../src/screens/onboarding/model.ts";

const S = (o?: Parameters<typeof state>[0]): ObState => {
  const s = normalize(state(o));
  assert.ok(s, "the fixture is understood");
  return s;
};

// ------------------------------------------------------------------------------------------------ the state
test("normalize: the pushed state is read; the nine steps in order are required", () => {
  const s = S();
  assert.equal(s.phase, "main");
  assert.deepEqual(s.steps.map((x) => x.id), STEP_IDS);
  assert.equal(s.steps.find((x) => x.id === "appearance")?.state, "failing");
  assert.equal(s.steps.find((x) => x.id === "name")?.level, "recommended");
  assert.equal(s.items.find((i) => i.id === "character_head")?.fix, "appearance");
  assert.deepEqual(s.client?.size, [800, 600]);
  const raw = state() as { steps: unknown[] };
  for (const bad of [null, "x", {}, { steps: raw.steps.slice(1) }, { steps: [...raw.steps].reverse() }]) assert.equal(normalize(bad), null);
});

test("normalize: fails closed - Finish only on an explicit can_finish in main; unknown levels / statuses count as not ready", () => {
  const raw = state({ items: ready() });
  assert.equal(normalize(raw)?.canFinish, true);
  assert.equal(normalize({ ...raw, can_finish: "yes" })?.canFinish, false);
  assert.equal(normalize({ ...raw, phase: "pre_main" })?.canFinish, false);
  const odd = normalize(state({ items: [{ ...item("x", "X", "weird", "maybe", "nowhere") }] }));
  assert.deepEqual([odd?.items[0].level, odd?.items[0].status, odd?.items[0].fix], ["mandatory", "action_required", null]);
});

// ------------------------------------------------------------------------------------------------ the first-run rule
test("first-run rule: opens once the account allows a session, when Python's rule says so, unless the user closed it", () => {
  const s = S();
  assert.equal(shouldAutoOpen(s, "choose_map", false), true);
  assert.equal(shouldAutoOpen(s, "main", false), true);
  assert.equal(shouldAutoOpen(s, "account", false), false, "never on the account screens");
  assert.equal(shouldAutoOpen(s, null, false), false);
  assert.equal(shouldAutoOpen(s, "main", true), false, "closed by the user: not again in this window");
  assert.equal(shouldAutoOpen(S({ items: ready(), completed: true, autoOpen: false }), "main", false), false, "never forced on a valid setup");
  assert.equal(shouldAutoOpen(null, "main", false), false);
});

test("first-run rule: it starts at the step Python names (the first failing one), valid steps shown as done", () => {
  const s = S({ start: "appearance" });
  const n = navigate(CLOSED, { type: "open" }, s);
  assert.deepEqual([n.open, n.step], [true, "appearance"]);
  for (const id of ["connection", "map", "bars", "keys"]) assert.equal(s.steps.find((x) => x.id === id)?.state, "done", id);
  // at the map chooser Python names a pre-map step and the reason; on Welcome the reason is not shown (owner S2 UX 2)
  const pre = S({ phase: "pre_main", start: "welcome", startNote: "Character head needs your map open: choose your map in the Map step first." });
  const p = navigate(CLOSED, { type: "open" }, pre);
  assert.deepEqual([p.step, p.note], ["welcome", null]);
});

test("requests (Open setup, Fix this): each is handled once", () => {
  const s = S({ request: { id: 3, step: "feet", note: null } });
  assert.deepEqual(newRequest(s, 0), { id: 3, step: "feet", note: null });
  assert.equal(newRequest(s, 3), null);
  assert.equal(newRequest(S({ request: { id: 4, step: "nowhere" } }), 0), null);
  const n = navigate(CLOSED, { type: "open", step: "feet", note: null }, s);
  assert.deepEqual([n.open, n.step, n.note], [true, "feet", null]);
});

// ------------------------------------------------------------------------------------------------ navigation
test("navigation: Next and Back walk the nine steps; Back stops at Welcome, Next at the final check", () => {
  const s = S();
  let n: Nav = navigate(CLOSED, { type: "open", step: "welcome" }, s);
  const seen = [n.step];
  for (let i = 0; i < 12; i++) { n = navigate(n, { type: "next" }, s); seen.push(n.step); }
  assert.deepEqual([...new Set(seen)], STEP_IDS);
  assert.equal(n.step, "final");
  assert.equal(nextBlocked(s, "final"), "This is the last step.");
  for (let i = 0; i < 12; i++) n = navigate(n, { type: "back" }, s);
  assert.equal(n.step, "welcome");
});

test("navigation: at the map chooser the steps after Map cannot be shown; Next from Map says why", () => {
  const pre = S({ phase: "pre_main" });
  assert.equal(reachable(pre, "map").ok, true);
  assert.deepEqual(reachable(pre, "appearance"), { ok: false, why: NEEDS_MAP_NOTE });
  assert.equal(nextBlocked(pre, "connection"), null);
  assert.match(nextBlocked(pre, "map") ?? "", /choose your map/i);
  const atMap = navigate(CLOSED, { type: "open", step: "map" }, pre);
  assert.equal(navigate(atMap, { type: "next" }, pre).step, "map", "Next does not leave the map step before the map is open");
  const fix = navigate(atMap, { type: "go", step: "bars" }, pre);
  assert.equal(fix.step, "map");
  assert.match(fix.note ?? "", /^HP and MP bars: /);
  assert.equal(nextBlocked(S(), "map"), null, "in main it can");
});

test("navigation: Fix this opens the item's step; closing remembers that the user closed it", () => {
  const s = S();
  const head = s.items.find((i) => i.id === "character_head")!;
  assert.equal(fixOf(head), "appearance");
  assert.equal(fixOf(s.items.find((i) => i.id === "hp_bar")!), null, "a ready item has nothing to fix");
  assert.equal(fixOf(s.items.find((i) => i.id === "monster_data")!), null, "no step can fix it");
  let n = navigate(CLOSED, { type: "open", step: "final" }, s);
  n = navigate(n, { type: "go", step: fixOf(head)! }, s);
  assert.deepEqual([n.open, n.step], [true, "appearance"]);
  n = navigate(n, { type: "close" }, s);
  assert.deepEqual([n.open, n.dismissed], [false, true]);
  assert.deepEqual(itemsOf(s, "bars").map((i) => i.id), ["hp_bar", "mp_bar"]);
});

// ------------------------------------------------------------------------------------------------ finish
test("Finish: start_ok AND head, feet, HP bar, MP bar ready; otherwise the items still open are named", () => {
  const set = (id: string, status: string) => ready().map((i) => (i.id === id ? { ...i, status } : i));
  assert.equal(finishBlocked(S({ items: ready() })), null);
  assert.equal(finishBlocked(S()), "Not ready yet: Character head, Character feet.");
  assert.match(finishBlocked(S({ phase: "pre_main", items: ready() })) ?? "", /open your map first/i);
  // the recommended name tag never blocks
  assert.equal(finishBlocked(S({ items: report({ character_head: { status: "ready" }, character_feet: { status: "ready" } }) })), null);
  // (a) an item that needs action and blocks Start (start_ok false) blocks Finish, calibration ready or not
  assert.equal(finishBlocked(S({ items: set("keys", "action_required") })), "Not ready yet: Keys.");
  assert.equal(finishBlocked(S({ items: set("connection", "action_required") })), "Not ready yet: Game connection.");
  // (b) each calibration item must be ready: needing action or not verified both block
  for (const [id, label] of [["character_head", "Character head"], ["character_feet", "Character feet"], ["hp_bar", "HP bar"], ["mp_bar", "MP bar"]] as const) {
    assert.equal(finishBlocked(S({ items: set(id, "action_required") })), `Not ready yet: ${label}.`, `${id} needs action`);
    assert.equal(finishBlocked(S({ items: set(id, "not_verified") })), `Not ready yet: ${label}.`, `${id} not verified`);
  }
  // any other item not verified never blocks (readiness's own rule): Finish is open
  for (const id of ["connection", "map", "minimap", "keys"]) assert.equal(finishBlocked(S({ items: set(id, "not_verified") })), null, id);
  // fails closed: a calibration item missing from the report, start_ok not true, or Python disagreeing
  assert.equal(finishBlocked(S({ items: ready().filter((i) => i.id !== "mp_bar") })), "Not ready yet: mp_bar.");
  const raw = state({ items: ready() }) as { report: Record<string, unknown> };
  assert.equal(finishBlocked(normalize({ ...raw, report: { ...raw.report, start_ok: false } })), "Smart Patrol cannot start yet.");
  assert.equal(finishBlocked(normalize({ ...raw, report: { ...raw.report, start_ok: "true" } })), "Smart Patrol cannot start yet.");
  assert.ok(finishBlocked(normalize({ ...raw, can_finish: false })));
  assert.match(finishBlocked(S({ items: ready(), scope: "error", error: "the readiness check failed (ZeroDivisionError)" })) ?? "", /final check needs/);
  assert.match(finishBlocked(null) ?? "", /not available/);
});

// ------------------------------------------------------------------------------------------------ the head box
test("head box: starts 15 x 15 (recommended), stays inside the picture, 4..80 px each way", () => {
  const d = defaultHeadBox(800, 600);
  assert.deepEqual(boxSize(d), [HEAD_DEFAULT, HEAD_DEFAULT]);
  assert.ok(d[0] >= 0 && d[1] >= 0 && d[2] <= 800 && d[3] <= 600);
  assert.deepEqual(boxSize(resizeBox(d, 200, 1, 800, 600)), [HEAD_MAX, HEAD_MIN]);
  assert.deepEqual(boxSize(boxAt(5, 5, 40, 30, 800, 600)), [40, 30]);
  assert.deepEqual(boxAt(5, 5, 40, 30, 800, 600).slice(0, 2), [0, 0], "kept inside at the corner");
  assert.deepEqual(boxAt(799, 599, 15, 15, 800, 600).slice(2), [800, 600]);
  const m = moveBox(d, 10, -3, 800, 600);
  assert.deepEqual([m[0] - d[0], m[1] - d[1]], [10, -3]);
  assert.deepEqual(boxSize(m), boxSize(d));
  assert.deepEqual(resizeBox([790, 590, 800, 600], 30, 30, 800, 600), [790, 590, 800, 600], "a box cannot grow out of the picture");
});

test("the Keys item's advisory (KM spec 4.3 item 3) is read, and is informational only", () => {
  const text = "Your character was calibrated again, after these keys were saved. If this is a different character, check the keys and Save. "
    + "The previous keys are kept in the calibration backup.";
  const plain = S({ items: ready() });
  const advised = S({ items: ready().map((i) => (i.id === "keys" ? { ...i, advisory: text } : i)) });
  const keys = advised.items.find((i) => i.id === "keys")!;
  assert.equal(keys.advisory, text);
  assert.equal(plain.items.find((i) => i.id === "keys")!.advisory, null);
  assert.equal(S({ items: ready().map((i) => (i.id === "keys" ? { ...i, advisory: 3 as unknown as string } : i)) }).items.find((i) => i.id === "keys")!.advisory, null);
  // nothing else changes: status, Fix this, the step's state, Finish
  assert.deepEqual([keys.status, fixOf(keys)], ["ready", null]);
  assert.deepEqual(advised.steps.map((x) => x.state), plain.steps.map((x) => x.state));
  assert.equal(finishBlocked(advised), null);
});

// ------------------------------------------------------------------------------------------------ rendered (mocked payloads)
const buttons = (h: string) => h.split("<button").slice(1).map((b) => `<button${b.slice(0, b.indexOf("</button>"))}`);
const button = (h: string, text: string) => buttons(h).find((b) => b.replace(/<[^>]+>/g, "").includes(text));

test("render: Finish is disabled (with the reason) until the Finish rule holds; completed shows Close", async () => {
  const { renderCases } = await import("./design-system/render.mjs");
  const c = (await renderCases(undefined, "../onboarding/cases.tsx")) as Record<string, string>;
  const notReady = button(c["final, not ready"], "Finish");
  assert.ok(notReady, "a Finish button");
  assert.match(notReady!, /aria-disabled="true"/);
  assert.match(notReady!, /data-ds-tip="Not ready yet: Character head, Character feet\."/);
  const ok = button(c["final, ready"], "Finish");
  assert.ok(ok && !/aria-disabled|disabled=""/.test(ok), "enabled when ready");
  const nv = button(c["final, map not verified"], "Finish");
  assert.ok(nv && !/aria-disabled|disabled=""/.test(nv), "a not-verified item other than a calibration item never blocks");
  const bar = button(c["final, HP bar not read"], "Finish");
  assert.match(bar ?? "", /aria-disabled="true"/);
  assert.match(bar!, /data-ds-tip="Not ready yet: HP bar\."/);
  // review R-m5: the Finish rule also names an unavailable required part (it blocks too: start_ok)
  assert.match(c["final, HP bar not read"], /no required part needs action or is unavailable, and your character head, feet, HP bar and MP bar are ready/);
  assert.equal(button(c["final, completed"], "Finish"), undefined);
  assert.ok(button(c["final, completed"], "Close"));
  assert.match(c["final, completed"], /Setup complete/);
  assert.match(c["final, not ready"], /Step 9 of 9: Final check/);
});

test("render: the Keys advisory is a note under the item; the badge stays Ready and Finish stays enabled", async () => {
  const { renderCases } = await import("./design-system/render.mjs");
  const c = (await renderCases(undefined, "../onboarding/cases.tsx")) as Record<string, string>;
  const h = c["final, keys advisory"];
  const row = h.slice(h.lastIndexOf('<li class="ob-item"', h.indexOf("Your character was calibrated again")));
  const li = row.slice(0, row.indexOf("</li>"));
  assert.match(li, /class="ob-item__label">Keys</);
  assert.match(li, /<div class="ob-item__meta">Your character was calibrated again on 2026-12-09 21:40, after these keys were saved\./);
  assert.match(li, /data-status="ready"/);
  assert.doesNotMatch(li, /Fix this/);
  assert.equal(li.replace(/<[^>]+>/g, "|").split("|").filter(Boolean).filter((t) => t === "Ready").length, 1);
  const fin = button(h, "Finish");
  assert.ok(fin && !/aria-disabled|disabled=""/.test(fin));
  assert.doesNotMatch(c["final, ready"], /calibrated again/);
});

test("render: the final check lists every item with Fix this for those a step can fix", async () => {
  const { renderCases } = await import("./design-system/render.mjs");
  const c = (await renderCases(undefined, "../onboarding/cases.tsx")) as Record<string, string>;
  const fixes = buttons(c["final, not ready"]).map((b) => b.replace(/<[^>]+>/g, "")).filter((t) => t.startsWith("Fix this"));
  assert.deepEqual(fixes, ["Fix this: Character head", "Fix this: Character feet", "Fix this: Name tag"]);
  assert.deepEqual(buttons(c["final, ready"]).filter((b) => b.includes("Fix this")), []);
  for (const label of ["Game connection", "Monster pictures", "Required", "Recommended", "Optional"]) assert.match(c["final, not ready"], new RegExp(label));
});

test("render: Desktop has the step rail, Compact the step strip; markers and states are words", async () => {
  const { renderCases } = await import("./design-system/render.mjs");
  const c = (await renderCases(undefined, "../onboarding/cases.tsx")) as Record<string, string>;
  const desk = c["welcome, desktop"], comp = c["welcome, compact"];
  assert.match(desk, /data-layout="desktop"/);
  assert.match(desk, /class="ob-rail"/);
  assert.doesNotMatch(desk, /class="ob-strip"/);
  assert.match(comp, /data-layout="compact"/);
  assert.match(comp, /class="ob-strip"/);
  assert.doesNotMatch(comp, /class="ob-rail"/);
  assert.match(comp, /aria-label="6\. Name tag \(recommended\) - Not set yet"/);
  assert.match(desk, /Required/);
  assert.match(desk, /aria-current="step"/);
  assert.equal((desk.match(/class="ob-step__btn"/g) ?? []).length, 9);
  // the welcome step: Start setup, Back disabled
  assert.ok(button(desk, "Start setup"));
  assert.match(button(desk, "Back") ?? "", /disabled=""/);
});

test("render: at the map chooser the steps after Map are marked unavailable with the reason; no state = loading", async () => {
  const { renderCases } = await import("./design-system/render.mjs");
  const c = (await renderCases(undefined, "../onboarding/cases.tsx")) as Record<string, string>;
  const steps = buttons(c["welcome, map chooser"]).filter((b) => b.includes("ob-step__btn"));
  assert.equal(steps.length, 9);
  steps.slice(0, 3).forEach((b) => assert.doesNotMatch(b, /aria-disabled/));
  steps.slice(3).forEach((b) => { assert.match(b, /aria-disabled="true"/); assert.match(b, /needs your map open/); });
  assert.match(c["no state"], /Loading the setup/);
  assert.doesNotMatch(c["welcome, map chooser"], /Emergency stop/, "no e-stop button where no bot runs (the F12 text is shown)");
  assert.match(c["welcome, map chooser"], /Press F12 during a run to stop it at once \(emergency stop\)/);
});

test("W1 R-6 / R-7: the wizard header is an e-stop zone with the app's Emergency stop; an e-stop label is never cut", async () => {
  const { renderCases } = await import("./design-system/render.mjs");
  const c = (await renderCases(undefined, "../onboarding/cases.tsx")) as Record<string, string>;
  const head = (k: string) => c[k].slice(c[k].indexOf("<header"), c[k].indexOf("</header>"));
  for (const k of ["header, e-stop", "header, e-stop compact", "header, latched"]) {
    // R-6: the item picker (placement.ts) keeps out of every [data-estop-zone] rect of its layer: the header is one
    assert.match(head(k), /^<header class="ob-header" data-estop-zone="">/, k);
    assert.match(head(k), /F12 stops a run/, k);
  }
  assert.match(button(head("header, e-stop"), "Emergency stop") ?? "", /data-ds-variant="danger"/);
  assert.ok(button(head("header, latched"), "Reset e-stop"), "latched: the shared Reset e-stop");
  assert.equal(button(head("header, latched"), "Emergency stop"), undefined);
  const fixedHeight = /class="[^"]*(?<![\w-])h-(?:8|9|12)(?![\w-])/;
  for (const k of ["header, e-stop", "header, e-stop compact", "e-stop, legacy", "e-stop, legacy small", "e-stop, legacy big", "e-stop, DS small", "e-stop, DS big"]) {
    const b = button(c[k], "Emergency stop");
    assert.ok(b, k);
    assert.doesNotMatch(b!, /truncate|text-ellipsis|overflow-hidden/, `${k}: the label is never cut`);
    assert.match(b!, /<span class="whitespace-normal">Emergency stop(?: \(F12\))?<\/span>$/, `${k}: the label wraps`);
    if (k !== "e-stop, legacy big") assert.doesNotMatch(b!, fixedHeight, `${k}: no fixed height, the button grows with a wrapped label`);
  }
  // the old fixed 36 px is the small / default button's minimum height; the large one keeps its size (the Dashboard's
  // design-system button unchanged; two lines fit in the legacy 48 px)
  for (const k of ["e-stop, legacy", "e-stop, legacy small", "header, e-stop"]) assert.match(button(c[k], "Emergency stop")!, /class="[^"]*h-auto min-h-9 py-1/, k);
  assert.match(button(c["e-stop, DS small"], "Emergency stop")!, /class="ds-btn ds-btn--danger ds-btn--sm h-auto min-h-9 py-1"/);
  assert.match(button(c["e-stop, DS big"], "Emergency stop")!, /class="ds-btn ds-btn--danger ds-btn--lg"/);
  assert.match(button(c["e-stop, legacy big"], "Emergency stop")!, /class="[^"]*h-12/);
});

// ------------------------------------------------------------------------------------------------ W2 part 2b: checks
test("check result: the 2a Test data is read; older messages without it give null", () => {
  const r = readResult(testMessage());
  assert.deepEqual(r?.player, { facing: "left", x: 400, top: 300, feetY: 362, confidence: 0.9132, status: "OK" });
  assert.deepEqual(r?.name, { x: 401.5, y: 375, dx: 1.5 });
  assert.deepEqual([r?.hp?.percent, r?.mp?.status, r?.frameSize], [87.3, "EMPTY_OR_MISALIGNED", [800, 600]]);
  assert.equal(readResult({ id: 1, error: false, text: "Capture: OK" }), null);
  assert.equal(readResult(testMessage({ player: null }))?.player, null);
});

test("facing check: pass only when the character is found facing the asked way; wrong facing and not found fail", () => {
  assert.deepEqual(facingVerdict(readResult(testMessage()), "left"), { ok: true, text: "Found facing left." });
  const wrong = facingVerdict(readResult(testMessage()), "right");
  assert.equal(wrong.ok, false);
  assert.match(wrong.text, /Found facing left, not right/);
  const none = facingVerdict(readResult(testMessage({ player: null, status: "NOT_FOUND" })), "right");
  assert.equal(none.ok, false);
  assert.match(none.text, /not found facing right.*Retry/);
  assert.match(facingVerdict(readResult(testMessage({ player: null, status: "AMBIGUOUS" })), "left").text, /several places/);
  assert.equal(facingVerdict(null, "left").ok, false);
  assert.match(LINE_TEXT, /^The line must run through the middle of your head in BOTH facings\. If it sits on the face side or flips sides when you turn, redo the head box \(Retry\)\.$/);
});

test("check marks: the head box (template size) centred on the line at x, the feet mark, the name tag; bound to its picture", () => {
  const sizes = templateSizes([{ key: "character_left", width: 14, height: 16 }, { key: "character_right", width: 12, height: 12 },
    { key: "character_name", width: 30, height: 10 }, { key: "monster_x", width: 9, height: 9 }]);
  assert.deepEqual(sizes, { left: [14, 16], right: [12, 12], name: [30, 10] });
  const o = overlayOf(readResult(testMessage()), sizes, true, 42);
  assert.deepEqual(o, { head: [393, 300, 407, 316], line: 400, feet: [400, 362], name: [386.5, 370, 416.5, 380], ok: true, frame: 42 });
  assert.deepEqual(overlayOf(readResult(testMessage({ player: playerRaw("right") })), sizes, false)?.head, [394, 300, 406, 312]);
  assert.deepEqual(overlayOf(readResult(testMessage()), {}, true)?.head, [392.5, 300, 407.5, 315], "no template yet: the recommended 15 x 15");
  assert.equal(overlayOf(readResult(testMessage({ player: null })), sizes, true), null);
  assert.equal(overlayOf(readResult(testMessage({ name: null })), sizes, true)?.name, null);
});

test("refusals: each 2a refusal shows the matching incorrect example", () => {
  const msg = (text: string, kind?: string) => ({ id: 1, error: true, text, ...(kind ? { check: { kind } } : {}) });
  assert.equal(refusalExample("char_left", msg("This box looks like 4 other place(s) in the picture", "head_alike")), "head_bad_eyes");
  assert.equal(refusalExample("char_right", msg("This box is almost one flat colour", "head_flat")), "head_bad_eyes");
  assert.equal(refusalExample("char_left", msg("Template must be between 4x4 and 80x80 px (recommended: 15x15 head, 10x10 monster).")), "head_bad_whole_character");
  assert.equal(refusalExample("char_name", msg("The bot would never find this name tag: ...", "name_window")), "name_bad_whole_character");
  assert.equal(refusalExample("char_name", msg("Set the feet point first: the bot looks for the name tag relative to the feet", "name_window")), null);
  assert.equal(refusalExample("char_name", msg("There is no white name text in this box.")), "name_bad_below_tag");
  assert.equal(refusalExample("char_feet", msg("Feet offset 1px is implausible")), "feet_bad_head");
  assert.equal(refusalExample("char_left", msg("This looks like the monster 'Stump', not your character.")), null, "no example looks like it");
  assert.equal(refusalExample("hp", msg("x")), null);
});

test("feet, name and bars checks: plain verdicts from the Test data", () => {
  const r = readResult(testMessage());
  assert.equal(partVerdicts("feet", r)[0].ok, true);
  assert.equal(partVerdicts("feet", readResult(testMessage({ player: null })))[0].ok, false);
  assert.equal(partVerdicts("name", r)[0].ok, true);
  assert.match(partVerdicts("name", readResult(testMessage({ name: null })))[0].text, /name tag was not found/);
  assert.deepEqual(partVerdicts("bars", r).map((v) => v.ok), [true, false]);
  assert.equal(barVerdict(r!.hp, "HP").text, "HP bar read: 87 %.");
  assert.match(barVerdict(r!.mp, "MP").text, /^MP bar not read: no coloured bar/);
  assert.deepEqual(barVerdict(null, "MP"), { ok: false, set: false, text: "MP bar: not set yet." });
});

test("live check: the 2a payload and counts are read; the recorded push; malformed counts read as zero", () => {
  assert.deepEqual([LIVE_CHANNEL, LIVE_CMD, LIVE_DONE_CMD], ["calib_live", "calib.live", "calib.live_done"]);
  const l = readLive(livePush());
  assert.ok(l);
  assert.deepEqual([l.connected, l.frameId, l.ageMs, l.current, l.recorded, l.player?.facing], [true, 1234, 90, true, false, "left"]);
  assert.deepEqual(l.counts, { frames: 9, left: 4, right: 3, other: 1, ambiguous: 1, nameLeft: 4, nameRight: 2 });
  const rec = readLive(recordedPush());
  assert.deepEqual([rec?.recorded, rec?.counts.frames, rec?.connected], [true, 9, false]);
  assert.deepEqual(readLive(livePush({ check: { frames: -3, found_left: "x" } }))?.counts, NO_COUNTS);
  assert.equal(readLive(null), null);
});

test("live check: recognised in both facings needs a direct head match facing each way; the panel's states", () => {
  const c = (o: Record<string, number>) => readLive(livePush({ check: counts(o) }))!.counts;
  assert.equal(LIVE_PASS_FRAMES, 3);
  assert.equal(livePass(c({})), true);
  assert.equal(livePass(c({ found_right: 2 })), false);
  assert.equal(livePass(c({ found_left: 0, other: 9 })), false, "tracking without a direct head match does not count");
  assert.equal(liveState(null).text, "Starting...");
  assert.equal(liveState(readLive(livePush({ connected: false }))).tone, "warning");
  assert.match(liveState(readLive(livePush({ templates_current: false }))).text, /Waiting for the bot to use your saved setup/);
  assert.deepEqual(liveState(readLive(livePush({ check: counts({ found_right: 1 }) }))),
    { tone: "neutral", text: "Not yet recognised facing right. Keep walking." });
  assert.deepEqual(liveState(readLive(livePush())), { tone: "success", text: "Recognised in both facings." });
  assert.equal(liveState(readLive(recordedPush())).text, "Recorded in the app log.");
  const lines = liveLines(c({}));
  assert.ok(lines.includes("Confused with something else on 1 picture."));
  assert.equal(lines[0], "Head found facing left on 4 pictures, facing right on 3 pictures (of 9 pictures checked).");
  assert.ok(!liveLines(c({ ambiguous: 0 })).some((t) => /Confused/.test(t)), "no ambiguity line without ambiguity");
});

test("render: a refusal shows the flow's text, the matching incorrect example and Retry (keeps the picture)", async () => {
  const { renderCases } = await import("./design-system/render.mjs");
  const c = (await renderCases(undefined, "../onboarding/cases.tsx")) as Record<string, string>;
  const r = c["refusal, head"];
  assert.match(r, /role="alert"/);
  assert.match(r, /looks like 4 other place\(s\)/);
  assert.match(r, /src="\.\/onboarding\/head_bad_eyes\.png"/);
  assert.match(r, /Like your selection:/);
  assert.match(r, />Retry</);
  assert.match(r, /Retry keeps the picture and clears the box\./);
});

test("render: facing checks - the line instruction verbatim, both facings, a clear failure with Retry", async () => {
  const { renderCases } = await import("./design-system/render.mjs");
  const c = (await renderCases(undefined, "../onboarding/cases.tsx")) as Record<string, string>;
  const esc = (t: string) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  for (const k of ["facing, not checked", "facing, both found", "facing, wrong"]) assert.match(c[k], new RegExp(esc(LINE_TEXT)), k);
  assert.match(c["facing, not checked"], /Check facing left/);
  assert.match(c["facing, not checked"], /Check facing right/);
  assert.equal((c["facing, not checked"].match(/<button[^>]*disabled/g) ?? []).length, 2, "disabled until both boxes are used");
  assert.match(c["facing, both found"], /Found facing left\./);
  assert.match(c["facing, both found"], /Found facing right\./);
  assert.doesNotMatch(c["facing, both found"], />Retry</);
  assert.match(c["facing, wrong"], /Failed/);
  assert.match(c["facing, wrong"], /Found facing left, not right/);
  assert.match(c["facing, wrong"], />Retry</);
  assert.match(c["facing, wrong"], /head_bad_wrong_facing\.png/);
});

test("render: feet / name / bars verdicts; the live panel's counts, ambiguity, last reading, pass, record and refusal", async () => {
  const { renderCases } = await import("./design-system/render.mjs");
  const c = (await renderCases(undefined, "../onboarding/cases.tsx")) as Record<string, string>;
  assert.match(c["test, bars"], /HP bar read: 87 %\./);
  assert.match(c["test, bars"], /MP bar not read/);
  assert.match(c["test, name missing"], /name tag was not found/);
  const counting = c["live, counting"];
  for (const t of [LIVE_HOW, LIVE_TEXT]) assert.ok(counting.includes(t), t);
  assert.match(counting, /Head found facing left on 4 pictures, facing right on 1 picture/);
  assert.match(counting, /Confused with something else on 1 picture\./);
  assert.match(counting, /Not yet recognised facing right/);
  assert.match(counting, /role="img" aria-label="Last picture: facing left, feet at 362, name tag found\."/);
  assert.match(c["live, passed"], /Recognised in both facings\./);
  assert.match(c["live, waiting"], /Waiting for the bot to use your saved setup/);
  const done = (h: string) => (h.match(/<button[^>]*>(?:(?!<button).)*?Done/s) ?? [""])[0];
  assert.match(done(c["live, waiting"]), /aria-disabled="true"|disabled=""/, "Done needs something counted");
  assert.doesNotMatch(done(c["live, counting"]), /aria-disabled="true"|disabled=""/);
  assert.match(c["live, recorded"], /Recorded in the app log\./);
  assert.match(c["live, recorded"], /Check again/);
  assert.match(c["live, refused"], /Connect to the game first/);
  assert.match(c["live, refused"], /Check again/);
});

// ------------------------------------------------------------------------------------------------ W1 wording and fixes
const src = (f: string) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf8");

test("W1 U-5: the Final check's Optional rows in customer words; statuses, fixes and Finish untouched", async () => {
  const { renderCases } = await import("./design-system/render.mjs");
  const c = (await renderCases(undefined, "../onboarding/cases.tsx")) as Record<string, string>;
  const h = c["final, capabilities"];
  for (const dev of ["R-B8", "pre-pass", "J2", "jump-grab", "occlusion", "Located walk", "not approved for the app", "APP_"])
    assert.doesNotMatch(h, new RegExp(dev.replace(/[()]/g, "\$&")), dev);
  const row = (label: string) => { const i = h.indexOf(`class="ob-item__label">${label}<`); assert.ok(i > 0, label); const li = h.slice(h.lastIndexOf("<li", i), h.indexOf("</li>", i)); return li; };
  assert.match(row("Faster monster recognition"), /data-status="unavailable"[\s\S]*Not available in this version/);
  assert.match(row("Jump to high ropes and ladders"), /data-status="not_verified"[\s\S]*On - not verified yet/);
  assert.match(row("Keep walking when your character is hidden"), /data-status="unavailable"[\s\S]*Off \(your setting\)/);
  assert.match(row("Combat"), /data-status="action_required"[\s\S]*On - NOT READY: Character feet not calibrated[\s\S]*Fix this: Character feet/);
  assert.match(row("HP potions"), /data-status="ready"[\s\S]*On - ready/);
  const fin = button(h, "Finish");
  assert.ok(fin && !/aria-disabled|disabled=""/.test(fin), "optional rows never block Finish (unchanged)");
  // the mapping changes text only
  const it = { id: "cap_native", label: "Native R-B8 pre-pass", level: "optional" as const, status: "unavailable" as const, reason: "Off (not approved for the app)",
    evidence: "e", fix: null, scope: null, advisory: null };
  assert.deepEqual(customerItem(it), { ...it, label: CAP_LABELS.cap_native, reason: "Not available in this version" });
  assert.equal(customerItem({ ...it, reason: "Off: a native recognition fault happened - restart the application" }).reason,
    "Off: a recognition error happened - restart the application");
  const keys = { ...it, id: "keys", label: "Keys", reason: "Off (not approved for the app)" };
  assert.equal(customerItem(keys), keys, "only capability rows");
  assert.match(src("screens/onboarding/steps.tsx"), /<ItemList items=\{items\.map\(customerItem\)\} onFix=\{go\} fixLabel=\{fixLabel\} \/>/);
});

test("M-3: where this build sends no game input the Final check names it - never Setup complete, no Fix this, no capability ready", async () => {
  const { renderCases } = await import("./design-system/render.mjs");
  const c = (await renderCases(undefined, "../onboarding/cases.tsx")) as Record<string, string>;
  const h = c["final, no game input"];
  const row = (label: string) => { const i = h.indexOf(`class="ob-item__label">${label}<`); assert.ok(i > 0, label); return h.slice(h.lastIndexOf("<li", i), h.indexOf("</li>", i)); };
  assert.match(row("Game input"), /data-status="unavailable"/);
  assert.ok(row("Game input").includes("Not available in this version: Smart Patrol presses game keys only in authorized testing"));
  assert.doesNotMatch(row("Game input"), /Fix this/);
  for (const label of ["Combat", "HP potions", "Jump to high ropes and ladders"])
    assert.match(row(label), /data-status="unavailable"[\s\S]*On - not available in this version/, label);
  assert.doesNotMatch(h, /On - ready|Setup complete/);
  const fin = button(h, "Finish");
  assert.match(fin ?? "", /aria-disabled="true"/);
  assert.match(fin!, /data-ds-tip="Not ready yet: Game input\."/);
  assert.match(h, /Finish is possible when no required part needs action or is unavailable,/);   // review R-m5
});

test("W1 U-1 / U-2 / G-K4: client help, no internal safety sentence, one keys sentence", async () => {
  const { renderCases } = await import("./design-system/render.mjs");
  const c = (await renderCases(undefined, "../onboarding/cases.tsx")) as Record<string, string>;
  const help = "Leave the game window at its normal size (Cosmic 800 x 600, Classic 1366 x 768), or choose the client in Settings > Game client.";
  assert.equal(c["client, not identified"], `Not identified: the game window is 1024 x 768. ${help}`);
  assert.equal(c["client, not measured"], `Not identified yet: the game window has not been measured. ${help}`);
  const steps = src("screens/onboarding/steps.tsx");
  assert.doesNotMatch(steps, /never decides whether keys may be pressed/);
  assert.doesNotMatch(steps, /KEYS_NOTE/);
  assert.doesNotMatch(src("screens/onboarding/model.ts"), /export const KEYS_NOTE/);
  assert.doesNotMatch(steps + src("screens/onboarding/model.ts"), /Checked once a map with Smart Patrol data is chosen/);
});

test("W1 U-3 / R-11: the Map step offers Connect and the manual minimap card when detection fails; the picture error offers Connect", () => {
  const steps = src("screens/onboarding/steps.tsx");
  const map = steps.slice(steps.indexOf("export function MapStep"), steps.indexOf("// -------", steps.indexOf("export function MapStep")));
  assert.match(map, /The next steps need the open map, then Connect to the game\./);
  assert.match(map, /const connected = !!snap\?\.view\.capturing;/);
  assert.match(map, /\{!connected && <Note icon=\{Plug\} tone="warning">/);
  assert.match(map, /onClick=\{\(\) => void act\("Connect", "capture\.connect"\)\}>Connect<\/Button>/);
  // fix round item 5: the card for the NOT-FOUND reason only (and the base's action_required), never "not checked yet"
  assert.match(map, /const notFound = minimap\?\.status === "not_verified" && connected && MINIMAP_NOT_FOUND\.test\(minimap\.reason\);/);
  assert.match(map, /\(minimap\?\.status === "action_required" \|\| notFound\) &&\s*<MinimapFallback compact=\{compact\} notFound=\{notFound\} \/>/);
  assert.ok(MINIMAP_NOT_FOUND.test("Minimap or marker not found on the latest picture - keep the minimap open in the game (M)"));
  for (const r of ["Minimap not checked yet", "Minimap set to manual, but its area is not calibrated",
    "The calibrated minimap area does not fit the game picture", "Minimap and your marker found"]) assert.ok(!MINIMAP_NOT_FOUND.test(r), r);
  assert.doesNotMatch(map, /useEffect|capture\.connect"\)\s*;/, "no auto-connect");
  const ch = src("screens/onboarding/character.tsx");
  const gate = ch.slice(ch.indexOf("function SessionGate"), ch.indexOf("function Saved"));
  assert.match(gate, /const connect = ctl && !ctl\.connected && !ctl\.farming;/);
  assert.match(gate, /\{connect && <Button size="sm" variant="primary" icon=\{Plug\} onClick=\{ctl\.toggleConn\}>Connect<\/Button>\}/);
  assert.match(gate, /icon=\{RotateCcw\} onClick=\{\(\) => void open\(\)\}>Retry<\/Button>/);
  // fix round item 3: the reason's own full stop is dropped, so "...on. Connect", never "...on.. Connect"
  assert.match(gate, /The picture could not be taken: \{\(st\.detail \?\? ""\)\.replace\(\/\[\.\\s\]\+\$\/, ""\)\}\. Connect to the game/);
  const reason = "Connect to the game first (Connect on the Dashboard) so there is a frame to calibrate on.";
  assert.equal(`${reason.replace(/[.\s]+$/, "")}. Connect`, "Connect to the game first (Connect on the Dashboard) so there is a frame to calibrate on. Connect");
  assert.match(ch, /If your minimap is open in the game but the bot does not find it, show the bot where it is\./);
  assert.match(ch, /The minimap was not found automatically\. Show the bot where it is\./);
});

test("W1 fix round item 9 (B-1): no customer text promises F12 at any time; it stops a run", () => {
  const root = new URL("../src/", import.meta.url);
  const walk = (d: URL): string[] => readdirSync(d, { withFileTypes: true }).flatMap((e) =>
    e.isDirectory() ? (e.name === "preview" ? [] : walk(new URL(`${e.name}/`, d)))   // the KM preview is not in the app bundle
      : /\.tsx?$/.test(e.name) ? [readFileSync(new URL(e.name, d), "utf8")] : []);
  const all = walk(root).join("\n");
  for (const bad of [/F12[^"\n]*at any time/i, /F12 stops everything/, /stop everything \(emergency stop\)/,
    /while Walk only \/ Walk \+ attack runs/, /F12[^"\n]*from anywhere/i]) assert.doesNotMatch(all, bad);
  const c = src("components/controls.tsx");
  assert.match(c, /export const F12_TEXT = "Press F12 during a run to stop it at once \(emergency stop\)";/);
  assert.match(c, /<span>F12 stops a run<\/span>/);
  assert.match(c, /title="Stops everything at once and sends a release for every held key\. F12 does the same during a run\."/);
  assert.match(src("screens/onboarding/steps.tsx"), /The setup never presses a key in the game\. Press F12 during a run to stop it at once \(emergency stop\)\./);
  assert.match(src("screens/farming.tsx"), /The F12 key does the same during a run\./);
});

test("W1 owner item 1: Monsters never opens the developer calibration panel in a customer build", () => {
  const m = src("screens/monsters.tsx");
  assert.match(m, /\{!release && <ActionButton label="Open calibration" icon=\{ScanSearch\} cmd="calib\.open" \/>\}/);
  assert.equal((m.match(/cmd="calib\.open"/g) ?? []).length, 1, "the panel only on the development branch");
  assert.match(m, /<ActionButton label="Open Monster Wizard" icon=\{Wand2\} cmd="monster\.open" \/>/);
  assert.match(m, /record it again with the Monster Wizard/);
  assert.match(src("screens/index.tsx"), /<MonstersScreen d=\{d\} nearby=\{nearby\} release=\{release\} \/>/);
});

test("W1 R-10: Settings 'Calibrate character...' opens the setup at the head step in a customer build; the panel in development", () => {
  const s = src("screens/settings.tsx");
  assert.match(s, /\{release\s*\? <ActionButton label="Calibrate character\.\.\." icon=\{UserRound\} cmd="onboarding\.open" args=\{\{ step: "appearance" \}\} \/>\s*: <ActionButton label="Calibrate character\.\.\." icon=\{UserRound\} cmd="calib\.open" \/>\}/);
  assert.match(s, /<CharacterCard ch=\{d\.character\} keys=\{attackRow\(b\.attack_key, b\.keys_note\)\} hp=\{potionRow\(potion\)\} release=\{release\} \/>/);
  assert.match(src("screens/index.tsx"), /<SettingsScreen d=\{d\} potion=\{[^}]*\} release=\{release\} \/>/);
  assert.equal((s.match(/cmd="calib\.open"/g) ?? []).length, 1, "the developer panel only on the development branch");
});

test("INV-71: the Character feet step's monster-height list only in a development build (fail closed)", () => {
  assert.equal(showFeetDetails({ release: false }), true);                 // development / diagnostics
  for (const app of [{ release: true }, {}, null, undefined]) assert.equal(showFeetDetails(app), false);   // customer / unknown
  const ch = src("screens/onboarding/character.tsx");
  const feet = ch.slice(ch.indexOf("export function FeetStep"), ch.indexOf("export function NameStep"));
  assert.match(feet, /const details = showFeetDetails\(useApp\(\)\);/);
  assert.match(feet, /\{details && <div className="ob-row"><span className="ob-meta">\{c\.feet\}<\/span><\/div>\}/);
  assert.equal((ch.match(/\{c\.feet\}/g) ?? []).length, 1, "the list is shown nowhere else in the wizard");
});

test("INV-72: the name tag examples say what a correct and a wrong name tag box contain; the images are kept", async () => {
  const { EXAMPLES, PART_EXAMPLES } = await import("../src/screens/onboarding/model.ts");
  assert.deepEqual(PART_EXAMPLES.name, ["name_ok", "name_bad_whole_character", "name_bad_below_tag"]);
  assert.equal(EXAMPLES.name_ok.caption, "A box around YOUR name tag under the character");
  assert.equal(EXAMPLES.name_bad_whole_character.caption, "The whole character: the box must hold only your name tag, not your body");
  assert.doesNotMatch(src("screens/onboarding/model.ts"), /only the eyes/);
  for (const id of PART_EXAMPLES.name) assert.ok(readFileSync(new URL(`../public/onboarding/${id}.png`, import.meta.url)).length > 0, id);
});

/* Owner S2 fresh-user UX findings (2026-12-10; minor, no Wizard redesign). */
const wizardCode = () => readFileSync(new URL("../src/screens/onboarding/Wizard.tsx", import.meta.url), "utf8");

test("S2 UX 1: entering a step resets the step's scroll position to the top", () => {
  const w = wizardCode();
  assert.match(w, /<section ref=\{content\} className="ob-content"/, "the scrolling element (.ob-content) is the one reset");
  assert.match(w, /useEffect\(\(\) => \{[^]*?if \(content\.current\) content\.current\.scrollTop = 0;\s*heading\.current\?\.focus\(\);\s*\}, \[step\]\);/,
    "on every step change, before the step heading takes the focus");
});

test("S2 UX 2: the Welcome screen shows no premature character-head / map warning; later steps keep their notes", () => {
  const HEAD_NOTE = "Character head needs your map open: choose your map in the Map step first.";
  const pre = S({ phase: "pre_main", start: "welcome", startNote: HEAD_NOTE });
  assert.equal(navigate(CLOSED, { type: "open" }, pre).note, null, "the first-run open at Welcome");
  assert.equal(navigate(CLOSED, { type: "open", step: "welcome", note: HEAD_NOTE }, pre).note, null, "Open setup at Welcome");
  // the same note still shows where it belongs: a step the user asked for lands on Map with the reason
  const atMap = navigate(CLOSED, { type: "open", step: "appearance" }, pre);
  assert.deepEqual([atMap.step, atMap.note], ["map", `Character head: ${NEEDS_MAP_NOTE}`]);
  const started = navigate(CLOSED, { type: "open" }, S({ phase: "pre_main", start: "map", startNote: HEAD_NOTE }));
  assert.deepEqual([started.step, started.note], ["map", HEAD_NOTE]);
  // without any state yet the loading reason stays (not a readiness warning)
  assert.equal(navigate(CLOSED, { type: "open", step: "feet" }, null).note, "The setup state is not available yet.");
});

test("S2 UX 3: the Game connection step says \"Not connected\" once (no second, picture badge with the same words)", () => {
  assert.equal(pictureBadge("not_connected"), null);
  assert.equal(pictureBadge(null), null);
  assert.equal(pictureBadge(undefined), null);
  assert.equal(pictureBadge("live"), "Live picture");
  assert.equal(pictureBadge("stale"), "Stale picture");
  assert.equal(pictureBadge("silent"), "No update");
  assert.equal(pictureBadge("no_data"), "Waiting for a picture");
  const steps = readFileSync(new URL("../src/screens/onboarding/steps.tsx", import.meta.url), "utf8");
  assert.match(steps, /const picture = pictureBadge\(fresh\?\.kind\);/);
  assert.match(steps, /\{picture && <StatusBadge tone=\{tone\}>\{picture\}<\/StatusBadge>\}/);
  assert.equal((steps.match(/"Not connected"/g) ?? []).length, 1, "only the connection badge says it");
});

test("S2 UX 4: the Map step names the recognised map in plain words; the title check's figures only in development builds", () => {
  const hhg2 = { client: "cosmic", id: "104040001", label: "Henesys Hunting Ground II", status: "VERIFIED", reason: "title 1.00, confirmed 15x",
    geometry: "VALID", basis: "live" as const, live: true };
  assert.equal(mapIdentityText(hhg2, false), "Map recognised: Henesys Hunting Ground II");
  assert.equal(mapIdentityText(hhg2, true), "Map recognised: Henesys Hunting Ground II - title 1.00, confirmed 15x");
  const pending = { ...hhg2, id: null, label: null, status: "PENDING", reason: "title 1.00, check 1/2", basis: null };
  assert.equal(mapIdentityText(pending, false), "Recognising the map...");
  for (const [status, reason] of [["NONE", "minimap not found"], ["NONE", "title 104040001 0.61 rejected: below 0.80"],
    ["UNRELIABLE", "title dimmed (peak 180 < 200): screen transition"], ["AMBIGUOUS", "two titles match"]]) {
    const t = mapIdentityText({ ...pending, status, reason }, false);
    assert.equal(t, "Map not recognised yet", status);
    assert.equal(mapIdentityText({ ...pending, status, reason }, true), `Map not recognised yet - ${reason}`);
  }
  const startup = { ...hhg2, status: "STARTUP", reason: "Recognised when the bot started - not observed live (Connect to check)", basis: "startup" as const, live: false };
  assert.equal(mapIdentityText(startup, false), "Henesys Hunting Ground II - Recognised when the bot started - not observed live (Connect to check)");
  assert.equal(mapIdentityText(startup, true), mapIdentityText(startup, false), "no technical figures to add");
  assert.equal(mapIdentityText(null, true), null);
  for (const t of [mapIdentityText(hhg2, false), mapIdentityText(pending, false)]) assert.doesNotMatch(t ?? "", /\d\.\d\d|confirmed \d+x|check \d\/\d/);
  const steps = readFileSync(new URL("../src/screens/onboarding/steps.tsx", import.meta.url), "utf8");
  assert.match(steps, /const identText = mapIdentityText\(snap\?\.map_identity, showFeetDetails\(app\)\);/);
  assert.doesNotMatch(steps, /ident\.reason/);
});

test("S2 UX 5: calibration confirmations in plain words (customer builds); the flow's own text in development builds", () => {
  const MIRROR = "character_right = mirrored character_left. Verify it in game if the sprite is not symmetric.";
  const cases: [string, string][] = [
    [MIRROR, "Right-facing picture: made automatically from the left one. If your character looks different facing right, use \"Select facing right myself\"."],
    ["Character left template set (18x18). Now set the feet point.", "Facing left: head picture set."],
    ["Character right template set (20x16). Now set the feet point.", "Facing right: head picture set."],
    ["Character feet offset = 60px below the head template.", "Feet point set."],
    ["Character feet offset = 58px below the head template. The name tag keeps its place (+13 px from the new feet).", "Feet point set. The name tag keeps its place."],
    ["HP bar region set to (100, 580, 300, 590).", "HP bar area set."],
    ["MP bar region set to (310, 580, 510, 590).", "MP bar area set."],
    ["Manual minimap rectangle (5, 72, 161, 196); minimap mode switched to manual.", "Minimap area set by hand."],
    // 0.1.7 C1: the Classic client's own values (calibration_flow._for_text)
    ["HP bar region set to (100, 580, 300, 590) for the Classic client.", "HP bar area set for the Classic client."],
    ["MP bar region set to (310, 580, 510, 590) for the Classic client.", "MP bar area set for the Classic client."],
    ["Manual minimap rectangle (5, 72, 161, 196) for the Classic client; minimap mode switched to manual.",
      "Minimap area set by hand for the Classic client."],
    ["Minimap fixed to (5, 72, 161, 196) (manual mode). Check the dashed box covers exactly the map picture.",
      "Minimap area set from the detected rectangle. Check that the dashed box covers exactly the map picture."],
  ];
  for (const [flow, plain] of cases) {
    assert.equal(calibText(flow, false), plain, flow);
    assert.equal(calibText(flow, true), flow, "development builds: unchanged");
    assert.doesNotMatch(plain, /character_|template|offset|region|\(\d/);
  }
  const other = "Last change undone.";
  assert.equal(calibText(other, false), other, "a text not listed is shown as it is");
  // the flow's texts these follow (msbot/calibration_flow.py): a change there must show up here
  const flow = readFileSync(new URL("../../msbot/calibration_flow.py", import.meta.url), "utf8");
  for (const src of ['return self._say(f"{keys[1]} = mirrored {keys[0]}. Verify it in game if the sprite is not symmetric.")',
    'return f"Character {facing} template set ({t.shape[1]}x{t.shape[0]}). Now set the feet point."',
    'return f"Character feet offset = {off}px below the head template." + note',
    'note = f" The name tag keeps its place ({c.name_dy:+d} px from the new feet)."',
    'return f"{key.upper()} bar region set to {self.sel}{self._for_text()}."',
    'return f"Manual minimap rectangle {self.sel}{self._for_text()}; minimap mode switched to manual."',
    'return "" if self.client == LEGACY_CLIENT else f" for the {NAMES.get(self.client, self.client)} client"',
    'return self._say(f"Minimap fixed to {rect} (manual mode). Check the dashed box covers exactly the map picture.")'])
    assert.ok(flow.includes(src), src);
  // keys[0] / keys[1] of the character are character_key("left" / "right") (msbot/config.py)
  assert.ok(readFileSync(new URL("../../msbot/config.py", import.meta.url), "utf8").includes('return f"character_{facing}"'));
  const ch = readFileSync(new URL("../src/screens/onboarding/character.tsx", import.meta.url), "utf8");
  assert.equal((ch.match(/<Said text=\{msg\.text\} \/>/g) ?? []).length, 5, "every calibration step's confirmation");
  assert.doesNotMatch(ch, /<Note>\{msg\.text\}<\/Note>/);
});

test("S2 UX 6 (review fix): a not-in-front 'minimap not found' reason still offers the manual-minimap card", () => {
  const py = readFileSync(new URL("../../msbot/readiness.py", import.meta.url), "utf8");
  const note = /^NOT_IN_FRONT_NOTE = "([^"]+)"$/m.exec(py)?.[1];
  assert.ok(note, "readiness.py appends NOT_IN_FRONT_NOTE");
  const found = "Minimap or marker not found on the latest picture - keep the minimap open in the game (M)";
  assert.ok(py.includes(`"${found}",`), "the minimap item's reason (readiness._minimap)");
  assert.match(found + note, MINIMAP_NOT_FOUND, "the qualifier is appended, so the prefix still matches");
  assert.match(found, MINIMAP_NOT_FOUND);
  // the Map step decides on that reason: the card shows for not_verified + connected + this prefix (R-11)
  const steps = readFileSync(new URL("../src/screens/onboarding/steps.tsx", import.meta.url), "utf8");
  assert.match(steps, /const notFound = minimap\?\.status === "not_verified" && connected && MINIMAP_NOT_FOUND\.test\(minimap\.reason\);/);
  assert.match(steps, /\(minimap\?\.status === "action_required" \|\| notFound\) &&\s*<MinimapFallback/);
  // and the Final check's customer wording keeps the reason with its qualifier
  const item = { id: "minimap", label: "Minimap and marker", level: "mandatory", status: "not_verified", reason: found + note,
    evidence: "minimap NOT_FOUND", fix: "map", advisory: null, scope: null } as never;
  assert.ok(customerItem(item).reason.startsWith(found));
});

test("S2 UX 7 (owner decision): the step's Save reads \"Save (stay here)\", the footer keeps \"Save and continue\"", () => {
  const ch = readFileSync(new URL("../src/screens/onboarding/character.tsx", import.meta.url), "utf8");
  assert.equal(SAVE_STAY, "Save (stay here)");
  assert.equal((ch.match(/<SaveButton c=\{c\} \/>/g) ?? []).length, 4, "head, feet, name tag, bars");
  assert.match(ch, /onClick=\{\(\) => void calibDo\("Save", "save"\)\}>\{SAVE_STAY\}<\/Button>/, "the manual minimap card");
  assert.doesNotMatch(ch, /Save the \{what\}|Save the minimap/);
  assert.match(wizardCode(), /c\.open && dirty\(c\) \? "Save and continue"/);
});

test("S2 UX 5 (review minor): no marker colour figures and no name-tag size in customer builds", () => {
  const marker = "Marker colour HSV 30,200,250 -> range (22, 130, 180)..(38, 255, 255)";
  const name = "Name tag set (60x12 px, text only); it is used only when the head is not found or tracking disagrees.";
  assert.equal(calibText(marker, false), "Marker colour set.");
  assert.equal(calibText(name, false),
    "Name tag set (only its letters are kept, not the background). The bot lines your character up with ropes from it, and uses it when your head is hidden.");
  for (const t of [marker, name]) {
    assert.equal(calibText(t, true), t, "development builds: the flow's own text");
    assert.doesNotMatch(calibText(t, false), /HSV|range|\d+x\d+|px/);
  }
  const flow = readFileSync(new URL("../../msbot/calibration_flow.py", import.meta.url), "utf8");
  for (const src of ['return f"Marker colour HSV {hh},{ss},{vv} -> range {lo}..{hi}"',
    'return (f"Name tag set ({t.shape[1]}x{t.shape[0]} px, text only); it is used only when the head is not "',
    'f"found or tracking disagrees.")',
    "lo, hi = (max(0, hh - 8), max(50, ss - 70), max(70, vv - 70)), (min(179, hh + 8), 255, 255)"])
    assert.ok(flow.includes(src), src);
});

test("Classic evidence: Map and Keys keep manual configuration usable and name remaining recognition limits", () => {
  const steps = readFileSync(new URL("../src/screens/onboarding/steps.tsx", import.meta.url), "utf8");
  const character = readFileSync(new URL("../src/screens/onboarding/character.tsx", import.meta.url), "utf8");
  assert.match(steps, /CLASSIC_RECOGNITION_NOTE/);
  assert.match(steps, /CLASSIC_KEY_IMPORT_NOTE/);
  assert.match(character, /started\.current/);
  assert.match(character, /yellow marker|yellow dot|red and orange/i);
  assert.match(character, /separate offline acceptance check/);
});
