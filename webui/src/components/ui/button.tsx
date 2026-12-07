import * as React from "react";
import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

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

export interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement>, VariantProps<typeof buttonVariants> {
  asChild?: boolean;
}

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, asChild = false, ...props }, ref) => {
    const Comp = asChild ? Slot : "button";
    return <Comp className={cn(buttonVariants({ variant, size, className }))} ref={ref} {...props} />;
  },
);
Button.displayName = "Button";
