/* Who shows the calibration session (W1 STEP_MAP gap 3). While the setup wizard is open, every calibration session
   is the wizard's: it shows the frame in its own steps, and the developer calibration panel
   (webui/src/screens/calibration/index.tsx) yields. A small store without the design system, so that panel can read it. */
import { useSyncExternalStore } from "react";

let owns = false;
const subs = new Set<() => void>();

export const calibOwner = {
  get: (): boolean => owns,
  set(v: boolean) {
    if (v === owns) return;
    owns = v;
    subs.forEach((f) => f());
  },
  subscribe(f: () => void) {
    subs.add(f);
    return () => { subs.delete(f); };
  },
};

/** true while the setup wizard owns the calibration session (the developer panel then shows nothing for it) */
export const useWizardOwnsCalib = (): boolean => useSyncExternalStore(calibOwner.subscribe, calibOwner.get, calibOwner.get);
