/* The four internal tabs (spec 5.5), on the design system's Tabs (ARIA tablist with roving focus: Left / Right / Home
   / End). Switching keeps the draft. */
import { Image, Keyboard, Layers, List } from "lucide-react";
import { Tabs, panelDomId, tabDomId, type TabItem } from "@/components/ui/tabs";
import type { TabId } from "./keyboardMapping.types";

export const TABS: TabItem<TabId>[] = [
  { id: "keyboard", label: "Keyboard", icon: Keyboard },
  { id: "bindings", label: "Actions & Bindings", icon: List },
  { id: "profiles", label: "Profiles", icon: Layers },
  { id: "import", label: "Import / Scan", icon: Image },
];

export const tabId = (t: TabId) => tabDomId("km", t);
export const panelId = (t: TabId) => panelDomId("km", t);

export function KeyboardMappingTabs({ active, onChange }: { active: TabId; onChange: (t: TabId) => void }) {
  return <Tabs className="km-tabs" items={TABS} value={active} onChange={onChange} label="Keyboard Mapping sections" idPrefix="km" />;
}
