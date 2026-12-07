/* The Action Bindings inspector (spec 7.7): a right-hand card on desktop, responsive category cards below the
   keyboard in compact layouts. Counts come from the draft. The Edit Mode switch only shows or hides the local edit
   controls; it enables nothing in the engine. */
import { memo, useState } from "react";
import { ChevronUp, Eraser, Gamepad2, Lock, Pencil } from "lucide-react";
import type { KeyboardBindingDraft, KeyboardCategory } from "../keyboardMapping.types";
import { ACTIONS, ACTION_BY_ID, CATEGORIES, CATEGORY_BY_ID } from "../state/actionCatalog";
import { KEY_BY_ID, RESERVED_KEYS } from "../state/keyboardLayout";
import { useKM } from "../state/keyboardMappingStore";
import { byCategory } from "../state/keyboardMappingSelectors";
import { conflictKeys } from "../state/keyboardMappingValidation";
import { useUi } from "../ui";
import { ActionIcon, CATEGORY_ICON } from "./icons";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { cx, tip } from "@/components/ui/ds-context";
import { SelectInput } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { KeyPill } from "./primitives";

const Row = memo(function Row({ b, conflict, selected, edit, onSelect, onEdit }: {
  b: KeyboardBindingDraft; conflict: boolean; selected: boolean; edit: boolean; onSelect: (id: string) => void; onEdit: (id: string) => void;
}) {
  const full = conflict ? `${b.label}: conflict on ${b.displayKey}` : b.label;
  const short = ACTION_BY_ID.get(b.actionId)?.short;
  return (
    <li className="km-row" data-cat={b.category} data-selected={selected || undefined} data-conflict={conflict || undefined}
      onClick={() => onSelect(b.actionId)}>
      <span className="km-row__icon"><ActionIcon iconId={b.iconId} /></span>
      {/* the name is the row's focusable control: it selects the action (the selected-key panel then offers Edit / Clear) */}
      <button type="button" className="km-row__name" aria-pressed={selected} aria-label={`${full}, key ${b.displayKey ?? "unassigned"}`} {...tip(full)}>
        {short ? <><span className="km-long">{b.label}</span><span className="km-short">{short}</span></> : b.label}
      </button>
      <KeyPill text={b.displayKey} cat={b.category} conflict={conflict} />
      {edit && (
        <button type="button" className="km-row__edit" aria-label={`Edit ${b.label}`} {...tip(`Change the key for ${b.label}`)}
          onClick={(e) => { e.stopPropagation(); onEdit(b.actionId); }}><Pencil aria-hidden="true" /></button>
      )}
    </li>
  );
});

function SelectedKey() {
  const { state, dispatch, d } = useKM();
  const ui = useUi();
  const id = state.selectedKeyCode;
  if (!id) return null;
  const k = KEY_BY_ID.get(id);
  const s = d.keys.get(id);
  if (!k || !s) return null;
  const reserved = RESERVED_KEYS[id];
  return (
    <Card variant="inset" className="km-insp__selected" aria-live="polite">
      <div className="km-insp__selected-head">
        <KeyPill text={k.display} size="lg" reserved={!!reserved} />
        <div style={{ minWidth: 0 }}>
          <div className="km-insp__selected-name">{k.name}</div>
          <div className="km-meta">{reserved ? "Reserved" : s.bindings.length ? s.bindings.map((b) => b.label).join(" + ") : "Unassigned"}</div>
        </div>
        <Button variant="ghost" size="sm" className="km-spacer" style={{ marginLeft: "auto", flex: "none" }}
          onClick={() => dispatch({ type: "selectKey", keyCode: null })}>Done</Button>
      </div>
      {reserved ? <p className="km-small" style={{ margin: 0 }}><Lock aria-hidden="true" style={{ width: 12, height: 12, verticalAlign: -1 }} /> {reserved}</p>
        : s.bindings.length ? (
          <div className="km-row-flex" style={{ flexWrap: "wrap" }}>
            {s.bindings.map((b) => (
              <Button key={b.actionId} size="sm" icon={Pencil} disabled={d.readOnly} onClick={() => ui.open({ kind: "rebind", actionId: b.actionId })}>
                Edit {s.bindings.length > 1 ? b.label : ""}
              </Button>
            ))}
            {s.bindings.map((b) => (
              <Button key={`c-${b.actionId}`} size="sm" icon={Eraser} disabled={d.readOnly} onClick={() => dispatch({ type: "assign", actionId: b.actionId, keyCode: null })}>
                Clear {s.bindings.length > 1 ? b.label : ""}
              </Button>
            ))}
          </div>
        ) : d.readOnly ? <p className="km-small" style={{ margin: 0 }}>This profile is read-only.</p> : (
          <div className="km-insp__assign">
            <SelectInput label={`Assign an action to ${k.name}`} value="" id="km-assign-select"
              onChange={(actionId) => actionId && dispatch({ type: "assign", actionId, keyCode: id })}
              options={[{ value: "", label: "Assign an action…" },
                ...ACTIONS.filter((x) => x.supported && x.editable).map((x) => {
                  const cur = d.draft.bindings.find((b) => b.actionId === x.id)?.displayKey;
                  return { value: x.id, label: `${CATEGORY_BY_ID.get(x.category)?.title}: ${x.label}${cur ? ` (now ${cur})` : ""}` };
                })]} />
          </div>
        )}
    </Card>
  );
}

export function ActionBindingsPanel() {
  const { state, dispatch, d } = useKM();
  const ui = useUi();
  const [closed, setClosed] = useState<Set<KeyboardCategory>>(new Set());
  const shared = conflictKeys(d.draft.bindings);
  const groups = byCategory(d.draft.bindings);
  const select = (actionId: string) => dispatch({ type: "selectAction", actionId });
  const edit = (actionId: string) => ui.open({ kind: "rebind", actionId });
  return (
    <Card as="aside" className="km-insp km-area-insp" aria-labelledby="km-insp-title">
      <CardHeader icon={Gamepad2} id="km-insp-title" title="Action Bindings" actions={
        <label className="km-row-flex km-small" style={{ gap: 8 }}>
          <span className="km-insp__mode-label">Edit Mode</span>
          <Switch checked={state.isEditMode} onCheckedChange={(on) => dispatch({ type: "editMode", on })} aria-label="Edit mode (local editing controls only)" />
        </label>} />
      <SelectedKey />
      <div className="km-insp__cats">
        {groups.map(({ id, bindings }) => {
          const c = CATEGORIES.find((x) => x.id === id)!;
          const Icon = CATEGORY_ICON[id];
          const open = !closed.has(id);
          const assigned = bindings.filter((b) => b.keyCode).length;
          return (
            <section key={id} className="km-cat" data-cat={id} data-open={open}>
              <button type="button" className="km-cat__head" aria-expanded={open}
                onClick={() => setClosed((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; })}>
                <Icon aria-hidden="true" />
                <span className="km-cat__title"><span className="km-long">{c.title}</span><span className="km-short">{c.legend}</span> ({assigned})</span>
                <ChevronUp className="km-cat__chev" aria-hidden="true" />
              </button>
              {open && (
                <ul className="km-cat__list">
                  {bindings.map((b) => (
                    <Row key={b.actionId} b={b} conflict={!!b.keyCode && shared.has(b.keyCode)} selected={state.selectedActionId === b.actionId}
                      edit={state.isEditMode && !d.readOnly} onSelect={select} onEdit={edit} />
                  ))}
                  {id === "app-control" && (
                    <li className={cx("km-row", "km-row--reserved")} data-safety="true" {...tip(RESERVED_KEYS.F12)}>
                      <span className="km-row__icon"><Lock aria-hidden="true" /></span>
                      <span className="km-row__name">Emergency Stop</span>
                      <KeyPill text="F12" reserved />
                    </li>
                  )}
                </ul>
              )}
            </section>
          );
        })}
      </div>
    </Card>
  );
}
