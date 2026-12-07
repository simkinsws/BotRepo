/* Edit Item (spec 10.5): the user's own classification of one detected (demonstration) item: label, action from the
   catalog, proposed key and review status. A changed classification is never carried over as confirmed: the status
   drops back to "unreviewed" and the user confirms it again. Nothing here is wired to the input executor. */
import { useRef, useState } from "react";
import { Check, Plus } from "lucide-react";
import type { ReviewStatus } from "../keyboardMapping.types";
import { ActionIcon } from "../components/icons";
import { Btn, Field, Modal, SelectField } from "../components/primitives";
import { ACTIONS, ACTION_BY_ID, CATEGORY_BY_ID } from "../state/actionCatalog";
import { KEYS, RESERVED_KEYS } from "../state/keyboardLayout";
import { useKM } from "../state/keyboardMappingStore";

const LABEL_MAX = 40;
const REVIEW: { value: ReviewStatus; label: string }[] = [
  { value: "unreviewed", label: "Unreviewed" },
  { value: "confirmed", label: "Confirmed by me" },
  { value: "unknown", label: "Unknown" },
  { value: "empty", label: "Empty slot" },
];

export function EditItemDialog({ slot, onClose }: { slot: number; onClose: () => void }) {
  const { state, dispatch } = useKM();
  const item = state.detected.find((x) => x.slot === slot);
  const [label, setLabel] = useState(item?.label ?? "");
  const [actionId, setActionId] = useState(item?.actionId ?? "");
  const [keyCode, setKeyCode] = useState(item?.keyCode ?? "");
  const [review, setReview] = useState<ReviewStatus>(item?.review ?? "unreviewed");
  const ref = useRef<HTMLInputElement>(null);
  if (!item) return null;
  const def = actionId ? ACTION_BY_ID.get(actionId) : undefined;
  const labelErr = !label.trim() ? "A label is required." : label.length > LABEL_MAX ? `Use at most ${LABEL_MAX} characters.` : null;
  const reviewErr = review === "confirmed" && !actionId ? "Choose an action before confirming." : null;
  const onAction = (id: string) => {
    setActionId(id);
    setLabel(id ? ACTION_BY_ID.get(id)?.label ?? "" : "Unknown item");
    if (review === "confirmed") setReview("unreviewed");               // a new classification needs a new confirmation
    if (!id && review !== "empty") setReview("unknown");
    if (id && review === "unknown") setReview("unreviewed");
  };
  const save = () => {
    dispatch({ type: "detected/update", slot, patch: { label: label.trim(), actionId: actionId || null, keyCode: keyCode || null,
      review: review === "empty" ? "empty" : actionId ? review : "unknown", include: review !== "empty" && (item.review === "empty" || item.include) } });
    onClose();
  };
  const slotName = slot === 0 ? "0" : String(slot);
  return (
    <Modal title={`Edit Item — Slot ${slotName}`} onClose={onClose} initialFocus={ref}
      desc="Your classification of this demonstration item. Changes affect only the import review."
      footer={<>
        <Btn onClick={onClose}>Cancel</Btn>
        <Btn variant="primary" icon={Check} disabled={!!labelErr || !!reviewErr} tipText={labelErr ?? reviewErr} onClick={save}>Save</Btn>
      </>}>
      <div className="km-edit-item">
        <div className="km-item__box km-edit-item__preview" data-cat={def?.category ?? "unassigned"} aria-hidden="true">
          {def ? <ActionIcon iconId={def.iconId} /> : review === "empty" ? <Plus className="km-slot__plus" /> : <span className="km-item__q">?</span>}
        </div>
        <form className="km-stack" style={{ flex: 1, minWidth: 0 }} onSubmit={(e) => { e.preventDefault(); if (!labelErr && !reviewErr) save(); }}>
          <Field label="Item label" htmlFor="km-item-label" required error={labelErr}>
            <input id="km-item-label" ref={ref} className="km-input" value={label} onChange={(e) => setLabel(e.target.value)} />
          </Field>
          <Field label="Classification (action)" htmlFor="km-item-action">
            <SelectField id="km-item-action" label="Classification" value={actionId} onChange={onAction}
              options={[{ value: "", label: "Unknown — not classified" },
                ...ACTIONS.filter((x) => x.supported && x.editable).map((x) => ({ value: x.id, label: `${CATEGORY_BY_ID.get(x.category)?.title}: ${x.label}` }))]} />
          </Field>
          <Field label="Proposed key" htmlFor="km-item-key" hint="The key you read on this slot. A slot's position never proves its key.">
            <SelectField id="km-item-key" label="Proposed key" value={keyCode} onChange={setKeyCode}
              options={[{ value: "", label: "No key" },
                ...KEYS.map((k) => ({ value: k.id, label: RESERVED_KEYS[k.id] ? `${k.name} (reserved)` : k.name, disabled: !!RESERVED_KEYS[k.id] }))]} />
          </Field>
          <Field label="Review status" htmlFor="km-item-review" error={reviewErr}>
            <SelectField id="km-item-review" label="Review status" value={review} onChange={(v) => setReview(v as ReviewStatus)}
              options={REVIEW.map((r) => ({ ...r, disabled: r.value === "confirmed" && !actionId }))} />
          </Field>
          <button type="submit" hidden />
        </form>
      </div>
    </Modal>
  );
}
