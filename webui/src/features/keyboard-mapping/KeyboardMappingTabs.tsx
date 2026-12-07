/* The four internal tabs (spec 5.5): ARIA tablist with roving focus (Left / Right / Home / End). Switching keeps the
   draft. */
import { useRef, type KeyboardEvent } from "react";
import { Image, Keyboard, Layers, List } from "lucide-react";
import type { TabId } from "./keyboardMapping.types";

export const TABS: { id: TabId; label: string; icon: typeof Keyboard }[] = [
  { id: "keyboard", label: "Keyboard", icon: Keyboard },
  { id: "bindings", label: "Actions & Bindings", icon: List },
  { id: "profiles", label: "Profiles", icon: Layers },
  { id: "import", label: "Import / Scan", icon: Image },
];

export const tabId = (t: TabId) => `km-tab-${t}`;
export const panelId = (t: TabId) => `km-panel-${t}`;

export function KeyboardMappingTabs({ active, onChange }: { active: TabId; onChange: (t: TabId) => void }) {
  const refs = useRef<(HTMLButtonElement | null)[]>([]);
  const onKeyDown = (e: KeyboardEvent, i: number) => {
    const n = TABS.length;
    const to = e.key === "ArrowRight" ? (i + 1) % n : e.key === "ArrowLeft" ? (i - 1 + n) % n : e.key === "Home" ? 0 : e.key === "End" ? n - 1 : -1;
    if (to < 0) return;
    e.preventDefault();
    onChange(TABS[to].id);
    refs.current[to]?.focus();
  };
  return (
    <div className="km-tabs" role="tablist" aria-label="Keyboard Mapping sections">
      {TABS.map((t, i) => (
        <button key={t.id} ref={(el) => { refs.current[i] = el; }} type="button" role="tab" id={tabId(t.id)} className="km-tab"
          aria-selected={active === t.id} aria-controls={panelId(t.id)} tabIndex={active === t.id ? 0 : -1}
          onClick={() => onChange(t.id)} onKeyDown={(e) => onKeyDown(e, i)}>
          <t.icon aria-hidden="true" /><span>{t.label}</span>
        </button>
      ))}
    </div>
  );
}
