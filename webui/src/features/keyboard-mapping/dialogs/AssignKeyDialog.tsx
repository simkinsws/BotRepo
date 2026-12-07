/* Assign an action to an unassigned key (from the key context menu). Prototype state only. */
import { useState } from "react";
import { Check } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { SelectInput } from "@/components/ui/select";
import { ACTIONS, CATEGORY_BY_ID } from "../state/actionCatalog";
import { KEY_BY_ID } from "../state/keyboardLayout";
import { useKM } from "../state/keyboardMappingStore";
import { usersOf } from "../state/keyboardMappingValidation";

export function AssignKeyDialog({ keyCode, onClose }: { keyCode: string; onClose: () => void }) {
  const { dispatch, d } = useKM();
  const [actionId, setActionId] = useState("");
  const k = KEY_BY_ID.get(keyCode);
  const others = usersOf(d.draft.bindings, keyCode, actionId);
  return (
    <Dialog title={`Assign an action to ${k?.name ?? keyCode}`} description="Only the prototype draft changes." onClose={onClose}
      footer={<>
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="primary" icon={Check} disabled={!actionId || d.readOnly}
          onClick={() => { dispatch({ type: "assign", actionId, keyCode }); onClose(); }}>Assign</Button>
      </>}>
      <SelectInput label="Action" value={actionId} onChange={setActionId}
        options={[{ value: "", label: "Choose an action…" }, ...ACTIONS.filter((x) => x.supported && x.editable).map((x) => {
          const cur = d.draft.bindings.find((b) => b.actionId === x.id)?.displayKey;
          return { value: x.id, label: `${CATEGORY_BY_ID.get(x.category)?.title}: ${x.label}${cur ? ` (now ${cur})` : ""}` };
        })]} />
      {d.readOnly && <p className="km-small">This profile is read-only. Duplicate it to make changes.</p>}
      {actionId && others.length > 0 && <p className="km-small">Also used by {others.map((x) => x.label).join(", ")}: this creates a conflict.</p>}
    </Dialog>
  );
}
