/* A sidebar navigation item (design system; DsScope only). The active item uses the shared accent fill with a softer
   glow than a button (spec 5.1). A link when `href` is given and it is not disabled; otherwise a button (focusable and
   operable, aria-current on the active one, like the production sidebar). A disabled item is a button with
   aria-disabled: it stays focusable (its tip is the reason) and never runs onClick or navigates. A collapsed item shows
   only its icon (the label stays the accessible name and becomes the tooltip). A tip that adds to the label is linked
   as the item's description (aria-describedby). */
import { useId, type MouseEvent } from "react";
import type { LucideIcon } from "lucide-react";
import { cx, tip as tipAttrs } from "./ds-context";

export function NavItem({ icon: Icon, label, active, collapsed, disabled, href, onClick, tip, className, ...aria }: {
  icon: LucideIcon; label: string; active?: boolean; collapsed?: boolean; disabled?: boolean; href?: string;
  onClick?: (e: MouseEvent<HTMLElement>) => void; tip?: string | null; className?: string; "aria-expanded"?: boolean;
}) {
  const tipId = useId();
  const cls = cx("ds-nav-item", collapsed && "ds-nav-item--collapsed", className);
  const text = tip !== undefined ? tip : collapsed ? label : null;
  const describe = !!text && text !== label;
  const common = {
    className: cls,
    "aria-current": active ? ("page" as const) : undefined,
    "aria-disabled": disabled ? ("true" as const) : undefined,
    "aria-label": collapsed ? label : undefined,
    "aria-describedby": describe ? tipId : undefined,
    ...tipAttrs(text),
    ...aria,
  };
  const body = <><Icon aria-hidden="true" /><span className="ds-nav-item__label">{label}</span>{describe && <span id={tipId} hidden>{text}</span>}</>;
  if (href !== undefined && !disabled) return <a href={href} onClick={onClick} {...common}>{body}</a>;
  // disabled: the click does nothing (no handler, no navigation, no form submission)
  return <button type="button" onClick={disabled ? (e) => e.preventDefault() : onClick} {...common}>{body}</button>;
}
