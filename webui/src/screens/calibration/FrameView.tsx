/* The frozen game frame, fitted into the available space (aspect kept, as the developer window's ImageView), with the
   selection drawn over it. A drag of at least 2 x 2 frame pixels selects a rectangle, a shorter press a point; both
   are sent in FRAME pixels (the picture itself may be scaled down for the page). The app checks them again. */
import { useEffect, useRef, useState, type PointerEvent } from "react";
import { cn } from "@/lib/utils";
import { clickPoint, dragRect, toFrame, type Frame, type Pt, type Rect } from "./model";

export function FrameView({ frame, selection, point, marked, onRect, onPoint, disabled, className }: {
  frame: Frame | null | undefined; selection?: Rect | null; point?: Pt | null; marked?: Rect | null;
  /** resolves true when the app accepted it (its state then shows the selection) */
  onRect?: (r: Rect) => Promise<boolean>; onPoint?: (p: Pt) => void; disabled?: boolean; className?: string;
}) {
  const outer = useRef<HTMLDivElement>(null);
  const box = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ w: 0, h: 0 });
  const [drag, setDragState] = useState<[Pt, Pt] | null>(null);
  const dragRef = useRef<[Pt, Pt] | null>(null);                     // the handlers read the drag from here
  const setDrag = (d: [Pt, Pt] | null) => { dragRef.current = d; setDragState(d); };
  const [pending, setPending] = useState<Rect | null>(null);          // sent, not yet in the app's state

  useEffect(() => {
    const el = outer.current; if (!el) return;
    const ro = new ResizeObserver(() => setSize({ w: el.clientWidth, h: el.clientHeight }));
    ro.observe(el); setSize({ w: el.clientWidth, h: el.clientHeight });
    return () => ro.disconnect();
  }, []);
  useEffect(() => { setPending(null); }, [selection, point, frame?.id]);

  const W = frame?.width ?? 0, H = frame?.height ?? 0;
  const s = W > 0 && H > 0 ? Math.min(size.w / W, size.h / H) : 0;
  const active = !!frame && !disabled && !!(onRect || onPoint);
  const at = (ev: PointerEvent<HTMLDivElement>): Pt => {
    const r = box.current!.getBoundingClientRect();
    return toFrame(ev.clientX - r.left, ev.clientY - r.top, r.width, r.height, W, H);
  };
  const down = (ev: PointerEvent<HTMLDivElement>) => {
    if (!active || ev.button !== 0) return;
    try { ev.currentTarget.setPointerCapture(ev.pointerId); } catch { /* no capture: the drag still works inside */ }
    const p = at(ev); setDrag([p, p]);
  };
  const move = (ev: PointerEvent<HTMLDivElement>) => { const d = dragRef.current; if (d) setDrag([d[0], at(ev)]); };
  const up = (ev: PointerEvent<HTMLDivElement>) => {
    const d = dragRef.current;
    if (!d) return;
    const start = d[0], r = dragRect(start, at(ev)); setDrag(null);
    if (r) { if (onRect) { setPending(r); void onRect(r).then((ok) => { if (!ok) setPending(null); }); } }
    else if (onPoint) onPoint(clickPoint(start, W, H));
  };
  const live = drag ? dragRect(drag[0], drag[1]) : null;
  const shown = live ?? pending ?? selection ?? null;
  const rect = (r: Rect, cls: string, dash: string) => (
    <rect x={r[0]} y={r[1]} width={Math.max(0, r[2] - r[0])} height={Math.max(0, r[3] - r[1])} fill="none"
      className={cls} strokeWidth={1.5} strokeDasharray={dash} vectorEffect="non-scaling-stroke" />
  );
  return (
    <div ref={outer} className={cn("relative flex min-h-0 min-w-0 items-center justify-center overflow-hidden rounded-lg bg-[#202020]", className)}>
      {!frame ? <span className="text-[13px] text-muted">no frame</span> : (
        <div ref={box} className={cn("relative select-none", active ? "cursor-crosshair" : "cursor-default")}
          style={{ width: W * s, height: H * s, touchAction: "none" }}
          onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={() => setDrag(null)}>
          <img src={frame.src} alt="The frozen game frame" draggable={false} className="pointer-events-none block size-full" />
          <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="pointer-events-none absolute inset-0 size-full">
            {marked && rect(marked, "stroke-cyan-300", "6 4")}
            {shown && rect(shown, "stroke-white", "5 4")}
            {!live && !pending && point && <g className="stroke-amber-300" strokeWidth={1.5}>
              <line x1={point[0] + 0.5} y1={0} x2={point[0] + 0.5} y2={H} vectorEffect="non-scaling-stroke" strokeDasharray="3 4" />
              <line x1={0} y1={point[1] + 0.5} x2={W} y2={point[1] + 0.5} vectorEffect="non-scaling-stroke" strokeDasharray="3 4" />
            </g>}
          </svg>
        </div>
      )}
    </div>
  );
}
