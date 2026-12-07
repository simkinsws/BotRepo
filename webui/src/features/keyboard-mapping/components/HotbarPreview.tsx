/* The hotbar preview (spec 7.8): what the draft assigns to keys 1..9, 0. A slot shows the binding of its key; the
   slot's position never proves a key. Used full-size on the Keyboard tab and small in the side panels and the
   Before / After comparison. */
import { memo } from "react";
import { Plus, TriangleAlert } from "lucide-react";
import type { KeyboardBindingDraft } from "../keyboardMapping.types";
import { hotbarSlots } from "../state/keyboardMappingSelectors";
import { ActionIcon } from "./icons";
import { cx, tip } from "@/components/ui/ds-context";

export const HotbarPreview = memo(function HotbarPreview({ bindings, size = "md", changed, label = "Hotbar preview" }: {
  /** "wide": one row of ten slots sharing the card width (the Keyboard tab); "fit": the same in a narrow side panel */
  bindings: readonly KeyboardBindingDraft[]; size?: "md" | "fit" | "wide"; changed?: ReadonlySet<string>; label?: string;
}) {
  const slots = hotbarSlots(bindings);
  return (
    <ol className={cx("km-hotbar", size !== "md" && "km-hotbar--fit", size === "wide" && "km-hotbar--wide")} aria-label={label}
      style={{ listStyle: "none", margin: 0, padding: 0 }}>
      {slots.map((s) => {
        const b = s.bindings[0];
        const text = s.conflict ? `Key ${s.label}: conflict — ${s.bindings.map((x) => x.label).join(" and ")}`
          : b ? `Key ${s.label}: ${b.label}` : `Key ${s.label}: empty`;
        return (
          <li key={s.keyCode} className="km-slot">
            <span className="km-slot__box" data-cat={b ? b.category : "unassigned"} data-conflict={s.conflict || undefined}
              data-changed={changed?.has(s.keyCode) || undefined} {...tip(text)} aria-label={text} role="img">
              {b ? <ActionIcon iconId={b.iconId} /> : <Plus className="km-slot__plus" aria-hidden="true" />}
              {s.conflict && <span className="km-key__warn" aria-hidden="true"><TriangleAlert /></span>}
            </span>
            <span className="km-slot__key" aria-hidden="true">{s.label}</span>
          </li>
        );
      })}
    </ol>
  );
});
