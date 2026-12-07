/* The Monster Wizard (the developer window's MonsterWizard as a screen), five plain steps: box ONE monster and name it;
   record ~45 s while YOU fight (the bot presses no key); the app analyses; you check its suggestion; the result is
   saved only when its checks pass. The app (msbot.monster_flow) does all of it; this only shows its state. */
import { useEffect, useRef, useState } from "react";
import { ArrowLeft, ArrowRight, Camera, Circle, RotateCcw, Save, Square, ThumbsDown, ThumbsUp } from "lucide-react";
import { Button } from "@/components/ui/button";
import { send } from "@/bridge/client";
import { cn } from "@/lib/utils";
import { FrameView } from "./FrameView";
import { Rich } from "./Rich";
import { MessageBox, Panel, Progress, run } from "./shared";
import { WIZARD_TITLES, type Rect, type WizardState } from "./model";

const say = (label: string, name: string, args?: Record<string, unknown>) => run("monster", label, name, args);
const NAME_DELAY_MS = 300;

function Shot({ src, alt }: { src: string | null | undefined; alt: string }) {
  return src ? <div className="flex justify-center rounded-lg bg-background p-1">
    <img src={src} alt={alt} className="h-auto max-w-full" /></div> : null;
}

function Steps({ step }: { step: number }) {
  const names = ["Choose", "Record", "Analyse", "Check", "Result"];
  return (
    <ol className="flex flex-wrap items-center gap-1.5 text-[12px]">
      {names.map((n, i) => (
        <li key={n} aria-current={i === step ? "step" : undefined}
          className={cn("rounded-full border px-2.5 py-0.5", i === step ? "border-primary/60 bg-primary/12 text-foreground"
            : i < step ? "border-border text-muted" : "border-border text-faint")}>{i + 1}. {n}</li>))}
    </ol>
  );
}

/* Step 1: the name typed here is sent to the app shortly after typing stops (and before Next). */
function Choose({ s, busy }: { s: WizardState; busy: boolean }) {
  const [name, setName] = useState(s.name ?? "");
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const sent = useRef(s.name ?? "");
  useEffect(() => () => { if (timer.current) clearTimeout(timer.current); }, []);
  const flush = async () => {
    if (timer.current) { clearTimeout(timer.current); timer.current = null; }
    if (name === sent.current) return true;
    const r = await say("Monster name", "name", { name });
    if (r.ok) sent.current = name;
    return r.ok;
  };
  const type = (v: string) => {
    setName(v);
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => {
      timer.current = null;
      void send("monster.name", { name: v }).then((r) => { if (r.ok) sent.current = v; });
    }, NAME_DELAY_MS);
  };
  const onBox = async (r: Rect) => (await say("Monster box", "box", { x1: r[0], y1: r[1], x2: r[2], y2: r[3] })).ok;
  return <>
    <div className="text-[13px] text-foreground/90">Stand next to the monsters you want to farm. Press <b>Take picture</b>, then drag a box
      around <b>one whole monster</b> standing close to your character, and type its name.</div>
    <FrameView frame={s.frame} selection={s.box} onRect={onBox} disabled={busy || !s.frame} className="min-h-[240px] flex-1" />
    <div className="flex flex-wrap items-center gap-2">
      <Button size="sm" disabled={busy} onClick={() => void say("Take picture", "picture")}><Camera />Take picture</Button>
      <label className="flex items-center gap-2 text-[13px] text-muted">Monster name:
        <input value={name} maxLength={s.name_max ?? 40} placeholder="e.g. slime" disabled={busy} spellCheck={false} autoComplete="off"
          onChange={(e) => type(e.target.value)} onBlur={() => void flush()}
          className="h-8 w-56 rounded-md border border-border bg-card-2 px-2 text-[13px] text-foreground outline-none focus:border-primary/60" />
      </label>
      <Button size="sm" variant="primary" className="ml-auto" disabled={busy || !s.box || !name.trim()}
        onClick={async () => { if (await flush()) void say("Next", "next"); }}>Next<ArrowRight /></Button>
    </div>
    <div className="text-[12.5px] text-muted">{s.sel_info}</div>
  </>;
}

export function MonsterWizardScreen({ s }: { s: WizardState }) {
  const busy = !!s.busy;
  const step = s.step ?? 0;
  const recS = s.record_s ?? 45;
  return (
    <Panel title="Monster Wizard - teach the bot a monster" busy={busy} onClose={() => void say("Close", "close")}
      closeLabel="Close the wizard without saving">
      <div className="mx-auto flex min-h-0 w-full max-w-[1100px] flex-1 flex-col gap-3 overflow-y-auto p-3">
        <Steps step={step} />
        <h2 className="text-[16px] font-bold">{step === 3 && s.review ? s.review.title : WIZARD_TITLES[step] ?? ""}</h2>

        {step === 0 && <Choose s={s} busy={busy} />}

        {step === 1 && <>
          <div className="text-[13px] text-foreground/90">Press <b>Start recording</b>, then fight <b>only this kind of monster</b> yourself
            for about {recS} seconds. Hit <b>many different</b> monsters, including fresh ones, close to your character. The bot does
            not press any keys now.</div>
          <Progress value={s.rec_value ?? 0} max={recS} label="Recording" />
          <div className="text-[13px] text-muted">{s.rec_info}</div>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" disabled={busy || !!s.recording} onClick={() => void say("Back", "back")}><ArrowLeft />Back</Button>
            <Button size="sm" variant="primary" disabled={busy || !!s.recording} onClick={() => void say("Start recording", "record")}>
              <Circle className="fill-current" />Start recording</Button>
            <Button size="sm" disabled={busy || !s.recording} onClick={() => void say("Stop and analyse", "stop")}><Square />Stop and analyse</Button>
          </div>
        </>}

        {step === 2 && <>
          <Progress value={s.an_value ?? 0} max={100} label="Analysis" />
          <div className="text-[13px] text-muted">{s.an_info}</div>
        </>}

        {step === 3 && s.review && <>
          <div className="text-[13px] text-foreground/90"><Rich text={s.review.text} /></div>
          <Shot src={s.review.image} alt="Suggested monster boxes" />
          <div className="text-[13px] text-foreground/90"><Rich text={s.review.question} /></div>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="primary" disabled={busy} onClick={() => void say("Yes", "approve")}><ThumbsUp />{s.review.yes}</Button>
            <Button size="sm" disabled={busy} onClick={() => void say("No", "reject")}><ThumbsDown />{s.review.no}</Button>
          </div>
        </>}

        {step === 4 && <>
          <div className="text-[13px] text-foreground/90"><Rich text={s.result?.text} /></div>
          <Shot src={s.result?.image} alt="The result on the check pictures" />
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="success" disabled={busy || !s.result?.ok} onClick={() => void say("Save this monster", "save")}><Save />Save this monster</Button>
            <Button size="sm" disabled={busy} onClick={() => void say("Record again", "restart")}><RotateCcw />Record again</Button>
            <Button size="sm" disabled={busy} onClick={() => void say("Close", "close")}>Close</Button>
          </div>
        </>}

        <MessageBox msg={s.message} />
      </div>
    </Panel>
  );
}
