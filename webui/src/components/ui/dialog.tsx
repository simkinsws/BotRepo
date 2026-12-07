/* Dialog and ConfirmDialog (design system; DsScope only). What they do:
   - a click outside NEVER dismisses a dialog (there is no option for it); Escape is cancel (onClose);
   - focus moves into the dialog, is trapped there (Tab cycle and a focus guard) and goes back to the opener on close;
   - the first focus is never a destructive or starting action (primary / success / warning / danger buttons are
     skipped; a ConfirmDialog focuses Cancel);
   - a held key never activates a control of the dialog: an auto-repeated Enter or Space, or an Enter / Space that was
     already down when the dialog opened, until it is released. A fresh press works. Text entry keeps its keys.
   - layers: dialog 50, its popovers (select lists, tooltips of its controls) 60; page tooltips and toasts stay below.
   NOT the rules of the application's PromptHost: there is no 400 ms arming, Space activates a focused button, the page
   behind is not inert (aria-modal and the focus guard only), a repeated Escape is not ignored, and focus is not
   recovered when the focused button becomes disabled. So safety prompts (Start, Reset, account, emergency-related) stay
   on PromptHost until ConfirmDialog has those rules and their tests (a DS2 prerequisite, see the README).
   PromptHost (the engine's prompts) is a separate component and is not changed by this file. */
import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode, type RefObject } from "react";
import { X, type LucideIcon } from "lucide-react";
import { Button, IconButton, type ButtonVariant } from "./button";
import { DsDialogContext, cx, dialogStack } from "./ds-context";

const FOCUSABLE = 'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';
const ACTION = '[data-ds-variant="primary"], [data-ds-variant="success"], [data-ds-variant="warning"], [data-ds-variant="danger"]';

const visible = (root: HTMLElement) => [...root.querySelectorAll<HTMLElement>(FOCUSABLE)].filter((x) => x.offsetParent !== null || x === document.activeElement);
/** the first focusable element that is not a destructive or starting action, nor a disabled one (aria-disabled) */
const firstSafe = (root: HTMLElement) => visible(root).find((x) => !x.matches(ACTION) && !x.matches('[aria-disabled="true"]'));

/* The activation keys that are down right now, tracked on the window (capture phase) from the moment this module loads,
   so a key pressed before a dialog opened is known when it opens. They are forgotten when the window gets the focus back
   (a key-up is lost while another window has it). */
const ACTIVATE = new Set(["Enter", " "]);
const held = new Set<string>();
if (typeof window !== "undefined") {
  window.addEventListener("keydown", (e) => { if (ACTIVATE.has(e.key)) held.add(e.key); }, true);
  window.addEventListener("keyup", (e) => { held.delete(e.key); }, true);
  window.addEventListener("focus", () => held.clear());
}
/** text entry keeps its keys: a textarea or an editable element (Enter, Space), a text field (Space) */
const TEXT_INPUT = new Set(["text", "search", "email", "url", "tel", "password", "number"]);
const typing = (t: EventTarget, key: string) =>
  t instanceof HTMLElement && (t.isContentEditable || t instanceof HTMLTextAreaElement || (key === " " && t instanceof HTMLInputElement && TEXT_INPUT.has(t.type)));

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
  // the activation keys already down when the dialog opens (first render); each leaves the set on its key-up
  const [heldAtOpen] = useState(() => new Set(held));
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
    const released = (e: globalThis.KeyboardEvent) => { heldAtOpen.delete(e.key); };
    const forget = () => heldAtOpen.clear();
    document.addEventListener("focusin", guard);
    window.addEventListener("keyup", released, true);
    window.addEventListener("focus", forget);
    return () => {
      document.removeEventListener("focusin", guard);
      window.removeEventListener("keyup", released, true);
      window.removeEventListener("focus", forget);
      dialogStack.remove(el);
      if (opener && document.contains(opener)) opener.focus();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  // a held key never activates a control (button, switch, checkbox, select) of the dialog: the key-down's default action
  // (Enter's click, Space's press) is cancelled, and the components' own handlers skip a prevented event
  const onKeyDownCapture = (e: KeyboardEvent) => {
    if (!ACTIVATE.has(e.key) || !(e.repeat || heldAtOpen.has(e.key)) || typing(e.target, e.key)) return;
    e.preventDefault();
  };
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
        aria-labelledby={titleId} aria-describedby={descId} tabIndex={-1} onKeyDownCapture={onKeyDownCapture} onKeyDown={onKeyDown}>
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
    it); a held Enter / Space never confirms (the Dialog's held-key rule). Not for safety prompts: see the file header. */
export function ConfirmDialog({ title, description, children, confirmLabel, cancelLabel = "Cancel", onConfirm, onCancel, destructive,
  confirmVariant, confirmIcon, confirmDisabled, confirmTip, size }: ConfirmDialogProps) {
  const cancel = useRef<HTMLButtonElement>(null);
  return (
    <Dialog title={title} description={description} onClose={onCancel} initialFocus={cancel} size={size}
      footer={<>
        <Button ref={cancel} onClick={onCancel}>{cancelLabel}</Button>
        <Button variant={destructive ? "danger" : confirmVariant ?? "primary"} icon={confirmIcon} disabled={confirmDisabled} tip={confirmTip}
          onClick={onConfirm}>{confirmLabel}</Button>
      </>}>
      {children}
    </Dialog>
  );
}
