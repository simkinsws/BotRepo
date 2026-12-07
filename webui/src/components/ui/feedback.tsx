/* Feedback components of the design system (DsScope only): AlertBanner, StickyActionBar and the toast stack. */
import { useEffect, type HTMLAttributes, type ReactNode } from "react";
import { CircleAlert, CircleCheck, Info, TriangleAlert, X, type LucideIcon } from "lucide-react";
import { IconButton } from "./button";
import { cx } from "./ds-context";

/** A message in the page flow. danger (default): conflicts, errors, danger, with a red bar; info, warning, accent: notes. Give
    it role="alert" for an error that appears, role="status" or "note" otherwise. Never colour alone: an icon and text. */
export function AlertBanner({ tone = "danger", icon: Icon, className, children, ...rest }: HTMLAttributes<HTMLDivElement> & {
  tone?: "danger" | "info" | "warning" | "accent"; icon?: LucideIcon;
}) {
  return (
    <div className={cx("ds-alert", tone !== "danger" && `ds-alert--${tone}`, className)} {...rest}>
      {Icon && <Icon aria-hidden="true" />}{children}
    </div>
  );
}

/** A bar of page actions that stays at the bottom of its scrolling panel. `note` takes the free room on the left and
    wraps its own text (it is dropped in short compact windows); `fill` spreads the buttons over the bar. */
export function StickyActionBar({ note, fill, className, children, ...rest }: HTMLAttributes<HTMLDivElement> & { note?: ReactNode; fill?: boolean }) {
  return (
    <div className={cx("ds-sticky-bar", fill && "ds-sticky-bar--fill", className)} {...rest}>
      {note && <span className="ds-sticky-bar__note">{note}</span>}
      {children}
    </div>
  );
}

export interface ToastItem { id: number; kind: "success" | "warning" | "error" | "info"; text: string }

const TOAST_ICON = { success: CircleCheck, warning: TriangleAlert, error: CircleAlert, info: Info };

/** The toast stack (bottom right, the toast layer: below dialogs). Each toast closes itself after 5 s (an error after
    7 s) or by its dismiss button. */
export function ToastStack({ items, onDismiss }: { items: ToastItem[]; onDismiss: (id: number) => void }) {
  useEffect(() => {
    if (!items.length) return;
    const timers = items.map((t) => window.setTimeout(() => onDismiss(t.id), t.kind === "error" ? 7000 : 5000));
    return () => timers.forEach((x) => window.clearTimeout(x));
  }, [items, onDismiss]);
  return (
    <div className="ds-toasts" role="status" aria-live="polite">
      {items.map((t) => {
        const Icon = TOAST_ICON[t.kind];
        return (
          <div key={t.id} className="ds-toast" data-kind={t.kind}>
            <Icon aria-hidden="true" />
            <span className="ds-toast__text">{t.text}</span>
            <IconButton variant="ghost" size="sm" icon={X} label="Dismiss" tip={null} className="ds-toast__dismiss" onClick={() => onDismiss(t.id)} />
          </div>
        );
      })}
    </div>
  );
}
