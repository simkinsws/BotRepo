/* A sidebar navigation item (design system; DsScope only). The active item uses the shared accent fill with a softer
   glow than a button (spec 5.1). A link when `href` is given, otherwise a button. A collapsed item shows only its icon
   (the label stays the accessible name and becomes the tooltip). */
import type { MouseEvent } from "react";
import type { LucideIcon } from "lucide-react";
import { cx, tip as tipAttrs } from "./ds-context";

export function NavItem({ icon: Icon, label, active, collapsed, disabled, href, onClick, tip, className, ...aria }: {
  icon: LucideIcon; label: string; active?: boolean; collapsed?: boolean; disabled?: boolean; href?: string;
  onClick?: (e: MouseEvent<HTMLElement>) => void; tip?: string | null; className?: string; "aria-expanded"?: boolean;
}) {
  const cls = cx("ds-nav-item", collapsed && "ds-nav-item--collapsed", className);
  const t = tipAttrs(tip !== undefined ? tip : collapsed ? label : null);
  const body = <><Icon aria-hidden="true" /><span className="ds-nav-item__label">{label}</span></>;
  if (href !== undefined || active) {
    return (
      <a href={href} className={cls} aria-current={active ? "page" : undefined} aria-disabled={disabled ? "true" : undefined}
        aria-label={collapsed ? label : undefined} onClick={onClick} {...t} {...aria}>{body}</a>
    );
  }
  return (
    <button type="button" className={cls} aria-disabled={disabled ? "true" : undefined} aria-label={collapsed ? label : undefined}
      onClick={onClick} {...t} {...aria}>{body}</button>
  );
}
