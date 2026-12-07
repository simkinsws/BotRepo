/* The header's right group (spec 5.3): current profile selector, save and duplicate (and delete) as icon buttons.
   The page portals it into the host header; it acts on the same mock draft. No window controls: the real
   application's title bar provides them. */
import { Copy, Save, Trash2 } from "lucide-react";
import { useKM } from "../state/keyboardMappingStore";
import { useUi } from "../ui";
import { Btn } from "./primitives";
import { ProfileSelect } from "./ProfileToolbar";

export function HeaderControls() {
  const { state, dispatch, d } = useKM();
  const ui = useUi();
  const id = state.selectedProfileId!;
  const delReason = d.readOnly ? "A system profile cannot be deleted." : id === state.activeProfileId ? "The default profile cannot be deleted." : null;
  return (
    <div className="kmp-header__controls">
      <ProfileSelect className="kmp-header__profile" />
      <Btn iconOnly icon={Save} disabled={!d.save.ok} tipText={d.save.ok ? "Save changes" : d.save.reason} onClick={() => dispatch({ type: "save" })}>Save changes</Btn>
      <Btn iconOnly icon={Copy} tipText="Duplicate profile" onClick={() => ui.open({ kind: "duplicate", id })}>Duplicate profile</Btn>
      <Btn iconOnly icon={Trash2} className="km-btn--danger-icon" disabled={!!delReason} tipText={delReason ?? "Delete profile"}
        onClick={() => ui.open({ kind: "delete", id })}>Delete profile</Btn>
    </div>
  );
}
