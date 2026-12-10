/* The wizard's frame (DS1): header (title, step count, emergency stop, Close), the nine steps with their Required /
   Recommended markers and states, the step's content, and Back / Next / Finish. Desktop: a step rail on the left;
   Compact (narrower than 1100 px, a window next to the game): a step strip above the content. */
import { useEffect, useRef, useState, type ComponentType } from "react";
import { ArrowLeft, ArrowRight, Check, CircleCheck, Flag, RotateCcw, TriangleAlert, X } from "lucide-react";
import { Button, IconButton } from "@/components/ui/button";
import { AlertBanner } from "@/components/ui/feedback";
import { tip } from "@/components/ui/ds-context";
import { EstopBar, F12_TEXT, useCtl } from "@/components/controls";
import { act, confirmLocal, prompts, send } from "@/bridge/client";
import { BarsStep, FeetStep, HeadStep, NameStep } from "./character";
import { STATE_TEXT, STEP_IDS, STEP_TITLES, finishBlocked, indexOf, itemsOf, nextBlocked, reachable, type Nav, type NavAction,
  type ObState, type Step, type StepId } from "./model";
import { Busy } from "./parts";
import { calibStore, dirty, settled, useCalib } from "./session";
import { ConnectionStep, FinalStep, KeysStep, MapStep, WelcomeStep, leaveKeys } from "./steps";

type Body = ComponentType<{ s: ObState | null; compact: boolean; go: (step: StepId) => void }>;
export const BODIES: Record<StepId, Body> = {
  welcome: WelcomeStep, connection: ConnectionStep, map: MapStep, appearance: HeadStep, feet: FeetStep, name: NameStep,
  bars: BarsStep, keys: KeysStep, final: FinalStep,
};

const stepOf = (s: ObState | null, id: StepId): Step | null => s?.steps.find((x) => x.id === id) ?? null;

function Marker({ level }: { level: Step["level"] | undefined }) {
  if (level === "required") return <span className="ob-level" data-level="required">Required</span>;
  if (level === "recommended") return <span className="ob-level" data-level="recommended">Recommended</span>;
  return null;
}

function StepIcon({ st, n, current }: { st: Step | null; n: number; current: boolean }) {
  if (!current && st?.state === "done") return <span className="ob-step__icon" data-state="done"><Check aria-hidden="true" /></span>;
  if (!current && st?.state === "failing") return <span className="ob-step__icon" data-state="failing"><TriangleAlert aria-hidden="true" /></span>;
  return <span className="ob-step__icon" data-state={current ? "current" : st?.state ?? "todo"}>{n}</span>;
}

/** One entry of the step list (rail or strip). */
function StepButton({ id, s, current, compact, onGo }: { id: StepId; s: ObState | null; current: boolean; compact: boolean; onGo: (id: StepId) => void }) {
  const st = stepOf(s, id);
  const r = reachable(s, id);
  const state = st ? STATE_TEXT[st.state] : "";
  const name = `${indexOf(id) + 1}. ${STEP_TITLES[id]}`;
  return (
    <li className="ob-step" data-current={current ? "true" : undefined} data-state={st?.state}>
      <button type="button" className="ob-step__btn" aria-current={current ? "step" : undefined} aria-disabled={r.ok ? undefined : "true"}
        aria-label={compact ? `${name}${st?.level === "recommended" ? " (recommended)" : ""} - ${state}` : undefined}
        {...tip(r.ok ? (compact ? name : null) : r.why)} onClick={() => { if (r.ok) onGo(id); }}>
        <StepIcon st={st} n={indexOf(id) + 1} current={current} />
        {!compact && <span className="ob-step__text">
          <span className="ob-step__title">{STEP_TITLES[id]}</span>
          <span className="ob-step__meta"><Marker level={st?.level} /><span className="ob-step__state">{state}</span></span>
        </span>}
      </button>
    </li>
  );
}

export function Wizard({ nav, onNav, s, error, compact }: { nav: Nav; onNav: (a: NavAction) => void; s: ObState | null; error: string | null; compact: boolean }) {
  const root = useRef<HTMLDivElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const content = useRef<HTMLElement>(null);
  const ctl = useCtl();
  const c = useCalib();
  const [moving, setMoving] = useState(false);
  const step = nav.step;
  const st = stepOf(s, step);
  const Body = BODIES[step];
  const n = indexOf(step) + 1;

  useEffect(() => {                                       // focus stays in the wizard (unless a prompt is open)
    root.current?.focus();
    const keep = (ev: FocusEvent) => {
      const r = root.current, main = document.getElementById("app-main");
      if (!r || prompts.all().length || !(ev.target instanceof Node) || !main?.contains(ev.target)) return;
      r.focus();
    };
    document.addEventListener("focusin", keep);
    return () => document.removeEventListener("focusin", keep);
  }, []);
  useEffect(() => {                                       // a new step starts at its top (owner S2 UX item 1)
    if (content.current) content.current.scrollTop = 0;
    heading.current?.focus();
  }, [step]);

  /** Leave the step's calibration session: Next saves its changes (calib.save closes it); anything else asks before
      changes that are not saved are discarded. false = stay. */
  const leave = async (kind: "next" | "away"): Promise<boolean> => {
    if (step === "keys" && !(await leaveKeys())) return false;    // unsaved keys: asked once (Keyboard Mapping, P7)
    const cs = calibStore.get();
    if (!cs.open) return true;
    if (dirty(cs)) {
      if (kind === "next") {
        const seq = cs.seq;
        const r = await act("Save", "calib.save");
        if (!r.ok) return false;
        const after = await settled(seq, 30000);
        return !!after && !after.open;                  // still open = not saved (the step shows the flow's message)
      }
      const ok = await confirmLocal({ title: "Discard the changes of this step?", destructive: true, confirm: "Discard changes", cancel: "Keep editing",
        text: "You changed this step but did not save it. Discard the changes? (Next saves them.)" });
      if (!ok) return false;
    }
    await send("calib.close");
    return true;
  };
  const guarded = async (kind: "next" | "away", then: () => void | Promise<void>) => {
    if (moving) return;
    setMoving(true);
    try { if (await leave(kind)) await then(); } finally { setMoving(false); }
  };
  const go = (id: StepId) => { if (id !== step) void guarded("away", () => onNav({ type: "go", step: id })); };
  const next = () => void guarded("next", async () => {
    if (step !== "final") await act("Setup progress", "onboarding.progress", { step, done: true });
    onNav({ type: "next" });
  });
  const back = () => void guarded("away", () => onNav({ type: "back" }));
  const close = () => void guarded("away", () => onNav({ type: "close" }));
  const finish = () => void guarded("next", async () => { await act("Finish setup", "onboarding.complete"); });

  const busy = moving || !!(c.open && c.busy);
  const blockedNext = nextBlocked(s, step);
  const blockedFinish = finishBlocked(s);
  const complete = !!s?.completed && !!s?.canFinish;
  const nameOpen = step === "name" && itemsOf(s, "name").some((i) => i.status !== "ready");
  const nextLabel = step === "welcome" ? "Start setup" : c.open && dirty(c) ? "Save and continue" : nameOpen ? "Skip for now" : "Next";
  const redo = !!s?.redo.includes(step);

  return (
    <div ref={root} tabIndex={-1} role="dialog" aria-modal="true" aria-labelledby="ob-title" className="ob-shell" data-layout={compact ? "compact" : "desktop"}>
      {/* data-estop-zone (R-6, W1): a popover of a step (Keyboard Mapping's item picker in the Keys step) never covers the
          header, so its Emergency stop and F12 notice stay visible and clickable - the app header's rule */}
      <header className="ob-header" data-estop-zone="">
        <div className="ob-header__text">
          <h1 id="ob-title" className="ob-header__title">Setup</h1>
          <span className="ob-header__sub">Step {n} of {STEP_IDS.length}: {STEP_TITLES[step]}</span>
        </div>
        <div className="ob-header__actions">
          {ctl ? <EstopBar latched={ctl.latched} /> : <span className="ob-meta">{F12_TEXT}</span>}
          <IconButton icon={X} label="Close the setup" variant="ghost" size="sm" disabled={moving} onClick={close} />
        </div>
      </header>

      {compact && (
        <nav className="ob-strip" aria-label="Setup steps">
          <ol className="ob-strip__list">{STEP_IDS.map((id) => <StepButton key={id} id={id} s={s} current={id === step} compact onGo={go} />)}</ol>
        </nav>
      )}

      <div className="ob-body">
        {!compact && (
          <nav className="ob-rail" aria-label="Setup steps">
            <ol className="ob-rail__list">{STEP_IDS.map((id) => <StepButton key={id} id={id} s={s} current={id === step} compact={false} onGo={go} />)}</ol>
          </nav>
        )}
        <section ref={content} className="ob-content" aria-labelledby="ob-step-title">
          <div className="ob-content__inner">
            <div className="ob-step-head">
              <h2 id="ob-step-title" ref={heading} tabIndex={-1} className="ob-step-head__title">{STEP_TITLES[step]}</h2>
              <Marker level={st?.level} />
              {st && st.id !== "welcome" && <span className="ob-step-head__state" data-state={st.state}>{STATE_TEXT[st.state]}</span>}
            </div>
            {nav.note && <AlertBanner tone="info" role="status" className="ob-note">{nav.note}</AlertBanner>}
            {redo && <AlertBanner tone="warning" icon={TriangleAlert} role="status" className="ob-note">Your head box changed, so this step must be done again.</AlertBanner>}
            {(error || s?.error) && (
              <AlertBanner tone="warning" icon={TriangleAlert} role="alert" className="ob-note">
                <div className="ob-row"><span>{s?.error ?? error}</span>
                  <Button size="sm" variant="secondary" icon={RotateCcw} onClick={() => void send("onboarding.state")}>Retry</Button></div>
              </AlertBanner>
            )}
            {!s && !error ? <Busy text="Loading the setup..." /> : <Body key={step} s={s} compact={compact} go={go} />}
          </div>
        </section>
      </div>

      <footer className="ob-footer">
        <Button variant="secondary" icon={ArrowLeft} disabled={busy || step === "welcome"} onClick={back}>Back</Button>
        <span className="ob-footer__note" role="status">
          {moving ? <Busy text="Saving..." /> : step === "final" ? (complete ? <><CircleCheck aria-hidden="true" />Setup complete</> : blockedFinish) : blockedNext ?? ""}
        </span>
        {step === "final"
          ? (complete
            ? <Button variant="primary" icon={Check} onClick={close}>Close</Button>
            : <Button variant="success" icon={Flag} disabled={busy || !!blockedFinish} tip={blockedFinish} onClick={finish}>Finish</Button>)
          : <Button variant="primary" icon={ArrowRight} disabled={busy || !!blockedNext} tip={blockedNext} onClick={next}>{nextLabel}</Button>}
      </footer>
    </div>
  );
}
