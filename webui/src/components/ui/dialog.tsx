/* Dialog and ConfirmDialog (design system; DsScope only). Safety rules, the same as the application's PromptHost:
   - a click outside NEVER dismisses a dialog (there is no option for it); Escape is cancel (onClose);
   - focus moves into the dialog, is trapped there (Tab cycle and a focus guard) and goes back to the opener on close;
   - the first focus is never a destructive or starting action (primary / success / warning / danger buttons are
     skipped; a ConfirmDialog focuses Cancel);
   - layers: dialog 50, its popovers (select lists, tooltips of its controls) 60; page tooltips and toasts stay below.
   PromptHost (the engine's prompts) is a separate component and is not changed by this file. */
import { useEffect, useId, useRef, type KeyboardEvent, type ReactNode, type RefObject } from "react";
import { X, type LucideIcon } from "lucide-react";
import { Button, IconButton, type ButtonVariant } from "./button";
import { DsDialogContext, cx, dialogStack } from "./ds-context";

const FOCUSABLE = 'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';
const ACTION = '[data-ds-variant="primary"], [data-ds-variant="success"], [data-ds-variant="warning"], [data-ds-variant="danger"]';

const visible = (root: HTMLElement) => [...root.querySelectorAll<HTMLElement>(FOCUSABLE)].filter((x) => x.offsetParent !== null || x === document.activeElement);
/** the first focusable element that is not a destructive or starting action (inside a tip wrapper: the wrapper's button decides) */
const firstSafe = (root: HTMLElement) => visible(root).find((x) => !x.matches(ACTION) && !x.querySelector(ACTION));

export interface DialogProps {
  title: ReactNode;
  description?: ReactNode;
  /** cancel: the close button and Escape call it (never an outside click) */
  onClose: () => void;
  children?: ReactNode;
  footer?: ReactNode;
  /** sm 460px, md 480px (default), lg 560px */
  size?: "sm" | "md" | "lg";
  /** the element to focus first (never a destructive or starting action) */
  initialFocus?: RefObject<HTMLElement | null>;
  labelledBy?: string;
  className?: string;
  closeLabel?: string;
}

export function Dialog({ title, description, onClose, children, footer, size = "md", initialFocus, labelledBy, className, closeLabel = "Close" }: DialogProps) {
  const ref = useRef<HTMLDivElement>(null);
  const uid = useId();
  const titleId = labelledBy ?? `${uid}-title`;
  const descId = description ? `${uid}-desc` : undefined;
  const close = useRef(onClose);
  close.current = onClose;
  useEffect(() => {
    const el = ref.current!;
    const opener = document.activeElement as HTMLElement | null;
    dialogStack.push(el);
    const want = initialFocus?.current;
    (want && !want.matches(ACTION) ? want : firstSafe(el) ?? el).focus();
    // focus guard: focus that leaves the topmost dialog (other than into its own portalled popovers) comes back
    const guard = (e: FocusEvent) => {
      const t = e.target as Element | null;
      if (dialogStack.top() !== el || !t || el.contains(t) || t.closest("[data-ds-portal]")) return;
      (firstSafe(el) ?? el).focus();
    };
    document.addEventListener("focusin", guard);
    return () => {
      document.removeEventListener("focusin", guard);
      dialogStack.remove(el);
      if (opener && document.contains(opener)) opener.focus();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const onKeyDown = (e: KeyboardEvent) => {
    const el = ref.current;
    // only the topmost dialog acts, and only on keys typed inside it (React also bubbles events from portals)
    if (!el || dialogStack.top() !== el || !(e.target instanceof Node) || !el.contains(e.target)) return;
    if (e.key === "Escape" && !e.defaultPrevented) { e.stopPropagation(); close.current(); return; }
    if (e.key !== "Tab") return;
    const items = visible(el);
    if (!items.length) { e.preventDefault(); return; }
    const first = items[0], last = items[items.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  };
  return (
    // the backdrop keeps focus where it is and never closes the dialog
    <div className="ds-dialog-backdrop" onMouseDown={(e) => { if (e.target === e.currentTarget) e.preventDefault(); }}>
      <div ref={ref} className={cx("ds-dialog", size !== "md" && `ds-dialog--${size}`, className)} role="dialog" aria-modal="true"
        aria-labelledby={titleId} aria-describedby={descId} tabIndex={-1} onKeyDown={onKeyDown}>
        <DsDialogContext.Provider value={true}>
          <div className="ds-dialog__head">
            <div>
              <h2 id={titleId}>{title}</h2>
              {description && <p id={descId}>{description}</p>}
            </div>
            <IconButton variant="ghost" size="sm" icon={X} label={closeLabel} className="ds-dialog__close" onClick={() => close.current()} />
          </div>
          <div className="ds-dialog__body">{children}</div>
          {footer && <div className="ds-dialog__foot">{footer}</div>}
        </DsDialogContext.Provider>
      </div>
    </div>
  );
}

export interface ConfirmDialogProps {
  title: ReactNode;
  description?: ReactNode;
  children?: ReactNode;
  confirmLabel: string;
  cancelLabel?: string;
  onConfirm: () => void;
  /** Escape, the close button and Cancel */
  onCancel: () => void;
  /** a destructive action: the confirm button is the danger variant */
  destructive?: boolean;
  confirmVariant?: Extract<ButtonVariant, "primary" | "success" | "warning" | "danger">;
  confirmIcon?: LucideIcon;
  confirmDisabled?: boolean;
  /** why the confirm button is disabled (or what it does) */
  confirmTip?: string | null;
  size?: DialogProps["size"];
}

/** A two-choice confirmation. Cancel has the first focus; an outside click never dismisses it (there is no option for
    it); held (auto-repeated) Enter / Space presses are ignored, so a key held from before cannot confirm. */
export function ConfirmDialog({ title, description, children, confirmLabel, cancelLabel = "Cancel", onConfirm, onCancel, destructive,
  confirmVariant, confirmIcon, confirmDisabled, confirmTip, size }: ConfirmDialogProps) {
  const cancel = useRef<HTMLButtonElement>(null);
  const ignoreRepeat = (e: KeyboardEvent) => { if (e.repeat && (e.key === "Enter" || e.key === " ")) e.preventDefault(); };
  return (
    <Dialog title={title} description={description} onClose={onCancel} initialFocus={cancel} size={size}
      footer={<div onKeyDownCapture={ignoreRepeat} style={{ display: "contents" }}>
        <Button ref={cancel} onClick={onCancel}>{cancelLabel}</Button>
        <Button variant={destructive ? "danger" : confirmVariant ?? "primary"} icon={confirmIcon} disabled={confirmDisabled} tip={confirmTip}
          onClick={onConfirm}>{confirmLabel}</Button>
      </div>}>
      {children}
    </Dialog>
  );
}
