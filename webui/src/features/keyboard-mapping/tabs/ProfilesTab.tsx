/* Tab 3, Profiles (spec 9; references 05 and 06): the isolated mock profile library, the selected profile's details,
   its key preview, profile actions, the calculated validation and a labelled fixture history. "Selected" (being
   edited) and "active" (the default) are separate state; selecting a card never changes the active profile. No
   operation here touches production profiles, settings or files. */
import { useRef, useState, type KeyboardEvent, type MouseEvent } from "react";
import {
  ArrowRight, ChevronRight, CircleAlert, CircleCheck, CircleX, Copy, Download, FlaskConical, History, Info, Keyboard,
  Layers, Lock, MoreHorizontal, PencilLine, Play, Plus, RotateCcw, Save, SquarePen, Star, Trash2, Upload, X, Zap,
  type LucideIcon,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { cx, tip } from "@/components/ui/ds-context";
import { AlertBanner, StickyActionBar } from "@/components/ui/feedback";
import { Field, Input, SearchInput, Textarea } from "@/components/ui/input";
import type { KeyboardCategory, KeyboardProfileDraft } from "../keyboardMapping.types";
import { CATEGORY_BY_ID } from "../state/actionCatalog";
import { FIXTURE_HISTORY } from "../state/keyboardMappingFixtures";
import { keyStates } from "../state/keyboardMappingSelectors";
import { useKM } from "../state/keyboardMappingStore";
import { DESCRIPTION_MAX, TAGS_MAX, TAG_MAX, countBindings } from "../state/keyboardMappingValidation";
import { useUi } from "../ui";
import { KeyboardBoard } from "../components/KeyboardBoard";
import { CATEGORY_ICON } from "../components/icons";
import { PopupMenu } from "../components/overlays";
import { KeyPill } from "../components/primitives";

type Filter = "all" | "editable" | "system";
const SUMMARY_CATS: KeyboardCategory[] = ["movement", "combat", "potions", "skills"];

const inCat = (p: KeyboardProfileDraft, c: KeyboardCategory) => p.bindings.filter((b) => b.category === c && b.keyCode && b.supported && b.editable);

function ProfileCard({ p, selected, active, unsaved, onSelect, onMenu }: {
  p: KeyboardProfileDraft; selected: boolean; active: boolean; unsaved: boolean;
  onSelect: () => void; onMenu: (e: MouseEvent<HTMLButtonElement>) => void;
}) {
  const keys = countBindings(p.bindings).assigned;
  return (
    <li className="km-pcard" aria-current={selected || undefined} onClick={onSelect}>
      <div className="km-pcard__top">
        <Star className={cx("km-pcard__icon", active && "km-pcard__icon--default")} aria-hidden="true" fill={active ? "currentColor" : "none"} />
        <button type="button" className="km-pcard__select" aria-pressed={selected} onClick={(e) => { e.stopPropagation(); onSelect(); }}
          {...tip(p.name)}>
          <span className="km-pcard__name">{p.name}</span>
        </button>
        {active && <Badge size="sm" tone="success" icon={CircleCheck} tip="The default profile (prototype state only)">Active</Badge>}
        {p.readOnly && <Badge size="sm" tone="neutral" icon={Lock} tip="A read-only system profile">Read-only</Badge>}
        {unsaved && <Badge size="sm" tone="warning" icon={PencilLine} tip="This draft has unsaved changes">Draft</Badge>}
        <button type="button" className="km-row__edit km-pcard__menu" aria-haspopup="menu" aria-label={`${p.name} options`}
          onClick={(e) => { e.stopPropagation(); onMenu(e); }}><MoreHorizontal aria-hidden="true" /></button>
      </div>
      <p className="km-pcard__desc">
        {p.description || <span className="km-muted">No description.</span>}
        {unsaved && <span className="km-pcard__unsaved"> (Unsaved changes)</span>}
      </p>
      <div className="km-pcard__meta">
        <span><Keyboard aria-hidden="true" />{keys} keys</span>
        <span><FlaskConical aria-hidden="true" />{inCat(p, "potions").length} potions</span>
        <span>{p.readOnly ? <><Lock aria-hidden="true" />System</> : <><Zap aria-hidden="true" />{inCat(p, "skills").length} skills</>}</span>
      </div>
    </li>
  );
}

function TagEditor({ tags, disabled, onChange }: { tags: string[]; disabled: boolean; onChange: (t: string[]) => void }) {
  const [text, setText] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const add = () => {
    const t = text.trim().replace(/,$/, "").trim();
    if (!t) return;
    if (t.length > TAG_MAX) { setErr(`A tag has at most ${TAG_MAX} characters.`); return; }
    if (tags.length >= TAGS_MAX) { setErr(`At most ${TAGS_MAX} tags.`); return; }
    if (tags.some((x) => x.toLocaleLowerCase() === t.toLocaleLowerCase())) { setErr("That tag is already there."); return; }
    onChange([...tags, t]); setText(""); setErr(null);
  };
  const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Enter" || e.key === ",") { e.preventDefault(); add(); }
    else if (e.key === "Backspace" && !text && tags.length) onChange(tags.slice(0, -1));
  };
  return (
    <Field label="Tags" htmlFor="km-ptags" error={err} hint={disabled ? undefined : `Enter or comma adds a tag (at most ${TAGS_MAX}).`}>
      <div className="km-pdetails__tags" aria-disabled={disabled || undefined}>
        {tags.map((t) => (
          <span key={t} className="km-tag">{t}
            {!disabled && <button type="button" aria-label={`Remove tag ${t}`} onClick={() => onChange(tags.filter((x) => x !== t))}><X aria-hidden="true" /></button>}
          </span>
        ))}
        {!disabled && <input id="km-ptags" className="km-tag-input" value={text} placeholder="Add tag…" maxLength={TAG_MAX + 1}
          onChange={(e) => { setText(e.target.value); setErr(null); }} onKeyDown={onKeyDown} onBlur={add} />}
        {disabled && !tags.length && <span className="km-meta">No tags.</span>}
      </div>
    </Field>
  );
}

export function ProfilesTab() {
  const { state, dispatch, d } = useKM();
  const ui = useUi();
  const [q, setQ] = useState("");
  const [filter, setFilter] = useState<Filter>("all");
  const [menu, setMenu] = useState<{ id: string; x: number; y: number } | null>(null);
  const nameRef = useRef<HTMLInputElement>(null);
  const draft = d.draft;
  const selId = state.selectedProfileId!;
  const activeId = state.activeProfileId;
  const v = d.validation;
  const s = q.trim().toLocaleLowerCase();
  const list = state.savedProfiles.filter((p) => (filter === "all" || (filter === "system" ? p.readOnly : !p.readOnly)) &&
    (!s || [p.name, p.description, ...p.tags].some((t) => t.toLocaleLowerCase().includes(s))));
  const delReason = (p: KeyboardProfileDraft) => p.readOnly ? "A system profile cannot be deleted."
    : p.id === activeId ? "The active (default) profile cannot be deleted. Set another profile as default first." : null;
  const selSaved = d.saved;
  const previewKeys = keyStates(draft.bindings);
  const menuProfile = menu ? state.savedProfiles.find((p) => p.id === menu.id) : undefined;
  const rename = () => { nameRef.current?.focus(); nameRef.current?.select(); };
  const chip = (f: Filter, label: string) => (
    <button key={f} type="button" className="km-chip" aria-pressed={filter === f} onClick={() => setFilter(f)}>{label}</button>
  );

  return (
    <>
      <div className="km-profiles-grid">
        <Card as="section" className="km-plib" aria-labelledby="km-plib-title">
          <CardHeader icon={Layers} iconTone="primary" id="km-plib-title" title="Profiles Library"
            description={<span className="km-plib__sub">Manage and switch between keyboard profiles.</span>}
            actions={<span className="km-row__edit" {...tip("Profiles are mock data in this prototype; nothing is stored on disk.")} tabIndex={0}
              aria-label="About profiles"><Info aria-hidden="true" /></span>} />
          <div className="km-plib__tools">
            <SearchInput placeholder="Search profiles…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search profiles" />
            <div className="km-plib__filters" role="group" aria-label="Profile filter">
              {chip("all", "All")}{chip("editable", "Editable")}{chip("system", "System")}
            </div>
          </div>
          <ul className="km-plib__list" aria-label="Profiles">
            {list.map((p) => (
              <ProfileCard key={p.id} p={p.id === selId ? draft : p} selected={p.id === selId} active={p.id === activeId}
                unsaved={p.id === selId && d.dirty} onSelect={() => dispatch({ type: "switchProfile", id: p.id })}
                onMenu={(e) => { const r = e.currentTarget.getBoundingClientRect(); setMenu({ id: p.id, x: r.right - 180, y: r.bottom + 4 }); }} />
            ))}
            {!list.length && <li className="km-ab-empty">No profile matches.</li>}
          </ul>
        </Card>

        <Card as="section" className="km-pdetails" aria-labelledby="km-pdetails-title">
          <CardHeader icon={SquarePen} iconTone="primary" id="km-pdetails-title" title="Profile Details"
            description={<span className="km-plib__sub">Edit the selected profile's information and review its key assignments.</span>}
            actions={<>
              {selId === activeId
                ? <><Star className="km-pdetails__star" aria-hidden="true" fill="currentColor" /><Badge tone="success" icon={CircleCheck}>Active</Badge></>
                : <Badge tone="neutral">Not active</Badge>}
              {d.readOnly && <Badge tone="neutral" icon={Lock}>Read-only</Badge>}
              {d.dirty && <Badge tone="warning" icon={PencilLine}>Unsaved changes</Badge>}
            </>} />
          {d.readOnly && (
            <AlertBanner tone="info" icon={Lock} role="note" style={{ marginBottom: 12 }}>
              <span>This is a read-only system profile. Duplicate it to make changes.</span>
            </AlertBanner>
          )}
          <div className="km-pdetails__form">
            <Field label="Profile Name" required htmlFor="km-pname" error={d.readOnly ? null : v.nameError}>
              <Input id="km-pname" ref={nameRef} value={draft.name} disabled={d.readOnly} aria-required="true"
                aria-invalid={!!v.nameError || undefined} onChange={(e) => dispatch({ type: "meta", name: e.target.value })} />
            </Field>
            <Field label="Description" htmlFor="km-pdesc" error={v.descriptionError}>
              <div className="km-pdetails__desc">
                <Textarea id="km-pdesc" rows={2} value={draft.description} disabled={d.readOnly}
                  maxLength={DESCRIPTION_MAX} placeholder="Optional description"
                  onChange={(e) => dispatch({ type: "meta", description: e.target.value })} />
                <span className="km-pdetails__counter" aria-live="polite">{draft.description.length} / {DESCRIPTION_MAX}</span>
              </div>
            </Field>
            <div className="km-pdetails__tagrow">
              <TagEditor tags={draft.tags} disabled={d.readOnly} onChange={(tags) => dispatch({ type: "meta", tags })} />
            </div>
          </div>

          <Card variant="inset" className="km-pdetails__preview">
            <div className="km-pdetails__preview-head">
              <Keyboard aria-hidden="true" className="ds-tone-secondary" style={{ width: 20, height: 20 }} />
              <h3>Assigned Keys Preview <span className="km-meta">(this profile)</span></h3>
              <span className="km-spacer" />
              <span className="km-plegend"><span className="km-swatch" data-cat="skills" aria-hidden="true" />Assigned ({d.counts.assigned})</span>
              <span className="km-plegend"><span className="km-swatch" data-cat="unassigned" aria-hidden="true" style={{ boxShadow: "none" }} />Unassigned</span>
              <Button variant="ghost" size="sm" className="km-pdetails__viewall" onClick={() => ui.goTab("keyboard")}
                tip="Open this profile on the Keyboard tab">View All<ArrowRight aria-hidden="true" /></Button>
            </div>
            <KeyboardBoard keys={previewKeys} variant="mini" sections={["main"]} label={`Assigned keys of ${draft.name || "this profile"}`} />
          </Card>

          <div className="km-pdetails__cats">
            {SUMMARY_CATS.map((c) => {
              const Icon = CATEGORY_ICON[c];
              const on = inCat(draft, c);
              const total = draft.bindings.filter((b) => b.category === c && b.supported && b.editable).length;
              return (
                <button key={c} type="button" className="km-catcard" data-cat={c} onClick={() => ui.goTab("bindings")}
                  {...tip(`Open ${CATEGORY_BY_ID.get(c)?.title} in Actions & Bindings`)}>
                  <span className="km-catcard__head"><Icon aria-hidden="true" /><span className="km-catcard__title">{CATEGORY_BY_ID.get(c)?.title}</span>
                    <ChevronRight className="km-catcard__chev" aria-hidden="true" /></span>
                  <span className="km-catcard__value">{on.length}<small>of {total} assigned</small></span>
                  <span className="km-catcard__keys">
                    {on.length ? on.map((b) => <KeyPill key={b.actionId} text={b.displayKey} cat={c} />) : <span className="km-meta">No keys</span>}
                  </span>
                </button>
              );
            })}
          </div>
        </Card>

        <div className="km-stack km-profiles-side">
          <Card as="section" aria-labelledby="km-pactions-title">
            <CardHeader icon={Zap} iconTone="primary" id="km-pactions-title" title="Profile Actions" />
            <div className="km-pactions">
              <Button variant="primary" icon={Plus} onClick={() => ui.open({ kind: "create" })}>Create New</Button>
              <Button icon={Copy} onClick={() => ui.open({ kind: "duplicate", id: selId })}>Duplicate</Button>
              <Button icon={Download} onClick={() => ui.open({ kind: "importJson" })} tip="Validate a profile JSON file and review it before adding it">Import JSON</Button>
              <Button icon={Upload} onClick={() => ui.open({ kind: "export" })} tip="Show the current draft as JSON">Export JSON</Button>
              <Button icon={Star} disabled={selId === activeId} tip={selId === activeId ? "This is already the default profile." : "Make this the default profile (prototype state only)"}
                onClick={() => dispatch({ type: "setActive", id: selId })}>Set as Default</Button>
              <Button icon={PencilLine} disabled={d.readOnly} tip={d.readOnly ? "A system profile cannot be renamed." : "Edit the profile name"} onClick={rename}>Rename</Button>
              <Button variant="danger" icon={Trash2} disabled={!!(selSaved && delReason(selSaved))} tip={selSaved ? delReason(selSaved) : null}
                onClick={() => ui.open({ kind: "delete", id: selId })}>Delete</Button>
            </div>
          </Card>

          <Card as="section" aria-labelledby="km-history-title">
            <CardHeader icon={History} iconTone="primary" id="km-history-title" title="Version History"
              actions={<Badge tone="warning" tip="Demonstration fixture: there is no revision history in this prototype">Fixture</Badge>} />
            <ol className="km-history">
              {FIXTURE_HISTORY.map((h) => (
                <li key={h.id}>
                  <span className="km-history__dot" aria-hidden="true" />
                  <span><span className="km-history__label">{h.label}</span><br /><span className="km-history__note">{h.note}</span></span>
                </li>
              ))}
            </ol>
            <p className="km-meta" style={{ margin: "8px 0 0" }}>Illustration only; no real revisions or dates.</p>
          </Card>

          <Card as="section" aria-labelledby="km-valid-title">
            <CardHeader icon={v.valid ? CircleCheck : CircleAlert} iconTone={v.valid ? "success" : "danger"} id="km-valid-title" title="Validation" />
            <ul className="km-validation">
              <VRow ok={v.valid} text={v.valid ? "Configuration valid" : "Configuration invalid"} />
              <VRow ok={!v.conflicts.length} text={v.conflicts.length ? `${v.conflicts.length} conflict${v.conflicts.length > 1 ? "s" : ""}` : "No conflicts"} />
              <VRow ok={!v.missingRequired.length} text={v.missingRequired.length
                ? `Missing: ${v.missingRequired.map((id) => draft.bindings.find((b) => b.actionId === id)?.label ?? id).join(", ")}`
                : "Required actions assigned"} />
              <VRow ok text={`${d.counts.assigned} of ${d.counts.total} actions assigned`} info />
              {v.unsupported.length > 0 && <VRow ok={false} text={`${v.unsupported.length} unsupported entr${v.unsupported.length > 1 ? "ies" : "y"}`} />}
              {v.nameError && <VRow ok={false} text={`Name: ${v.nameError}`} />}
            </ul>
          </Card>
        </div>
      </div>

      <StickyActionBar note={d.readOnly ? <><Lock aria-hidden="true" />Read-only profile</>
        : d.dirty ? <><PencilLine aria-hidden="true" className="ds-tone-warning" />Unsaved changes in “{selSaved?.name}”</>
          : <><CircleCheck aria-hidden="true" className="ds-tone-success" />All changes saved (prototype state only)</>}>
        <Button variant="primary" size="lg" icon={Save} disabled={!d.save.ok} tip={d.save.ok ? "Save the profile (prototype state only)" : d.save.reason}
          onClick={() => dispatch({ type: "save" })}>Save Profile</Button>
        <Button size="lg" icon={RotateCcw} disabled={!d.dirty} tip={d.dirty ? null : "There are no changes to discard."}
          onClick={() => dispatch({ type: "discard" })}>Discard Changes</Button>
        <Button variant="info" size="lg" icon={Play} disabled tip="Not available in this prototype">Apply to Current Session</Button>
      </StickyActionBar>

      {menu && menuProfile && (
        <PopupMenu x={menu.x} y={menu.y} title={menuProfile.name} onClose={() => setMenu(null)} items={[
          { label: "Edit", icon: SquarePen, onSelect: () => dispatch({ type: "switchProfile", id: menuProfile.id }) },
          { label: "Duplicate", icon: Copy, onSelect: () => ui.open({ kind: "duplicate", id: menuProfile.id }) },
          { label: "Set as Default", icon: Star, onSelect: () => dispatch({ type: "setActive", id: menuProfile.id }), disabled: menuProfile.id === activeId },
          { label: "Export JSON", icon: Upload, onSelect: () => ui.open({ kind: "export", id: menuProfile.id === selId ? undefined : menuProfile.id }) },
          { label: "Delete", icon: Trash2, onSelect: () => ui.open({ kind: "delete", id: menuProfile.id }), disabled: !!delReason(menuProfile), danger: true },
        ]} />
      )}
    </>
  );
}

function VRow({ ok, text, info }: { ok: boolean; text: string; info?: boolean }) {
  const Icon: LucideIcon = info ? Info : ok ? CircleCheck : CircleX;
  return <li><Icon className={info ? "km-muted" : ok ? "km-ok" : "km-err"} aria-hidden="true" />{text}</li>;
}
