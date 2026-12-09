/* The Dashboard's readiness line (G10; WP2 review M1 / m1 / m3, re-check R2 / R4 / N5; rules and the request logic in
   ./honesty.ts, ReadinessAsker). This hook only wires the asker to React, the bridge and the page's timers.
   Asked through dash.readiness (a reply, never a push): the setup wizard's "onboarding" state is only READ here, so the
   wizard opens exactly as before. Asked on mount and whenever the situation changes, only in the Smart Patrol mode and
   never while farming. */
import { useEffect, useState } from "react";
import { send } from "@/bridge";
import type { ReceivedSnapshot } from "@/bridge/types";
import { useOnboarding } from "../onboarding/session";
import { READINESS_CMD, ReadinessAsker, readinessAllowed, readinessKey, readinessShown, wizardVerdict,
  type ReadinessLine } from "./honesty";

export function useReadiness(snap: ReceivedSnapshot): string | null {
  const allowed = readinessAllowed(snap);
  const key = readinessKey(snap, wizardVerdict(useOnboarding()));
  const [got, setGot] = useState<ReadinessLine | null>(null);
  const [asker] = useState(() => new ReadinessAsker({
    send: () => send(READINESS_CMD), set: (f, ms) => setTimeout(f, ms), clear: (t) => clearTimeout(t as number),
    now: () => Date.now(), show: setGot,
  }));
  useEffect(() => { asker.update(key, allowed); return () => asker.stop(); }, [asker, key, allowed]);
  return readinessShown(got, key, allowed);
}
