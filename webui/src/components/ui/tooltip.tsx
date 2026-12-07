/* The ONE tooltip layer of a DsScope (rendered by DsScope; hover and keyboard focus on any [data-ds-tip] inside its
   root). Layer rules: a tooltip never draws above a dialog. While a dialog is open, page tips are hidden; a tip of a
   control inside the topmost dialog is shown on the in-dialog popover layer (so a disabled control's reason stays
   readable there). Use tip(text) from ds-context to mark an element. */
import { useEffect, useLayoutEffect, useRef, useState, type RefObject } from "react";
import { cx, dialogStack, useTopDialog } from "./ds-context";

export { tip } from "./ds-context";

export function TooltipLayer({ root }: { root: RefObject<HTMLElement | null> }) {
  const [t, setT] = useState<{ text: string; r: DOMRect; inDialog: boolean } | null>(null);
  const ref = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null);
  const top = useTopDialog();
  useEffect(() => { setT(null); }, [top]);           // a dialog opened or closed: drop the current tip
  useEffect(() => {
    const el = root.current;
    if (!el) return;
    let cur: HTMLElement | null = null;
    const show = (target: EventTarget | null) => {
      const h = target instanceof Element ? (target.closest("[data-ds-tip]") as HTMLElement | null) : null;
      if (h === cur) return;
      cur = h;
      const d = dialogStack.top();
      if (!h || !el.contains(h) || (d && !d.contains(h))) { setT(null); return; }
      setT({ text: h.dataset.dsTip ?? "", r: h.getBoundingClientRect(), inDialog: !!d });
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
    setPos({ left, top: below + h > window.innerHeight - 8 ? t.r.top - h - 8 : below });
  }, [t]);
  if (!t) return null;
  return (
    <div ref={ref} className={cx("ds-tooltip", t.inDialog && "ds-tooltip--in-dialog")} role="tooltip"
      style={{ left: pos?.left ?? -9999, top: pos?.top ?? -9999 }}>{t.text}</div>
  );
}
