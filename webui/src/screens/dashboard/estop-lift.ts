/* The floating layers never cover the Dashboard's or the Mini's Emergency stop (review B1, 2026-12-09).

   Two layers float over every page at a fixed place in the window: the update notice (screens/update, update-owned and
   not edited: bottom right, App.tsx's #app-update) and the toast stack (components/Toaster: top right, App.tsx's
   #app-toasts). On the Dashboard and the Mini the ONE Emergency stop (or its Reset) sits in a control row at the
   bottom of the window ([data-estop-zone]), so the notice covered it, and on a low window a tall toast stack could.

   While that control row is mounted, it publishes the distance from its top edge to the bottom of the window as the
   CSS variable --dashboard-estop-lift on the document element, and marks the document element with the class
   "dashboard-estop-lift". dashboard.css then places the update notice above the row and ends the toast stack above it
   (the toasts that do not fit are cut off until older ones expire: toasts are information only). Removed on unmount:
   with no Dashboard and no Mini the layers sit where they always did. The row is sticky (at the end of the scroll
   region it rests a padding above the bottom) and follows the cards above it on a tall window, so the distance is
   measured again when the row, the content above it, the scroll region or the window changes size and on a scroll; the
   variable is written only when the value changes. The scroll region (App.tsx .app-shell__content; the Mini has none,
   so the body) changes size whenever the header above it does (re-check N1: the header's stale banner moved the row by
   ~44 px with no other observed event). Presentation only: nothing here touches a control, a command or the e-stop. */
import { useLayoutEffect, type RefObject } from "react";

export const LIFT_VAR = "--dashboard-estop-lift";
export const LIFT_CLASS = "dashboard-estop-lift";

/** Whole pixels from the row's top edge to the window's bottom edge (never negative). */
export function liftPx(top: number, windowHeight: number): number {
  return Math.max(0, Math.ceil(windowHeight - top));
}

/** ref: an element of the control row; the row is its closest [data-estop-zone] (or the element itself). */
export function useEstopLift(ref: RefObject<HTMLElement | null>): void {
  useLayoutEffect(() => {
    const el = ref.current?.closest<HTMLElement>("[data-estop-zone]") ?? ref.current;
    if (!el) return;
    const root = document.documentElement;
    let last = -1;
    const measure = () => {
      const v = liftPx(el.getBoundingClientRect().top, window.innerHeight);
      if (v !== last) { last = v; root.style.setProperty(LIFT_VAR, `${v}px`); }
    };
    measure();
    root.classList.add(LIFT_CLASS);
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    if (el.parentElement) ro.observe(el.parentElement);
    ro.observe(el.closest<HTMLElement>(".app-shell__content") ?? document.body);   // N1: the header above it changed
    window.addEventListener("resize", measure);
    document.addEventListener("scroll", measure, true);
    return () => {
      ro.disconnect();
      window.removeEventListener("resize", measure);
      document.removeEventListener("scroll", measure, true);
      root.classList.remove(LIFT_CLASS);
      root.style.removeProperty(LIFT_VAR);
    };
  }, [ref]);
}
