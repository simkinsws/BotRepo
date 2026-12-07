/* The profile toolbar (spec 7.2): profile dropdown, Save Changes, Reset to Default, Import Screenshot. Save is
   disabled (with the reason) when there is nothing valid to save. Saving writes the isolated mock state only. */
import { Gamepad2, RotateCcw, Save, Upload } from "lucide-react";
import { useKM } from "../state/keyboardMappingStore";
import { useUi } from "../ui";
import { Btn, Card, SelectField } from "./primitives";

export function ProfileSelect({ className }: { className?: string }) {
  const { state, dispatch } = useKM();
  return (
    <SelectField className={className} icon={Gamepad2} label="Profile" value={state.selectedProfileId ?? ""}
      onChange={(id) => dispatch({ type: "switchProfile", id })}
      options={state.savedProfiles.map((p) => ({ value: p.id, label: p.readOnly ? `${p.name} (read-only)` : p.name }))} />
  );
}

export function ProfileToolbar() {
  const { dispatch, d } = useKM();
  const ui = useUi();
  return (
    <Card className="km-toolbar km-area-toolbar" aria-label="Profile toolbar">
      <span className="km-toolbar__label" id="km-profile-label">Profile</span>
      <ProfileSelect className="km-toolbar__select" />
      <div className="km-toolbar__actions">
        <Btn variant="primary" icon={Save} disabled={!d.save.ok} tipText={d.save.ok ? "Save the draft (prototype state only)" : d.save.reason}
          onClick={() => dispatch({ type: "save" })}>Save Changes</Btn>
        <Btn icon={RotateCcw} disabled={d.readOnly} tipText={d.readOnly ? "This profile is read-only." : "Reset the draft to the factory defaults"}
          onClick={() => dispatch({ type: "resetToDefault" })}>Reset to Default</Btn>
        <Btn icon={Upload} onClick={() => ui.goTab("import", { pickFile: true })}>Import Screenshot</Btn>
      </div>
    </Card>
  );
}
