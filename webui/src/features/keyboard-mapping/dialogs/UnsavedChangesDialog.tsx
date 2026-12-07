/* Unsaved changes when switching profiles (spec 9.7): Save Draft, Discard or Cancel. Switching tabs never asks. */
import { Save, Trash2 } from "lucide-react";
import { Btn, Modal } from "../components/primitives";
import { useKM } from "../state/keyboardMappingStore";

export function UnsavedChangesDialog() {
  const { state, dispatch, d } = useKM();
  const target = state.savedProfiles.find((p) => p.id === state.pendingProfileId);
  if (!target) return null;
  const cancel = () => dispatch({ type: "resolveSwitch", choice: "cancel" });
  return (
    <Modal title="Unsaved changes" onClose={cancel}
      desc={<>“{d.saved?.name}” has unsaved changes. Switch to “{target.name}”?</>}
      footer={<>
        <Btn onClick={cancel}>Cancel</Btn>
        <Btn variant="danger" icon={Trash2} onClick={() => dispatch({ type: "resolveSwitch", choice: "discard" })}>Discard</Btn>
        <Btn variant="primary" icon={Save} disabled={!d.save.ok} tipText={d.save.ok ? null : d.save.reason}
          onClick={() => dispatch({ type: "resolveSwitch", choice: "save" })}>Save Draft</Btn>
      </>}>
      {!d.save.ok && <p className="km-small" style={{ margin: 0 }}>The draft cannot be saved yet: {d.save.reason}</p>}
    </Modal>
  );
}
