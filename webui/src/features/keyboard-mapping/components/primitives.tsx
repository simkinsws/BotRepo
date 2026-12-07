/* Module-specific primitive (spec 4): the key pill. The generic controls (buttons, cards, inputs, selects, switches,
   badges, dialogs, tooltips) come from the design system, src/components/ui (rendered inside the page's DsScope). */
import { Lock } from "lucide-react";
import { cx, tip } from "@/components/ui/ds-context";

export function KeyPill({ text, cat, conflict, reserved, size, title }: {
  text: string | null; cat?: string; conflict?: boolean; reserved?: boolean; size?: "lg"; title?: string;
}) {
  if (reserved) return <span className="km-pill km-pill--reserved" {...tip(title)}><Lock aria-hidden="true" />{text}</span>;
  if (!text) return <span className="km-pill km-pill--empty" aria-label="Unassigned">—</span>;
  return <span className={cx("km-pill", conflict && "km-pill--conflict", size === "lg" && "km-pill--lg")} data-cat={cat} {...tip(title)}>{text}</span>;
}
