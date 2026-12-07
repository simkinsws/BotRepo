/* Test helper (not a test): a stand-in for @radix-ui/react-select in the legacy-identity bundle. Radix renders the
   select list only through a DOM portal after mount, so server rendering shows nothing of SelectContent / SelectItem.
   This stub renders every part in place as an element that carries exactly the props our wrappers pass (class names,
   children, disabled, aria and data attributes), so the golden snapshot pins what components/ui/select.tsx controls.
   The golden (from the base files) and the current check use the same stub. */
import * as React from "react";

type P = Record<string, unknown> & { children?: React.ReactNode; asChild?: boolean };

function attrs(name: string, p: P): Record<string, unknown> {
  const out: Record<string, unknown> = { "data-stub": name };
  for (const [k, v] of Object.entries(p)) {
    if (k === "children" || k === "asChild" || typeof v === "function" || v === undefined) continue;
    if (k === "className" || k === "id" || k === "style" || k.startsWith("aria-") || k.startsWith("data-")) out[k] = v;
    else if (typeof v === "string" || typeof v === "number" || typeof v === "boolean") out[`data-p-${k.toLowerCase()}`] = String(v);
  }
  return out;
}

function part(name: string, tag: string) {
  const C = React.forwardRef<HTMLElement, P>((p, ref) => {
    if (p.asChild && React.isValidElement(p.children)) {
      const child = p.children as React.ReactElement<Record<string, unknown>>;
      return React.cloneElement(child, { ...attrs(name, p), className: [child.props.className, p.className].filter(Boolean).join(" ") || undefined });
    }
    return React.createElement(tag, { ref, ...attrs(name, p) }, p.children);
  });
  C.displayName = name;
  return C;
}

export const Root = (p: P) => React.createElement("div", attrs("Root", p), p.children);
export const Trigger = part("Trigger", "button");
export const Value = part("Value", "span");
export const Icon = part("Icon", "span");
export const Portal = (p: P) => React.createElement("div", attrs("Portal", p), p.children);
export const Content = part("Content", "div");
export const Viewport = part("Viewport", "div");
export const Item = part("Item", "div");
export const ItemText = part("ItemText", "span");
export const ItemIndicator = part("ItemIndicator", "span");
export const Group = part("Group", "div");
export const Label = part("Label", "div");
export const Separator = part("Separator", "div");
export const ScrollUpButton = part("ScrollUpButton", "div");
export const ScrollDownButton = part("ScrollDownButton", "div");
