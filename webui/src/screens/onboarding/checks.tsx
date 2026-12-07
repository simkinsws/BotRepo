/* The checks of the character and bar steps.

   PART 2 SLOTS (package W2 part 2b, user-approved character-step design): this file is where the refusal with its
   matching incorrect example, the "Check facing left / right" overlays and the live verification panel go. Part 1
   ships the plain versions: the flow's refusal text with Retry, and 'Test on this picture' with the flow's text. */
import { FlaskConical, RotateCcw } from "lucide-react";
import { Button } from "@/components/ui/button";
import type { CalibState, Msg } from "@/screens/calibration/model";
import type { Overlay } from "./CalibFrame";
import { isTestMessage } from "./model";
import { CalibMessage } from "./parts";
import { calibDo } from "./session";

/** PART 2 SLOT (refusal): the flow's refusal, prominently, with Retry (keeps the picture, clears the selection). */
export function Refusal({ msg, onRetry }: { msg: Msg; example: string | null; onRetry: () => void }) {
  return (
    <CalibMessage msg={msg}>
      <div className="ob-actions"><Button size="sm" variant="secondary" icon={RotateCcw} onClick={onRetry}>Retry</Button></div>
    </CalibMessage>
  );
}

/** 'Test on this picture' and the flow's own text. */
export function TestCheck({ c, disabled }: { c: CalibState; part: "feet" | "name" | "bars"; disabled: boolean; onOverlay?: (o: Overlay | null) => void }) {
  return (
    <div className="ob-check">
      <Button size="sm" variant="info" icon={FlaskConical} disabled={disabled} onClick={() => void calibDo("Check", "test")}>Check</Button>
      {c.message && !c.message.error && isTestMessage(c.message) && <pre className="ob-check__text">{c.message.text}</pre>}
    </div>
  );
}

/** PART 2 SLOT (checks in both facings): Part 1 runs the plain Test. */
export function FacingChecks({ c, disabled, onOverlay }: { c: CalibState; disabled: boolean; onOverlay: (o: Overlay | null) => void }) {
  return <TestCheck c={c} part="feet" disabled={disabled} onOverlay={onOverlay} />;
}

/** PART 2 SLOT (live verification panel, after head, feet and name are saved): not in Part 1. */
export function LiveCheck() {
  return null;
}
