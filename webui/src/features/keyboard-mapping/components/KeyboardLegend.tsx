/* The colour legend (spec 7.6): 14px swatches with a 1px border and 4px radius, 12px labels, wrapping. */
import { Lock } from "lucide-react";
import { CATEGORIES } from "../state/actionCatalog";

export function KeyboardLegend({ extended = true }: { extended?: boolean }) {
  return (
    <ul className="km-legend" aria-label="Key colours" style={{ listStyle: "none", padding: 0, marginBottom: 0 }}>
      {CATEGORIES.map((c) => (
        <li key={c.id} className="km-legend__item" data-cat={c.id}><span className="km-swatch" aria-hidden="true" />{c.legend}</li>
      ))}
      <li className="km-legend__item" data-cat="unassigned"><span className="km-swatch" aria-hidden="true" style={{ boxShadow: "none" }} />Unassigned</li>
      {extended && <>
        <li className="km-legend__item"><span className="km-swatch km-swatch--conflict" aria-hidden="true" />Conflict</li>
        <li className="km-legend__item" data-cat="reserved"><span className="km-swatch km-swatch--lock" aria-hidden="true"><Lock /></span>Reserved</li>
      </>}
    </ul>
  );
}
