/* PREVIEW ONLY: the Calibration Wizard's "Keys" step (spec revision 3, 7.2) as a frame around the SAME editor as the
   page (KeyboardMappingEditor, variant "wizard"), in the wizard's narrow content column, with its own action bar. The
   production wizard (src/screens/onboarding) is not changed or imported: the step rail, the heading and Back / Next are
   drawn here after its layout. Next asks once when the keys are not saved (the decided default). */
import { useState } from "react";
import { ArrowLeft, ArrowRight, Check } from "lucide-react";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/dialog";
import { KeyboardMappingEditor } from "../KeyboardMappingPage";
import { describeChange } from "../state/characterKeys";
import { useKeys } from "../state/keysPageStore";

/* the wizard's steps (onboarding/model.ts STEP_TITLES, copied: the preview does not load production screens) */
const STEPS = ["Welcome", "Game connection", "Map", "Character head", "Character feet", "Name tag", "HP and MP bars", "Keys", "Final check"];
const KEYS_STEP = 7;

export function WizardKeysPreview({ confirmNext }: { confirmNext: boolean }) {
  const { state, d, dispatch } = useKeys();
  const [asking, setAsking] = useState(confirmNext);
  const next = () => {
    if (d.dirty) setAsking(true);
    else dispatch({ type: "toast", kind: "info", text: "Preview: the next wizard step is not part of this preview." });
  };
  return (
    <div className="kmp-wizard">
      <header className="kmp-wizard__head">
        <div>
          <h1 className="kmp-wizard__title">Setup</h1>
          <span className="kmp-wizard__sub">Step {KEYS_STEP + 1} of {STEPS.length}: Keys</span>
        </div>
        <span className="kmp-wizard__meta">F12 stops the bot at any time</span>
      </header>
      <div className="kmp-wizard__body">
        <nav className="kmp-wizard__rail" aria-label="Setup steps">
          <ol>
            {STEPS.map((s, i) => (
              <li key={s} className="kmp-wizard__step" data-state={i < KEYS_STEP ? "done" : i === KEYS_STEP ? "current" : "todo"}
                aria-current={i === KEYS_STEP ? "step" : undefined}>
                <span className="kmp-wizard__n">{i < KEYS_STEP ? <Check aria-hidden="true" /> : i + 1}</span>{s}
              </li>
            ))}
          </ol>
        </nav>
        <section className="kmp-wizard__content" aria-labelledby="kmp-wizard-step">
          <div className="kmp-wizard__inner">
            <h2 id="kmp-wizard-step" className="kmp-wizard__step-title">Keys</h2>
            <KeyboardMappingEditor variant="wizard" tooltips={false} />
            <div className="kmp-wizard__nav">
              <Button icon={ArrowLeft} onClick={() => dispatch({ type: "toast", kind: "info", text: "Preview: the previous wizard step is not part of this preview." })}>Back</Button>
              <Button variant="primary" onClick={next}>Next<ArrowRight aria-hidden="true" /></Button>
            </div>
          </div>
        </section>
      </div>
      {asking && (
        <ConfirmDialog title="Your keys are not saved" confirmLabel="Continue without saving" cancelLabel="Stay and save"
          onCancel={() => setAsking(false)} onConfirm={() => setAsking(false)}
          description={`${d.changes.length} unsaved: ${d.changes.map((c) => describeChange(c, state.received.catalog)).join("; ")}. The bot keeps using your saved keys.`} />
      )}
    </div>
  );
}
