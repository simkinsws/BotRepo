/* The editor's heading (spec revision 3, 7.1 / 7.2): title, subtitle, "Import from game..." and the character
   calibration chip. In the wizard's Keys step the wizard owns the title, so only a lead line and the import button. */
import { Import, Keyboard, UserRound } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { tip } from "@/components/ui/ds-context";
import { editBlock } from "../state/keysPage";
import { useKeys } from "../state/keysPageStore";

function CalibrationChip({ calibrated, loaded }: { calibrated: boolean; loaded: boolean }) {
  const text = !loaded ? "Character: waiting for data" : calibrated ? "Character calibrated" : "Character not calibrated";
  return (
    <span className="km-calib" data-state={!loaded ? "loading" : calibrated ? "ready" : "missing"}
      {...tip("The head picture of your character calibration shows here (placeholder in this preview).")}>
      <span className="km-calib__head" aria-hidden="true"><UserRound /></span>
      <span className="km-calib__text">{text}</span>
      {loaded && <Badge tone={calibrated ? "success" : "warning"} size="sm">{calibrated ? "Ready" : "Not ready"}</Badge>}
    </span>
  );
}

export function EditorHeader({ variant }: { variant: "page" | "wizard" }) {
  const { state, dispatch } = useKeys();
  const block = editBlock(state);
  const importButton = (
    <Button icon={Import} className="km-import-btn" disabled={!!block} tip={block} onClick={() => dispatch({ type: "import/open" })}>
      Import from game…
    </Button>
  );
  if (variant === "wizard") {
    return (
      <div className="km-editor__head" data-variant="wizard">
        <p className="km-editor__lead">
          Your character's keys - used on every map. Pick what your game has on each key; the bot presses only the keys
          under "The bot presses".
        </p>
        {importButton}
      </div>
    );
  }
  return (
    <header className="km-heading km-editor__head">
      <span className="km-heading__icon" aria-hidden="true"><Keyboard /></span>
      <div className="km-editor__title">
        <h1>Keyboard Mapping</h1>
        <p>Your character's keys - used on every map</p>
      </div>
      <div className="km-editor__side">
        {importButton}
        <CalibrationChip calibrated={state.page.calibrated} loaded={state.page.loaded} />
      </div>
    </header>
  );
}
