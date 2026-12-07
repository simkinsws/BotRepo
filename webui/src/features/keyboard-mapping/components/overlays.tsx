/* Page-level overlays: the single tooltip layer (hover and keyboard focus on any [data-km-tip]), local toasts
   (spec 11.3) and the key context menu (spec 7.5). Event listeners are attached to the module root only. */
import { useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent, type RefObject } from "react";
import { CircleAlert, CircleCheck, Eraser, Info, Pencil, ScanSearch, TriangleAlert, X, type LucideIcon } from "lucide-react";
import type { Toast } from "../keyboardMapping.types";

export function TooltipLayer({ root }: { root: RefObject<HTMLElement | null> }) {
  const [t, setT] = useState<{ text: string; r: DOMRect } | null>(null);
  const ref = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null);
  useEffect(() => {
    const el = root.current;
    if (!el) return;
    let cur: HTMLElement | null = null;
    const show = (target: EventTarget | null) => {
      const h = target instanceof Element ? (target.closest("[data-km-tip]") as HTMLElement | null) : null;
      if (h === cur) return;
      cur = h;
      setT(h && el.contains(h) ? { text: h.dataset.kmTip ?? "", r: h.getBoundingClientRect() } : null);
    };
    const over = (e: PointerEvent) => show(e.target);
    const leave = () => show(null);
    const focusIn = (e: FocusEvent) => show(e.target);
    const hide = () => { cur = null; setT(null); };
    el.addEventListener("pointerover", over);
    el.addEventListener("pointerleave", leave);
    el.addEventListener("focusin", focusIn);
    el.addEventListener("focusout", hide);
    el.addEventListener("scroll", hide, true);
    el.addEventListener("pointerdown", hide);
    return () => {
      el.removeEventListener("pointerover", over); el.removeEventListener("pointerleave", leave);
      el.removeEventListener("focusin", focusIn); el.removeEventListener("focusout", hide);
      el.removeEventListener("scroll", hide, true); el.removeEventListener("pointerdown", hide);
    };
  }, [root]);
  useLayoutEffect(() => {
    if (!t || !ref.current) { setPos(null); return; }
    const w = ref.current.offsetWidth, h = ref.current.offsetHeight;
    const left = Math.min(Math.max(8, t.r.left + t.r.width / 2 - w / 2), window.innerWidth - w - 8);
    const below = t.r.bottom + 8;
    const top = below + h > window.innerHeight - 8 ? t.r.top - h - 8 : below;
    setPos({ left, top });
  }, [t]);
  if (!t) return null;
  return (
    <div ref={ref} className="km-tooltip" role="tooltip" style={{ left: pos?.left ?? -9999, top: pos?.top ?? -9999 }}>{t.text}</div>
  );
}

const TOAST_ICON = { success: CircleCheck, warning: TriangleAlert, error: CircleAlert, info: Info };

export function Toasts({ toasts, dismiss }: { toasts: Toast[]; dismiss: (id: number) => void }) {
  useEffect(() => {
    if (!toasts.length) return;
    const timers = toasts.map((t) => window.setTimeout(() => dismiss(t.id), t.kind === "error" ? 7000 : 5000));
    return () => timers.forEach((x) => window.clearTimeout(x));
  }, [toasts, dismiss]);
  return (
    <div className="km-toasts" role="status" aria-live="polite">
      {toasts.map((t) => {
        const Icon = TOAST_ICON[t.kind];
        return (
          <div key={t.id} className="km-toast" data-kind={t.kind}>
            <Icon aria-hidden="true" />
            <span className="km-toast__text">{t.text}</span>
            <button type="button" className="km-row__edit" aria-label="Dismiss" onClick={() => dismiss(t.id)}><X aria-hidden="true" /></button>
          </div>
        );
      })}
    </div>
  );
}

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
