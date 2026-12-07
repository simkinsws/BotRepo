/* Preview only: builds the initial mock state from URL parameters so each reference view can be rendered.
   ?tab=keyboard|bindings|profiles|import  &profile=<id>  &key=<KeyboardEvent.code>  &collapsed=1
   &state=conflict,review  (conflict: a draft edit that shares key 7; review: the demonstration import results with
   slots 1-4 and 9 confirmed by "the user"). Every value is applied through the same reducer the UI uses. */
import type { KeyboardModuleState, TabId } from "../keyboardMapping.types";
import { initialState, reducer, type ModuleAction } from "../state/keyboardMappingReducer";

const TABS: TabId[] = ["keyboard", "bindings", "profiles", "import"];

export function fixtureState(search: string): KeyboardModuleState {
  const q = new URLSearchParams(search);
  const steps: ModuleAction[] = [];
  const profile = q.get("profile");
  if (profile) steps.push({ type: "switchProfile", id: profile });
  const flags = new Set((q.get("state") ?? "").split(",").filter(Boolean));
  if (flags.has("conflict")) steps.push({ type: "assign", actionId: "app.overlay", keyCode: "Digit7" });
  if (flags.has("review") || flags.has("demo")) steps.push({ type: "detected/load" });
  if (flags.has("review")) for (const slot of [1, 2, 3, 4, 9]) steps.push({ type: "detected/update", slot, patch: { review: "confirmed" } });
  const key = q.get("key");
  if (key) steps.push({ type: "selectKey", keyCode: key });
  const action = q.get("action");
  if (action) steps.push({ type: "selectAction", actionId: action });
  const tab = q.get("tab") as TabId | null;
  if (tab && TABS.includes(tab)) steps.push({ type: "tab", tab });
  if (q.get("collapsed") === "1") steps.push({ type: "sidebar", collapsed: true });
  const s = steps.reduce(reducer, initialState());
  return { ...s, toasts: [] };                                     // fixture setup raises no notifications
}
