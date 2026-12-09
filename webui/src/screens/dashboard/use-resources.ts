/* The System Resources card's data (./resources.ts). The card asks the app to sample ONLY while it is mounted and the
   page is visible: mount + visible = {"on": true}, unmount or hidden = {"on": false} (dash.resources, a reply; the
   readings arrive on the "resources" channel). The Mini never mounts the card, so it never samples. A reading from an
   earlier time the card was shown is never replayed: the card starts at "Measuring...". A refused or unanswered
   request to switch on (the reply's ok false) shows that, with the app's reason, until a reading arrives (review m5); a
   later accepted request clears it back to "Measuring..." (re-check m5; a reading that already arrived is kept). */
import { useEffect, useState } from "react";
import { hub, send } from "@/bridge";
import { RESOURCES, RESOURCES_CMD, ResourcesSwitch, normalizeResources, refusedResources, type ResourcesState } from "./resources";

export function useResources(): ResourcesState | null {
  const [r, setR] = useState<ResourcesState | null>(null);
  useEffect(() => {
    let alive = true;
    const off = hub.subscribe(RESOURCES, (p) => setR(normalizeResources(p)));
    const sw = new ResourcesSwitch((on) => {
      void send(RESOURCES_CMD, { on }).then((reply) => {
        if (!on || !alive) return;
        if (!reply.ok) setR(refusedResources(reply.detail));
        else setR((cur) => (cur?.refused ? null : cur));
      });
    });
    const visible = () => document.visibilityState !== "hidden";
    const onVis = () => sw.update(true, visible());
    sw.update(true, visible());
    document.addEventListener("visibilitychange", onVis);
    return () => { alive = false; document.removeEventListener("visibilitychange", onVis); sw.update(false, false); off(); };
  }, []);
  return r;
}
