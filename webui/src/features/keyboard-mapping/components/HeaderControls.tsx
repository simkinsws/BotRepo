/* The header's right group (spec 5.3): current profile selector, save and duplicate (and delete) as icon buttons.
   The page portals it into the host header; it acts on the same mock draft. No window controls: the real
   application's title bar provides them. */
import { Copy, Save, Trash2 } from "lucide-react";
import { useKM } from "../state/keyboardMappingStore";
import { useUi } from "../ui";
import { IconButton } from "@/components/ui/button";
import { ProfileSelect } from "./ProfileToolbar";

export function HeaderControls() {
  const { state, dispatch, d } = useKM();
  const ui = useUi();
  const id = state.selectedProfileId!;
  const delReason = d.readOnly ? "A system profile cannot be deleted." : id === state.activeProfileId ? "The default profile cannot be deleted." : null;
  return (
    <div className="kmp-header__controls">
      <ProfileSelect className="kmp-header__profile" />
      <IconButton icon={Save} label="Save changes" disabled={!d.save.ok} tip={d.save.ok ? "Save changes" : d.save.reason} onClick={() => dispatch({ type: "save" })} />
      <IconButton icon={Copy} label="Duplicate profile" onClick={() => ui.open({ kind: "duplicate", id })} />
      <IconButton icon={Trash2} label="Delete profile" className="ds-tone-danger" disabled={!!delReason} tip={delReason ?? "Delete profile"}
        onClick={() => ui.open({ kind: "delete", id })} />
    </div>
  );
}
