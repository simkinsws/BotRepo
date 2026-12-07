/* Tab 2, Actions & Bindings (spec 8; references 03 and 04): the list alternative to the keyboard, on the same draft.
   Search and filters are local view state. Conflicts are computed; "Validate Bindings" checks the draft locally and
   never tests anything in the game. */
import { memo, useState } from "react";
import {
  ChevronUp, Download, Eraser, Info, Lock, RotateCcw, Save, ShieldCheck, TriangleAlert, type LucideIcon,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button, IconButton } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { tip } from "@/components/ui/ds-context";
import { AlertBanner, StickyActionBar } from "@/components/ui/feedback";
import { SearchInput } from "@/components/ui/input";
import type { KeyboardBindingDraft, KeyboardCategory } from "../keyboardMapping.types";
import { ACTION_BY_ID, CATEGORIES, CATEGORY_BY_ID } from "../state/actionCatalog";
import { RESERVED_KEYS, displayKey } from "../state/keyboardLayout";
import { useKM } from "../state/keyboardMappingStore";
import { byCategory, matchesSearch } from "../state/keyboardMappingSelectors";
import { conflictKeys, usersOf } from "../state/keyboardMappingValidation";
import { useUi } from "../ui";
import { BindingSummary } from "../components/BindingSummary";
import { HotbarPreview } from "../components/HotbarPreview";
import { ActionIcon, CATEGORY_ICON } from "../components/icons";
import { KeyPill } from "../components/primitives";

type Status = "all" | "assigned" | "unassigned" | "conflicts";

const AbRow = memo(function AbRow({ b, description, conflictText, selected, readOnly, onRebind, onClear, onSelect }: {
  b: KeyboardBindingDraft; description: string; conflictText: string | null; selected: boolean; readOnly: boolean;
  onRebind: (id: string) => void; onClear: (id: string) => void; onSelect: (id: string) => void;
}) {
  return (
    <li className="km-ab-row" data-cat={b.category} data-selected={selected || undefined} data-conflict={!!conflictText || undefined}
      onClick={() => onSelect(b.actionId)}>
      <span className="km-ab-row__icon"><ActionIcon iconId={b.iconId} /></span>
      <span className="km-ab-row__name" {...tip(b.label)}>{b.label}</span>
      {conflictText
        ? <span className="km-ab-row__desc km-ab-row__desc--conflict" role="note"><TriangleAlert aria-hidden="true" />{conflictText}</span>
        : <span className="km-ab-row__desc">{description}</span>}
      <span className="km-ab-row__key"><KeyPill text={b.displayKey} cat={b.category} conflict={!!conflictText} /></span>
      <span className="km-ab-row__actions" onClick={(e) => e.stopPropagation()}>
        <Button size="sm" icon={RotateCcw} disabled={readOnly} tip={readOnly ? "This profile is read-only." : `Change the key for ${b.label}`}
          onClick={() => onRebind(b.actionId)}>Rebind</Button>
        <Button size="sm" icon={Eraser} disabled={readOnly || !b.keyCode} tip={readOnly ? "This profile is read-only." : !b.keyCode ? "Nothing to clear." : `Clear ${b.label}`}
          onClick={() => onClear(b.actionId)}>Clear</Button>
      </span>
    </li>
  );
});

export function ActionsBindingsTab() {
  const { state, dispatch, d } = useKM();
  const ui = useUi();
  const [q, setQ] = useState("");
  const [cat, setCat] = useState<KeyboardCategory | "all">("all");
  const [status, setStatus] = useState<Status>("all");
  const [closed, setClosed] = useState<Set<KeyboardCategory>>(new Set());
  const shared = conflictKeys(d.draft.bindings);
  const conflicts = d.validation.conflicts;
  const rebind = (actionId: string) => ui.open({ kind: "rebind", actionId });
  const clear = (actionId: string) => dispatch({ type: "assign", actionId, keyCode: null });
  const select = (actionId: string) => dispatch({ type: "selectAction", actionId });
  const keep = (b: KeyboardBindingDraft) => matchesSearch(b, q) && (cat === "all" || b.category === cat) &&
    (status === "all" || (status === "assigned" ? !!b.keyCode : status === "unassigned" ? !b.keyCode : !!b.keyCode && shared.has(b.keyCode)));
  const groups = byCategory(d.draft.bindings).map((g) => ({ ...g, shown: g.bindings.filter(keep) })).filter((g) => g.shown.length);

  const validate = () => {
    const v = d.validation;
    if (v.valid) dispatch({ type: "toast", kind: "success", text: "Bindings are valid: no conflicts and every required action is assigned (local check only)." });
    else {
      const parts = [v.conflicts.length && `${v.conflicts.length} conflict${v.conflicts.length > 1 ? "s" : ""}`,
        v.missingRequired.length && `${v.missingRequired.length} required action${v.missingRequired.length > 1 ? "s" : ""} unassigned`,
        v.nameError && "the profile name is invalid"].filter(Boolean);
      dispatch({ type: "toast", kind: "warning", text: `Validation found ${parts.join(", ")}.` });
    }
  };
  const chip = (active: boolean, label: string, onClick: () => void, Icon?: LucideIcon, c?: string) => (
    <button key={label} type="button" className="km-chip" aria-pressed={active} onClick={onClick} data-cat={c}>
      {Icon && <Icon aria-hidden="true" />}{label}
    </button>
  );

  return (
    <div className="km-ab-grid">
      <div className="km-stack">
        <Card as="section" aria-label="Search and filters">
          <div className="km-ab-filters">
            <SearchInput placeholder="Search action or key..." value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search action or key" />
            <div className="km-ab-filters__group" role="group" aria-label="Category filter">
              {chip(cat === "all", "All", () => setCat("all"))}
              {CATEGORIES.map((c) => chip(cat === c.id, c.title, () => setCat(c.id), CATEGORY_ICON[c.id], c.id))}
            </div>
          </div>
          <div className="km-ab-filters" style={{ marginTop: 8 }}>
            <span className="km-small" style={{ marginRight: 4 }}>Status</span>
            <div className="km-ab-filters__group" role="group" aria-label="Status filter">
              {chip(status === "all", "All", () => setStatus("all"))}
              {chip(status === "assigned", "Assigned", () => setStatus("assigned"))}
              {chip(status === "unassigned", "Unassigned", () => setStatus("unassigned"))}
              {chip(status === "conflicts", `Conflicts${conflicts.length ? ` (${conflicts.length})` : ""}`, () => setStatus("conflicts"))}
            </div>
          </div>
          {conflicts.length > 0 && (
            <AlertBanner icon={TriangleAlert} role="alert" style={{ marginTop: 10 }}>
              <span><strong>{conflicts.length} binding conflict{conflicts.length > 1 ? "s" : ""} detected.</strong>{" "}
                {conflicts.map((c) => `${displayKey(c.keyCode)}: ${c.actionIds.map((id) => d.draft.bindings.find((b) => b.actionId === id)?.label).join(" and ")}`).join("; ")}.
                {" "}Edit or clear one of them; saving stays blocked until then.</span>
            </AlertBanner>
          )}
        </Card>

        {groups.length === 0 && <Card as="section"><p className="km-ab-empty">No action matches the search and filters.</p></Card>}
        {groups.map(({ id, bindings, shown }) => {
          const c = CATEGORY_BY_ID.get(id)!;
          const Icon = CATEGORY_ICON[id];
          const open = !closed.has(id);
          return (
            <section key={id} className="km-ab-cat" data-cat={id} data-open={open} aria-labelledby={`km-ab-${id}`}>
              <div className="km-ab-cat__side">
                <div className="km-ab-cat__title"><Icon aria-hidden="true" /><h3 id={`km-ab-${id}`}>{c.title}</h3></div>
                <p className="km-ab-cat__desc">{c.description}</p>
                <div className="km-ab-cat__foot">
                  <Badge tone="neutral">{bindings.length} actions</Badge>
                  <IconButton variant="ghost" size="sm" icon={ChevronUp} className="km-ab-cat__toggle" aria-expanded={open}
                    label={open ? `Collapse ${c.title}` : `Expand ${c.title}`}
                    onClick={() => setClosed((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; })} />
                </div>
              </div>
              <ul className="km-ab-cat__rows">
                {shown.map((b) => {
                  const others = b.keyCode && shared.has(b.keyCode) ? usersOf(d.draft.bindings, b.keyCode, b.actionId) : [];
                  const def = CATEGORY_BY_ID.get(b.category);
                  return (
                    <AbRow key={b.actionId} b={b} selected={state.selectedActionId === b.actionId} readOnly={d.readOnly}
                      description={actionDescription(b.actionId) ?? def?.description ?? ""}
                      conflictText={others.length ? `Conflict: also assigned to “${others.map((x) => x.label).join("”, “")}” (${others.map((x) => CATEGORY_BY_ID.get(x.category)?.title).join(", ")})` : null}
                      onRebind={rebind} onClear={clear} onSelect={select} />
                  );
                })}
                {id === "app-control" && (status === "all") && matchesReserved(q) && (
                  <li className="km-ab-row km-row--reserved km-ab-row--reserved" data-safety="true" {...tip(RESERVED_KEYS.F12)}>
                    <span className="km-ab-row__icon"><Lock aria-hidden="true" /></span>
                    <span className="km-ab-row__name">Emergency Stop</span>
                    <span className="km-ab-row__desc">Reserved by the application; never assignable.</span>
                    <span className="km-ab-row__key"><KeyPill text="F12" reserved /></span>
                    <span className="km-ab-row__actions"><Badge tone="neutral" icon={Lock}>Reserved</Badge></span>
                  </li>
                )}
              </ul>
            </section>
          );
        })}

        <StickyActionBar fill>
          <Button variant="primary" size="lg" icon={Save} disabled={!d.save.ok} tip={d.save.ok ? "Save the draft (prototype state only)" : d.save.reason}
            onClick={() => dispatch({ type: "save" })}>Save Changes</Button>
          <Button size="lg" icon={RotateCcw} disabled={d.readOnly} tip={d.readOnly ? "This profile is read-only." : null}
            onClick={() => dispatch({ type: "resetToDefault" })}>Reset to Default</Button>
          <Button size="lg" icon={Download} onClick={() => ui.open({ kind: "export" })}>Export Profile</Button>
          <Button variant="info" size="lg" icon={ShieldCheck} onClick={validate} tip="Checks the draft locally; nothing is sent to the game.">Validate Bindings</Button>
        </StickyActionBar>
      </div>

      <div className="km-stack km-ab-side">
        <BindingSummary />
        <Card as="section" aria-labelledby="km-ab-hotbar">
          <CardHeader icon={Info} iconTone="info" id="km-ab-hotbar" title="Hotbar Preview" actions={<span className="km-meta">Keys 1–0</span>} />
          <HotbarPreview bindings={d.draft.bindings} size="fit" />
        </Card>
        <Card as="section" aria-labelledby="km-ab-notes">
          <CardHeader icon={Info} iconTone="secondary" id="km-ab-notes" title="Configuration Notes" />
          <ul className="km-notes">
            <li>A key bound to two actions is a conflict; saving stays blocked until it is resolved.</li>
            <li>F12 is reserved for the emergency stop and can never be assigned.</li>
            <li>Validate Bindings checks this draft locally. Nothing is sent to the game.</li>
            <li>Saving changes only this prototype's mock state.</li>
          </ul>
        </Card>
      </div>
    </div>
  );
}

const actionDescription = (id: string): string | undefined => ACTION_BY_ID.get(id)?.description;
const matchesReserved = (q: string): boolean => {
  const s = q.trim().toLocaleLowerCase();
  return !s || ["emergency stop", "f12", "reserved", "app controls"].some((t) => t.includes(s));
};
