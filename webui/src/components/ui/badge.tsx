import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const badgeVariants = cva("inline-flex items-center justify-center rounded-md px-2 py-0.5 text-[11px] font-bold tracking-wide", {
  variants: {
    tone: {
      info: "bg-primary/15 text-primary ring-1 ring-primary/30",
      ok: "bg-success/15 text-success ring-1 ring-success/30",
      warn: "bg-warning/15 text-warning ring-1 ring-warning/30",
      bad: "bg-danger/15 text-danger ring-1 ring-danger/30",
    },
  },
  defaultVariants: { tone: "info" },
});

export const Badge = ({ className, tone, ...p }: React.HTMLAttributes<HTMLSpanElement> & VariantProps<typeof badgeVariants>) => (
  <span className={cn(badgeVariants({ tone }), className)} {...p} />
);
