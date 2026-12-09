/* The editor's heading (spec revision 3, 7.1 / 7.2): title, subtitle, "Import from game..." and the character
   calibration chip. In the wizard's Keys step the wizard owns the title, so only a lead line and the import button. */
import { Check, Import, Keyboard, TriangleAlert, UserRound } from "lucide-react";
import { Button } from "@/components/ui/button";
import { tip } from "@/components/ui/ds-context";
import { IMPORT_UNAVAILABLE, editBlock } from "../state/keysPage";
import { useKeys } from "../state/keysPageStore";

/** The CHARACTER calibration only: it says nothing about the keys (no "Ready" that reads as overall readiness beside
    a keys error); the keys' own state is the page's banners and the action bar. */
function CalibrationChip({ calibrated, loaded }: { calibrated: boolean; loaded: boolean }) {
  const text = !loaded ? "Character: waiting for data" : calibrated ? "Character calibrated" : "Character not calibrated";
  const Mark = calibrated ? Check : TriangleAlert;
  return (
    <span className="km-calib" data-state={!loaded ? "loading" : calibrated ? "ready" : "missing"}
      {...tip("Whether your character is calibrated. Your keys are saved for this character and used on every map.")}>
      <span className="km-calib__head" aria-hidden="true"><UserRound /></span>
      <span className="km-calib__text">{text}</span>
      {loaded && <Mark className="km-calib__mark" aria-hidden="true" />}
    </span>
  );
}

export function EditorHeader({ variant }: { variant: "page" | "wizard" }) {
  const { state, dispatch } = useKeys();
  // not part of this version in the app (MAJOR-1): disabled with the reason, whatever else blocks editing
  const block = state.importAvailable ? editBlock(state) : IMPORT_UNAVAILABLE;
  const importButton = (
    <Button icon={Import} className="km-import-btn" disabled={!!block} tip={block} onClick={() => dispatch({ type: "import/open" })}>
      Import from game…
    </Button>
  );
  if (variant === "wizard") {
    return (
      <div className="km-editor__head" data-variant="wizard">
        <p className="km-editor__lead">
          Your character's keys - used on every map. Label each key with what you use it for in your game; the bot presses
          only the keys under "The bot presses".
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
