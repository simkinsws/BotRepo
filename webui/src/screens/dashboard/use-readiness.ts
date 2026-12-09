/* The Dashboard's readiness line (G10; WP2 review M1 / m1 / m3, re-check R2 / R4 / N5; rules and the request logic in
   ./honesty.ts, ReadinessAsker). This hook only wires the asker to React, the bridge and the page's timers.
   Asked through dash.readiness (a reply, never a push): the setup wizard's "onboarding" state is only READ here, so the
   wizard opens exactly as before. Asked on mount and whenever the situation changes, only in the Smart Patrol mode and
   never while farming. The production Dashboard's Session Information card also needs to tell "ready" from "not
   checked" (both show no line): the asker reports each answer's verdict too (honesty.readinessStatus).
   W1: the same answer carries the Setup step of the first blocker (R-8, the Dashboard's Fix this) and each capability's
   readiness row (C.4, the Farming page's switches; `extra` = the switches' state, so a change asks again). */
import { useEffect, useState } from "react";
import { CH, hub, send, subscribe } from "@/bridge";
import type { ReceivedSnapshot } from "@/bridge/types";
import { useOnboarding } from "../onboarding/session";
import { READINESS_CMD, ReadinessAsker, readinessAllowed, readinessExtras, readinessKey, readinessShown, readinessStatus,
  wizardVerdict, type CapReadiness, type ReadinessLine, type ReadinessState, type ReadinessVerdict } from "./honesty";

export interface Readiness { line: string | null; state: ReadinessState; detail: string | null; fix: string | null;
  caps: Record<string, CapReadiness> | null }

export function useReadinessState(snap: ReceivedSnapshot, extra: string | null = null): Readiness {
  const allowed = readinessAllowed(snap);
  const key = readinessKey(snap, wizardVerdict(useOnboarding()), extra);
  return useAsked(key, allowed, snap.view.farming);
}

/** The asker for one situation (key), wired to React, the bridge and the timers. */
function useAsked(key: string, allowed: boolean, farming: boolean): Readiness {
  const [got, setGot] = useState<ReadinessLine | null>(null);
  const [verdict, setVerdict] = useState<ReadinessVerdict | null>(null);
  const [asker] = useState(() => new ReadinessAsker({
    send: () => send(READINESS_CMD), set: (f, ms) => setTimeout(f, ms), clear: (t) => clearTimeout(t as number),
    now: () => Date.now(), show: setGot, verdict: setVerdict,
  }));
  useEffect(() => { asker.update(key, allowed); return () => asker.stop(); }, [asker, key, allowed]);
  const status = readinessStatus(farming, allowed, key, got, verdict);
  return { line: readinessShown(got, key, allowed), state: status.state, detail: status.line,
    ...readinessExtras(status.state, key, got) };
}

/** W1 C.4: the capability rows for a screen that does not render the snapshot (Farming): the same request and rules,
    the situation read from the snapshot channel on each push, the screen re-rendered only when that situation changes
    (not at the snapshot rate). Before the first snapshot: null (the plain lines). `extra`: the switches' state. */
interface Situation { key: string; allowed: boolean; farming: boolean }
function situation(snap: ReceivedSnapshot | undefined, wizard: string | null, extra: string): Situation | null {
  if (!snap?.view) return null;
  return { key: readinessKey(snap, wizard, extra), allowed: readinessAllowed(snap), farming: snap.view.farming };
}
export function useCapReadiness(extra: string): Record<string, CapReadiness> | null {
  const wizard = wizardVerdict(useOnboarding());
  const [sit, setSit] = useState<Situation | null>(() => situation(hub.latest<ReceivedSnapshot>(CH.snapshot), wizard, extra));
  useEffect(() => {
    const read = () => setSit((old) => {
      const now = situation(hub.latest<ReceivedSnapshot>(CH.snapshot), wizard, extra);
      return old && now && old.key === now.key && old.allowed === now.allowed && old.farming === now.farming ? old : now;
    });
    read();
    return subscribe(CH.snapshot, read);
  }, [wizard, extra]);
  const r = useAsked(sit?.key ?? "", !!sit?.allowed, !!sit?.farming);
  return sit ? r.caps : null;
}

/** The readiness line alone ("" / refused / another situation: null). */
export function useReadiness(snap: ReceivedSnapshot): string | null {
  return useReadinessState(snap).line;
}
