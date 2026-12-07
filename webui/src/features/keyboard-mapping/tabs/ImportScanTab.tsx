/* Tab 4, Import / Scan (spec 10; references 07 and 08): the local image-import and review workflow. There is NO
   recognition engine: loading an image shows the labelled demonstration items, which the user classifies and confirms
   by hand. Nothing is applied until the user confirms, and only selected, valid suggestions change the draft. The
   image stays in memory (one object URL, released on replace, remove and unmount). */
import { useEffect, useMemo, useRef, useState, type ClipboardEvent, type DragEvent, type KeyboardEvent, type ReactNode } from "react";
import {
  ArrowRight, Ban, Check, CircleCheck, CircleDashed, CircleHelp, ClipboardPaste, Eraser, Eye, Filter, Image as ImageIcon, ImageUp,
  Keyboard, Layers, Lightbulb, ListChecks, Minus, Pencil, Plus, RotateCcw, Save, ScanLine, Settings2, Sparkles, Trash2, TriangleAlert,
  Upload, Wand2, X, type LucideIcon,
} from "lucide-react";
import type { DetectedItem, Suggestion, SuggestionState } from "../keyboardMapping.types";
import { HOTBAR_KEYS, displayKey } from "../state/keyboardLayout";
import { DEMO_RESULT_TEXT } from "../state/keyboardMappingFixtures";
import { useKM } from "../state/keyboardMappingStore";
import { ACCEPTED_TYPES, IMAGE_MAX_DIM } from "../state/imageValidation";
import { SUGGESTION_TEXT, applySuggestions, changedActions, selectedSuggestions } from "../state/keyboardMappingValidation";
import { ACTION_BY_ID } from "../state/actionCatalog";
import { useUi } from "../ui";
import { HotbarPreview } from "../components/HotbarPreview";
import { ActionIcon } from "../components/icons";
import { KeyPill } from "../components/primitives";
import { useLocalImage } from "../components/useLocalImage";
import { Badge, type BadgeTone } from "@/components/ui/badge";
import { Button, IconButton } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { tip } from "@/components/ui/ds-context";
import { AlertBanner, StickyActionBar } from "@/components/ui/feedback";
import { Switch } from "@/components/ui/switch";

/** The module's state tones (data-tone / data-state on the item boxes, the state icons and the legend). */
type Tone = "green" | "amber" | "red" | "purple" | "cyan" | "muted";
/** The same tones as design-system badge tones. */
const BADGE: Record<Tone, BadgeTone> = { green: "success", amber: "warning", red: "danger", purple: "accent", cyan: "info", muted: "neutral" };
const STATE_TONE: Record<SuggestionState, Tone> = {
  ok: "green", unchanged: "muted", review: "amber", unknown: "amber", unsupported: "muted", "no-key": "amber",
  "invalid-key": "red", reserved: "red", conflict: "red", empty: "muted",
};

function itemStatus(x: DetectedItem, s: Suggestion | undefined): { text: string; tone: Tone; icon: LucideIcon } {
  if (x.review === "empty") return { text: "Empty", tone: "muted", icon: Minus };
  if (s?.state === "conflict") return { text: "Conflict", tone: "red", icon: TriangleAlert };
  if (x.review === "unknown" || !x.actionId) return { text: "Unknown", tone: "amber", icon: CircleHelp };
  if (x.review === "confirmed") return { text: "Confirmed", tone: "green", icon: Check };
  return x.demo ? { text: "Demo", tone: "purple", icon: Sparkles } : { text: "Unreviewed", tone: "amber", icon: CircleDashed };
}
/** Legend order of the item states (10.4); the legend lists only the states present. */
const STATE_ORDER = ["Confirmed", "Unreviewed", "Demo", "Unknown", "Conflict", "Empty"];

function StepHead({ n, title, desc, icon: Icon }: { n: number; title: string; desc: string; icon: LucideIcon }) {
  return (
    <div className="km-step-head">
      <span className="km-step-num" aria-hidden="true">{n}</span>
      <Icon className="km-step-head__icon" aria-hidden="true" />
      <div style={{ minWidth: 0 }}>
        <h3 id={`km-step${n}`}><em>Step {n}:</em> {title}</h3>
        <p>{desc}</p>
      </div>
    </div>
  );
}

/** An original illustration of a hotbar, shown only as a clearly labelled demonstration (no real screenshot). */
function DemoShot() {
  const art = ["potion-red", "potion-blue", "potion-gold", "potion-purple", "skill-burst", "skill-flame", "skill-swirl", "skill-shield", "skill-ice", null];
  return (
    <div className="km-demo-shot" role="img" aria-label="Demonstration image of a hotbar with ten slots (an illustration, not a screenshot)">
      <div className="km-demo-shot__bar">
        {art.map((a, i) => (
          <span key={i} className="km-demo-shot__slot">
            <span className="km-demo-shot__box">{a ? <ActionIcon iconId={a} /> : <Plus className="km-slot__plus" aria-hidden="true" />}</span>
            <span className="km-demo-shot__n">{(i + 1) % 10}</span>
          </span>
        ))}
      </div>
    </div>
  );
}

export function ImportScanTab() {
  const { state, dispatch, d } = useKM();
  const ui = useUi();
  const fileRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [showPreview, setShowPreview] = useState(true);
  const [reviewedOnly, setReviewedOnly] = useState(false);
  const [showUnknown, setShowUnknown] = useState(true);
  const image = useLocalImage(() => dispatch({ type: "detected/load" }));
  const { img } = image;
  const canReadClipboard = typeof navigator !== "undefined" && !!navigator.clipboard && "read" in navigator.clipboard;

  const pick = () => fileRef.current?.click();
  useEffect(() => {
    if (!ui.pickFile) return;
    ui.clearPickFile();
    pick();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ui.pickFile]);

  const detected = state.detected;
  const sugBySlot = useMemo(() => new Map(d.suggestions.map((s) => [s.item.slot, s])), [d.suggestions]);
  const visible = detected.filter((x) => (!reviewedOnly || x.review === "confirmed") && (showUnknown || x.review !== "unknown"));
  const selected = selectedSuggestions(d.suggestions);
  const proposed = useMemo(() => applySuggestions(d.draft.bindings, d.suggestions), [d.draft.bindings, d.suggestions]);
  const changed = changedActions(d.draft.bindings, proposed);
  const changedKeys = new Set(changed.flatMap((id) => [d.draft.bindings.find((b) => b.actionId === id)?.keyCode, proposed.find((b) => b.actionId === id)?.keyCode])
    .filter((k): k is string => !!k));
  const outside = changed.filter((id) => !HOTBAR_KEYS.includes(proposed.find((b) => b.actionId === id)?.keyCode ?? ""));
  const reviewed = detected.filter((x) => x.review === "confirmed").length;
  const unknown = detected.filter((x) => x.review !== "empty" && (x.review === "unknown" || !x.actionId)).length;
  const conflicts = d.suggestions.filter((s) => s.state === "conflict").length;
  const toReview = detected.filter((x) => x.review === "unreviewed").length;
  const anyDemo = detected.some((x) => x.demo);
  const corrected = detected.some((x) => !x.demo);
  const applyReason = !selected.length ? "Select at least one confirmed, valid suggestion first."
    : d.readOnly ? "This profile is read-only. Use Save as New Draft instead." : null;

  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setDragging(false);
    const files = e.dataTransfer.files;
    if (!files.length) { image.setError("Drop an image file."); return; }
    void image.load(files[0], files[0].name);
  };
  const onPaste = (e: ClipboardEvent) => {
    const f = [...e.clipboardData.items].find((i) => i.kind === "file")?.getAsFile();
    if (!f) { image.setError("The clipboard holds no image."); return; }
    e.preventDefault();
    void image.load(f, f.name || "Pasted image");
  };
  const pasteButton = async () => {
    try {
      for (const it of await navigator.clipboard.read()) {
        const type = it.types.find((t) => t.startsWith("image/"));
        if (type) { void image.load(await it.getType(type), "Pasted image"); return; }
      }
      image.setError("The clipboard holds no image.");
    } catch {
      image.setError("Clipboard access was refused. Focus the drop area and press Ctrl+V instead.");
    }
  };
  const drop = {
    tabIndex: 0, onDrop, onPaste,
    onDragOver: (e: DragEvent) => { e.preventDefault(); e.dataTransfer.dropEffect = "copy"; setDragging(true); },
    onDragLeave: (e: DragEvent) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDragging(false); },
    onKeyDown: (e: KeyboardEvent) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); } },
    "data-dragging": dragging || undefined,
  };
  const cancel = () => {
    image.remove();
    dispatch({ type: "detected/clear" });
    dispatch({ type: "toast", kind: "info", text: "Import cancelled. The draft was not changed." });
  };

  let source: ReactNode;
  if (img && showPreview) {
    source = (
      <div className="km-shot km-shot--drop" role="button" aria-label="Your screenshot. Press Enter to choose another image, or drop or paste one here."
        onClick={pick} {...drop}>
        <img src={img.url} alt={`Your screenshot ${img.name} (local preview)`} />
        <span className="km-shot__tag"><Badge tone="info" icon={ImageIcon}>Your screenshot · local preview</Badge></span>
        <span className="km-shot__meta"><Badge tone="neutral">{img.width} × {img.height} · {Math.max(1, Math.round(img.size / 1024))} KiB</Badge></span>
        <span className="km-shot__hint">Drop or paste another image to replace it.</span>
      </div>
    );
  } else if (!img && detected.length > 0) {
    source = (
      <div className="km-shot km-shot--drop" role="button" aria-label="Demonstration image. Press Enter to choose your own screenshot, or drop or paste one here."
        onClick={pick} {...drop}>
        <DemoShot />
        <span className="km-shot__tag"><Badge tone="warning" icon={Sparkles}>Demonstration image — not a screenshot</Badge></span>
        <span className="km-shot__hint"><ImageUp aria-hidden="true" />Drag &amp; drop a screenshot here, or click to import.</span>
      </div>
    );
  } else {
    source = (
      <div className="km-dropzone" role="button" aria-label="Import a screenshot: press Enter to choose a file, or drop or paste an image here"
        aria-describedby="km-drop-formats" onClick={pick} {...drop}>
        <div>
          <Upload className="km-dropzone__icon" aria-hidden="true" />
          <p className="km-dropzone__title">{img ? `${img.name} (preview hidden)` : "Drag & drop a screenshot here"}</p>
          <p className="km-dropzone__desc">{img ? "Turn on Preview image in the import settings to see it." : "or click to import, or focus here and paste (Ctrl+V)"}</p>
          <span className="km-dropzone__formats" id="km-drop-formats">PNG, JPEG, WebP · Max 10 MiB · Up to {IMAGE_MAX_DIM} × {IMAGE_MAX_DIM}</span>
        </div>
      </div>
    );
  }

  return (
    <>
      <div className="km-import-grid">
        <div className="km-stack">
          <Card as="section" aria-labelledby="km-step1">
            <StepHead n={1} icon={ImageIcon} title="Add Screenshot"
              desc="Choose a local screenshot of your hotbar or key settings. It stays in memory; it is never uploaded or saved." />
            <div className="km-add">
              {source}
              <div className="km-add__side">
                <p className="km-add__hint"><CircleHelp aria-hidden="true" />
                  No recognition runs in this prototype: the items below are demonstration entries for you to review.</p>
                <div className="km-add__buttons">
                  <Button variant="primary" icon={Upload} disabled={image.busy} onClick={pick}>{img ? "Replace Screenshot" : "Import Screenshot"}</Button>
                  <Button icon={ClipboardPaste} disabled={!canReadClipboard || image.busy}
                    tip={canReadClipboard ? "Paste an image from the clipboard" : "Not supported here: focus the drop area and press Ctrl+V."}
                    onClick={() => void pasteButton()}>Paste Image</Button>
                  {img && <Button icon={Trash2} onClick={image.remove} tip="Remove the screenshot from memory">Remove</Button>}
                </div>
              </div>
            </div>
            {image.busy && <p className="km-small" role="status" style={{ margin: "10px 0 0" }}>Checking the image…</p>}
            {image.error && <AlertBanner icon={TriangleAlert} role="alert" style={{ marginTop: 12 }}><span>{image.error}</span></AlertBanner>}
            <input ref={fileRef} type="file" accept={ACCEPTED_TYPES} hidden
              onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) void image.load(f, f.name); }} />
          </Card>

          <Card as="section" aria-labelledby="km-step2">
            <StepHead n={2} icon={ScanLine} title="Detected Items"
              desc="Demonstration items, not recognition results. Review and edit each one; nothing is confirmed automatically." />
            {visible.length ? (
              <ul className="km-items" style={{ listStyle: "none", margin: 0, padding: 0 }}>
                {visible.map((x) => {
                  const s = sugBySlot.get(x.slot);
                  const st = itemStatus(x, s);
                  const def = x.actionId ? ACTION_BY_ID.get(x.actionId) : undefined;
                  const text = `Slot ${x.slot}: ${x.label}${x.keyCode ? `, proposed key ${displayKey(x.keyCode)}` : ", no key"} — ${st.text}${x.demo ? " (demo result)" : ""}`;
                  return (
                    <li key={x.slot} className="km-item">
                      <div className="km-item__box" data-cat={x.review === "empty" ? "unassigned" : def?.category ?? "unassigned"} data-state={st.tone}
                        {...tip(text)}>
                        <span aria-hidden="true" style={{ display: "contents" }}>
                          {x.review === "empty" ? <Plus className="km-slot__plus" /> : def && x.iconId ? <ActionIcon iconId={x.iconId} /> : <span className="km-item__q">?</span>}
                        </span>
                        <button type="button" className="km-item__edit" aria-label={`Edit slot ${x.slot}: ${x.label}`} onClick={() => ui.open({ kind: "editItem", slot: x.slot })}>
                          <Pencil aria-hidden="true" />
                        </button>
                      </div>
                      <span className="km-item__slot" aria-hidden="true">{x.slot}</span>
                      {/* one row of ten slots leaves no room for readable state words, so each slot shows its state icon
                          and the legend below names them (text stays >= 11px, spec 4.7) */}
                      <span className="km-item__state" data-tone={st.tone} {...tip(text)}>
                        <st.icon aria-hidden="true" /><span className="ds-sr-only">{st.text}</span>
                      </span>
                    </li>
                  );
                })}
              </ul>
            ) : (
              <p className="km-ab-empty">{detected.length ? "No item matches the import settings." : "Import a screenshot (or use the demonstration) to review items here."}</p>
            )}
            {visible.length > 0 && (
              <ul className="km-item-legend" aria-label="Item states">
                {STATE_ORDER.map((name) => {
                  const hit = visible.map((x) => itemStatus(x, sugBySlot.get(x.slot))).find((st) => st.text === name);
                  return hit && (
                    <li key={name} data-tone={hit.tone}><hit.icon aria-hidden="true" />{name}</li>
                  );
                })}
              </ul>
            )}
            {!detected.length && (
              <div className="km-table-actions" style={{ justifyContent: "center" }}>
                <Button icon={Sparkles} onClick={() => dispatch({ type: "detected/load" })}>Load Demonstration Items</Button>
              </div>
            )}
            {anyDemo && <p className="km-demo-note" role="note"><TriangleAlert aria-hidden="true" />{DEMO_RESULT_TEXT}</p>}
          </Card>

          <Card as="section" aria-labelledby="km-step3">
            <StepHead n={3} icon={Keyboard} title="Suggested Bindings"
              desc="Confirm, correct or exclude each suggestion. Only confirmed, valid and selected rows change the draft." />
            {visible.length ? (
              <table className="km-table">
                <thead>
                  <tr><th scope="col">Include · Item</th><th scope="col">Current</th><th scope="col">Suggested</th><th scope="col">Status</th><th scope="col"><span className="ds-sr-only">Actions</span></th></tr>
                </thead>
                <tbody>
                  {visible.map((x) => {
                    const s = sugBySlot.get(x.slot);
                    const state = s?.state ?? "unknown";
                    const excluded = state === "ok" && !x.include;
                    const can = x.review !== "empty" && state !== "unknown" && state !== "unsupported";
                    const def = x.actionId ? ACTION_BY_ID.get(x.actionId) : undefined;
                    const statusTip = state === "conflict" && s?.conflictsWith.length ? `Also wanted by: ${s.conflictsWith.join(", ")}` : null;
                    return (
                      <tr key={x.slot} data-state={excluded ? "excluded" : state}>
                        <td>
                          <span className="km-table__item">
                            <Checkbox checked={x.include && can} disabled={!can} aria-label={`Include slot ${x.slot}: ${x.label}`}
                              onCheckedChange={(v) => dispatch({ type: "detected/update", slot: x.slot, patch: { include: v === true } })} />
                            <span className="km-table__icon" data-cat={def?.category}>{x.iconId && def ? <ActionIcon iconId={x.iconId} /> : x.review === "empty" ? <Plus className="km-slot__plus" aria-hidden="true" /> : <CircleHelp aria-hidden="true" />}</span>
                            <span style={{ minWidth: 0 }}>
                              <span className="km-table__name">{x.label}</span>
                              <span className="km-meta"> · slot {x.slot}</span>
                            </span>
                          </span>
                        </td>
                        <td><span className="km-table__cell-label">Current</span><KeyPill text={s?.currentKey ? displayKey(s.currentKey) : null} cat={def?.category} /></td>
                        <td><span className="km-table__cell-label">Suggested</span>
                          <span className="km-row-flex"><ArrowRight className="km-table__arrow" aria-hidden="true" />
                            <KeyPill text={displayKey(x.keyCode)} cat={def?.category} conflict={state === "conflict"} reserved={state === "reserved"} /></span></td>
                        <td><span className="km-table__cell-label">Status</span>
                          <Badge tone={BADGE[excluded ? "muted" : STATE_TONE[state]]} tip={statusTip}>{excluded ? "Excluded" : SUGGESTION_TEXT[state]}</Badge></td>
                        <td>
                          <span className="km-row-flex" style={{ justifyContent: "flex-end" }}>
                            {x.review === "unreviewed" && x.actionId && (
                              <Button size="sm" icon={Check} tip="Confirm this classification and key"
                                onClick={() => dispatch({ type: "detected/update", slot: x.slot, patch: { review: "confirmed" } })}>Confirm</Button>
                            )}
                            <IconButton size="sm" icon={Pencil} label={`Edit slot ${x.slot}`} onClick={() => ui.open({ kind: "editItem", slot: x.slot })} />
                          </span>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            ) : <p className="km-ab-empty">No suggestions yet.</p>}
          </Card>
        </div>

        <div className="km-stack km-import-side">
          <Card as="section" aria-labelledby="km-iset-title">
            <div className="km-step-head">
              <Settings2 className="km-step-head__icon km-step-head__icon--lead" aria-hidden="true" />
              <div><h3 id="km-iset-title">Import Settings</h3><p>Only settings that work in this prototype.</p></div>
            </div>
            <ul className="km-settings">
              <li><Eye aria-hidden="true" /><span>Preview image</span><Switch checked={showPreview} onCheckedChange={setShowPreview} aria-label="Preview image" /></li>
              <li><ListChecks aria-hidden="true" /><span>Show reviewed items only</span><Switch checked={reviewedOnly} onCheckedChange={setReviewedOnly} aria-label="Show reviewed items only" /></li>
              <li><CircleHelp aria-hidden="true" /><span>Show unknown items</span><Switch checked={showUnknown} onCheckedChange={setShowUnknown} aria-label="Show unknown items" /></li>
              <li {...tip("Not available in this prototype: no recognition engine exists.")}><Wand2 aria-hidden="true" />
                <span className="km-muted">Automatic recognition (text and icons)</span><Switch checked={false} aria-label="Automatic recognition (not available)" disabled /></li>
            </ul>
            <div className="km-settings__buttons">
              <Button size="sm" icon={Eraser} disabled={!detected.length} tip={detected.length ? "Remove every detected item" : "There is nothing to clear."}
                onClick={() => dispatch({ type: "detected/clear" })}>Clear Demonstration Results</Button>
              <Button size="sm" icon={RotateCcw} disabled={!detected.length || !corrected} tip={corrected ? "Restore the demonstration items" : "There are no manual corrections."}
                onClick={() => dispatch({ type: "detected/reset" })}>Reset Manual Corrections</Button>
            </div>
          </Card>

          <Card as="section" aria-labelledby="km-results-title">
            <div className="km-step-head">
              <Filter className="km-step-head__icon km-step-head__icon--lead" aria-hidden="true" />
              <div><h3 id="km-results-title">Results Summary</h3><p>Counted from the items above; no accuracy figures exist.</p></div>
            </div>
            <div className="km-results" role="group" aria-label="Results summary">
              <Stat value={reviewed} label="Items reviewed" icon={CircleCheck} tone={reviewed ? "green" : undefined} />
              <Stat value={unknown} label="Unknown items" icon={CircleHelp} tone={unknown ? "amber" : undefined} />
              <Stat value={selected.length} label="Selected suggestions" icon={ListChecks} tone="purple" />
              <Stat value={conflicts} label={conflicts === 1 ? "Conflict" : "Conflicts"} icon={TriangleAlert} tone={conflicts ? "red" : undefined} />
            </div>
            <div className="km-results-notes">
              {conflicts ? <div><TriangleAlert aria-hidden="true" className="km-err" />{conflicts} suggestion{conflicts > 1 ? "s need" : " needs"} correction before it can be applied.</div>
                : <div><CircleCheck aria-hidden="true" className="km-ok" />No conflicts among the suggestions.</div>}
              {toReview > 0 && <div><CircleHelp aria-hidden="true" className="km-warn" />{toReview} item{toReview > 1 ? "s" : ""} still need{toReview > 1 ? "" : "s"} your review.</div>}
              {anyDemo && <div><Sparkles aria-hidden="true" className="ds-tone-accent" />{DEMO_RESULT_TEXT}</div>}
              {!detected.length && <div><Ban aria-hidden="true" className="km-muted" />No items yet.</div>}
            </div>
          </Card>

          <Card as="section" aria-labelledby="km-ba-title">
            <div className="km-step-head">
              <Layers className="km-step-head__icon km-step-head__icon--lead" aria-hidden="true" />
              <div><h3 id="km-ba-title">Before / After Preview</h3><p>Keys 1–0 of the current draft and of the draft after applying the selection.</p></div>
            </div>
            <div className="km-ba">
              <div className="km-ba__row">
                <span className="km-ba__label">Current<small>Draft now</small></span>
                <HotbarPreview bindings={d.draft.bindings} size="fit" label="Current draft hotbar" />
              </div>
              <div className="km-ba__row km-ba__row--after">
                <span className="km-ba__label">Proposed<small>After applying</small></span>
                <HotbarPreview bindings={proposed} size="fit" changed={changedKeys} label="Proposed draft hotbar" />
                <span className="km-ba__extra">
                  {changed.length ? `${changed.length} change${changed.length > 1 ? "s" : ""}: ${changed.map((id) => `${ACTION_BY_ID.get(id)?.label} ${displayKey(d.draft.bindings.find((b) => b.actionId === id)?.keyCode ?? null) ?? "—"} → ${displayKey(proposed.find((b) => b.actionId === id)?.keyCode ?? null) ?? "—"}`).join(", ")}`
                    : "No change selected."}
                  {outside.length > 0 && " Some changes are outside keys 1–0."}
                </span>
              </div>
            </div>
          </Card>

          <Card as="section" aria-labelledby="km-help-title">
            <div className="km-step-head">
              <Lightbulb className="km-step-head__icon km-step-head__icon--lead" aria-hidden="true" />
              <div><h3 id="km-help-title">Tips &amp; Troubleshooting</h3><p>Getting a useful review.</p></div>
            </div>
            <div className="km-help">
              <div><h4><Lightbulb aria-hidden="true" />A good screenshot</h4>
                <ul><li>Show the whole hotbar with all ten slots (1–0) visible.</li><li>Use a clear, uncropped capture of the game window.</li></ul></div>
              <div><h4><TriangleAlert aria-hidden="true" />Common problems</h4>
                <ul><li>Wrong classification? Use the pencil to edit the item.</li><li>A conflict? Change the key or exclude one of the rows.</li>
                  <li>F12 is reserved for the emergency stop and is never applied.</li></ul></div>
              <div><h4><ImageIcon aria-hidden="true" />Supported images</h4>
                <ul><li>PNG, JPEG or WebP, checked by content; at most 10 MiB and {IMAGE_MAX_DIM} × {IMAGE_MAX_DIM}.</li></ul></div>
            </div>
          </Card>
        </div>
      </div>

      <StickyActionBar note={selected.length
        ? <><ListChecks aria-hidden="true" />{selected.length} selected suggestion{selected.length > 1 ? "s" : ""} ready. Nothing changes until you apply.</>
        : <><CircleHelp aria-hidden="true" />Nothing is applied until you confirm.</>}>
        <Button variant="primary" size="lg" icon={Check} disabled={!!applyReason} tip={applyReason ?? "Apply the selected suggestions to the draft (prototype state only)"}
          onClick={() => dispatch({ type: "suggestions/apply" })}>Apply to Draft</Button>
        <Button size="lg" icon={Save} disabled={!selected.length} tip={selected.length ? "Create a separate profile with these changes" : "Select at least one confirmed, valid suggestion first."}
          onClick={() => ui.open({ kind: "saveAsNew" })}>Save as New Draft</Button>
        <Button size="lg" icon={X} disabled={!detected.length && !img} tip={!detected.length && !img ? "There is no import to cancel." : "Discard this import; the draft is not changed"}
          onClick={cancel}>Cancel</Button>
      </StickyActionBar>
    </>
  );
}

function Stat({ value, label, icon: Icon, tone }: { value: number; label: string; icon: LucideIcon; tone?: "green" | "amber" | "red" | "purple" }) {
  return (
    <div className={tone ? `km-stat km-stat--${tone}` : "km-stat km-stat--plain"}>
      <Icon aria-hidden="true" />
      <span><span className="km-stat__value">{value}</span><span className="km-stat__label">{label}</span></span>
    </div>
  );
}
