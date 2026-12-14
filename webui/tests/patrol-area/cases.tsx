/* Test helper (not a test): the Patrol area editor (src/screens/patrol-area) rendered with react-dom/server in its
   design-system scope, bundled by tests/design-system/render.mjs (entry "../patrol-area/cases.tsx"), in each state the
   app's patrol_area.get / check / pick replies can put it in (msbot/ui/patrol_area_commands.py). A synthetic 100 x 60 map
   (the floors of tests/test_patrol_area.py: ground, ledge, a two-pixel step, a slope). Static markup only: no command is
   sent (the `initial` state). */
import "../onboarding/window-stub";
import * as React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { DsScope } from "@/components/ui/ds-scope";
import { PatrolAreaEditor, PatrolAreaEntry, type Initial } from "@/screens/patrol-area/PatrolAreaDialog";
import type { Loaded, Validation } from "@/screens/patrol-area/model";

const MAP = { id: "100000001", label: "Synthetic Forest" };
const FLOORS = [[0, 50, 100, 50], [20, 30, 50, 30], [70, 40, 72, 40], [55, 20, 80, 25]];
const PICTURE = { id: MAP.id, label: MAP.label, w: 100, h: 60, img_w: 100, img_h: 60, png: "data:image/png;base64,AAAA", floors: FLOORS, ropes: [[30, 30, 50]] };
const GEO = { extent: [0, 0, 100, 60] as [number, number, number, number], min: [4, 1] as [number, number], floorPlatform: [0, 1, 2, 3] };
const AREA: [number, number, number, number] = [15, 25, 60, 55];
const V_OK: Validation = { status: "ok", rect: AREA, platforms: [{ id: 0, state: "partial" }, { id: 1, state: "full" }],
  findings: [{ level: "ok", code: "platforms_inside", text: "2 platforms are inside (1 of them only partly)." }] };
const V_PIN: Validation = { ...V_OK, status: "warning", findings: [...V_OK.findings,
  { level: "warning", code: "pin_changed", text: "The map data has changed since this area was saved. Check the area and save it again." }] };
const PLATFORM: [number, number, number, number] = [20, 26, 50, 31];
const V_ONE: Validation = { status: "ok", rect: PLATFORM, platforms: [{ id: 1, state: "full" }],
  findings: [{ level: "ok", code: "platforms_inside", text: "1 platform is inside." }] };
const DRAWN: [number, number, number, number] = [40, 15, 90, 45];
const V_DRAWN: Validation = { status: "warning", rect: DRAWN, platforms: [{ id: 1, state: "partial" }, { id: 2, state: "full" }, { id: 3, state: "partial" }],
  findings: [{ level: "ok", code: "platforms_inside", text: "3 platforms are inside (2 of them only partly)." },
    { level: "warning", code: "platform_sliver", text: "Only a small piece of 1 platform is inside." }] };
const V_ERR: Validation = { status: "error", rect: [1, 1, 3, 2], platforms: [],
  findings: [{ level: "error", code: "too_small", text: "The rectangle is too small. Draw a larger one, or click a platform to select just that platform." }] };

const L = (over: Partial<Loaded> = {}): Loaded => ({ state: "none", note: null, rect: null, validation: null, review: false, running: false, geometry: GEO, used: false, ...over });
const html = (initial: Initial) => renderToStaticMarkup(
  <DsScope className="km-editor patrol-area-scope"><PatrolAreaEditor map={MAP} onClose={() => {}} initial={{ picture: PICTURE, box: [600, 360], ...initial }} /></DsScope>);

export function cases(): Record<string, string> {
  return {
    "no area": html({ loaded: L() }),
    "saved area": html({ loaded: L({ state: "ok", rect: AREA, validation: V_OK }), mode: "move" }),
    "drawn, unsaved, partly inside": html({ loaded: L(), edited: DRAWN, validation: V_DRAWN, mode: "draw" }),
    "drawn, still checking": html({ loaded: L({ state: "ok", rect: AREA, validation: V_OK }), edited: DRAWN, validation: V_OK, mode: "move" }),
    "drawn, too small": html({ loaded: L(), edited: [1, 1, 3, 2], validation: V_ERR }),
    "select platform": html({ loaded: L(), edited: PLATFORM, validation: V_ONE, mode: "select", hover: 3 }),
    "map data changed": html({ loaded: L({ state: "ok", rect: AREA, validation: V_PIN, review: true }), mode: "move" }),
    "cleared": html({ loaded: L({ state: "cleared" }) }),
    "unreadable": html({ loaded: L({ state: "unreadable", note: "The saved patrol area for this map cannot be read, so it is ignored and the whole map is used." }) }),
    "newer version": html({ loaded: L({ state: "other_schema", note: "The patrol area was saved by a newer version of the bot; this version does not overwrite it." }) }),
    "no geometry": html({ loaded: L({ state: "no_geometry", geometry: null, note: "This map has no map geometry, so a patrol area cannot be used on it." }), picture: null }),
    "running": html({ loaded: L({ state: "ok", rect: AREA, validation: V_OK, running: true }) }),
    "loading": html({ loaded: null, picture: null }),
    "no picture": html({ loaded: L(), picture: null }),
    "save not written": html({ loaded: L(), edited: DRAWN, validation: V_DRAWN,
      msg: { tone: "danger", text: "Not saved: the patrol area could not be written. The saved area is unchanged." } }),
    "saved message": html({ loaded: L({ state: "ok", rect: AREA, validation: V_OK }), mode: "move", msg: { tone: "success", text: "Saved. Smart Patrol does not use the area yet." } }),
    "zoomed": html({ loaded: L({ state: "ok", rect: AREA, validation: V_OK }), zoom: 8 }),
    // once Smart Patrol uses the area (app_config.APP_PATROL_AREA_APPROVED; owner OD-3 / OD-9)
    "used, saved area": html({ loaded: L({ state: "ok", rect: AREA, validation: V_OK, used: true }), mode: "move" }),
    "used, map data changed": html({ loaded: L({ state: "ok", rect: AREA, validation: V_PIN, review: true, used: true }), mode: "move" }),
    "used, unreadable": html({ loaded: L({ state: "unreadable", used: true, note: "The saved patrol area for this map cannot be read. Smart Patrol does not start on this map until you save the area again or clear it." }) }),
    "used, newer version": html({ loaded: L({ state: "other_schema", used: true, note: "The patrol area for this map was saved by a newer version of the bot. It is kept unchanged, and Smart Patrol does not start on this map until the newer version changes or clears it." }) }),
    "entry": renderToStaticMarkup(<DsScope><PatrolAreaEntry map={MAP} label={<span>Patrol area</span>} /></DsScope>),
    "entry, no map": renderToStaticMarkup(<DsScope><PatrolAreaEntry map={null} label={<span>Patrol area</span>} /></DsScope>),
  };
}
