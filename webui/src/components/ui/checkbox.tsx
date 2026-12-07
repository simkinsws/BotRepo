import * as React from "react";
import * as CheckboxPrimitive from "@radix-ui/react-checkbox";
import { Check } from "lucide-react";
import { cn } from "@/lib/utils";
import { cx, useDs } from "./ds-context";

export const Checkbox = React.forwardRef<
  React.ElementRef<typeof CheckboxPrimitive.Root>, React.ComponentPropsWithoutRef<typeof CheckboxPrimitive.Root>
>(({ className, ...props }, ref) => {
  const ds = useDs();
  if (ds) {
    return (
      <CheckboxPrimitive.Root ref={ref} className={cx("ds-check", className)} {...props}>
        <CheckboxPrimitive.Indicator><Check aria-hidden="true" strokeWidth={3} /></CheckboxPrimitive.Indicator>
      </CheckboxPrimitive.Root>
    );
  }
  return (
  <CheckboxPrimitive.Root ref={ref} className={cn(
    "disabled:cursor-not-allowed disabled:opacity-60 " +
    "size-[18px] shrink-0 rounded-[5px] border border-border-strong bg-card-2 data-[state=checked]:bg-primary " +
      "data-[state=checked]:border-primary", className)} {...props}>
    <CheckboxPrimitive.Indicator className="flex items-center justify-center text-white"><Check className="size-3.5" strokeWidth={3} /></CheckboxPrimitive.Indicator>
  </CheckboxPrimitive.Root>
  );
});
Checkbox.displayName = "Checkbox";
