/* The profile toolbar (spec 7.2): profile dropdown, Save Changes, Reset to Default, Import Screenshot. Save is
   disabled (with the reason) when there is nothing valid to save. Saving writes the isolated mock state only. */
import { Gamepad2, RotateCcw, Save, Upload } from "lucide-react";
import { useKM } from "../state/keyboardMappingStore";
import { useUi } from "../ui";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { SelectInput } from "@/components/ui/select";

export function ProfileSelect({ className }: { className?: string }) {
  const { state, dispatch } = useKM();
  return (
    <SelectInput className={className} icon={Gamepad2} label="Profile" value={state.selectedProfileId ?? ""}
      onChange={(id) => dispatch({ type: "switchProfile", id })}
      options={state.savedProfiles.map((p) => ({ value: p.id, label: p.readOnly ? `${p.name} (read-only)` : p.name }))} />
  );
}

export function ProfileToolbar() {
  const { dispatch, d } = useKM();
  const ui = useUi();
  return (
    <Card as="section" className="km-toolbar km-area-toolbar" aria-label="Profile toolbar">
      <span className="km-toolbar__label" id="km-profile-label">Profile</span>
      <ProfileSelect className="km-toolbar__select" />
      <div className="km-toolbar__actions">
        <Button variant="primary" icon={Save} disabled={!d.save.ok} tip={d.save.ok ? "Save the draft (prototype state only)" : d.save.reason}
          onClick={() => dispatch({ type: "save" })}>Save Changes</Button>
        <Button icon={RotateCcw} disabled={d.readOnly} tip={d.readOnly ? "This profile is read-only." : "Reset the draft to the factory defaults"}
          onClick={() => dispatch({ type: "resetToDefault" })}>Reset to Default</Button>
        <Button icon={Upload} onClick={() => ui.goTab("import", { pickFile: true })}>Import Screenshot</Button>
      </div>
    </Card>
  );
}
