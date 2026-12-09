/* The ONE action bar (spec revision 3, 7.1): the state of the draft on the left in one short line (how many unsaved
   changes and where, or which problem blocks Save; the full wording is the status's tooltip and, for a problem, the
   card that shows it), then Discard / Reset to defaults / Save. Save is disabled with its reason; Reset changes the
   draft only. The status is a child element (not the bar's note), so it stays in short compact windows. */
import { CircleAlert, CircleCheck, Hourglass, Info, RotateCcw, Save, TriangleAlert, Undo2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { tip } from "@/components/ui/ds-context";
import { StickyActionBar } from "@/components/ui/feedback";
import { type Change, type KeyRoles, codeText, defaultDraft, describeChange, keyText, sameKeys } from "../state/characterKeys";
import { useKeys } from "../state/keysPageStore";

const defaultsText = (r: KeyRoles) => `Attack on ${keyText(r.attack_key)}, ${r.hp_potion_key
  ? `HP potion on ${keyText(r.hp_potion_key)} below ${r.hp_potion_pct} %` : "no HP potion key"}, no items. Changes only this page until you Save.`;

/** where a change is, in a word (the full "from → to" is the tooltip) */
const ROLE_WORD = { attack_key: "attack key", hp_potion_key: "HP potion key", hp_potion_pct: "HP potion level" } as const;
const where = (c: Change) => (c.kind === "role" ? ROLE_WORD[c.field] : codeText(c.code));
/** the blocking problem in a few words (its full text shows once, beside the role or key it concerns) */
const PROBLEM_WORD: Record<string, string> = {
  "role-conflict": "Attack and HP potion share one key", "attack-key": "This attack key cannot be used",
  "attack-label": "The attack key's label is not an attack", "hp-key": "This HP potion key cannot be used",
  "hp-level": "The HP potion level is out of range", reserved: "F12 has a label",
};

function Status() {
  const { state, d } = useKeys();
  const busy = state.save.phase === "saving" || state.save.phase === "checking";
  const errors = d.check.errors;
  let tone = "muted", Icon = Info, text: string, detail: string | null = null;
  if (!state.page.loaded) { Icon = Hourglass; text = "Loading…"; }
  else if (busy) { Icon = Hourglass; text = state.save.phase === "saving" ? "Saving..." : "Checking what is saved..."; }
  else if (errors.length) {
    tone = "danger"; Icon = CircleAlert;
    text = errors.length === 1 ? `${PROBLEM_WORD[errors[0].code] ?? "A key needs fixing"}: fix it to save.` : `${errors.length} problems: fix them to save.`;
    detail = errors.map((p) => p.text).join(" ");
  } else if (d.changes.length) {
    tone = "warning"; Icon = TriangleAlert;
    const n = d.changes.length, names = [...new Set(d.changes.map(where))];
    text = `${n} unsaved change${n === 1 ? "" : "s"}: ${names.slice(0, 4).join(", ")}${names.length > 4 ? ", …" : ""}`;
    detail = d.changes.map((c) => describeChange(c, state.received.catalog)).join("; ");
  } else if (!state.page.profile) { tone = "warning"; Icon = TriangleAlert; text = "No character profile yet: each map keeps its own keys."; }
  else if (state.saved.rev <= 0) { tone = "warning"; Icon = TriangleAlert; text = "Not saved for your character yet."; }
  else if (state.saved.items_unreadable) { tone = "warning"; Icon = TriangleAlert; text = "Save to write your labels anew."; }
  else if (state.saved.calibration_changed) { tone = "warning"; Icon = TriangleAlert; text = "Check the keys, then Save to confirm them."; }
  else { tone = "success"; Icon = CircleCheck; text = "No unsaved changes."; }
  return (
    <span className="km-status" data-tone={tone} role="status" {...tip(detail ?? (text.length > 60 ? text : null))}>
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
      <Button icon={Undo2} disabled={!!block || !d.edited} tip={block ?? (d.edited ? "Go back to your saved keys." : "No unsaved changes.")}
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
