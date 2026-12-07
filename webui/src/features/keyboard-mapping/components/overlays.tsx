/* The key context menu (spec 7.5) and the small popup menu it uses. The page's tooltip layer and toast stack are the
   design system's (DsScope's TooltipLayer, feedback.tsx ToastStack). */
import { useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent } from "react";
import { Eraser, Pencil, ScanSearch, type LucideIcon } from "lucide-react";

export interface MenuState { keyId: string; x: number; y: number; title: string; assigned: boolean; reserved: boolean }

export interface MenuItem { label: string; icon: LucideIcon; onSelect: () => void; disabled?: boolean; danger?: boolean }

/** A small popup menu at (x, y): focus moves into it, arrow keys move, Escape / Tab / outside click close it and the
    opener gets focus back. */
export function PopupMenu({ x, y, title, items, onClose }: { x: number; y: number; title: string; items: MenuItem[]; onClose: () => void }) {
  const ref = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState({ left: x, top: y });
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    setPos({ left: Math.max(8, Math.min(x, window.innerWidth - el.offsetWidth - 8)), top: Math.max(8, Math.min(y, window.innerHeight - el.offsetHeight - 8)) });
    const opener = document.activeElement as HTMLElement | null;
    el.querySelector<HTMLElement>("button:not([disabled])")?.focus();
    return () => { if (opener && document.contains(opener)) opener.focus(); };
  }, [x, y]);
  useEffect(() => {
    const down = (e: PointerEvent) => { if (!ref.current?.contains(e.target as Node)) onClose(); };
    window.addEventListener("pointerdown", down, true);
    window.addEventListener("resize", onClose);
    return () => { window.removeEventListener("pointerdown", down, true); window.removeEventListener("resize", onClose); };
  }, [onClose]);
  const onKeyDown = (e: KeyboardEvent) => {
    const list = [...(ref.current?.querySelectorAll<HTMLElement>("button:not([disabled])") ?? [])];
    const i = list.indexOf(document.activeElement as HTMLElement);
    if (e.key === "Escape" || e.key === "Tab") { e.preventDefault(); e.stopPropagation(); onClose(); }
    else if (e.key === "ArrowDown") { e.preventDefault(); list[(i + 1) % list.length]?.focus(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); list[(i - 1 + list.length) % list.length]?.focus(); }
    else if (e.key === "Home") { e.preventDefault(); list[0]?.focus(); }
    else if (e.key === "End") { e.preventDefault(); list[list.length - 1]?.focus(); }
  };
  return (
    <div ref={ref} className="km-menu" role="menu" aria-label={`${title} options`} style={pos} onKeyDown={onKeyDown}>
      <div className="km-menu__title">{title}</div>
      {items.map(({ label, icon: Icon, onSelect, disabled, danger }) => (
        <button key={label} type="button" role="menuitem" className={danger ? "km-menu__item km-menu__item--danger" : "km-menu__item"}
          disabled={disabled} onClick={() => { onClose(); onSelect(); }}>
          <Icon aria-hidden="true" />{label}
        </button>
      ))}
    </div>
  );
}

export function KeyMenu({ menu, onClose, onInspect, onEdit, onClear }: {
  menu: MenuState; onClose: () => void; onInspect: () => void; onEdit: () => void; onClear: () => void;
}) {
  return (
    <PopupMenu x={menu.x} y={menu.y} title={menu.title} onClose={onClose} items={[
      { label: "Inspect", icon: ScanSearch, onSelect: onInspect },
      { label: menu.assigned ? "Edit binding" : "Assign an action", icon: Pencil, onSelect: onEdit, disabled: menu.reserved },
      { label: "Clear", icon: Eraser, onSelect: onClear, disabled: !menu.assigned || menu.reserved, danger: true },
    ]} />
  );
}
