import * as React from "react";
import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";
import type { LucideIcon } from "lucide-react";
import { cn } from "@/lib/utils";
import { cx, tip as tipAttrs, useDs } from "./ds-context";

const buttonVariants = cva(
  "inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-lg text-sm font-semibold transition-colors " +
    "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/60 disabled:pointer-events-none " +
    // disabled: neutral but legible (muted text on a solid surface) instead of fading the coloured variant
    "disabled:cursor-not-allowed disabled:border disabled:border-border-strong disabled:bg-card-2 disabled:text-muted " +
    "disabled:shadow-none [&_svg]:size-4 [&_svg]:shrink-0",
  {
    variants: {
      variant: {
        default: "bg-card-2 text-foreground border border-border hover:bg-border",
        primary: "bg-primary text-white hover:bg-primary/90",
        success: "bg-success text-white hover:bg-success/90 shadow-[0_1px_0_0_rgba(255,255,255,0.15)_inset]",
        danger: "bg-danger/10 text-danger border border-danger/60 hover:bg-danger/20",
        ghost: "text-muted hover:bg-card-2 hover:text-foreground",
      },
      size: { default: "h-9 px-3.5", lg: "h-12 px-5 text-[15px]", sm: "h-8 px-3 text-[13px]" },
    },
    defaultVariants: { variant: "default", size: "default" },
  },
);

type LegacyVariant = NonNullable<VariantProps<typeof buttonVariants>["variant"]>;
type LegacySize = NonNullable<VariantProps<typeof buttonVariants>["size"]>;
/** Design-system variants. "default" is the legacy name of "secondary"; "info" is the cyan check / preview action. */
export type ButtonVariant = LegacyVariant | "secondary" | "warning" | "info";
export type ButtonSize = LegacySize | "md";

export interface ButtonProps extends Omit<React.ButtonHTMLAttributes<HTMLButtonElement>, "children"> {
  asChild?: boolean;
  variant?: ButtonVariant | null;
  size?: ButtonSize | null;
  children?: React.ReactNode;
  /** an icon before the label (design-system API; outside a DsScope it is rendered as the first child) */
  icon?: LucideIcon;
  /** a tooltip, linked as the button's description when it adds to the name. With `disabled` it is the reason: the button
      stays focusable (aria-disabled) and its action never runs. Outside a DsScope: the title. */
  tip?: string | null;
}

// outside a DsScope a design-system value falls back to the nearest legacy one
const LEGACY_VARIANT: Record<ButtonVariant, LegacyVariant> = {
  default: "default", secondary: "default", warning: "default", info: "default", primary: "primary", success: "success", danger: "danger", ghost: "ghost",
};
const DS_VARIANT: Record<ButtonVariant, string> = {
  default: "secondary", secondary: "secondary", primary: "primary", success: "success", warning: "warning", danger: "danger", info: "info", ghost: "ghost",
};

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, asChild = false, icon: Icon, tip, children, ...props }, ref) => {
    const ds = useDs();
    if (ds) return <DsButton ref={ref} className={className} variant={variant} size={size} asChild={asChild} icon={Icon} tip={tip} {...props}>{children}</DsButton>;
    const Comp = asChild ? Slot : "button";
    const v = variant ? LEGACY_VARIANT[variant] : variant;
    const s = size === "md" ? "default" : size;
    const extra = tip && props.title === undefined ? { title: tip } : {};
    const content = Icon && !asChild ? <><Icon aria-hidden="true" />{children}</> : children;
    return <Comp className={cn(buttonVariants({ variant: v, size: s, className }))} ref={ref} {...extra} {...props}>{content}</Comp>;
  },
);
Button.displayName = "Button";

/* The design-system button (inside a DsScope). A separate component so the legacy path keeps its exact hooks and markup.
   Disabled with a reason (`disabled` + `tip`): ONE focusable <button> with aria-disabled, a click handler that never runs
   the action, and the reason as its description (aria-describedby). The element is the same whether or not it is
   disabled, so toggling `disabled` never remounts it and the focus stays on it. */
const DsButton = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, asChild = false, icon: Icon, tip, children, disabled, onClick, ...props }, ref) => {
    const tipId = React.useId();
    const Comp = asChild ? Slot : "button";
    const v = DS_VARIANT[variant ?? "default"];
    const s = !size || size === "default" ? "md" : size;
    const iconOnly = typeof className === "string" && className.split(" ").includes("ds-btn--icon");
    const name = iconOnly ? props["aria-label"] : typeof children === "string" ? children : props["aria-label"];
    const reason = !!disabled && !!tip && !asChild;
    // a tip that only repeats the accessible name (an icon button's default) is not a description
    const describe = !asChild && !!tip && tip !== name;
    const describedBy = cx(props["aria-describedby"], describe && tipId) || undefined;
    return (
      <Comp ref={ref} type={asChild ? undefined : (props.type ?? "button")} data-ds-variant={v}
        className={cx("ds-btn", `ds-btn--${v}`, `ds-btn--${s}`, className)} {...(!disabled || reason ? tipAttrs(tip) : {})} {...props}
        disabled={reason ? undefined : disabled} aria-disabled={reason ? true : props["aria-disabled"]} aria-describedby={describedBy}
        onClick={reason ? (e: React.MouseEvent<HTMLButtonElement>) => e.preventDefault() : onClick}>
        {Icon && !asChild ? <><Icon aria-hidden="true" />{children}</> : children}
        {describe && <span id={tipId} hidden>{tip}</span>}
      </Comp>
    );
  },
);
DsButton.displayName = "DsButton";

export interface IconButtonProps extends Omit<ButtonProps, "icon" | "children" | "asChild"> {
  icon: LucideIcon;
  /** the accessible name (screen-reader text); also the tooltip unless `tip` is given */
  label: string;
}

/** A square icon-only button: the label is screen-reader text and (by default) the tooltip. */
export const IconButton = React.forwardRef<HTMLButtonElement, IconButtonProps>(({ icon: Icon, label, tip, className, ...props }, ref) => {
  const ds = useDs();
  return (
    <Button ref={ref} {...props} className={cx(ds && "ds-btn--icon", className)} aria-label={label} tip={tip === undefined ? label : tip}>
      <Icon aria-hidden="true" />
    </Button>
  );
});
IconButton.displayName = "IconButton";
