/* Tabs (design system; from the Keyboard Mapping module's tab strip): an ARIA tablist with roving focus (Left / Right /
   Home / End move and select). The panel is the consumer's: give it id={panelDomId(prefix, id)} and
   aria-labelledby={tabDomId(prefix, id)}. */
import { useRef, type KeyboardEvent } from "react";
import type { LucideIcon } from "lucide-react";
import { cx } from "./ds-context";

export interface TabItem<T extends string> { id: T; label: string; icon?: LucideIcon }

export const tabDomId = (prefix: string, id: string) => `${prefix}-tab-${id}`;
export const panelDomId = (prefix: string, id: string) => `${prefix}-panel-${id}`;

export function Tabs<T extends string>({ items, value, onChange, label, idPrefix, className }: {
  items: readonly TabItem<T>[]; value: T; onChange: (id: T) => void; label: string; idPrefix: string; className?: string;
}) {
  const refs = useRef<(HTMLButtonElement | null)[]>([]);
  const onKeyDown = (e: KeyboardEvent, i: number) => {
    const n = items.length;
    const to = e.key === "ArrowRight" ? (i + 1) % n : e.key === "ArrowLeft" ? (i - 1 + n) % n : e.key === "Home" ? 0 : e.key === "End" ? n - 1 : -1;
    if (to < 0) return;
    e.preventDefault();
    onChange(items[to].id);
    refs.current[to]?.focus();
  };
  return (
    <div className={cx("ds-tabs", className)} role="tablist" aria-label={label}>
      {items.map((t, i) => (
        <button key={t.id} ref={(el) => { refs.current[i] = el; }} type="button" role="tab" id={tabDomId(idPrefix, t.id)} className="ds-tab"
          aria-selected={value === t.id} aria-controls={panelDomId(idPrefix, t.id)} tabIndex={value === t.id ? 0 : -1}
          onClick={() => onChange(t.id)} onKeyDown={(e) => onKeyDown(e, i)}>
          {t.icon && <t.icon aria-hidden="true" />}<span>{t.label}</span>
        </button>
      ))}
    </div>
  );
}
