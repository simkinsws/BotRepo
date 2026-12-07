/* The onboarding wizard (0.1.3 W2): the state reader, the first-run rule, the step navigation, Finish, Fix this, the
   head box rules, and the rendered frame (Finish disabled until ready, Fix this, Desktop and Compact layouts) on mocked
   payloads (tests/onboarding/fixtures.ts mirrors msbot/ui/onboarding_commands.py build_state). Run: npm test. */
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  CLOSED, HEAD_DEFAULT, HEAD_MAX, HEAD_MIN, NEEDS_MAP_NOTE, STEP_IDS, boxAt, boxSize, defaultHeadBox, finishBlocked, fixOf,
  itemsOf, moveBox, navigate, newRequest, nextBlocked, normalize, reachable, resizeBox, shouldAutoOpen, type Nav, type ObState,
} from "../src/screens/onboarding/model.ts";
import { item, ready, report, state } from "./onboarding/fixtures.ts";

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
  // at the map chooser Python names a pre-map step and the reason
  const pre = S({ phase: "pre_main", start: "welcome", startNote: "Character head needs your map open: choose your map in the Map step first." });
  const p = navigate(CLOSED, { type: "open" }, pre);
  assert.deepEqual([p.step, p.note], ["welcome", "Character head needs your map open: choose your map in the Map step first."]);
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
test("Finish: only when Python says every mandatory item is ready; otherwise the items still open are named", () => {
  assert.equal(finishBlocked(S({ items: ready() })), null);
  assert.equal(finishBlocked(S()), "Not ready yet: Character head, Character feet.");
  assert.match(finishBlocked(S({ phase: "pre_main", items: ready() })) ?? "", /open your map first/i);
  // the recommended name tag never blocks
  assert.equal(finishBlocked(S({ items: report({ character_head: { status: "ready" }, character_feet: { status: "ready" } }) })), null);
  // a mandatory item that is not verified yet still blocks completion (strict)
  assert.match(finishBlocked(S({ items: ready().map((i) => (i.id === "map" ? { ...i, status: "not_verified" } : i)) })) ?? "", /Map/);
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

// ------------------------------------------------------------------------------------------------ rendered (mocked payloads)
const buttons = (h: string) => h.split("<button").slice(1).map((b) => `<button${b.slice(0, b.indexOf("</button>"))}`);
const button = (h: string, text: string) => buttons(h).find((b) => b.replace(/<[^>]+>/g, "").includes(text));

test("render: Finish is disabled (with the reason) until every mandatory item is ready; completed shows Close", async () => {
  const { renderCases } = await import("./design-system/render.mjs");
  const c = (await renderCases(undefined, "../onboarding/cases.tsx")) as Record<string, string>;
  const notReady = button(c["final, not ready"], "Finish");
  assert.ok(notReady, "a Finish button");
  assert.match(notReady!, /aria-disabled="true"/);
  assert.match(notReady!, /data-ds-tip="Not ready yet: Character head, Character feet\."/);
  const ok = button(c["final, ready"], "Finish");
  assert.ok(ok && !/aria-disabled|disabled=""/.test(ok), "enabled when ready");
  assert.equal(button(c["final, completed"], "Finish"), undefined);
  assert.ok(button(c["final, completed"], "Close"));
  assert.match(c["final, completed"], /Setup complete/);
  assert.match(c["final, not ready"], /Step 9 of 9: Final check/);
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
  assert.match(c["welcome, map chooser"], /Press F12 at any time/);
});
