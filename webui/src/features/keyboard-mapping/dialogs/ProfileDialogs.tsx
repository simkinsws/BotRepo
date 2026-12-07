/* Profile dialogs (spec 9.5, 10.10): create, duplicate, delete, export JSON, import JSON and "save as new draft".
   Every operation changes the isolated mock state only. Export shows the JSON for copying (no download, no disk
   write); import reads a locally chosen file or pasted text as data, validates it and adds it only after an explicit
   review. */
import { useRef, useState, type ChangeEvent, type ReactNode, type RefObject } from "react";
import { CircleCheck, ClipboardCopy, Copy, FileJson, FileUp, Plus, Save, ShieldCheck, Trash2, TriangleAlert } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ConfirmDialog, Dialog } from "@/components/ui/dialog";
import { AlertBanner } from "@/components/ui/feedback";
import { Field, Input, Textarea } from "@/components/ui/input";
import { SelectInput } from "@/components/ui/select";
import { displayKey } from "../state/keyboardLayout";
import { useKM } from "../state/keyboardMappingStore";
import {
  DESCRIPTION_MAX, PROFILE_JSON_MAX_BYTES, copyName, descriptionError, exportProfileJson, parseProfileJson, profileNameError,
  selectedSuggestions, type ImportedProfile,
} from "../state/keyboardMappingValidation";
import { ACTION_BY_ID } from "../state/actionCatalog";
import type { DialogSpec } from "../ui";

export function ProfileDialogs({ dialog, onClose }: { dialog: DialogSpec; onClose: () => void }) {
  switch (dialog.kind) {
    case "create": return <CreateDialog onClose={onClose} />;
    case "duplicate": return <DuplicateDialog id={dialog.id} onClose={onClose} />;
    case "delete": return <DeleteDialog id={dialog.id} onClose={onClose} />;
    case "export": return <ExportDialog id={dialog.id} onClose={onClose} />;
    case "importJson": return <ImportJsonDialog onClose={onClose} />;
    case "saveAsNew": return <SaveAsNewDialog onClose={onClose} />;
    default: return null;
  }
}

function NameField({ value, onChange, error, inputRef, id }: {
  value: string; onChange: (v: string) => void; error: string | null; inputRef?: RefObject<HTMLInputElement>; id: string;
}) {
  const [touched, setTouched] = useState(false);
  return (
    <Field label="Profile Name" required htmlFor={id} error={touched ? error : null}>
      <Input id={id} ref={inputRef} value={value} aria-required="true" aria-invalid={(touched && !!error) || undefined}
        onChange={(e) => { setTouched(true); onChange(e.target.value); }} onBlur={() => setTouched(true)} />
    </Field>
  );
}

function CreateDialog({ onClose }: { onClose: () => void }) {
  const { state, dispatch } = useKM();
  const [name, setName] = useState("");
  const [desc, setDesc] = useState("");
  const [from, setFrom] = useState("");
  const ref = useRef<HTMLInputElement>(null);
  const err = profileNameError(name, state.savedProfiles);
  const dErr = descriptionError(desc);
  const create = () => { dispatch({ type: "create", name, description: desc, from: from || null }); onClose(); };
  return (
    <Dialog title="Create New Profile" description="A new profile in this prototype's mock state." onClose={onClose} initialFocus={ref}
      footer={<>
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="primary" icon={Plus} disabled={!!err || !!dErr} tip={err ?? dErr} onClick={create}>Create</Button>
      </>}>
      <form className="km-stack" onSubmit={(e) => { e.preventDefault(); if (!err && !dErr) create(); }}>
        <NameField id="km-create-name" value={name} onChange={setName} error={err} inputRef={ref} />
        <Field label="Description" htmlFor="km-create-desc" error={dErr} hint={`${desc.length} / ${DESCRIPTION_MAX}`}>
          <Textarea id="km-create-desc" rows={2} maxLength={DESCRIPTION_MAX} value={desc} onChange={(e) => setDesc(e.target.value)} />
        </Field>
        <Field label="Starting point" htmlFor="km-create-from">
          <SelectInput id="km-create-from" label="Starting point" value={from} onChange={setFrom}
            options={[{ value: "", label: "Blank (no keys assigned)" },
              ...state.savedProfiles.map((p) => ({ value: p.id, label: `Copy of ${p.name}` }))]} />
        </Field>
        <button type="submit" hidden />
      </form>
    </Dialog>
  );
}

function DuplicateDialog({ id, onClose }: { id: string; onClose: () => void }) {
  const { state, dispatch, d } = useKM();
  const src = id === state.selectedProfileId ? d.draft : state.savedProfiles.find((p) => p.id === id);
  const [name, setName] = useState(() => (src ? copyName(src.name, state.savedProfiles) : ""));
  const ref = useRef<HTMLInputElement>(null);
  if (!src) return null;
  const err = profileNameError(name, state.savedProfiles);
  const go = () => { dispatch({ type: "duplicate", id, name }); onClose(); };
  return (
    <Dialog title="Duplicate Profile" description={<>Copy “{src.name}”{id === state.selectedProfileId && d.dirty ? " including its unsaved changes" : ""}.</>}
      onClose={onClose} initialFocus={ref}
      footer={<>
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="primary" icon={Copy} disabled={!!err} tip={err} onClick={go}>Duplicate</Button>
      </>}>
      <form onSubmit={(e) => { e.preventDefault(); if (!err) go(); }}>
        <NameField id="km-dup-name" value={name} onChange={setName} error={err} inputRef={ref} />
        <button type="submit" hidden />
      </form>
    </Dialog>
  );
}

/* A destructive confirmation: the shared ConfirmDialog (Cancel first, Escape cancels, an outside click never deletes). */
function DeleteDialog({ id, onClose }: { id: string; onClose: () => void }) {
  const { state, dispatch } = useKM();
  const p = state.savedProfiles.find((x) => x.id === id);
  if (!p) return null;
  const reason = p.readOnly ? "A system profile cannot be deleted."
    : id === state.activeProfileId ? "The active (default) profile cannot be deleted. Set another profile as default first." : null;
  return (
    <ConfirmDialog title="Delete Profile" destructive confirmLabel="Delete" confirmIcon={Trash2} confirmDisabled={!!reason} confirmTip={reason}
      onConfirm={() => { dispatch({ type: "delete", id }); onClose(); }} onCancel={onClose}>
      <p style={{ margin: 0 }}>Delete the profile <strong>“{p.name}”</strong>?</p>
      <p className="km-small" style={{ margin: "8px 0 0" }}>
        It is removed from this prototype's mock profile list only. No file or production setting is changed.
      </p>
      {reason && <AlertBanner icon={TriangleAlert} role="alert" style={{ marginTop: 12 }}><span>{reason}</span></AlertBanner>}
    </ConfirmDialog>
  );
}

/* The copy result is shown inside the dialog (a status line), not as a toast: toasts are drawn below dialogs. */
function ExportDialog({ id, onClose }: { id?: string; onClose: () => void }) {
  const { state, d } = useKM();
  const [copied, setCopied] = useState<"done" | "failed" | null>(null);
  const p = id ? state.savedProfiles.find((x) => x.id === id) : d.draft;
  if (!p) return null;
  const json = exportProfileJson(p);
  const copy = () => {
    const done = () => setCopied("done");
    const fail = () => setCopied("failed");
    setCopied(null);
    if (navigator.clipboard?.writeText) navigator.clipboard.writeText(json).then(done, fail); else fail();
  };
  return (
    <Dialog size="lg" title="Export Profile JSON" onClose={onClose}
      description={<>“{p.name}”{!id && d.dirty ? " (the current draft, including unsaved changes)" : ""}.</>}
      footer={<>
        <Button onClick={onClose}>Close</Button>
        <Button variant="primary" icon={ClipboardCopy} onClick={copy}>Copy to Clipboard</Button>
      </>}>
      <p className="km-small" style={{ margin: "0 0 8px", display: "flex", gap: 8, alignItems: "center" }}>
        <ShieldCheck aria-hidden="true" className="ds-tone-success" style={{ width: 16, height: 16, flex: "none" }} />
        Only the keyboard configuration: name, description, tags and action-to-key pairs. No account data, tokens, paths,
        logs or images.
      </p>
      <Textarea className="km-json" readOnly value={json} rows={14} aria-label="Profile JSON" spellCheck={false}
        onFocus={(e) => e.currentTarget.select()} />
      <p role="status" className="km-copy-status">
        {copied === "done" && <><CircleCheck aria-hidden="true" className="ds-tone-success" />Profile JSON copied to the clipboard.</>}
        {copied === "failed" && <><TriangleAlert aria-hidden="true" className="ds-tone-warning" />The clipboard is not available here. Select the text and copy it instead.</>}
      </p>
    </Dialog>
  );
}

function ImportJsonDialog({ onClose }: { onClose: () => void }) {
  const { state, dispatch } = useKM();
  const [text, setText] = useState("");
  const [source, setSource] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [review, setReview] = useState<ImportedProfile | null>(null);
  const [name, setName] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);

  const check = (t: string) => {
    const r = parseProfileJson(t);
    if (!r.ok) { setError(r.error); setReview(null); return; }
    setError(null);
    setReview(r.profile);
    setName(profileNameError(r.profile.name, state.savedProfiles) ? copyName(r.profile.name, state.savedProfiles) : r.profile.name);
  };
  const onFile = (e: ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (!f) return;
    setReview(null);
    if (f.size > PROFILE_JSON_MAX_BYTES) { setError(`The file is larger than ${PROFILE_JSON_MAX_BYTES / 1024} KiB.`); return; }
    f.text().then((t) => { setText(t); setSource(f.name); check(t); }, () => setError("The file could not be read."));
  };
  const nameErr = profileNameError(name, state.savedProfiles);
  const assigned = review ? Object.values(review.keys).filter(Boolean).length : 0;

  let body: ReactNode;
  if (!review) {
    body = (
      <div className="km-stack">
        <div className="km-row-flex" style={{ flexWrap: "wrap" }}>
          <Button icon={FileUp} onClick={() => fileRef.current?.click()}>Choose JSON File</Button>
          <span className="km-meta">{source ? `Read: ${source}` : `A local .json file, at most ${PROFILE_JSON_MAX_BYTES / 1024} KiB.`}</span>
          <input ref={fileRef} type="file" accept=".json,application/json" hidden onChange={onFile} />
        </div>
        <Field label="Or paste the JSON text" htmlFor="km-import-text" error={error}>
          <Textarea id="km-import-text" className="km-json" rows={9} value={text} spellCheck={false}
            onChange={(e) => { setText(e.target.value); setError(null); setSource(null); }} />
        </Field>
      </div>
    );
  } else {
    body = (
      <div className="km-stack">
        <AlertBanner tone="info" icon={ShieldCheck} role="status">
          <span>The file is valid. Review it before adding it as a new profile; nothing is applied yet.</span></AlertBanner>
        <NameField id="km-import-name" value={name} onChange={setName} error={nameErr} />
        <dl className="km-kv">
          <dt>Description</dt><dd>{review.description || <span className="km-muted">None</span>}</dd>
          <dt>Tags</dt><dd>{review.tags.length ? review.tags.map((t) => <Badge key={t} tone="accent">{t}</Badge>) : <span className="km-muted">None</span>}</dd>
          <dt>Assigned keys</dt><dd>{assigned} of {Object.keys(review.keys).length} listed actions</dd>
        </dl>
        {review.conflicts.length > 0 && (
          <AlertBanner icon={TriangleAlert} role="alert">
            <span><strong>{review.conflicts.length} conflict{review.conflicts.length > 1 ? "s" : ""} in the file.</strong>{" "}
              {review.conflicts.map((c) => `${displayKey(c.keyCode)}: ${c.actionIds.map((x) => ACTION_BY_ID.get(x)?.label ?? x).join(" and ")}`).join("; ")}.
              {" "}You can import it, but saving stays blocked until they are resolved.</span></AlertBanner>
        )}
      </div>
    );
  }
  return (
    <Dialog size="lg" title="Import Profile JSON" onClose={onClose}
      description="The file is read locally as data and validated; it is never executed or uploaded."
      footer={review ? <>
        <Button onClick={() => setReview(null)}>Back</Button>
        <Button variant="primary" icon={Plus} disabled={!!nameErr} tip={nameErr}
          onClick={() => { dispatch({ type: "importProfile", profile: review, name }); onClose(); }}>Add as New Profile</Button>
      </> : <>
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="primary" icon={FileJson} disabled={!text.trim()} tip={text.trim() ? null : "Choose a file or paste JSON first."}
          onClick={() => check(text)}>Validate</Button>
      </>}>
      {body}
    </Dialog>
  );
}

function SaveAsNewDialog({ onClose }: { onClose: () => void }) {
  const { state, dispatch, d } = useKM();
  const [name, setName] = useState(() => {
    const base = `${(d.draft.name.trim() || "Profile").slice(0, 51)} (Import)`;
    return profileNameError(base, state.savedProfiles) ? copyName(base, state.savedProfiles) : base;
  });
  const ref = useRef<HTMLInputElement>(null);
  const err = profileNameError(name, state.savedProfiles);
  const n = selectedSuggestions(d.suggestions).length;
  const go = () => { dispatch({ type: "suggestions/saveAsNew", name }); onClose(); };
  return (
    <Dialog title="Save as New Draft" onClose={onClose} initialFocus={ref}
      description={<>A new profile from the current draft plus {n} selected suggestion{n === 1 ? "" : "s"}. The current draft is not changed.</>}
      footer={<>
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="primary" icon={Save} disabled={!!err} tip={err} onClick={go}>Save as New</Button>
      </>}>
      <form onSubmit={(e) => { e.preventDefault(); if (!err) go(); }}>
        <NameField id="km-new-name" value={name} onChange={setName} error={err} inputRef={ref} />
        <button type="submit" hidden />
      </form>
    </Dialog>
  );
}
