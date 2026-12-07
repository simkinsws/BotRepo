/* Page-level UI requests (which dialog or menu is open), shared by the tabs. Local view state only; the
   configuration itself lives in the store. */
import { createContext, useContext } from "react";
import type { TabId } from "./keyboardMapping.types";

export type DialogSpec =
  | { kind: "rebind"; actionId: string }
  | { kind: "assignKey"; keyCode: string }
  | { kind: "create" }
  | { kind: "duplicate"; id: string }
  | { kind: "delete"; id: string }
  /** export a saved profile, or (no id) the current draft */
  | { kind: "export"; id?: string }
  | { kind: "importJson" }
  | { kind: "editItem"; slot: number }
  | { kind: "saveAsNew" };

export interface Ui {
  open: (d: DialogSpec) => void;
  openKeyMenu: (keyId: string, x: number, y: number) => void;
  goTab: (tab: TabId, opts?: { pickFile?: boolean }) => void;
  /** set when another tab asked the Import tab to open the file picker */
  pickFile: boolean;
  clearPickFile: () => void;
}

export const UiCtx = createContext<Ui | null>(null);
export function useUi(): Ui {
  const u = useContext(UiCtx);
  if (!u) throw new Error("useUi outside KeyboardMappingPage");
  return u;
}
