/* The System Resources card's data (./resources.ts). The card asks the app to sample ONLY while it is mounted and the
   page is visible: mount + visible = {"on": true}, unmount or hidden = {"on": false} (dash.resources, a reply; the
   readings arrive on the "resources" channel). The Mini never mounts the card, so it never samples. A reading from an
   earlier time the card was shown is never replayed: the card starts at "Measuring...". */
import { useEffect, useState } from "react";
import { hub, send } from "@/bridge";
import { RESOURCES, RESOURCES_CMD, ResourcesSwitch, normalizeResources, type ResourcesState } from "./resources";

export function useResources(): ResourcesState | null {
  const [r, setR] = useState<ResourcesState | null>(null);
  useEffect(() => {
    const off = hub.subscribe(RESOURCES, (p) => setR(normalizeResources(p)));
    const sw = new ResourcesSwitch((on) => { void send(RESOURCES_CMD, { on }); });
    const visible = () => document.visibilityState !== "hidden";
    const onVis = () => sw.update(true, visible());
    sw.update(true, visible());
    document.addEventListener("visibilitychange", onVis);
    return () => { document.removeEventListener("visibilitychange", onVis); sw.update(false, false); off(); };
  }, []);
  return r;
}
