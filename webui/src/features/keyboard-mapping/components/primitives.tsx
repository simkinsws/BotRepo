/* Module UI primitives (spec 4): buttons, cards, inputs, pills, badges, switch, checkbox, modal. Styled by the
   module's own scoped CSS; Radix Switch / Checkbox (existing dependencies) supply the accessible behaviour. */
import {
  forwardRef, useEffect, useId, useRef, type ButtonHTMLAttributes, type KeyboardEvent, type ReactNode, type RefObject,
} from "react";
import * as SwitchPrimitive from "@radix-ui/react-switch";
import * as CheckboxPrimitive from "@radix-ui/react-checkbox";
import { Check as CheckIcon, ChevronDown, Lock, X, type LucideIcon } from "lucide-react";

export const cx = (...c: (string | false | null | undefined)[]): string => c.filter(Boolean).join(" ");

/** Tooltip attributes for the module's single tooltip layer (hover and keyboard focus). */
export const tip = (text: string | null | undefined): Record<string, string> => (text ? { "data-km-tip": text } : {});

type Variant = "primary" | "secondary" | "danger" | "preview" | "ghost";
export interface BtnProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
  size?: "sm" | "md" | "lg";
  icon?: LucideIcon;
  iconOnly?: boolean;
  /** shown on hover / focus; for a disabled button it explains why (the wrapper stays focusable) */
  tipText?: string | null;
}

export const Btn = forwardRef<HTMLButtonElement, BtnProps>(function Btn(
  { variant = "secondary", size = "md", icon: Icon, iconOnly, tipText, className, children, type = "button", ...rest }, ref) {
  const cls = cx("km-btn", variant !== "secondary" && `km-btn--${variant}`, size !== "md" && `km-btn--${size}`,
    iconOnly && "km-btn--icon", className);
  const b = (
    <button ref={ref} type={type} className={cls} {...(!rest.disabled ? tip(tipText) : {})} {...rest}>
      {Icon && <Icon aria-hidden="true" />}
      {iconOnly ? <span className="km-sr-only">{children}</span> : children}
    </button>
  );
  if (rest.disabled && tipText) {
    return <span className="km-tip-wrap" tabIndex={0} aria-label={`${typeof children === "string" ? children : ""}: ${tipText}`} {...tip(tipText)}>{b}</span>;
  }
  return b;
});

export function Card({ className, children, as: As = "section", ...rest }:
  { className?: string; children: ReactNode; as?: "section" | "div" | "aside" } & Record<string, unknown>) {
  return <As className={cx("km-card", className)} {...rest}>{children}</As>;
}

export function CardHead({ icon: Icon, title, desc, actions, iconColor, id, titleExtra, className }: {
  icon?: LucideIcon; title: ReactNode; desc?: ReactNode; actions?: ReactNode; iconColor?: string; id?: string; titleExtra?: ReactNode;
  className?: string;
}) {
  return (
    <div className={cx("km-card-head", className)}>
      {Icon && <Icon className="km-card-head__icon" aria-hidden="true" style={iconColor ? { color: iconColor } : undefined} />}
      <div className="km-card-head__text">
        <h2 className="km-card-title" id={id}>{title}{titleExtra}</h2>
        {desc && <p className="km-card-desc">{desc}</p>}
      </div>
      {actions && <div className="km-card-head__actions">{actions}</div>}
    </div>
  );
}

export function KeyPill({ text, cat, conflict, reserved, size, title }: {
  text: string | null; cat?: string; conflict?: boolean; reserved?: boolean; size?: "lg"; title?: string;
}) {
  if (reserved) return <span className="km-pill km-pill--reserved" {...tip(title)}><Lock aria-hidden="true" />{text}</span>;
  if (!text) return <span className="km-pill km-pill--empty" aria-label="Unassigned">—</span>;
  return <span className={cx("km-pill", conflict && "km-pill--conflict", size === "lg" && "km-pill--lg")} data-cat={cat} {...tip(title)}>{text}</span>;
}

export function Badge({ tone = "muted", icon: Icon, children, tipText }: {
  tone?: "green" | "amber" | "red" | "purple" | "cyan" | "muted"; icon?: LucideIcon; children: ReactNode; tipText?: string;
}) {
  return <span className={cx("km-badge", `km-badge--${tone}`)} {...tip(tipText)}>{Icon && <Icon aria-hidden="true" />}{children}</span>;
}

export function Toggle({ checked, onChange, label, disabled }: { checked: boolean; onChange: (v: boolean) => void; label: string; disabled?: boolean }) {
  return (
    <SwitchPrimitive.Root className="km-switch" checked={checked} onCheckedChange={onChange} aria-label={label} disabled={disabled}>
      <SwitchPrimitive.Thumb className="km-switch__thumb" />
    </SwitchPrimitive.Root>
  );
}

export function Check({ checked, onChange, label, disabled }: { checked: boolean; onChange: (v: boolean) => void; label: string; disabled?: boolean }) {
  return (
    <CheckboxPrimitive.Root className="km-check" checked={checked} onCheckedChange={(v) => onChange(v === true)} aria-label={label}
      disabled={disabled}>
      <CheckboxPrimitive.Indicator><CheckIcon aria-hidden="true" strokeWidth={3} /></CheckboxPrimitive.Indicator>
    </CheckboxPrimitive.Root>
  );
}

/** A native select styled as the spec's dropdown (icon on the left, 14px chevron on the right). */
export function SelectField({ value, onChange, options, label, icon: Icon, className, disabled, id }: {
  value: string; onChange: (v: string) => void; options: { value: string; label: string; disabled?: boolean }[]; label: string;
  icon?: LucideIcon; className?: string; disabled?: boolean; id?: string;
}) {
  return (
    <div className={cx("km-select", Icon && "km-select--icon", className)}>
      {Icon && <Icon className="km-select__icon" aria-hidden="true" />}
      <select id={id} value={value} onChange={(e) => onChange(e.target.value)} aria-label={label} disabled={disabled}>
        {options.map((o) => <option key={o.value} value={o.value} disabled={o.disabled}>{o.label}</option>)}
      </select>
      <ChevronDown className="km-select__chevron" aria-hidden="true" />
    </div>
  );
}

export function Field({ label, required, error, hint, children, htmlFor }: {
  label: string; required?: boolean; error?: string | null; hint?: ReactNode; children: ReactNode; htmlFor?: string;
}) {
  return (
    <div className="km-field">
      <label className="km-label" htmlFor={htmlFor}>{label}{required && <span className="km-req" aria-hidden="true">*</span>}</label>
      {children}
      {error ? <span className="km-field__error" role="alert">{error}</span> : hint ? <span className="km-field__hint">{hint}</span> : null}
    </div>
  );
}

const FOCUSABLE = 'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/** An accessible modal (spec 11.1): heading, close control, focus trap, Escape, focus restored to the opener. */
export function Modal({ title, desc, onClose, children, footer, size, initialFocus, closeOnEscape = true, labelledBy }: {
  title: ReactNode; desc?: ReactNode; onClose: () => void; children?: ReactNode; footer: ReactNode; size?: "wide" | "rebind";
  initialFocus?: RefObject<HTMLElement | null>; closeOnEscape?: boolean; labelledBy?: string;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const uid = useId();
  const titleId = labelledBy ?? `${uid}-title`;
  const close = useRef(onClose);
  close.current = onClose;
  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null;
    const el = initialFocus?.current ?? ref.current?.querySelector<HTMLElement>(FOCUSABLE);
    el?.focus();
    return () => { if (opener && document.contains(opener)) opener.focus(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key === "Escape" && closeOnEscape && !e.defaultPrevented) { e.stopPropagation(); close.current(); return; }
    if (e.key !== "Tab" || !ref.current) return;
    const items = [...ref.current.querySelectorAll<HTMLElement>(FOCUSABLE)].filter((x) => x.offsetParent !== null);
    if (!items.length) return;
    const first = items[0], last = items[items.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  };
  return (
    <div className="km-modal-backdrop" onMouseDown={(e) => { if (e.target === e.currentTarget) close.current(); }}>
      <div ref={ref} className={cx("km-modal", size && `km-modal--${size}`)} role="dialog" aria-modal="true" aria-labelledby={titleId}
        onKeyDown={onKeyDown}>
        <div className="km-modal__head">
          <div>
            <h2 id={titleId}>{title}</h2>
            {desc && <p>{desc}</p>}
          </div>
          <Btn variant="ghost" size="sm" iconOnly icon={X} className="km-modal__close" onClick={() => close.current()} tipText="Close">Close</Btn>
        </div>
        <div className="km-modal__body">{children}</div>
        <div className="km-modal__foot">{footer}</div>
      </div>
    </div>
  );
}
