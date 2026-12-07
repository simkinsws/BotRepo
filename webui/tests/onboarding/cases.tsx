/* Test helper (not a test): the onboarding wizard's markup for a few mocked states, rendered with react-dom/server and
   bundled by tests/design-system/render.mjs (entry "../onboarding/cases.tsx"). Checked in tests/onboarding.test.ts.
   Static markup only (no effects, no events). */
import "./window-stub";
import * as React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { DsScope } from "@/components/ui/ds-scope";
import { Wizard } from "@/screens/onboarding/Wizard";
import { CLOSED, normalize, type StepId } from "@/screens/onboarding/model";
import { ready, state } from "./fixtures";

const html = (n: React.ReactElement) => renderToStaticMarkup(<DsScope tooltips={false}>{n}</DsScope>);
const wizard = (raw: unknown, step: StepId, compact = false) =>
  html(<Wizard nav={{ ...CLOSED, open: true, step }} onNav={() => undefined} s={normalize(raw)} error={null} compact={compact} />);

export function cases(): Record<string, string> {
  return {
    "final, not ready": wizard(state(), "final"),
    "final, ready": wizard(state({ items: ready() }), "final"),
    "final, completed": wizard(state({ items: ready(), completed: true }), "final"),
    "welcome, desktop": wizard(state(), "welcome"),
    "welcome, compact": wizard(state(), "welcome", true),
    "welcome, map chooser": wizard(state({ phase: "pre_main" }), "welcome"),
    "no state": html(<Wizard nav={{ ...CLOSED, open: true }} onNav={() => undefined} s={null} error={null} compact={false} />),
  };
}
