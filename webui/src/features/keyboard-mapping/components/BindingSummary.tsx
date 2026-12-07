/* Binding Summary (spec 8.6): Assigned / Conflicts / Unassigned from the current draft, plus the mini keyboard. */
import { CircleDashed, KeyRound, Keyboard, TriangleAlert } from "lucide-react";
import { useKM } from "../state/keyboardMappingStore";
import { KeyboardBoard } from "./KeyboardBoard";
import { KeyboardLegend } from "./KeyboardLegend";
import { Card, CardHeader } from "@/components/ui/card";
import { cx } from "@/components/ui/ds-context";

export function SummaryStats() {
  const { d } = useKM();
  const c = d.counts;
  return (
    <div className="km-summary-stats" role="group" aria-label="Binding summary">
      <div className="km-stat km-stat--purple"><KeyRound aria-hidden="true" /><span><span className="km-stat__value">{c.assigned}</span><span className="km-stat__label">Assigned</span></span></div>
      <div className={cx("km-stat", c.conflicts ? "km-stat--red" : "km-stat--green")}><TriangleAlert aria-hidden="true" />
        <span><span className="km-stat__value">{c.conflicts}</span><span className="km-stat__label">{c.conflicts === 1 ? "Conflict" : "Conflicts"}</span></span></div>
      <div className={cx("km-stat", c.unassigned ? "km-stat--amber" : "km-stat--cyan")}><CircleDashed aria-hidden="true" />
        <span><span className="km-stat__value">{c.unassigned}</span><span className="km-stat__label">Unassigned</span></span></div>
    </div>
  );
}

export function BindingSummary() {
  const { state, d } = useKM();
  return (
    <Card as="section" aria-labelledby="km-summary-title">
      <CardHeader icon={Keyboard} id="km-summary-title" title="Binding Summary" />
      <SummaryStats />
      <h3 className="km-section-title" style={{ margin: "16px 0 8px", display: "flex", alignItems: "center", gap: 8 }}>
        <Keyboard aria-hidden="true" className="ds-tone-accent" style={{ width: 18, height: 18 }} />Key Distribution <span className="km-meta">(mini keyboard)</span>
      </h3>
      <KeyboardBoard keys={d.keys} selected={state.selectedKeyCode} variant="mini" sections={["main"]} label="Key distribution preview" />
      <div style={{ marginTop: -4 }}><KeyboardLegend extended={false} /></div>
    </Card>
  );
}
