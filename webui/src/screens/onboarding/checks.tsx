/* The checks of the character and bar steps (package W2 part 2b, the user-approved character-step design; DS1).

   - Refusal: the flow's refusal of a selection, prominently, with the incorrect example that matches it. Retry keeps
     the picture and clears the box.
   - FacingChecks: "Check facing left / right" = a new picture (calib.grab) and the engine's Test on it (calib.test).
     The page draws the head box, a vertical line at the head's centre, the feet mark and the name tag over the picture;
     a wrong facing or no character found is a clear failure with Retry (redo the head box).
   - TestCheck: the feet, name tag and bars checks (calib.test), with a verdict, the marks and the full text in details.
   - LiveCheck: once the head and feet are saved, the read-only live check (calib.live about 3 times a second while it
     shows and runs; calib.live_done records it in the app log). The bot sends no key; it blocks nothing.

   The views (RefusalView, FacingView, TestView, LiveView) take plain data only: the tests render them from mocked
   payloads. The containers do the commands. */
import { useEffect, useRef, useState } from "react";
import { CircleCheck, CircleX, FlaskConical, Flag, Pause, Play, RotateCcw, ScanFace } from "lucide-react";
import { Button } from "@/components/ui/button";
import { StatusBadge } from "@/components/ui/badge";
import { act, send, subscribe } from "@/bridge/client";
import type { CalibState, Msg } from "@/screens/calibration/model";
import {
  EXAMPLES, LINE_TEXT, LIVE_CHANNEL, LIVE_CMD, LIVE_DONE_CMD, LIVE_HOW, LIVE_OLD_MS, LIVE_POLL_MS, LIVE_TEXT,
  exampleSrc, facingVerdict, liveLines, liveState, overlayOf, partVerdicts, readLive, readResult, templateSizes,
  type Facing, type Live, type Overlay, type Part, type Sizes, type TestResult, type Verdict,
} from "./model";
import { CalibMessage } from "./parts";
import { calibDo, calibStore, shownFrame } from "./session";

// ------------------------------------------------------------------------------------------------ refusal
/** One incorrect example with a lead-in ("Like your selection:"). */
function ExampleFigure({ id, lead }: { id: string; lead: string }) {
  const e = EXAMPLES[id];
  if (!e) return null;
  return (
    <figure className="ob-refusal__example">
      <img src={exampleSrc(id)} alt={`Incorrect example: ${e.caption}`} className="ob-refusal__img" />
      <figcaption className="ob-refusal__caption"><CircleX aria-hidden="true" /><span><b>{lead}</b> {e.caption}</span></figcaption>
    </figure>
  );
}

/** A refused selection: the flow's text, the incorrect example that looks like it, Retry. */
export function Refusal({ msg, example, onRetry }: { msg: Msg; example: string | null; onRetry: () => void }) {
  return (
    <CalibMessage msg={msg}>
      <div className="ob-refusal">
        {example && <ExampleFigure id={example} lead="Like your selection:" />}
        <div className="ob-row">
          <Button size="sm" variant="secondary" icon={RotateCcw} onClick={onRetry}>Retry</Button>
          <span className="ob-meta">Retry keeps the picture and clears the box.</span>
        </div>
      </div>
    </CalibMessage>
  );
}

// ------------------------------------------------------------------------------------------------ shared
function VerdictLine({ v }: { v: Verdict }) {
  const I = v.ok ? CircleCheck : CircleX;
  return <p className="ob-verdict" data-ok={v.ok ? "true" : "false"}><I aria-hidden="true" /><span>{v.text}</span></p>;
}

function Details({ text, open }: { text: string | null | undefined; open?: boolean }) {
  if (!text) return null;
  return (
    <details className="ob-details" open={open}>
      <summary>What the bot found (details)</summary>
      <pre className="ob-check__text">{text}</pre>
    </details>
  );
}

interface Run { verdicts: Verdict[]; text: string | null; frame: number | null; facing?: Facing; found?: string | null }

/** One Test on the session's picture: the flow's refusal (an error message), or its result and text. */
async function runTest(label: string): Promise<{ msg: Msg | null; result: TestResult | null; sizes: Sizes; frame: number | null } | null> {
  const before = calibStore.get().message?.id;
  const t = await calibDo(label, "test");
  if (!t.state) return null;                                          // refused by the app: its toast says why
  const msg = t.state.message && t.state.message.id !== before ? t.state.message : null;
  return { msg, result: msg && !msg.error ? readResult(msg) : null, sizes: templateSizes(t.state.templates ?? calibStore.get().templates),
    frame: shownFrame(calibStore.get())?.id ?? null };
}

// ------------------------------------------------------------------------------------------------ both facings
const FACINGS: Facing[] = ["left", "right"];

export function FacingView({ runs, running, disabled, onCheck, onRedo }: {
  runs: Partial<Record<Facing, Run>>; running: Facing | null; disabled: boolean;
  onCheck: (f: Facing) => void; onRedo: () => void;
}) {
  const failed = FACINGS.some((f) => runs[f] && !runs[f]!.verdicts.every((v) => v.ok));
  const wrong = FACINGS.find((f) => runs[f]?.found && runs[f]!.found !== f) ?? null;
  return (
    <section className="ob-check ob-facing" aria-label="Check both facings">
      <h4 className="ob-check__title">Check both facings</h4>
      <p className="ob-muted">{LINE_TEXT}</p>
      <ul className="ob-facing__list">
        {FACINGS.map((f) => {
          const r = runs[f];
          const ok = r ? r.verdicts.every((v) => v.ok) : null;
          return (
            <li key={f} className="ob-facing__row">
              <div className="ob-row">
                <Button size="sm" variant="info" icon={ScanFace} disabled={disabled || running !== null}
                  tip={disabled ? "Use a box for both facings first." : null} onClick={() => onCheck(f)}>
                  {running === f ? "Checking..." : `Check facing ${f}`}</Button>
                <StatusBadge tone={ok === null ? "neutral" : ok ? "success" : "danger"} size="sm">
                  {ok === null ? "Not checked" : ok ? `Found facing ${f}` : "Failed"}</StatusBadge>
                {!r && <span className="ob-meta">Turn your character {f.toUpperCase()} in the game and stand still first.</span>}
              </div>
              {r && r.verdicts.map((v, i) => <VerdictLine key={i} v={v} />)}
            </li>
          );
        })}
      </ul>
      {wrong && <ExampleFigure id="head_bad_wrong_facing" lead="If you did turn, the boxes may be swapped:" />}
      {failed && (
        <div className="ob-row">
          <Button size="sm" variant="secondary" icon={RotateCcw} onClick={onRedo}>Retry</Button>
          <span className="ob-meta">Redo the head box: Retry keeps the picture and clears the box.</span>
        </div>
      )}
    </section>
  );
}

export function FacingChecks({ c, disabled, onOverlay, onRedo }: {
  c: CalibState; disabled: boolean; onOverlay: (o: Overlay | null) => void; onRedo: () => void;
}) {
  const [runs, setRuns] = useState<Partial<Record<Facing, Run>>>({});
  const [running, setRunning] = useState<Facing | null>(null);
  const check = async (f: Facing) => {
    setRunning(f); onOverlay(null);
    try {
      const before = calibStore.get().message?.id;
      const g = await calibDo(`Check facing ${f}`, "grab");
      if (!g.state) return;
      const gm = g.state.message;
      if (gm && gm.id !== before && gm.error) { setRuns((p) => ({ ...p, [f]: { verdicts: [{ ok: false, text: gm.text }], text: null, frame: null } })); return; }
      const t = await runTest(`Check facing ${f}`);
      if (!t) return;
      let v: Verdict;
      if (t.msg?.error) v = { ok: false, text: t.msg.text };
      else if (!t.result) v = { ok: false, text: "The check gave no result data: read the details." };
      else v = facingVerdict(t.result, f);
      setRuns((p) => ({ ...p, [f]: { verdicts: [v], text: t.msg?.text ?? null, frame: t.frame, facing: f, found: t.result?.player?.facing ?? null } }));
      onOverlay(overlayOf(t.result, t.sizes, v.ok, t.frame));
    } finally { setRunning(null); }
  };
  return (
    <div className="ob-stack">
      <FacingView runs={runs} running={running} disabled={disabled || !!c.busy} onCheck={(f) => void check(f)}
        onRedo={() => { setRuns({}); onOverlay(null); onRedo(); }} />
      {FACINGS.map((f) => runs[f]?.text ? <Details key={f} text={`Facing ${f}:\n${runs[f]!.text}`} /> : null)}
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ feet, name, bars
const CHECK_TITLE: Record<Part, string> = { feet: "Check the feet", name: "Check the name tag", bars: "Check the bars" };
const CHECK_HOW: Record<Part, string> = {
  feet: "The bot looks for your character on this picture and draws a short line at your feet.",
  name: "The bot looks for your character and your name tag on this picture.",
  bars: "The bot reads your HP and MP bars on this picture.",
};

export function TestView({ part, run, busy, disabled, onCheck }: { part: Part; run: Run | null; busy: boolean; disabled: boolean; onCheck: () => void }) {
  return (
    <section className="ob-check" aria-label={CHECK_TITLE[part]}>
      <h4 className="ob-check__title">{CHECK_TITLE[part]}</h4>
      <p className="ob-muted">{CHECK_HOW[part]}</p>
      <div><Button size="sm" variant="info" icon={FlaskConical} disabled={disabled || busy} onClick={onCheck}>{busy ? "Checking..." : "Check"}</Button></div>
      {run && run.verdicts.map((v, i) => <VerdictLine key={i} v={v} />)}
      {run && <Details text={run.text} open={!run.verdicts.length} />}
    </section>
  );
}

export function TestCheck({ c, part, disabled, onOverlay }: { c: CalibState; part: Part; disabled: boolean; onOverlay?: (o: Overlay | null) => void }) {
  const [run, setRun] = useState<Run | null>(null);
  const [busy, setBusy] = useState(false);
  const frame = shownFrame(c)?.id ?? null;
  const check = async () => {
    setBusy(true); onOverlay?.(null);
    try {
      const t = await runTest("Check");
      if (!t) return;
      const verdicts = t.msg?.error ? [{ ok: false, text: t.msg.text }] : t.result ? partVerdicts(part, t.result) : [];
      setRun({ verdicts, text: t.msg?.error ? null : t.msg?.text ?? null, frame: t.frame });
      if (part !== "bars") onOverlay?.(overlayOf(t.result, t.sizes, verdicts.every((v) => v.ok), t.frame));
    } finally { setBusy(false); }
  };
  return <TestView part={part} run={run && run.frame === frame ? run : null} busy={busy} disabled={disabled || !!c.busy} onCheck={() => void check()} />;
}

// ------------------------------------------------------------------------------------------------ live check
/** The last reading as a small drawing (not a picture): the head box, the centre line, the feet and the name tag. */
function LastReading({ l, sizes }: { l: Live; sizes: Sizes }) {
  const p = l.player;
  if (!p) return <p className="ob-meta">Last picture: your character was not found{l.status ? ` (${l.status.toLowerCase().replace(/_/g, " ")})` : ""}.</p>;
  const o = overlayOf({ status: l.status, player: p, name: l.name, hp: null, mp: null, frameSize: null }, sizes, true);
  if (!o?.head || !o.feet) return null;
  const x0 = p.x - 50, y0 = o.head[1] - 10;
  const y1 = Math.max(o.feet[1], o.name ? o.name[3] : o.feet[1]) + 10;
  const h = Math.max(40, y1 - y0);
  const r = (b: [number, number, number, number], cls: string) =>
    <rect x={b[0]} y={b[1]} width={b[2] - b[0]} height={b[3] - b[1]} className={cls} vectorEffect="non-scaling-stroke" />;
  return (
    <figure className="ob-live__reading">
      <svg viewBox={`${x0} ${y0} 100 ${h}`} className="ob-live__schematic" role="img"
        aria-label={`Last picture: facing ${p.facing}, feet at ${Math.round(p.feetY)}${l.name ? ", name tag found" : ", no name tag"}.`}>
        {r(o.head, "ob-mark ob-mark--found ob-mark--ok")}
        <line x1={p.x} y1={y0} x2={p.x} y2={y0 + h} className="ob-mark ob-mark--line ob-mark--ok" vectorEffect="non-scaling-stroke" />
        <line x1={p.x - 12} y1={p.feetY} x2={p.x + 12} y2={p.feetY} className="ob-mark ob-mark--feet ob-mark--ok" vectorEffect="non-scaling-stroke" />
        {o.name && r(o.name, "ob-mark ob-mark--found ob-mark--ok")}
      </svg>
      <figcaption className="ob-meta">Last picture, drawn (not a screenshot): facing {p.facing}; head box, centre line, feet{l.name ? " and name tag" : ""}.</figcaption>
    </figure>
  );
}

export function LiveView({ live, running, error, sizes, onPause, onResume, onReset, onDone }: {
  live: Live | null; running: boolean; error: string | null; sizes: Sizes;
  onPause: () => void; onResume: () => void; onReset: () => void; onDone: () => void;
}) {
  const st = liveState(live);
  const counts = live?.counts;
  return (
    <section className="ob-check ob-live" aria-label="Live check">
      <div className="ob-row">
        <h4 className="ob-check__title">Live check</h4>
        <StatusBadge tone={error ? "warning" : st.tone} size="sm">{error ? "Stopped" : running || live?.recorded ? st.text : "Paused"}</StatusBadge>
      </div>
      <p className="ob-fact">{LIVE_HOW}</p>
      {error && <p className="ob-verdict" data-ok="false"><CircleX aria-hidden="true" /><span>{error}</span></p>}
      {counts && (live?.current || live?.recorded) && <ul className="ob-live__counts">{liveLines(counts).map((t) => <li key={t}>{t}</li>)}</ul>}
      {live && live.connected && !live.recorded && live.ageMs !== null && live.ageMs > LIVE_OLD_MS &&
        <p className="ob-meta">The last picture is {(live.ageMs / 1000).toFixed(1)} s old.</p>}
      {live && live.current && !live.recorded && <LastReading l={live} sizes={sizes} />}
      <div className="ob-row">
        {running
          ? <Button size="sm" variant="secondary" icon={Pause} onClick={onPause}>Pause</Button>
          : <Button size="sm" variant="secondary" icon={Play} onClick={onResume}>{live?.recorded || error ? "Check again" : "Resume"}</Button>}
        <Button size="sm" variant="ghost" icon={RotateCcw} disabled={!running} onClick={onReset}>Start the count again</Button>
        <Button size="sm" variant="primary" icon={Flag} disabled={!counts?.frames || !!live?.recorded}
          tip={!counts?.frames ? "Nothing counted yet." : null} onClick={onDone}>Done</Button>
      </div>
      <p className="ob-meta">{LIVE_TEXT}</p>
    </section>
  );
}

/** Polls calib.live while it shows and runs (one request at a time); records the check (calib.live_done) on Done, or
    when the panel goes away with something counted and not recorded yet. */
export function LiveCheck() {
  const [live, setLive] = useState<Live | null>(null);
  const [running, setRunning] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const inflight = useRef(false);
  const reset = useRef(true);
  const last = useRef<Live | null>(null);
  const alive = useRef(true);

  useEffect(() => {
    alive.current = true;
    const un = subscribe(LIVE_CHANNEL, (p) => {
      const l = readLive(p);
      if (!l || !alive.current) return;
      last.current = l; setLive(l);
      if (l.recorded) setRunning(false);
    });
    return () => {
      alive.current = false; un();
      const l = last.current;
      if (l && !l.recorded && l.counts.frames > 0) void send(LIVE_DONE_CMD);   // at the end: one log line
    };
  }, []);

  useEffect(() => {
    if (!running) return;
    const tick = async () => {
      if (inflight.current) return;
      inflight.current = true;
      try {
        const r = await send(LIVE_CMD, reset.current ? { reset: true } : {});
        if (!alive.current) return;
        if (r.ok) { reset.current = false; setError(null); }
        else { setError(r.detail || "refused by the app"); setRunning(false); }
      } finally { inflight.current = false; }
    };
    void tick();
    const id = setInterval(() => void tick(), LIVE_POLL_MS);
    return () => clearInterval(id);
  }, [running]);

  const again = () => { reset.current = true; last.current = null; setLive(null); setError(null); setRunning(true); };
  return (
    <LiveView live={live} running={running} error={error} sizes={templateSizes(calibStore.get().templates)}
      onPause={() => setRunning(false)}
      onResume={() => (live?.recorded || error ? again() : setRunning(true))}
      onReset={() => { reset.current = true; }}
      onDone={() => void act("Record the live check", LIVE_DONE_CMD)} />
  );
}

