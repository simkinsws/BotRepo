/* React hooks over the bridge stores. */
import { useCallback, useEffect, useState, useSyncExternalStore } from "react";
import { CH, hub, prompts, toasts } from "./client";
import type { AppInfo, MapPayload, Pages, ReceivedSnapshot } from "./types";

/** The latest payload of a channel; re-renders on every push to it. */
export function useChannel<T>(channel: string): T | undefined {
  const sub = useCallback((cb: () => void) => hub.subscribe(channel, cb), [channel]);
  return useSyncExternalStore(sub, () => hub.latest<T>(channel));
}

export const useApp = () => useChannel<AppInfo>(CH.app) ?? null;
export const useSnapshot = () => useChannel<ReceivedSnapshot>(CH.snapshot) ?? null;
export const usePages = () => useChannel<Pages>(CH.pages) ?? null;
export const useMapPicture = () => useChannel<MapPayload | null>(CH.mapPreview) ?? null;
export const useCatalogMap = () => useChannel<MapPayload>(CH.catalogMap) ?? null;
export const useLogHistory = () => useChannel<string[][]>(CH.logHistory) ?? null;

export const usePrompts = () => useSyncExternalStore(prompts.subscribe, () => prompts.all());
export const useToasts = () => useSyncExternalStore(toasts.subscribe, () => toasts.all());

/** Wall clock, refreshed every `ms` (the page-side watchdog: no snapshot = no heartbeat). */
export function useNow(ms: number) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => { const id = setInterval(() => setNow(Date.now()), ms); return () => clearInterval(id); }, [ms]);
  return now;
}

export function useWindowSize() {
  const [s, setS] = useState({ w: window.innerWidth, h: window.innerHeight });
  useEffect(() => {
    const on = () => setS({ w: window.innerWidth, h: window.innerHeight });
    window.addEventListener("resize", on); return () => window.removeEventListener("resize", on);
  }, []);
  return s;
}
