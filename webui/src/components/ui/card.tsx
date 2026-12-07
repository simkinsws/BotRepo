import * as React from "react";
import type { LucideIcon } from "lucide-react";
import { cn } from "@/lib/utils";
import { cx, useDs } from "./ds-context";

export interface CardProps extends React.HTMLAttributes<HTMLElement> {
  /** design system: "card" (depth level 1, default) or "inset" (level 2: an inset panel or tile inside a card) */
  variant?: "card" | "inset";
  /** the element; a labelled card can be a section or an aside */
  as?: "div" | "section" | "aside" | "article";
}

export const Card = ({ className, variant, as: As = "div", ...p }: CardProps) => {
  const ds = useDs();
  if (!ds) return <As className={cn("rounded-xl border border-border bg-card", className)} {...p} />;
  return <As className={cx("ds-card", variant === "inset" && "ds-card--inset", className)} {...p} />;
};

export type CardIconTone = "accent" | "info" | "success" | "warning" | "danger" | "secondary" | "primary";

/** A card's heading row: icon, title (h2 unless `level`), description and actions on the right. Design system only. */
export function CardHeader({ icon: Icon, iconTone, title, description, actions, id, titleExtra, className, level = 2 }: {
  icon?: LucideIcon; iconTone?: CardIconTone; title: React.ReactNode; description?: React.ReactNode; actions?: React.ReactNode;
  id?: string; titleExtra?: React.ReactNode; className?: string; level?: 2 | 3;
}) {
  const H = level === 3 ? "h3" : "h2";
  return (
    <div className={cx("ds-card-header", className)}>
      {Icon && <Icon className="ds-card-header__icon" data-tone={iconTone} aria-hidden="true" />}
      <div className="ds-card-header__text">
        <H className="ds-card-title" id={id}>{title}{titleExtra}</H>
        {description && <p className="ds-card-desc">{description}</p>}
      </div>
      {actions && <div className="ds-card-header__actions">{actions}</div>}
    </div>
  );
}
