/* The frozen game picture of a wizard step (DS1), with what is selected and what the check found drawn over it. It
   reuses the calibration screen's frame-pixel mapping (screens/calibration/model.ts: toFrame, dragRect, clickPoint);
   the developer FrameView itself is not used here because it carries visual literals of its own and has no movable box.

   Modes: "box" = the head box (starts 15 x 15, the RECOMMENDED size; drag it to move, drag its corner to resize, click
   elsewhere to move it there, arrows move it, Shift + arrows resize it; 4..80 px, the flow's own rule); "rect" = drag a
   rectangle (sent at once, as the calibration screen does); "point" = click a point; "none" = view only. Everything is
   in FRAME pixels; the app checks every selection again. */
import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { clickPoint, dragRect, toFrame, type Frame } from "@/screens/calibration/model";
import { boxAt, boxSize, moveBox, resizeBox, type Pt, type Rect } from "./model";

export interface Overlay {
  head?: Rect | null;          // the head the check found
  line?: number | null;        // a vertical line at this x (the head's centre)
  feet?: Pt | null;            // the feet mark (x, feet y)
  name?: Rect | null;          // the name tag the check found
  ok?: boolean;                // the check passed (colours of the marks)
}

type Drag = { kind: "move"; off: Pt; start: Rect } | { kind: "resize"; start: Rect } | { kind: "draw"; a: Pt; b: Pt };

export function CalibFrame({ frame, mode, box, onBox, selection, point, marked, onRect, onPoint, overlay, zoom = 1, focus,
  disabled, label, className }: {
  frame: Frame | null | undefined; mode: "box" | "rect" | "point" | "none";
  box?: Rect | null; onBox?: (r: Rect) => void;
  selection?: Rect | null; point?: Pt | null; marked?: Rect | null;
  /** resolves true when the app accepted it */
  onRect?: (r: Rect) => Promise<boolean>; onPoint?: (p: Pt) => void;
  overlay?: Overlay | null; zoom?: number; focus?: Pt | null; disabled?: boolean; label: string; className?: string;
}) {
  const outer = useRef<HTMLDivElement>(null);
  const plane = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ w: 0, h: 0 });
  const dragRef = useRef<Drag | null>(null);
  const [drag, setDragState] = useState<Drag | null>(null);
  const setDrag = (d: Drag | null) => { dragRef.current = d; setDragState(d); };
  const [pending, setPending] = useState<Rect | null>(null);

  useEffect(() => {
    const el = outer.current; if (!el) return;
    const ro = new ResizeObserver(() => setSize({ w: el.clientWidth, h: el.clientHeight }));
    ro.observe(el); setSize({ w: el.clientWidth, h: el.clientHeight });
    return () => ro.disconnect();
  }, []);
  useEffect(() => { setPending(null); }, [selection, point, frame?.id]);

  const W = frame?.width ?? 0, H = frame?.height ?? 0;
  const fit = W > 0 && H > 0 ? Math.min(size.w / W, size.h / H) : 0;
  const s = fit * Math.max(1, zoom);
  const cw = W * s, ch = H * s;
  // zoomed: the focus (the box, else the selection, else the middle) in the middle of the view, kept inside the picture
  const f: Pt = focus ?? (box ? [(box[0] + box[2]) / 2, (box[1] + box[3]) / 2] : selection ? [(selection[0] + selection[2]) / 2, (selection[1] + selection[3]) / 2] : [W / 2, H / 2]);
  const left = cw <= size.w ? (size.w - cw) / 2 : Math.min(0, Math.max(size.w - cw, size.w / 2 - f[0] * s));
  const top = ch <= size.h ? (size.h - ch) / 2 : Math.min(0, Math.max(size.h - ch, size.h / 2 - f[1] * s));
  const active = !!frame && !disabled && mode !== "none";
  const handle = s > 0 ? Math.max(2, 9 / s) : 2;                       // the resize corner, about 9 CSS px

  const at = (ev: PointerEvent<HTMLDivElement>): Pt => {
    const r = plane.current!.getBoundingClientRect();
    return toFrame(ev.clientX - r.left, ev.clientY - r.top, r.width, r.height, W, H);
  };
  const inside = (p: Pt, r: Rect, pad = 0) => p[0] >= r[0] - pad && p[0] <= r[2] + pad && p[1] >= r[1] - pad && p[1] <= r[3] + pad;

  const down = (ev: PointerEvent<HTMLDivElement>) => {
    if (!active || ev.button !== 0) return;
    try { ev.currentTarget.setPointerCapture(ev.pointerId); } catch { /* no capture: the drag still works inside */ }
    const p = at(ev);
    if (mode === "box" && box) {
      if (Math.abs(p[0] - box[2]) <= handle && Math.abs(p[1] - box[3]) <= handle) { setDrag({ kind: "resize", start: box }); return; }
      if (inside(p, box)) { setDrag({ kind: "move", off: [p[0] - (box[0] + box[2]) / 2, p[1] - (box[1] + box[3]) / 2], start: box }); return; }
    }
    setDrag({ kind: "draw", a: p, b: p });
  };
  const move = (ev: PointerEvent<HTMLDivElement>) => {
    const d = dragRef.current; if (!d) return;
    const p = at(ev);
    if (d.kind === "draw") setDrag({ ...d, b: p });
    else if (d.kind === "move" && onBox) { const [w, h] = boxSize(d.start); onBox(boxAt(p[0] - d.off[0], p[1] - d.off[1], w, h, W, H)); }
    else if (d.kind === "resize" && onBox) onBox(resizeBox(d.start, p[0] - d.start[0], p[1] - d.start[1], W, H));
  };
  const up = (ev: PointerEvent<HTMLDivElement>) => {
    const d = dragRef.current; if (!d) return;
    setDrag(null);
    if (d.kind !== "draw") return;
    const end = at(ev), r = dragRect(d.a, end);
    if (mode === "box" && onBox) {
      const [w, h] = r ? [r[2] - r[0], r[3] - r[1]] : box ? boxSize(box) : [15, 15];
      const c: Pt = r ? [(r[0] + r[2]) / 2, (r[1] + r[3]) / 2] : d.a;
      onBox(boxAt(c[0], c[1], w, h, W, H));                         // a drawn box keeps 4..80; a click moves the box there
    } else if (mode === "rect" && r && onRect) {
      setPending(r); void onRect(r).then((ok) => { if (!ok) setPending(null); });
    } else if (mode === "point" && !r && onPoint) onPoint(clickPoint(d.a, W, H));
  };
  const key = (ev: KeyboardEvent<HTMLDivElement>) => {
    if (mode !== "box" || !box || !onBox || !active) return;
    const dir: Record<string, Pt> = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
    const d = dir[ev.key]; if (!d) return;
    ev.preventDefault();
    const [w, h] = boxSize(box);
    onBox(ev.shiftKey ? resizeBox(box, w + d[0], h + d[1], W, H) : moveBox(box, d[0], d[1], W, H));
  };

  const live = drag?.kind === "draw" ? dragRect(drag.a, drag.b) : null;
  const shownSel = mode === "rect" ? live ?? pending ?? selection ?? null : selection ?? null;
  const rect = (r: Rect, cls: string, key?: string) => (
    <rect key={key} x={r[0]} y={r[1]} width={Math.max(0, r[2] - r[0])} height={Math.max(0, r[3] - r[1])} className={cls} vectorEffect="non-scaling-stroke" />
  );
  const tone = overlay?.ok === false ? "ob-mark--bad" : "ob-mark--ok";
  const [bw, bh] = box ? boxSize(box) : [0, 0];
  const keysHelp = mode === "box" ? " Arrow keys move the box; Shift and an arrow key change its size." : "";
  return (
    <div ref={outer} className={["ob-frame", className].filter(Boolean).join(" ")} data-mode={mode}>
      {!frame ? <span className="ob-frame__empty">No picture yet</span> : (
        <div ref={plane} className="ob-frame__plane" data-active={active ? "true" : undefined}
          style={{ width: cw, height: ch, left, top }}
          role={mode === "none" ? "img" : "application"} tabIndex={active && mode === "box" ? 0 : undefined}
          aria-label={`${label}${box && mode === "box" ? ` Head box ${bw} x ${bh} px at ${box[0]}, ${box[1]}.` : ""}${keysHelp}`}
          onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={() => setDrag(null)} onKeyDown={key}>
          <img src={frame.src} alt="" draggable={false} className="ob-frame__img" />
          <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="ob-frame__marks" aria-hidden="true">
            {marked && rect(marked, "ob-mark ob-mark--marked")}
            {shownSel && rect(shownSel, "ob-mark ob-mark--sel")}
            {mode === "point" && point && <g className="ob-mark ob-mark--point">
              <line x1={point[0] + 0.5} y1={0} x2={point[0] + 0.5} y2={H} vectorEffect="non-scaling-stroke" />
              <line x1={0} y1={point[1] + 0.5} x2={W} y2={point[1] + 0.5} vectorEffect="non-scaling-stroke" />
            </g>}
            {overlay?.head && rect(overlay.head, `ob-mark ob-mark--found ${tone}`)}
            {overlay?.name && rect(overlay.name, `ob-mark ob-mark--found ${tone}`)}
            {overlay?.line != null && <line className={`ob-mark ob-mark--line ${tone}`} x1={overlay.line} y1={0} x2={overlay.line} y2={H} vectorEffect="non-scaling-stroke" />}
            {overlay?.feet && <line className={`ob-mark ob-mark--feet ${tone}`} x1={overlay.feet[0] - 14} y1={overlay.feet[1]} x2={overlay.feet[0] + 14}
              y2={overlay.feet[1]} vectorEffect="non-scaling-stroke" />}
            {mode === "box" && box && <>
              {rect(box, "ob-mark ob-mark--box")}
              <rect className="ob-mark__handle" x={box[2] - handle / 2} y={box[3] - handle / 2} width={handle} height={handle} />
            </>}
          </svg>
        </div>
      )}
    </div>
  );
}
