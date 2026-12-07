/* Text inputs of the design system (DsScope only; new components, no legacy form): Input, Textarea, SearchInput and
   the Field wrapper (label, required mark, error or hint). Heights follow the control-height tokens. */
import * as React from "react";
import { Search } from "lucide-react";
import { cx } from "./ds-context";

export const Input = React.forwardRef<HTMLInputElement, React.InputHTMLAttributes<HTMLInputElement>>(({ className, ...p }, ref) => (
  <input ref={ref} className={cx("ds-input", className)} {...p} />
));
Input.displayName = "Input";

export const Textarea = React.forwardRef<HTMLTextAreaElement, React.TextareaHTMLAttributes<HTMLTextAreaElement>>(({ className, ...p }, ref) => (
  <textarea ref={ref} className={cx("ds-textarea", className)} {...p} />
));
Textarea.displayName = "Textarea";

/** A search box: a magnifier icon inside a type="search" input; `className` goes to the wrapping label. */
export const SearchInput = React.forwardRef<HTMLInputElement, React.InputHTMLAttributes<HTMLInputElement>>(({ className, ...p }, ref) => (
  <label className={cx("ds-search", className)}>
    <Search aria-hidden="true" />
    <input ref={ref} type="search" className="ds-input" {...p} />
  </label>
));
SearchInput.displayName = "SearchInput";

export function Field({ label, required, error, hint, children, htmlFor, className }: {
  label: string; required?: boolean; error?: string | null; hint?: React.ReactNode; children: React.ReactNode; htmlFor?: string; className?: string;
}) {
  return (
    <div className={cx("ds-field", className)}>
      <label className="ds-label" htmlFor={htmlFor}>{label}{required && <span className="ds-req" aria-hidden="true">*</span>}</label>
      {children}
      {error ? <span className="ds-field__error" role="alert">{error}</span> : hint ? <span className="ds-field__hint">{hint}</span> : null}
    </div>
  );
}
