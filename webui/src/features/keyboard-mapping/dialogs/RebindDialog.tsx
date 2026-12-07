/* Change key binding (spec 8.4). Key capture happens ONLY on the focused capture area inside this dialog: an
   ordinary React keydown on one element, no global hook, no synthetic input. Repeats are ignored. F12 (the reserved
   emergency stop) is never intercepted: its event is left untouched and only a warning is shown. Escape cancels and
   Tab moves focus, so both stay available; any key, including those two, can be picked from the list instead. */
import { useRef, useState, type KeyboardEvent } from "react";
import { Check, Eraser, Keyboard, TriangleAlert } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { AlertBanner } from "@/components/ui/feedback";
import { SelectInput } from "@/components/ui/select";
import { KeyPill } from "../components/primitives";
import { KEYS, KEY_BY_ID, RESERVED_KEYS, displayKey, isReserved } from "../state/keyboardLayout";
import { useKM } from "../state/keyboardMappingStore";
import { usersOf } from "../state/keyboardMappingValidation";

export function RebindDialog({ actionId, presetKey, onClose }: { actionId: string; presetKey?: string; onClose: () => void }) {
  const { dispatch, d } = useKM();
  const b = d.draft.bindings.find((x) => x.actionId === actionId);
  const [picked, setPicked] = useState<string | null>(presetKey ?? null);
  const [note, setNote] = useState<string | null>(null);
  const area = useRef<HTMLDivElement>(null);
  if (!b) return null;

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key === "Escape" || e.key === "Tab") return;              // cancel / focus navigation stay with the dialog
    if (e.code === "F12") { setNote(RESERVED_KEYS.F12); return; }    // never intercepted, never captured
    if (e.repeat) { e.preventDefault(); return; }                     // a held key counts once
    e.preventDefault();
    if (!KEY_BY_ID.has(e.code)) { setNote(`"${e.key}" is not part of the standard 104-key layout.`); return; }
    setNote(null);
    setPicked(e.code);
  };

  const reserved = isReserved(picked);
  const others = picked ? usersOf(d.draft.bindings, picked, actionId) : [];
  const valid = !!picked && !reserved && KEY_BY_ID.has(picked) && picked !== b.keyCode;
  const confirm = () => { if (valid) { dispatch({ type: "assign", actionId, keyCode: picked }); onClose(); } };

  return (
    <Dialog size="sm" title="Change key binding" description={<>Action: <strong>{b.label}</strong></>} onClose={onClose} initialFocus={area}
      footer={<>
        <Button onClick={onClose}>Cancel</Button>
        <Button icon={Eraser} disabled={!b.keyCode} onClick={() => { dispatch({ type: "assign", actionId, keyCode: null }); onClose(); }}>Clear binding</Button>
        <Button variant="primary" icon={Check} disabled={!valid} onClick={confirm}
          tip={valid ? null : !picked ? "Press or choose a key first." : reserved ? "Reserved keys cannot be assigned." : "Choose a different key."}>
          Confirm
        </Button>
      </>}>
      <dl className="km-kv">
        <dt>Current</dt><dd><KeyPill text={b.displayKey} cat={b.category} /></dd>
        <dt>New</dt><dd>{picked ? <KeyPill text={displayKey(picked)} cat={b.category} conflict={others.length > 0} reserved={reserved} /> : <span className="km-muted">—</span>}</dd>
      </dl>
      <div ref={area} className="km-capture" tabIndex={0} role="textbox" aria-label={`Key capture for ${b.label}. Press a key.`}
        aria-describedby="km-capture-hint" onKeyDown={onKeyDown}>
        <Keyboard aria-hidden="true" className="ds-tone-accent" style={{ width: 26, height: 26 }} />
        <span className="km-capture__key">{picked ? KEY_BY_ID.get(picked)?.name : "Press a key"}</span>
        <span className="km-capture__hint" id="km-capture-hint">Press a key while this dialog is focused.</span>
      </div>
      <SelectInput label="Or choose a key from the list" value={picked ?? ""} onChange={(v) => { setNote(null); setPicked(v || null); }}
        options={[{ value: "", label: "Or choose a key from the list…" },
          ...KEYS.map((k) => ({ value: k.id, label: isReserved(k.id) ? `${k.name} (reserved)` : k.name, disabled: isReserved(k.id) }))]} />
      {note && <AlertBanner tone="warning" icon={TriangleAlert} role="alert"><span>{note}</span></AlertBanner>}
      {picked && others.length > 0 && (
        <AlertBanner icon={TriangleAlert} role="alert">
          <span><strong>{displayKey(picked)} is also used by {others.map((x) => x.label).join(", ")}.</strong> Saving stays blocked until the conflict is resolved.</span>
        </AlertBanner>
      )}
    </Dialog>
  );
}
