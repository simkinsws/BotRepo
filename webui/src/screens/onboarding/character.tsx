/* The wizard steps that work on a frozen game picture through the EXISTING calibration session (calib.*,
   msbot/ui/calibration_commands.py; the flow msbot/calibration_flow.py checks every selection): Character head,
   Character feet, Name tag, HP and MP bars, and the Map step's manual minimap / marker fallback.

   Each step opens its own session (calib.open grabs a new picture), sets its target, lets the user select, applies
   (the flow may refuse with a plain message), checks (calib.test) and saves (calib.save, which closes the session:
   gap 4, see session.ts). The checks (package W2 part 2b) sit in checks.tsx: a refusal with its matching incorrect
   example, "Check facing left / right" on the head step, the feet / name / bars checks and the live check. */
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Camera, Check, FlipHorizontal2, Pencil, Plug, RotateCcw, Save, ZoomIn, ZoomOut } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useCtl } from "@/components/controls";
import { Card, CardHeader } from "@/components/ui/card";
import { StatusBadge } from "@/components/ui/badge";
import { useApp } from "@/bridge/hooks";
import type { CalibState } from "@/screens/calibration/model";
import { CalibFrame } from "./CalibFrame";
import { FacingChecks, LiveCheck, Refusal, TestCheck } from "./checks";
import { PART_EXAMPLES, SAVE_STAY, defaultHeadBox, boxText, calibText, HEAD_DEFAULT, isTestMessage, itemsOf, refusalExample, resizeBox, showFeetDetails, type ObState, type Overlay, type Pt,
  type Rect } from "./model";
import { Busy, Examples, ItemList, Note, Steps } from "./parts";
import { calibDo, calibSet, dirty, openSession, shownFrame, useCalib } from "./session";

// ------------------------------------------------------------------------------------------------ the session
type Open = { state: "opening" | "open" | "refused" | "saved"; detail: string | null };

/** The step's own calibration session: opened when the step shows (a new picture), with the step's target set. */
export function useSession(target: string) {
  const c = useCalib();
  const app = useApp();
  const [st, setSt] = useState<Open>({ state: "opening", detail: null });
  const wasOpen = useRef(false);
  const started = useRef(false);
  const open = async () => {
    setSt({ state: "opening", detail: null });
    const r = await openSession();
    if (!r.ok) { setSt({ state: "refused", detail: r.detail }); return; }
    setSt({ state: "open", detail: null });
  };
  useEffect(() => {
    if (app?.phase === "main" && !started.current) {
      started.current = true;
      void open();
    }
  }, []);                                                                     // mount only: Strict Mode / rerenders never open twice
  useEffect(() => {                                                           // saved (calib.save closes it) or dropped
    if (c.open) wasOpen.current = true;
    else if (wasOpen.current && st.state === "open") { wasOpen.current = false; setSt({ state: c.saved ? "saved" : "refused", detail: c.saved ? null : "The picture was closed." }); }
  }, [c.open, c.saved, st.state]);
  useEffect(() => { if (c.open && c.target !== target && !c.busy) void calibSet("What to set", "target", { key: target }); }, [c.open, c.target, target, c.busy]);
  return { c, st, open };
}

/** A calibration confirmation in the customer's words (owner S2 UX 5; development builds: the flow's own text). */
function Said({ text }: { text: string }) {
  return <Note>{calibText(text, showFeetDetails(useApp()))}</Note>;
}

/** Keeps the latest calibration message on screen until the user retries (Retry hides it). */
function useMessage(c: CalibState) {
  const [hidden, setHidden] = useState<number | null>(null);
  const msg = c.message && c.message.id !== hidden ? c.message : null;
  return { msg, hide: () => setHidden(c.message?.id ?? null) };
}

// ------------------------------------------------------------------------------------------------ the bench
function SessionGate({ st, open, children }: { st: Open; open: () => Promise<void>; children: ReactNode }) {
  const ctl = useCtl();
  if (st.state === "opening") return <Busy text="Taking a picture of the game..." />;
  if (st.state === "refused") {
    // U-3 (W1): the existing Connect action right here while the game is not connected (no auto-connect: the user's
    // click, the Game connection step's own command); then Retry takes the picture
    // W1 fix round, owner item 3: the app's reason ends with its own full stop ("...on."): dropped here, so one stop
    const connect = ctl && !ctl.connected && !ctl.farming;
    return (
      <div className="ob-stack">
        <Note tone="warning">The picture could not be taken: {(st.detail ?? "").replace(/[.\s]+$/, "")}. Connect to the game (Game connection step), stop farming, then try again.</Note>
        <div className="ob-row">
          {connect && <Button size="sm" variant="primary" icon={Plug} onClick={ctl.toggleConn}>Connect</Button>}
          <Button size="sm" variant="secondary" icon={RotateCcw} onClick={() => void open()}>Retry</Button>
        </div>
      </div>
    );
  }
  return <>{children}</>;
}

function Saved({ what, onEdit, children }: { what: string; onEdit: () => void; children?: ReactNode }) {
  return (
    <div className="ob-stack">
      <Note tone="accent">{what} saved.</Note>
      {children}
      <div><Button size="sm" variant="secondary" icon={Pencil} onClick={onEdit}>Change it again</Button></div>
    </div>
  );
}

/** The frame with its toolbar (new picture, zoom) and the examples next to it. */
function Bench({ c, mode, examples, highlight, box, onBox, onRect, onPoint, overlay, zoom, setZoom, focus, compact, label, below }: {
  c: CalibState; mode: "box" | "rect" | "point" | "none"; examples: string[]; highlight?: string | null;
  box?: Rect | null; onBox?: (r: Rect) => void; onRect?: (r: Rect) => Promise<boolean>; onPoint?: (p: Pt) => void;
  overlay?: Overlay | null; zoom: number; setZoom: (z: number) => void; focus?: Pt | null; compact: boolean; label: string; below?: ReactNode;
}) {
  const busy = !!c.busy;
  const frame = shownFrame(c);
  return (
    <div className="ob-bench" data-compact={compact ? "true" : undefined}>
      <div className="ob-bench__main">
        <div className="ob-toolbar">
          <Button size="sm" variant="secondary" icon={Camera} disabled={busy || !c.can_grab} tip={!c.can_grab ? "No new picture: is the game connected?" : null}
            onClick={() => void calibDo("New picture", "grab")}>New picture</Button>
          <div className="ob-toolbar__zoom" role="group" aria-label="Zoom">
            <Button size="sm" variant="ghost" icon={ZoomOut} disabled={zoom <= 1} onClick={() => setZoom(Math.max(1, zoom - 1))}>Zoom out</Button>
            <span className="ob-meta">{zoom === 1 ? "Whole picture" : `${zoom}x`}</span>
            <Button size="sm" variant="ghost" icon={ZoomIn} disabled={zoom >= 4} onClick={() => setZoom(Math.min(4, zoom + 1))}>Zoom in</Button>
          </div>
          {busy && <Busy text="Working..." />}
        </div>
        <CalibFrame frame={frame} mode={mode} box={box} onBox={onBox} selection={c.selection} point={c.point} marked={c.marked}
          onRect={onRect} onPoint={onPoint} overlay={overlay && (overlay.frame == null || overlay.frame === frame?.id) ? overlay : null} zoom={zoom} focus={focus} disabled={busy} label={label} className="ob-bench__frame" />
        {below}
      </div>
      <aside className="ob-bench__side"><Examples ids={examples} highlight={highlight} /></aside>
    </div>
  );
}

const rectArgs = (r: Rect) => ({ x1: r[0], y1: r[1], x2: r[2], y2: r[3] });

/** Save the step's changes (calib.save; it closes the session: the step then shows what was saved). The footer's
    "Save and continue" saves the same way, then goes on (owner decision, S2 UX item 7: clear labels, SAVE_STAY). */
function SaveButton({ c }: { c: CalibState }) {
  return <Button size="sm" variant="success" icon={Save} disabled={!!c.busy || !dirty(c)} tip={!dirty(c) ? "Nothing to save yet." : null}
    onClick={() => void calibDo("Save", "save")}>{SAVE_STAY}</Button>;
}
const hasTemplate = (c: CalibState, key: string) => !!c.templates?.some((t) => t.key === key);

export interface CalibStepProps { s: ObState | null; compact: boolean }

// ------------------------------------------------------------------------------------------------ head
export function HeadStep({ s, compact }: CalibStepProps) {
  const [side, setSide] = useState<"left" | "right">("left");
  const target = side === "left" ? "char_left" : "char_right";
  const { c, st, open } = useSession(target);
  const { msg, hide } = useMessage(c);
  const [box, setBox] = useState<Rect | null>(null);
  const [zoom, setZoom] = useState(2);
  const [overlay, setOverlay] = useState<Overlay | null>(null);
  const W = c.frame?.width ?? 0, H = c.frame?.height ?? 0;
  useEffect(() => { if (W && H && !box) setBox(defaultHeadBox(W, H)); }, [W, H, box]);
  const busy = !!c.busy;
  const left = hasTemplate(c, "character_left"), right = hasTemplate(c, "character_right");
  const use = async () => {
    if (!box) return;
    hide(); setOverlay(null);
    if (!(await calibSet("Head box", "rect", rectArgs(box)))) return;
    await calibDo(`Use this box (facing ${side})`, "apply");
  };
  const retry = async () => { hide(); setOverlay(null); await calibSet("Clear", "clear"); if (W && H) setBox(defaultHeadBox(W, H)); };
  const refused = msg?.error ? msg : null;
  return (
    <SessionGate st={st} open={open}>
      {st.state === "saved" ? <Saved what="The head" onEdit={() => void open()}><ItemList items={itemsOf(s, "appearance")} /></Saved> : (
        <div className="ob-stack">
          <Card as="section" className="ob-card">
            <CardHeader title="Mark the top of your head" level={3}
              description="The bot finds your character by a small picture of the head. Hair is best: the eyes blink." />
            <Steps>
              <li>Turn your character <b>{side.toUpperCase()}</b> in the game and stand still, then take a <b>New picture</b>.</li>
              <li>Move the box onto the hair, above the eyes. It starts at {HEAD_DEFAULT} x {HEAD_DEFAULT}, the recommended size; drag its corner to resize it (4 to 80 px).</li>
              <li>Press <b>Use this box</b>.</li>
            </Steps>
            <div className="ob-row">
              <StatusBadge tone={left ? "success" : "neutral"}>Facing left: {left ? "set" : "not set"}</StatusBadge>
              <StatusBadge tone={right ? "success" : "neutral"}>Facing right: {right ? "set" : "not set"}</StatusBadge>
              {box && <span className="ob-meta">Box: {boxText(box)}</span>}
            </div>
            <div className="ob-actions">
              <Button size="sm" variant={side === "left" && left ? "secondary" : "primary"} icon={Check} disabled={busy || !box}
                onClick={() => void use()}>Use this box (facing {side})</Button>
              {side === "left"
                ? <>
                  <Button size="sm" variant={left ? "primary" : "secondary"} icon={FlipHorizontal2} disabled={busy || !left} tip={!left ? "Set facing left first." : null}
                    onClick={() => void calibDo("RIGHT = mirror of LEFT", "mirror")}>RIGHT = mirror of LEFT</Button>
                  <Button size="sm" variant="ghost" disabled={busy} onClick={() => { hide(); setSide("right"); }}>Select facing right myself</Button>
                </>
                : <Button size="sm" variant="ghost" disabled={busy} onClick={() => { hide(); setSide("left"); }}>Back to facing left</Button>}
              <Button size="sm" variant="ghost" disabled={busy || !box} onClick={() => box && setBox(resizeBox(box, HEAD_DEFAULT, HEAD_DEFAULT, W, H))}>Size {HEAD_DEFAULT} x {HEAD_DEFAULT}</Button>
              <SaveButton c={c} />
            </div>
            {refused ? <Refusal msg={refused} example={refusalExample(c.target, refused)} onRetry={() => void retry()} />
              : msg && !isTestMessage(msg) && <Said text={msg.text} />}
          </Card>
          <Bench c={c} mode="box" examples={PART_EXAMPLES.head} highlight={refused ? refusalExample(c.target, refused) : null} box={box} onBox={setBox}
            overlay={overlay} zoom={zoom} setZoom={setZoom} compact={compact} label="The game picture."
            below={<FacingChecks c={c} disabled={busy || !(left && right)} onOverlay={setOverlay} onRedo={() => void retry()} />} />
        </div>
      )}
    </SessionGate>
  );
}

// ------------------------------------------------------------------------------------------------ feet
export function FeetStep({ s, compact }: CalibStepProps) {
  const { c, st, open } = useSession("char_feet");
  const details = showFeetDetails(useApp());                 // INV-71: the monster-height list, development builds only
  const { msg, hide } = useMessage(c);
  const [zoom, setZoom] = useState(2);
  const [overlay, setOverlay] = useState<Overlay | null>(null);
  const busy = !!c.busy;
  const refused = msg?.error ? msg : null;
  return (
    <SessionGate st={st} open={open}>
      {st.state === "saved" ? <Saved what="The feet" onEdit={() => void open()}><ItemList items={itemsOf(s, "feet")} /></Saved> : (
        <div className="ob-stack">
          <Card as="section" className="ob-card">
            <CardHeader title="Click where your feet touch the ground" level={3}
              description="The bot uses it to tell which monsters stand on your level." />
            <Steps>
              <li>Stand still on flat ground and take a <b>New picture</b>.</li>
              <li>Click the point where your character's feet touch the ground.</li>
              <li>Press <b>Use this point</b>, then <b>Check</b>: the mark must sit at your feet.</li>
            </Steps>
            {details && <div className="ob-row"><span className="ob-meta">{c.feet}</span></div>}
            <div className="ob-actions">
              <Button size="sm" variant="primary" icon={Check} disabled={busy || !c.point} tip={!c.point ? "Click the point first." : null}
                onClick={() => { hide(); setOverlay(null); void calibDo("Use this point", "apply"); }}>Use this point</Button>
              <SaveButton c={c} />
            </div>
            {refused ? <Refusal msg={refused} example={refusalExample(c.target, refused)} onRetry={() => { hide(); void calibSet("Clear", "clear"); }} />
              : msg && !isTestMessage(msg) && <Said text={msg.text} />}
          </Card>
          <Bench c={c} mode="point" examples={PART_EXAMPLES.feet} onPoint={(p) => { hide(); void calibSet("Feet point", "point", { x: p[0], y: p[1] }); }}
            overlay={overlay} zoom={zoom} setZoom={setZoom} focus={c.point ?? null} compact={compact} label="The game picture. Click where the feet touch the ground."
            below={<TestCheck c={c} part="feet" disabled={busy} onOverlay={setOverlay} />} />
        </div>
      )}
    </SessionGate>
  );
}

// ------------------------------------------------------------------------------------------------ name tag
export function NameStep({ s, compact }: CalibStepProps) {
  const { c, st, open } = useSession("char_name");
  const { msg, hide } = useMessage(c);
  const [zoom, setZoom] = useState(2);
  const [overlay, setOverlay] = useState<Overlay | null>(null);
  const busy = !!c.busy;
  const refused = msg?.error ? msg : null;
  const headFeet = itemsOf(s, "appearance").every((i) => i.status === "ready") && itemsOf(s, "feet").every((i) => i.status === "ready");
  return (
    <SessionGate st={st} open={open}>
      {st.state === "saved" ? (
        <Saved what="The name tag" onEdit={() => void open()}>
          <ItemList items={itemsOf(s, "name")} />
          {headFeet && <LiveCheck />}
        </Saved>
      ) : (
        <div className="ob-stack">
          <Card as="section" className="ob-card">
            <CardHeader title="Mark your name tag" level={3}
              description="The dark label with your name under your character. The bot uses it to line your character up with ropes and ladders, and when your head is hidden. Smart Patrol needs it." />
            <Steps>
              <li>Take a <b>New picture</b> with your name tag visible.</li>
              <li>Drag a box around the name tag only. The bot keeps just the text.</li>
              <li>Press <b>Use this box</b>, then <b>Check</b>.</li>
            </Steps>
            <div className="ob-actions">
              <Button size="sm" variant="primary" icon={Check} disabled={busy || !c.selection} tip={!c.selection ? "Drag a box first." : null}
                onClick={() => { hide(); setOverlay(null); void calibDo("Use this box", "apply"); }}>Use this box</Button>
              <SaveButton c={c} />
            </div>
            {refused ? <Refusal msg={refused} example={refusalExample(c.target, refused)} onRetry={() => { hide(); void calibSet("Clear", "clear"); }} />
              : msg && !isTestMessage(msg) && <Said text={msg.text} />}
          </Card>
          <Bench c={c} mode="rect" examples={PART_EXAMPLES.name} highlight={refused ? refusalExample(c.target, refused) : null}
            onRect={async (r) => { hide(); return calibSet("Name tag box", "rect", rectArgs(r)); }}
            overlay={overlay} zoom={zoom} setZoom={setZoom} compact={compact} label="The game picture. Drag a box around your name tag."
            below={<TestCheck c={c} part="name" disabled={busy} onOverlay={setOverlay} />} />
          {headFeet && !dirty(c) && <LiveCheck />}
        </div>
      )}
    </SessionGate>
  );
}

// ------------------------------------------------------------------------------------------------ bars
export function BarsStep({ s, compact }: CalibStepProps) {
  const [part, setPart] = useState<"hp" | "mp">("hp");
  const { c, st, open } = useSession(part);
  const { msg, hide } = useMessage(c);
  const [zoom, setZoom] = useState(1);
  const busy = !!c.busy;
  const name = part === "hp" ? "HP" : "MP";
  return (
    <SessionGate st={st} open={open}>
      {st.state === "saved" ? <Saved what="The bars" onEdit={() => void open()}><ItemList items={itemsOf(s, "bars")} /></Saved> : (
        <div className="ob-stack">
          <Card as="section" className="ob-card">
            <CardHeader title="Mark your HP and MP bars" level={3}
              description="The bot reads your HP and MP from the coloured bars at the bottom of the game." />
            <div className="ob-row" role="group" aria-label="Which bar">
              <Button size="sm" variant={part === "hp" ? "primary" : "secondary"} aria-pressed={part === "hp"} onClick={() => { hide(); setPart("hp"); }}>HP bar</Button>
              <Button size="sm" variant={part === "mp" ? "primary" : "secondary"} aria-pressed={part === "mp"} onClick={() => { hide(); setPart("mp"); }}>MP bar</Button>
            </div>
            <Steps>
              <li>Drag a box exactly over the coloured {name} bar: no label, no numbers.</li>
              <li>Press <b>Use this box</b>. Do the same for the other bar, then <b>Check</b>.</li>
            </Steps>
            <div className="ob-actions">
              <Button size="sm" variant="primary" icon={Check} disabled={busy || !c.selection} tip={!c.selection ? "Drag a box first." : null}
                onClick={() => { hide(); void calibDo(`Use this box (${name})`, "apply"); }}>Use this box ({name})</Button>
              <SaveButton c={c} />
            </div>
            {msg?.error ? <Refusal msg={msg} example={null} onRetry={() => { hide(); void calibSet("Clear", "clear"); }} />
              : msg && !isTestMessage(msg) && <Said text={msg.text} />}
            <ItemList items={itemsOf(s, "bars")} />
          </Card>
          <Bench c={c} mode="rect" examples={part === "hp" ? PART_EXAMPLES.hp : PART_EXAMPLES.mp}
            onRect={async (r) => { hide(); return calibSet(`${name} bar box`, "rect", rectArgs(r)); }}
            zoom={zoom} setZoom={setZoom} compact={compact} label={`The game picture. Drag a box over the ${name} bar.`}
            below={<TestCheck c={c} part="bars" disabled={busy} />} />
        </div>
      )}
    </SessionGate>
  );
}

// ------------------------------------------------------------------------------------------------ map fallback
/** The Map step's manual fallback, only when the minimap is not found (main only): the minimap rectangle (drag, or
    the detected one fixed as manual) and the player marker's colour (a click). */
/** R-11 (W1): `notFound` - the automatic detection did not find the minimap or the marker on the picture (readiness
    not_verified with the game connected), offered as well as for action_required. */
export function MinimapFallback({ compact, notFound }: { compact: boolean; notFound?: boolean }) {
  const [part, setPart] = useState<"minimap" | "marker">("minimap");
  const { c, st, open } = useSession(part);
  const { msg, hide } = useMessage(c);
  const [zoom, setZoom] = useState(1);
  const busy = !!c.busy;
  return (
    <Card as="section" className="ob-card">
      <CardHeader title="Set the minimap by hand" level={3} description={notFound
        ? "If your minimap is open in the game but the bot does not find it, show the bot where it is."
        : "The minimap was not found automatically. Show the bot where it is."} />
      <p className="ob-muted">Classic reference examples are different from Cosmic. A yellow marker identifies your position; red and orange player dots must not be selected as yours. Classic recognition still needs a separate offline acceptance check.</p>
      <SessionGate st={st} open={open}>
        {st.state === "saved" ? <Saved what="The minimap" onEdit={() => void open()} /> : (
          <div className="ob-stack">
            <div className="ob-row" role="group" aria-label="What to set">
              <Button size="sm" variant={part === "minimap" ? "primary" : "secondary"} aria-pressed={part === "minimap"} onClick={() => { hide(); setPart("minimap"); }}>Minimap</Button>
              <Button size="sm" variant={part === "marker" ? "primary" : "secondary"} aria-pressed={part === "marker"} onClick={() => { hide(); setPart("marker"); }}>Your marker</Button>
            </div>
            <p className="ob-muted">{part === "minimap" ? "Drag a box over the whole map picture of the minimap, or use the rectangle the bot detects." : "Click your yellow dot on the minimap."}</p>
            <div className="ob-actions">
              {part === "minimap" && <Button size="sm" variant="secondary" disabled={busy} onClick={() => { hide(); void calibDo("Detected rectangle", "fix_minimap"); }}>Use the detected rectangle</Button>}
              <Button size="sm" variant="primary" icon={Check} disabled={busy || !(part === "minimap" ? c.selection : c.point)} onClick={() => { hide(); void calibDo("Use this selection", "apply"); }}>Use this selection</Button>
              <Button size="sm" variant="success" icon={Save} disabled={busy || !dirty(c)} onClick={() => void calibDo("Save", "save")}>{SAVE_STAY}</Button>
            </div>
            {msg?.error ? <Refusal msg={msg} example={refusalExample(c.target, msg)} onRetry={() => { hide(); void calibSet("Clear", "clear"); }} />
              : msg && !isTestMessage(msg) && <Said text={msg.text} />}
            <Bench c={c} mode={part === "minimap" ? "rect" : "point"} examples={part === "minimap" ? PART_EXAMPLES.minimap : PART_EXAMPLES.marker}
              onRect={async (r) => { hide(); return calibSet("Minimap box", "rect", rectArgs(r)); }}
              onPoint={(p) => { hide(); void calibSet("Marker", "point", { x: p[0], y: p[1] }); }}
              zoom={zoom} setZoom={setZoom} compact={compact} label="The game picture." />
          </div>
        )}
      </SessionGate>
    </Card>
  );
}
