/* Design-system opt-in (DS1, user decision U1: incremental adoption). A component of this folder renders its design-
   system markup only inside a <DsScope> (ds-scope.tsx); outside one it renders exactly its legacy markup, so the
   production screens are unchanged. This file has no CSS import: a production screen that imports a component does
   not pull the design-system stylesheet. */
import { createContext, useContext, useSyncExternalStore } from "react";

/** true inside a DsScope */
export const DsContext = createContext(false);
export const useDs = (): boolean => useContext(DsContext);

/** true inside a design-system Dialog: popovers (select lists) use the in-dialog layer */
export const DsDialogContext = createContext(false);

export const cx = (...c: (string | false | null | undefined)[]): string => c.filter(Boolean).join(" ");

/** Tooltip attributes for the one tooltip layer of the surrounding DsScope (hover and keyboard focus). */
export const tip = (text: string | null | undefined): Record<string, string> => (text ? { "data-ds-tip": text } : {});

/* The open design-system dialogs, newest last. The tooltip layer reads it (no page tooltip above a dialog) and each
   dialog uses it to act only while it is the topmost one. */
let stack: HTMLElement[] = [];
const listeners = new Set<() => void>();
const emit = () => listeners.forEach((l) => l());
export const dialogStack = {
  push(el: HTMLElement) { stack = [...stack, el]; emit(); },
  remove(el: HTMLElement) { stack = stack.filter((x) => x !== el); emit(); },
  top: (): HTMLElement | null => stack[stack.length - 1] ?? null,
  subscribe(l: () => void) { listeners.add(l); return () => { listeners.delete(l); }; },
};
export const useTopDialog = (): HTMLElement | null => useSyncExternalStore(dialogStack.subscribe, dialogStack.top, () => null);
