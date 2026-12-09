/* The ONE action bar (spec revision 3, 7.1): the state of the draft on the left (the unsaved changes by name, the
   first error, "Saving..."), then Discard / Reset to defaults / Save. Save is disabled with its reason; Reset changes
   the draft only. The status is a child element (not the bar's note), so it stays in short compact windows. */
import { CircleAlert, CircleCheck, Hourglass, Info, RotateCcw, Save, TriangleAlert, Undo2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { tip } from "@/components/ui/ds-context";
import { StickyActionBar } from "@/components/ui/feedback";
import { type KeyRoles, defaultDraft, describeChange, keyText, sameKeys } from "../state/characterKeys";
import { useKeys } from "../state/keysPageStore";

const defaultsText = (r: KeyRoles) => `Attack on ${keyText(r.attack_key)}, ${r.hp_potion_key
  ? `HP potion on ${keyText(r.hp_potion_key)} below ${r.hp_potion_pct} %` : "no HP potion key"}, no items. Changes only this page until you Save.`;

function Status() {
  const { state, d } = useKeys();
  const busy = state.save.phase === "saving" || state.save.phase === "checking";
  let tone = "muted", Icon = Info, text: string;
  if (!state.page.loaded) { Icon = Hourglass; text = "Waiting for the bot's data..."; }
  else if (busy) { Icon = Hourglass; text = state.save.phase === "saving" ? "Saving..." : "Checking what is saved..."; }
  else if (d.check.errors.length) { tone = "danger"; Icon = CircleAlert; text = d.check.errors[0].text; }
  else if (d.changes.length) {
    tone = "warning"; Icon = TriangleAlert;
    text = `${d.changes.length} unsaved: ${d.changes.map((c) => describeChange(c, state.received.catalog)).join("; ")}`;
  } else if (state.saved.rev <= 0) { tone = "warning"; Icon = TriangleAlert; text = "Not saved for your character yet."; }
  else { tone = "success"; Icon = CircleCheck; text = "No unsaved changes."; }
  return (
    <span className="km-status" data-tone={tone} role="status" {...tip(text.length > 60 ? text : null)}>
      <Icon aria-hidden="true" /><span className="km-status__text">{text}</span>
    </span>
  );
}

export function KeysActionBar() {
  const { state, dispatch, d, save } = useKeys();
  const block = d.blocked;
  const isDefault = sameKeys(state.draft, defaultDraft(state.page.rules));
  const saving = state.save.phase === "saving" || state.save.phase === "checking";
  return (
    <StickyActionBar className="km-actionbar">
      <Status />
      <Button icon={Undo2} disabled={!!block || !d.dirty} tip={block ?? (d.dirty ? "Go back to your saved keys." : "No unsaved changes.")}
        onClick={() => dispatch({ type: "discard" })}>Discard</Button>
      <Button icon={RotateCcw} aria-label="Reset to defaults" disabled={!!block || isDefault}
        tip={block ?? (isDefault ? "The keys are the defaults already." : defaultsText(state.page.rules.defaults))}
        onClick={() => dispatch({ type: "reset" })}>
        <span className="km-long">Reset to defaults</span><span className="km-short" aria-hidden="true">Reset</span>
      </Button>
      <Button variant="primary" icon={Save} disabled={!d.canSave} tip={d.saveBlocked} onClick={save}>
        {saving ? "Saving…" : "Save"}
      </Button>
    </StickyActionBar>
  );
}
