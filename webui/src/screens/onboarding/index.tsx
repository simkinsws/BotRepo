/* The onboarding wizard (release 0.1.3, package W2; plan C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/RELEASE_0_1_3_PLAN.md
   section 0.3 "Package W"). Mounted once at the app root (App.tsx, inside "app-plugins"), in every phase; it shows only
   once the account allows a session (map chooser or main).

   It opens by itself on the first-run rule (Python's state "auto_open": a mandatory setup item needs action, or setup
   was never completed for a setup that is not valid; never for a valid setup), at the step Python names (the first
   failing one), and when asked (onboarding.open: Settings' Open setup, a readiness item's Fix this). Closing it keeps
   it closed until the user opens it again (or the page reloads). While it is open it owns the calibration session
   (owner.ts: the developer calibration panel yields). */
import { useEffect, useReducer, useRef } from "react";
import { DsScope } from "@/components/ui/ds-scope";
import { useApp, useWindowSize } from "@/bridge/hooks";
import { CLOSED, navigate, newRequest, sessionAllowed, shouldAutoOpen, type Nav, type NavAction } from "./model";
import { calibOwner } from "./owner";
import { calibStore, obStore, useOnboarding, useOnboardingError, usePollState } from "./session";
import { Wizard } from "./Wizard";
import "./onboarding.css";

/** Readiness reads the live picture: while the wizard is open its state is asked for this often. */
const POLL_MS = 3000;

export default function Onboarding() {
  const app = useApp();
  const s = useOnboarding();
  const error = useOnboardingError();
  const size = useWindowSize();
  const phase = app?.phase;
  const allowed = sessionAllowed(phase);
  const [nav, dispatch] = useReducer((n: Nav, a: NavAction) => navigate(n, a, obStore.get()), CLOSED);
  const handled = useRef(0);

  usePollState(nav.open && allowed, POLL_MS);
  useEffect(() => { if (phase === "choose_map") calibStore.reset(); }, [phase]);       // the map closed: no session
  useEffect(() => {                                                                    // the first-run rule
    if (!nav.open && shouldAutoOpen(s, phase, nav.dismissed)) dispatch({ type: "open" });
  }, [s, phase, nav.open, nav.dismissed]);
  useEffect(() => {                                                                    // Open setup, Fix this
    const r = newRequest(s, handled.current);
    if (!r || !allowed) return;
    handled.current = r.id;
    dispatch({ type: "open", step: r.step, note: r.note });
  }, [s, allowed]);
  useEffect(() => { calibOwner.set(nav.open && allowed); return () => calibOwner.set(false); }, [nav.open, allowed]);

  if (!nav.open || !allowed) return null;
  return (
    <DsScope className="ob-root">
      <Wizard nav={nav} onNav={dispatch} s={s} error={error} compact={size.w < 1100} />
    </DsScope>
  );
}
