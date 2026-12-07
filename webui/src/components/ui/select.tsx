import * as React from "react";
import * as SelectPrimitive from "@radix-ui/react-select";
import { Check, ChevronDown, type LucideIcon } from "lucide-react";
import { cn } from "@/lib/utils";
import { DsDialogContext, cx, useDs } from "./ds-context";

export const Select = SelectPrimitive.Root;
export const SelectValue = SelectPrimitive.Value;

export const SelectTrigger = React.forwardRef<
  React.ElementRef<typeof SelectPrimitive.Trigger>, React.ComponentPropsWithoutRef<typeof SelectPrimitive.Trigger>
>(({ className, children, ...props }, ref) => {
  const ds = useDs();
  if (ds) {
    return (
      <SelectPrimitive.Trigger ref={ref} className={cx("ds-select__trigger", className)} {...props}>
        {children}
        <SelectPrimitive.Icon asChild><ChevronDown className="ds-select__chevron" aria-hidden="true" /></SelectPrimitive.Icon>
      </SelectPrimitive.Trigger>
    );
  }
  return (
  <SelectPrimitive.Trigger ref={ref} className={cn(
    "flex h-9 items-center justify-between gap-2 whitespace-nowrap rounded-lg border border-border bg-card-2 px-3 text-sm font-semibold " +
      "text-foreground focus:outline-none focus:ring-2 focus:ring-primary/50 disabled:cursor-not-allowed disabled:text-muted", className)} {...props}>
    {children}
    <SelectPrimitive.Icon asChild><ChevronDown className="size-4 text-muted" /></SelectPrimitive.Icon>
  </SelectPrimitive.Trigger>
  );
});
SelectTrigger.displayName = "SelectTrigger";

export const SelectContent = React.forwardRef<
  React.ElementRef<typeof SelectPrimitive.Content>, React.ComponentPropsWithoutRef<typeof SelectPrimitive.Content>
>(({ className, children, ...props }, ref) => {
  const ds = useDs();
  const inDialog = React.useContext(DsDialogContext);
  if (ds) {
    // the list is portalled to <body>: it carries .ds-root for the design-system styles and data-ds-portal so an open
    // dialog's focus guard accepts it; inside a dialog it uses the in-dialog popover layer
    return (
      <SelectPrimitive.Portal>
        <SelectPrimitive.Content ref={ref} position="popper" sideOffset={6} data-ds-portal=""
          className={cx("ds-root", "ds-select__content", inDialog && "ds-select__content--in-dialog", className)} {...props}>
          <SelectPrimitive.Viewport>{children}</SelectPrimitive.Viewport>
        </SelectPrimitive.Content>
      </SelectPrimitive.Portal>
    );
  }
  return (
  <SelectPrimitive.Portal>
    <SelectPrimitive.Content ref={ref} position="popper" sideOffset={6} className={cn(
      "z-50 min-w-[var(--radix-select-trigger-width)] overflow-hidden rounded-lg border border-border bg-card-2 p-1 shadow-xl", className)} {...props}>
      <SelectPrimitive.Viewport>{children}</SelectPrimitive.Viewport>
    </SelectPrimitive.Content>
  </SelectPrimitive.Portal>
  );
});
SelectContent.displayName = "SelectContent";

export const SelectItem = React.forwardRef<
  React.ElementRef<typeof SelectPrimitive.Item>, React.ComponentPropsWithoutRef<typeof SelectPrimitive.Item>
>(({ className, children, ...props }, ref) => {
  const ds = useDs();
  if (ds) {
    return (
      <SelectPrimitive.Item ref={ref} className={cx("ds-select__item", className)} {...props}>
        <span className="ds-select__check"><SelectPrimitive.ItemIndicator><Check aria-hidden="true" /></SelectPrimitive.ItemIndicator></span>
        <SelectPrimitive.ItemText>{children}</SelectPrimitive.ItemText>
      </SelectPrimitive.Item>
    );
  }
  return (
  <SelectPrimitive.Item ref={ref} className={cn(
    "relative flex cursor-default select-none items-center rounded-md py-1.5 pl-7 pr-2 text-sm outline-none " +
      "data-[highlighted]:bg-border data-[disabled]:opacity-50", className)} {...props}>
    <span className="absolute left-2 flex size-3.5 items-center justify-center">
      <SelectPrimitive.ItemIndicator><Check className="size-3.5" /></SelectPrimitive.ItemIndicator>
    </span>
    <SelectPrimitive.ItemText>{children}</SelectPrimitive.ItemText>
  </SelectPrimitive.Item>
  );
});
SelectItem.displayName = "SelectItem";

export interface SelectOption { value: string; label: string; disabled?: boolean }

// Radix reserves the empty string (it clears the value), so an option whose value is "" travels as this sentinel
const EMPTY = "__ds-empty__";
const toRadix = (v: string) => (v === "" ? EMPTY : v);
const fromRadix = (v: string) => (v === EMPTY ? "" : v);

/** A complete single-choice dropdown (design system): Radix Select with an optional icon on the left, the accessible
    name `label`, and plain string values ("" allowed, for example a "Choose…" first option). */
export function SelectInput({ value, onChange, options, label, icon: Icon, className, disabled, id, placeholder }: {
  value: string; onChange: (v: string) => void; options: SelectOption[]; label: string; icon?: LucideIcon; className?: string;
  disabled?: boolean; id?: string; placeholder?: string;
}) {
  const known = options.some((o) => o.value === value);
  return (
    <div className={cx("ds-select", Icon && "ds-select--icon", className)}>
      <Select value={known ? toRadix(value) : ""} onValueChange={(v) => onChange(fromRadix(v))} disabled={disabled}>
        <SelectTrigger id={id} aria-label={label}>
          {Icon && <Icon className="ds-select__icon" aria-hidden="true" />}
          <SelectValue placeholder={placeholder} />
        </SelectTrigger>
        <SelectContent>
          {options.map((o) => <SelectItem key={o.value} value={toRadix(o.value)} disabled={o.disabled}>{o.label}</SelectItem>)}
        </SelectContent>
      </Select>
    </div>
  );
}
