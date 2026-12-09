/* The Dashboard's readiness line (G10; WP2 review M1 / m1 / m3; rules in ./honesty.ts, section "readiness").
   Asked through dash.readiness (a reply, never a push): the setup wizard's "onboarding" state is only READ here, so the
   wizard opens exactly as before. Asked on mount and again whenever the situation changes (readinessKey), at most once
   per READINESS_GAP_MS, never while farming (the line is hidden then; the end of farming is a change). */
import { useEffect, useRef, useState } from "react";
import { send } from "@/bridge";
import type { ReceivedSnapshot } from "@/bridge/types";
import { useOnboarding } from "../onboarding/session";
import { READINESS_CMD, readinessDelay, readinessKey, readinessShown, wizardVerdict, type ReadinessLine } from "./honesty";

export function useReadiness(snap: ReceivedSnapshot): string | null {
  const farming = snap.view.farming;
  const key = readinessKey(snap, wizardVerdict(useOnboarding()));
  const [got, setGot] = useState<ReadinessLine | null>(null);
  const last = useRef<number | null>(null);        // page time of the latest request
  const latest = useRef(0);                         // its number: only the latest request's reply is kept
  useEffect(() => {
    if (farming) return;
    const t = setTimeout(() => {
      last.current = Date.now();
      const id = ++latest.current;
      void send(READINESS_CMD).then((r) => {
        if (id === latest.current) setGot({ key, line: r.ok ? r.detail : "" });   // refused: nothing shown
      });
    }, readinessDelay(last.current, Date.now()));
    return () => clearTimeout(t);
  }, [key, farming]);
  return readinessShown(got, key, farming);
}
