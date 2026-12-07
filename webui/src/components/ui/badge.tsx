import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { CircleAlert, CircleCheck, Clock, Info, TriangleAlert, type LucideIcon } from "lucide-react";
import { cn } from "@/lib/utils";
import { cx, tip as tipAttrs, useDs } from "./ds-context";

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

type LegacyTone = NonNullable<VariantProps<typeof badgeVariants>["tone"]>;
/** Design-system tones; the legacy names ok / warn / bad mean success / warning / danger. Stale (U3) is neutral grey. */
export type BadgeTone = LegacyTone | "neutral" | "accent" | "success" | "warning" | "danger" | "stale";
const LEGACY_TONE: Record<BadgeTone, LegacyTone> = {
  info: "info", ok: "ok", warn: "warn", bad: "bad", success: "ok", warning: "warn", danger: "bad", neutral: "info", accent: "info", stale: "info",
};
const DS_TONE: Record<BadgeTone, string> = {
  info: "info", ok: "success", warn: "warning", bad: "danger", success: "success", warning: "warning", danger: "danger", neutral: "neutral",
  accent: "accent", stale: "stale",
};

export interface BadgeProps extends Omit<React.HTMLAttributes<HTMLSpanElement>, "children"> {
  tone?: BadgeTone | null;
  /** design system: "md" (22px, default) or "sm" (20px) */
  size?: "sm" | "md";
  icon?: LucideIcon;
  tip?: string | null;
  children?: React.ReactNode;
}

export const Badge = ({ className, tone, size, icon: Icon, tip, children, ...p }: BadgeProps) => {
  const ds = useDs();
  if (!ds) {
    const extra = tip && p.title === undefined ? { title: tip } : {};
    return <span className={cn(badgeVariants({ tone: tone ? LEGACY_TONE[tone] : tone }), className)} {...extra} {...p}>{Icon && <Icon aria-hidden="true" />}{children}</span>;
  }
  // U3: stale always carries its non-colour cue, a clock, unless another icon is given
  const Mark = Icon ?? (tone === "stale" ? Clock : undefined);
  return (
    <span className={cx("ds-badge", `ds-badge--${DS_TONE[tone ?? "neutral"]}`, size === "sm" && "ds-badge--sm", className)} {...tipAttrs(tip)} {...p}>
      {Mark && <Mark aria-hidden="true" />}{children}
    </span>
  );
};

const STATUS_ICON: Partial<Record<BadgeTone, LucideIcon>> = {
  success: CircleCheck, ok: CircleCheck, warning: TriangleAlert, warn: TriangleAlert, danger: CircleAlert, bad: CircleAlert, info: Info, stale: Clock,
};

/** A status: tone + icon + words, never colour alone. Each tone has a default icon (stale: a clock); `icon` overrides it. */
export const StatusBadge = ({ tone = "neutral", icon, ...p }: BadgeProps) => <Badge tone={tone} icon={icon ?? STATUS_ICON[tone ?? "neutral"]} {...p} />;
