import * as React from "react";
import * as SwitchPrimitive from "@radix-ui/react-switch";
import { cn } from "@/lib/utils";
import { cx, useDs } from "./ds-context";

export const Switch = React.forwardRef<
  React.ElementRef<typeof SwitchPrimitive.Root>, React.ComponentPropsWithoutRef<typeof SwitchPrimitive.Root>
>(({ className, ...props }, ref) => {
  const ds = useDs();
  if (ds) {
    return (
      <SwitchPrimitive.Root ref={ref} className={cx("ds-switch", className)} {...props}>
        <SwitchPrimitive.Thumb className="ds-switch__thumb" />
      </SwitchPrimitive.Root>
    );
  }
  return (
  <SwitchPrimitive.Root ref={ref} className={cn(
    "disabled:cursor-not-allowed disabled:opacity-60 " +
    "peer inline-flex h-6 w-11 shrink-0 cursor-pointer items-center rounded-full border border-border-strong transition-colors " +
      "data-[state=checked]:bg-primary data-[state=checked]:border-primary data-[state=unchecked]:bg-card-2", className)}
    {...props}>
    <SwitchPrimitive.Thumb className="pointer-events-none block size-[18px] rounded-full bg-white shadow transition-transform
      data-[state=checked]:translate-x-[21px] data-[state=unchecked]:translate-x-[2px]" />
  </SwitchPrimitive.Root>
  );
});
Switch.displayName = "Switch";
