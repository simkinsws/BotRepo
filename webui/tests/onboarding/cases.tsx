/* Test helper (not a test): the onboarding wizard's markup for a few mocked states, rendered with react-dom/server and
   bundled by tests/design-system/render.mjs (entry "../onboarding/cases.tsx"). Checked in tests/onboarding.test.ts.
   Static markup only (no effects, no events). */
import "./window-stub";
import * as React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { DsScope } from "@/components/ui/ds-scope";
import { CtlCtx, EstopButton, type Ctl } from "@/components/controls";
import { Wizard } from "@/screens/onboarding/Wizard";
import { clientText } from "@/screens/onboarding/steps";
import { FacingView, LiveView, Refusal, TestView } from "@/screens/onboarding/checks";
import { CLOSED, facingVerdict, normalize, partVerdicts, readLive, readResult, refusalExample, type StepId } from "@/screens/onboarding/model";
import { livePush, playerRaw, ready, recordedPush, state, testMessage, counts } from "./fixtures";

const html = (n: React.ReactElement) => renderToStaticMarkup(<DsScope tooltips={false}>{n}</DsScope>);
const wizard = (raw: unknown, step: StepId, compact = false) =>
  html(<Wizard nav={{ ...CLOSED, open: true, step }} onNav={() => undefined} s={normalize(raw)} error={null} compact={compact} />);

export function cases(): Record<string, string> {
  return {
    "final, not ready": wizard(state(), "final"),
    "final, ready": wizard(state({ items: ready() }), "final"),
    "final, completed": wizard(state({ items: ready(), completed: true }), "final"),
    "final, map not verified": wizard(state({ items: ready().map((i) => (i.id === "map" ? { ...i, status: "not_verified" } : i)) }), "final"),
    "final, keys advisory": wizard(state({ items: ready().map((i) => (i.id === "keys" ? { ...i, advisory: KEYS_ADVISORY } : i)) }), "final"),
    "final, HP bar not read": wizard(state({ items: ready().map((i) => (i.id === "hp_bar" ? { ...i, status: "not_verified" } : i)) }), "final"),
    "welcome, desktop": wizard(state(), "welcome"),
    "welcome, compact": wizard(state(), "welcome", true),
    "welcome, map chooser": wizard(state({ phase: "pre_main" }), "welcome"),
    "no state": html(<Wizard nav={{ ...CLOSED, open: true }} onNav={() => undefined} s={null} error={null} compact={false} />),
    ...checkCases(),
    ...estopCases(),
    ...w1Cases(),
  };
}

/** W1 U-5 / U-1: the Final check's Optional capability rows as readiness reports them (developer labels and reasons),
    and the client text when the window is not identified. */
export const W1_CAPS = [
  { id: "cap_combat", label: "Combat", status: "action_required", fix: "feet", reason: "On - NOT READY: Character feet not calibrated" },
  { id: "cap_potions", label: "HP potions", status: "ready", fix: null, reason: "On - ready" },
  { id: "cap_native", label: "Native R-B8 pre-pass", status: "unavailable", fix: null, reason: "Off (not approved for the app)" },
  { id: "cap_stand_jump_grab", label: "Standing jump-grab (J2)", status: "not_verified", fix: null, reason: "On - not verified yet" },
  { id: "cap_located_walk", label: "Located walk (occlusion recovery)", status: "unavailable", fix: null, reason: "Off (your setting)" },
].map((c) => ({ ...c, level: "optional", evidence: "APP_X_APPROVED is False" }));
/** Review M-3 (2026-12-10): readiness.evaluate's report where this build sends no game input (a customer build). */
export const GAME_INPUT_OFF = "Not available in this version: Smart Patrol presses game keys only in authorized testing";
export const NO_INPUT = (() => {
  const r = ready();
  const caps = W1_CAPS.map((c) => (c.reason.startsWith("On") ? { ...c, status: "unavailable", fix: null, reason: "On - not available in this version" } : c));
  return [r[0], { id: "game_input", label: "Game input", level: "mandatory", status: "unavailable", reason: GAME_INPUT_OFF,
    evidence: "the signed-in account is not an administrator", fix: null }, ...r.slice(1), ...caps];
})();
function w1Cases(): Record<string, string> {
  const client = (size: [number, number] | null) => clientText({ client: null, source: null, choice: "auto", size, variant: null, label: null } as never);
  return {
    "final, capabilities": wizard(state({ items: [...ready(), ...W1_CAPS] }), "final"),
    "final, no game input": wizard(state({ items: NO_INPUT, completed: true }), "final"),
    "client, not identified": client([1024, 768]),
    "client, not measured": client(null),
  };
}

/** W1 R-6 / R-7: the wizard header with the app's controls (its EstopBar and Emergency stop), and the shared Emergency
    stop button inside and outside a DsScope, with a long label. */
function estopCases(): Record<string, string> {
  const ctl = (latched: boolean): Ctl => ({ farming: false, connected: true, latched, mode: "patrol", start: none, stop: none, reset: none,
    setMode: none, setWatching: none, toggleConn: none, setting: none });
  const header = (latched: boolean, compact: boolean) => html(<CtlCtx.Provider value={ctl(latched)}>
    <Wizard nav={{ ...CLOSED, open: true, step: "welcome" }} onNav={none} s={normalize(state())} error={null} compact={compact} /></CtlCtx.Provider>);
  return {
    "header, e-stop": header(false, false),
    "header, e-stop compact": header(false, true),
    "header, latched": header(true, false),
    "e-stop, legacy": renderToStaticMarkup(<EstopButton />),
    "e-stop, legacy small": renderToStaticMarkup(<EstopButton small label="Emergency stop (F12)" />),
    "e-stop, legacy big": renderToStaticMarkup(<EstopButton big label="Emergency stop (F12)" />),
    "e-stop, DS small": html(<EstopButton small label="Emergency stop (F12)" />),
    "e-stop, DS big": html(<EstopButton big label="Emergency stop (F12)" />),
  };
}

/** readiness.keys_advisory's text (msbot/readiness.py RECALIBRATED) with a date */
export const KEYS_ADVISORY = "Your character was calibrated again on 2026-12-09 21:40, after these keys were saved. If this is a different "
  + "character, check the keys and Save. The previous keys are kept in the calibration backup.";

const none = () => undefined;
const sizes = { left: [15, 15] as [number, number], right: [15, 15] as [number, number], name: [34, 10] as [number, number] };

/** The checks of W2 part 2b on mocked 2a payloads. */
function checkCases(): Record<string, string> {
  const alike = { id: 3, error: true, text: "This box looks like 4 other place(s) in the picture, so the bot would confuse it.",
    check: { kind: "head_alike", places: 5, max_places: 3 } };
  const left = readResult(testMessage());
  const right = readResult(testMessage({ player: playerRaw("right") }));
  const wrong = readResult(testMessage({ player: playerRaw("left") }));
  const run = (v: ReturnType<typeof facingVerdict>, found: string | null) => ({ verdicts: [v], text: "Capture: OK", frame: 5, found });
  const live = (o: Record<string, unknown> = {}) => readLive(livePush(o));
  const view = (l: ReturnType<typeof readLive>, running = true, error: string | null = null) =>
    html(<LiveView live={l} running={running} error={error} sizes={sizes} onPause={none} onResume={none} onReset={none} onDone={none} />);
  return {
    "refusal, head": html(<Refusal msg={alike} example={refusalExample("char_left", alike)} onRetry={none} />),
    "facing, not checked": html(<FacingView runs={{}} running={null} disabled onCheck={none} onRedo={none} />),
    "facing, both found": html(<FacingView runs={{ left: run(facingVerdict(left, "left"), "left"), right: run(facingVerdict(right, "right"), "right") }}
      running={null} disabled={false} onCheck={none} onRedo={none} />),
    "facing, wrong": html(<FacingView runs={{ right: run(facingVerdict(wrong, "right"), "left") }} running={null} disabled={false} onCheck={none} onRedo={none} />),
    "test, bars": html(<TestView part="bars" run={{ verdicts: partVerdicts("bars", left), text: "HP: OK 87.3", frame: 5 }} busy={false} disabled={false} onCheck={none} />),
    "test, name missing": html(<TestView part="name" run={{ verdicts: partVerdicts("name", readResult(testMessage({ name: null }))), text: "x", frame: 5 }}
      busy={false} disabled={false} onCheck={none} />),
    "live, waiting": view(live({ templates_current: false, check: counts({ frames: 0, found_left: 0, found_right: 0, other: 0, ambiguous: 0, name_left: 0, name_right: 0 }) })),
    "live, counting": view(live({ check: counts({ found_right: 1 }) })),
    "live, passed": view(live()),
    "live, recorded": view(readLive(recordedPush()), false),
    "live, refused": view(null, false, "Connect to the game first (Connect on the Dashboard) so the bot can see your character."),
  };
}
