/* The Patrol area editor (v0.1.7 Restricted Patrol Area, step 3; a PROPOSAL for the owner's visual approval): the Farming
   page's "Patrol area" row (PatrolAreaEntry) and its dialog, where the customer draws ONE rectangle on the map picture,
   moves and resizes it, or makes it one platform (Select platform), and saves or clears it. OFFLINE: Smart Patrol does not
   use the saved area yet, and the dialog says so.
   - Data: the patrol_area.* commands (msbot/ui/patrol_area_commands.py; Python's validation is authoritative) and the
     catalog map picture of map.preview (its catalog map channel; the MapPreviewCard's SVG: viewBox in catalog geometry px, the picture at its real
     pixel size). The pointer is converted with the inverse of the SVG's screen matrix, exact at every zoom and scroll.
   - The dialog is portalled to <body> in its own DsScope: the Farming page's container query makes its scope the
     containing block of fixed-position children, which would misplace the dialog's backdrop. The portal's scope runs its
     own tooltip layer (DsContext false), as a DsScope inside a DsScope would reuse the outer one, which never sees it.
   - Never shown: coordinates, codes, pins, file paths or internal names; every text comes from ./model or the app. */
import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent, type ReactNode } from "react";
import { createPortal } from "react-dom";
import {
  CircleAlert, CircleCheck, Eraser, Info, LandPlot, Maximize2, MousePointerClick, Move, PencilLine, Save, TriangleAlert, ZoomIn, ZoomOut,
  type LucideIcon,
} from "lucide-react";
import { CH, send, subscribe } from "@/bridge/client";
import type { MapPayload } from "@/bridge/types";
import { StatusBadge } from "@/components/ui/badge";
import { Button, IconButton } from "@/components/ui/button";
import { ConfirmDialog, Dialog } from "@/components/ui/dialog";
import { DsContext } from "@/components/ui/ds-context";
import { DsScope } from "@/components/ui/ds-scope";
import { AlertBanner } from "@/components/ui/feedback";
import * as M from "./model";
import "./patrolArea.css";

export interface MapRef { id: string; label: string }

const SAVE_WAIT_MS = 10000;
const CHECK_DELAY_MS = 250;        // the live check after the rectangle stops changing (the bridge allows 10 commands / s)
const HANDLE_CSS = 10;             // a handle's size on screen (CSS px), at every zoom
const GRAB_CSS = 8;                // how near a handle a press grabs it
const PICK_CSS = 8;                // how near a floor line a click selects its platform
const DRAG_CSS = 3;                // a press that moves less is a click, not a drawn rectangle
const CANVAS_PAD = 16;             // the canvas's inner room around the fitted picture

const TOOLS: { id: M.Mode; label: string; icon: LucideIcon }[] = [
  { id: "draw", label: "Draw", icon: PencilLine },
  { id: "move", label: "Move", icon: Move },
  { id: "select", label: "Select platform", icon: MousePointerClick },
];
const LINE_ICON: Record<M.Level | "info", LucideIcon> = { ok: CircleCheck, warning: TriangleAlert, error: CircleAlert, info: Info };
const MSG_ICON: Record<M.Tone, LucideIcon> = { success: CircleCheck, info: Info, warning: TriangleAlert, danger: CircleAlert };

/* ------------------------------------------------------------------------------------------------ the Farming row */
/** The Farming page's row: what is saved for the open map, and the button that opens the editor. `label` is the page's own
    field label. It asks the app once per map and again after the dialog closes. */
export function PatrolAreaEntry({ map, label }: { map: MapRef | null; label: ReactNode }) {
  const [loaded, setLoaded] = useState<M.Loaded | null>(null);
  const [failed, setFailed] = useState(false);
  const [open, setOpen] = useState(false);
  const [asked, setAsked] = useState(0);
  const id = map?.id ?? null;
  useEffect(() => {
    if (!id) return;
    let live = true;
    setLoaded(null); setFailed(false);
    void send("patrol_area.get", { map_id: id }).then((r) => {
      if (!live) return;
      const l = r.ok ? M.asLoaded(M.parseDetail(r.detail)) : null;
      setLoaded(l); setFailed(!l);
    });
    return () => { live = false; };
  }, [id, asked]);
  const s = map ? M.entrySummary(loaded, failed) : { text: "Choose your map first.", tone: null };
  return (
    <div className="farming-setting-row patrol-area-entry">
      <div className="farming-setting-text">{label}
        <div className="farming-setting-description">Where Smart Patrol may farm on this map.</div>
        <div className="farming-setting-description patrol-area-entry__summary" data-tone={s.tone ?? undefined} role="status">{s.text}</div>
      </div>
      <div className="farming-setting-control">
        <Button icon={LandPlot} disabled={!map} tip={map ? null : "Choose your map first."} onClick={() => setOpen(true)}>Edit patrol area</Button>
      </div>
      {open && map && <PatrolAreaDialog map={map} onClose={() => { setOpen(false); setAsked((n) => n + 1); }} />}
    </div>
  );
}

/* ------------------------------------------------------------------------------------------------ the dialog */
export interface EditorProps {
  map: MapRef;
  onClose: () => void;
  /** a static state (tests): no command is sent and the given state is shown as it is */
  initial?: Initial;
}
export interface Initial {
  loaded?: M.Loaded | null; picture?: MapPayload | null; edited?: M.Rect | null; validation?: M.Validation | null;
  mode?: M.Mode; msg?: M.Message | null; hover?: number | null; zoom?: number; box?: [number, number];
}

/** The dialog in its own design-system scope on <body> (see the file header). */
export function PatrolAreaDialog(props: EditorProps) {
  return createPortal(
    <DsContext.Provider value={false}>
      <DsScope className="km-editor patrol-area-scope"><PatrolAreaEditor {...props} /></DsScope>
    </DsContext.Provider>, document.body);
}

type Drag = { kind: "draw"; p0: M.Pt; cx: number; cy: number; moved: boolean }
  | { kind: "move"; p0: M.Pt; r0: M.Rect }
  | { kind: "resize"; h: M.Handle; r0: M.Rect };

/** The editor (the dialog's contents and its confirmations); rendered inside a DsScope. */
export function PatrolAreaEditor({ map, onClose, initial }: EditorProps) {
  const first = initial?.loaded ?? null;
  const [loaded, setLoaded] = useState<M.Loaded | null>(first);
  const [loadFailed, setLoadFailed] = useState(false);
  const [edited, setEdited] = useState<M.Rect | null>(initial && "edited" in initial ? initial.edited ?? null : first?.rect ?? null);
  const [mode, setMode] = useState<M.Mode>(initial?.mode ?? (first?.rect ? "move" : "draw"));
  const [v, setV] = useState<M.Validation | null>(initial?.validation ?? first?.validation ?? null);
  const [vFor, setVFor] = useState<M.Rect | null>(initial?.validation ? (initial.validation.rect ?? null) : first?.validation ? first.rect : null);
  const [checkFailed, setCheckFailed] = useState(false);
  const [msg, setMsg] = useState<M.Message | null>(initial?.msg ?? null);
  const [busy, setBusy] = useState<"save" | "clear" | null>(null);
  const [confirm, setConfirm] = useState<"discard" | "clear" | null>(null);
  const [hover, setHover] = useState<number | null>(initial?.hover ?? null);
  const [grab, setGrab] = useState<M.Handle | "inside" | null>(null);
  const [zoomSet, setZoomSet] = useState<number | null>(initial?.zoom ?? null);     // null: fit to the canvas
  const [box, setBox] = useState<[number, number]>(initial?.box ?? [0, 0]);
  const [picFailed, setPicFailed] = useState(false);
  const [channelPic, setChannelPic] = useState<MapPayload | null>(null);
  const picture = [initial?.picture ?? null, channelPic].find((p) => p && p.id === map.id) ?? null;
  const boxRef = useRef<HTMLDivElement>(null);
  const svgRef = useRef<SVGSVGElement>(null);
  const drag = useRef<Drag | null>(null);
  const checkSeq = useRef(0);

  // open: the saved area and the map picture (map.preview answers through the catalog map channel)
  useEffect(() => {
    if (initial) return;
    let live = true;
    void send("patrol_area.get", { map_id: map.id }).then((r) => {
      if (!live) return;
      const l = r.ok ? M.asLoaded(M.parseDetail(r.detail)) : null;
      if (!l) { setLoadFailed(true); return; }
      setLoaded(l); setEdited(l.rect); setV(l.validation); setVFor(l.validation ? l.rect : null); setMode(l.rect ? "move" : "draw");
    });
    const off = subscribe(CH.catalogMap, (p) => { if (live) setChannelPic((p ?? null) as MapPayload | null); }, { replay: true });
    void send("map.preview", { id: map.id }).then((r) => { if (live && !r.ok) setPicFailed(true); });
    return () => { live = false; off(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [map.id]);

  const g = loaded?.geometry ?? null;
  const canEdit = M.editable(loaded, !!picture);
  const dirty = !!loaded && M.isDirty(loaded.rect, edited);
  const vw = picture ? Math.max(picture.w, picture.img_w) : 0;
  const vh = picture ? Math.max(picture.h, picture.img_h) : 0;
  const fitZ = M.fitZoom(box[0] - CANVAS_PAD, box[1] - CANVAS_PAD, vw, vh);
  const z = zoomSet ?? fitZ;
  const current = v && M.sameRect(vFor, edited) ? v : null;

  // the canvas's size (the fitted zoom follows the window)
  useEffect(() => {
    const el = boxRef.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const read = () => setBox([el.clientWidth, el.clientHeight]);
    read();
    const ro = new ResizeObserver(read);
    ro.observe(el);
    return () => ro.disconnect();
  }, [!!picture]);

  // a zoom keeps the middle of the view where it was
  const prevZ = useRef(z);
  useEffect(() => {
    const el = boxRef.current, z0 = prevZ.current;
    prevZ.current = z;
    if (!el || !z0 || z0 === z) return;
    const k = z / z0;
    el.scrollLeft = (el.scrollLeft + el.clientWidth / 2) * k - el.clientWidth / 2;
    el.scrollTop = (el.scrollTop + el.clientHeight / 2) * k - el.clientHeight / 2;
  }, [z]);

  // the live check: Python's validation of the rectangle once it stops changing (a later answer replaces an earlier one)
  useEffect(() => {
    if (initial || !edited || !canEdit || (v && M.sameRect(vFor, edited))) return;
    const seq = ++checkSeq.current;
    const rect = edited;
    const t = setTimeout(() => {
      void send("patrol_area.check", { map_id: map.id, rect }).then((r) => {
        if (seq !== checkSeq.current) return;
        const nv = r.ok ? M.asValidation(M.parseDetail(r.detail)?.validation) : null;
        if (nv) { setV(nv); setVFor(rect); setCheckFailed(false); } else setCheckFailed(true);
      });
    }, CHECK_DELAY_MS);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [edited, canEdit]);

  const pick = (platform: number) => {
    const seq = ++checkSeq.current;
    void send("patrol_area.pick", { map_id: map.id, platform }).then((r) => {
      if (seq !== checkSeq.current) return;
      const d = M.parseDetail(r.detail);
      const rect = M.asRect(d?.rect), nv = M.asValidation(d?.validation);
      if (r.ok && rect && nv) { setEdited(rect); setV(nv); setVFor(rect); setCheckFailed(false); setMsg(null); }
      else setMsg({ tone: "warning", text: typeof d?.reason === "string" ? d.reason : "That platform could not be selected right now." });
    });
  };

  const save = async () => {
    if (!edited || busy) return;
    const rect = edited;
    setBusy("save"); setMsg(null);
    const r = await send("patrol_area.save", { map_id: map.id, rect }, SAVE_WAIT_MS);
    setBusy(null);
    const d = M.parseDetail(r.detail);
    setMsg(M.outcomeMessage(r.ok, r.detail, "save", !!loaded?.used));
    if (r.ok && d?.outcome === "verified") {
      const back = M.asRect(d.rect) ?? rect, nv = M.asValidation(d.validation);
      setLoaded((l) => l && { ...l, state: "ok", note: null, rect: back, validation: nv, review: false });
      setEdited(back);
      if (nv) { setV(nv); setVFor(back); }
    } else if (d?.code === "invalid") {
      const nv = M.asValidation(d.validation);
      if (nv) { setV(nv); setVFor(rect); }
    } else if (d?.code === "running") setLoaded((l) => l && { ...l, running: true });
  };

  const clear = async () => {
    setConfirm(null); setBusy("clear"); setMsg(null);
    const r = await send("patrol_area.clear", { map_id: map.id }, SAVE_WAIT_MS);
    setBusy(null);
    const d = M.parseDetail(r.detail);
    setMsg(M.outcomeMessage(r.ok, r.detail, "clear", !!loaded?.used));
    if (r.ok && d?.outcome === "verified") {
      const state: M.SavedState = d.state === "cleared" ? "cleared" : "none";
      setLoaded((l) => l && { ...l, state, note: null, rect: null, validation: null, review: false });
      setEdited(null); setV(null); setVFor(null); setMode("draw");
    } else if (d?.code === "running") setLoaded((l) => l && { ...l, running: true });
  };

  const cancel = () => { if (dirty && canEdit && !busy) setConfirm("discard"); else onClose(); };

  // ------------------------------------------------------------------ the pointer on the map
  const at = (e: { clientX: number; clientY: number }): M.Pt | null => {
    const m = svgRef.current?.getScreenCTM();
    return m ? M.toMap(m, e.clientX, e.clientY) : null;
  };
  const floors = picture?.floors ?? [];
  const floorAt = (p: M.Pt) => {
    const f = M.nearestFloor(floors, p, PICK_CSS / z);
    return f == null || !g || g.floorPlatform.length !== floors.length ? null : g.floorPlatform[f];
  };
  const onPointerDown = (e: PointerEvent<SVGSVGElement>) => {
    if (!canEdit || !g || e.button !== 0) return;
    const p = at(e);
    if (!p) return;
    if (mode === "select") { const pid = floorAt(p); if (pid != null) pick(pid); return; }
    const hit = M.grabAt(edited, p, GRAB_CSS / z);
    let d: Drag | null = null;
    if (hit && hit !== "inside" && edited) d = { kind: "resize", h: hit, r0: edited };
    else if (hit === "inside" && mode === "move" && edited) d = { kind: "move", p0: p, r0: edited };
    else if (mode === "draw") d = { kind: "draw", p0: p, cx: e.clientX, cy: e.clientY, moved: false };
    if (!d) return;
    drag.current = d;
    try { e.currentTarget.setPointerCapture(e.pointerId); } catch { /* not capturable: the drag still works inside */ }
    e.preventDefault();
  };
  const onPointerMove = (e: PointerEvent<SVGSVGElement>) => {
    const p = at(e);
    if (!p || !g) return;
    const d = drag.current;
    if (!d) {
      if (!canEdit) return;
      if (mode === "select") setHover(floorAt(p));
      else setGrab(M.grabAt(edited, p, GRAB_CSS / z));
      return;
    }
    if (d.kind === "draw") {
      if (!d.moved && Math.hypot(e.clientX - d.cx, e.clientY - d.cy) < DRAG_CSS) return;
      d.moved = true;
      setEdited(M.drawRect(d.p0, p, g));
    } else if (d.kind === "move") setEdited(M.moveRect(d.r0, p[0] - d.p0[0], p[1] - d.p0[1], g));
    else setEdited(M.resizeRect(d.r0, d.h, p, g));
    setMsg(null);
  };
  const onPointerEnd = (e: PointerEvent<SVGSVGElement>) => {
    if (!drag.current) return;
    drag.current = null;
    try { e.currentTarget.releasePointerCapture(e.pointerId); } catch { /* already released */ }
  };
  const onKeyDown = (e: KeyboardEvent<SVGSVGElement>) => {
    if (!canEdit || !g || !edited || mode === "select") return;
    const s = e.shiftKey ? 10 : 1;
    const step: Record<string, [number, number]> = { ArrowLeft: [-s, 0], ArrowRight: [s, 0], ArrowUp: [0, -s], ArrowDown: [0, s] };
    const d = step[e.key];
    if (!d) return;
    e.preventDefault();
    setEdited(M.moveRect(edited, d[0], d[1], g)); setMsg(null);
  };

  // ------------------------------------------------------------------ what is shown
  const banner = loaded ? M.stateBanner(loaded) : null;
  const blocked = M.viewReason(loaded, !!picture);
  const saveWhy = busy ? "Please wait." : M.saveReason(loaded, !!picture, edited, v, vFor);
  const clearOk = !busy && M.canClear(loaded, !!picture, edited);
  const lines = loaded?.geometry ? M.areaLines(edited, v, vFor, checkFailed, loaded.state, loaded.used) : [];
  const badge = M.areaBadge(loaded, dirty);
  const states = M.floorStates(g, current, floors.length);
  const hovered = M.platformFloors(g, mode === "select" && canEdit ? hover : null, floors.length);
  const help = !canEdit ? blocked : mode === "move" && !edited ? M.NO_AREA_DRAWN : M.MODE_HELP[mode];
  const hs = HANDLE_CSS / (z || 1);

  let canvas: ReactNode;
  if (!loaded) canvas = <p className="patrol-area-canvas__note">{loadFailed ? M.NOT_LOADED : M.LOADING}</p>;
  else if (!loaded.geometry) canvas = <p className="patrol-area-canvas__note">A patrol area cannot be used on this map.</p>;
  else if (!picture) canvas = <p className="patrol-area-canvas__note">{picFailed ? M.NO_PICTURE : M.LOADING}</p>;
  else {
    canvas = (
      <svg ref={svgRef} className="patrol-area-map" viewBox={`0 0 ${vw} ${vh}`} style={{ width: vw * z, height: vh * z }}
        data-mode={canEdit ? mode : "view"} data-grab={grab ?? undefined} role="group" aria-label={`Map of ${map.label}`}
        aria-describedby="patrol-area-help" tabIndex={0}
        onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={onPointerEnd} onPointerCancel={onPointerEnd}
        onPointerLeave={() => { if (!drag.current) { setHover(null); setGrab(null); } }} onKeyDown={onKeyDown}>
        <image className="patrol-area-picture" href={picture.png} x={0} y={0} width={picture.img_w} height={picture.img_h} preserveAspectRatio="none" />
        {edited && <path className="patrol-area-shade" d={M.shadePath(vw, vh, edited)} />}
        {picture.ropes.map((r, i) => <line key={`r${i}`} className="patrol-area-rope" x1={r[0]} y1={r[1]} x2={r[0]} y2={r[2]} />)}
        {floors.map((f, i) => (
          <line key={`f${i}`} className="patrol-area-floor" data-state={states[i] ?? "out"} data-hover={hovered.has(i) ? "" : undefined}
            x1={f[0]} y1={f[1]} x2={f[2]} y2={f[3]} />
        ))}
        {edited && <rect className="patrol-area-rect" x={edited[0]} y={edited[1]} width={edited[2] - edited[0]} height={edited[3] - edited[1]} />}
        {edited && canEdit && mode !== "select" && M.HANDLES.map((h) => {
          const [hx, hy] = M.handlePoint(edited, h);
          return <rect key={h} className="patrol-area-handle" data-handle={h} x={hx - hs / 2} y={hy - hs / 2} width={hs} height={hs} />;
        })}
      </svg>
    );
  }

  return (
    <>
      <Dialog title={M.TITLE} description={map.label} onClose={cancel} className="patrol-area-dialog" closeLabel={dirty ? "Cancel" : "Close"}
        footer={<>
          {dirty && <StatusBadge tone="warning" className="patrol-area-unsaved" role="status">{M.UNSAVED}</StatusBadge>}
          <Button icon={Eraser} disabled={!clearOk} tip={clearOk ? null : blocked ?? "There is no area to remove."} onClick={() => setConfirm("clear")}>Clear area</Button>
          <Button onClick={cancel}>{dirty ? "Cancel" : "Close"}</Button>
          <Button variant="primary" icon={Save} disabled={!!saveWhy} tip={saveWhy} onClick={() => void save()}>{busy === "save" ? "Saving..." : "Save area"}</Button>
        </>}>
        {banner && (
          <AlertBanner tone={banner.tone === "danger" ? "danger" : banner.tone === "warning" ? "warning" : "info"}
            icon={banner.tone === "warning" ? TriangleAlert : Info} role="status" className="patrol-area-banner">
            <div><strong>{banner.title}.</strong> {banner.text}</div>
          </AlertBanner>
        )}
        {loaded?.running && <AlertBanner tone="warning" icon={TriangleAlert} role="status" className="patrol-area-banner">{M.RUNNING_TEXT}</AlertBanner>}
        <div className="patrol-area-layout">
          <div className="patrol-area-main">
            <div className="patrol-area-toolbar" role="toolbar" aria-label="Patrol area tools">
              <div className="patrol-area-tools">
                {TOOLS.map((t) => (
                  <Button key={t.id} size="sm" icon={t.icon} className="patrol-area-tool" aria-pressed={mode === t.id}
                    disabled={!canEdit} tip={canEdit ? null : blocked} onClick={() => { setMode(t.id); setHover(null); setGrab(null); }}>{t.label}</Button>
                ))}
              </div>
              <div className="patrol-area-zoom">
                <IconButton icon={ZoomOut} label="Zoom out" size="sm" disabled={!picture || z <= Math.min(1, fitZ) + 1e-6}
                  onClick={() => setZoomSet(M.zoomStep(z, -1, fitZ))} />
                <span className="patrol-area-zoom__value">{M.zoomLabel(z)}</span>
                <IconButton icon={ZoomIn} label="Zoom in" size="sm" disabled={!picture || z >= M.ZOOM_MAX - 1e-6}
                  onClick={() => setZoomSet(M.zoomStep(z, 1, fitZ))} />
                <Button size="sm" icon={Maximize2} disabled={!picture || zoomSet === null} onClick={() => setZoomSet(null)}>Fit</Button>
              </div>
            </div>
            <div className="patrol-area-canvas" ref={boxRef}>{canvas}</div>
            <p id="patrol-area-help" className="patrol-area-help">{help}</p>
          </div>
          <aside className="patrol-area-side" aria-label="Patrol area status">
            <AlertBanner tone="info" icon={Info} role="note" className="patrol-area-notice">{M.notice(loaded)}</AlertBanner>
            <section className="patrol-area-panel" aria-labelledby="patrol-area-selected">
              <div className="patrol-area-panel__head">
                <h3 id="patrol-area-selected">Selected area</h3>
                {badge && <StatusBadge tone={badge.tone} size="sm">{badge.text}</StatusBadge>}
              </div>
              {lines.length > 0 && (
                <ul className="patrol-area-findings">
                  {lines.map((l, i) => {
                    const Icon = LINE_ICON[l.level];
                    return <li key={i} data-level={l.level}><Icon aria-hidden="true" /><span>{l.text}</span></li>;
                  })}
                </ul>
              )}
            </section>
            <section className="patrol-area-panel" aria-labelledby="patrol-area-key">
              <h3 id="patrol-area-key">Map key</h3>
              <ul className="patrol-area-legend">
                <li><svg className="patrol-area-swatch" viewBox="0 0 24 12" aria-hidden="true"><rect className="patrol-area-rect" x={1} y={1} width={22} height={10} /></svg>Patrol area</li>
                <li><svg className="patrol-area-swatch" viewBox="0 0 24 12" aria-hidden="true"><line className="patrol-area-floor" data-state="full" x1={2} y1={6} x2={22} y2={6} /></svg>Platform inside</li>
                <li><svg className="patrol-area-swatch" viewBox="0 0 24 12" aria-hidden="true"><line className="patrol-area-floor" data-state="partial" x1={2} y1={6} x2={22} y2={6} /></svg>Platform partly inside</li>
                <li><svg className="patrol-area-swatch" viewBox="0 0 24 12" aria-hidden="true"><line className="patrol-area-floor" data-state="out" x1={2} y1={6} x2={22} y2={6} /></svg>Other platforms</li>
              </ul>
            </section>
            {msg && (() => {
              const Icon = MSG_ICON[msg.tone];
              return <div className="patrol-area-msg" data-tone={msg.tone} role="status"><Icon aria-hidden="true" /><span>{msg.text}</span></div>;
            })()}
          </aside>
        </div>
      </Dialog>
      {confirm === "discard" && (
        <ConfirmDialog title={M.DISCARD.title} description={M.DISCARD.text} confirmLabel={M.DISCARD.confirm} cancelLabel="Keep editing" destructive size="sm"
          onConfirm={onClose} onCancel={() => setConfirm(null)} />
      )}
      {confirm === "clear" && (
        <ConfirmDialog title={M.CLEAR.title} description={M.CLEAR.text} confirmLabel={M.CLEAR.confirm} destructive confirmIcon={Eraser} size="sm"
          onConfirm={() => void clear()} onCancel={() => setConfirm(null)} />
      )}
    </>
  );
}
