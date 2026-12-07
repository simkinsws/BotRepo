/* Unsaved changes when switching profiles (spec 9.7): Save Draft, Discard or Cancel. Switching tabs never asks.
   Cancel has the first focus (the design-system Dialog never focuses a destructive or starting action first). */
import { useRef } from "react";
import { Save, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { useKM } from "../state/keyboardMappingStore";

export function UnsavedChangesDialog() {
  const { state, dispatch, d } = useKM();
  const first = useRef<HTMLButtonElement>(null);
  const target = state.savedProfiles.find((p) => p.id === state.pendingProfileId);
  if (!target) return null;
  const cancel = () => dispatch({ type: "resolveSwitch", choice: "cancel" });
  return (
    <Dialog title="Unsaved changes" onClose={cancel} initialFocus={first}
      description={<>“{d.saved?.name}” has unsaved changes. Switch to “{target.name}”?</>}
      footer={<>
        <Button ref={first} onClick={cancel}>Cancel</Button>
        <Button variant="danger" icon={Trash2} onClick={() => dispatch({ type: "resolveSwitch", choice: "discard" })}>Discard</Button>
        <Button variant="primary" icon={Save} disabled={!d.save.ok} tip={d.save.ok ? null : d.save.reason}
          onClick={() => dispatch({ type: "resolveSwitch", choice: "save" })}>Save Draft</Button>
      </>}>
      {!d.save.ok && <p className="km-small" style={{ margin: 0 }}>The draft cannot be saved yet: {d.save.reason}</p>}
    </Dialog>
  );
}
