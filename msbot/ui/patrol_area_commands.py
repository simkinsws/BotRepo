"""Bridge commands of the Restricted Patrol Area editor (v0.1.7 step 3: the Farming page's "Patrol area" dialog).
OFFLINE: nothing at run time reads the area - Smart Patrol does not use it yet (the navigation step comes later).

Design: C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/RESTRICTED_PATROL_AREA_FEASIBILITY.md sections 9.4 / 9.5. Storage and
validation are msbot.patrol_area's (the step-2 foundation, used as it is); this module checks the page's arguments,
finds the map's catalog geometry and turns the foundation's results into the page's replies. Validation is
AUTHORITATIVE here: the page shows what these replies say and writes only through patrol_area.save / clear.

handlers(ctx) -> the five patrol_area.* commands. Like combat.save: an open map is needed (the bridge's phase rule), the
open-prompt rule applies, and they run synchronously on the Qt thread. Each works on ONE map: the map whose farm values
the open window holds (MainWindow.settings_map(), the Farming page's "values_for"); another map id is refused.
- get {map_id}: the saved area (patrol_area.read) with its validation, and what the editor needs of the map's geometry
  (the picture's extent, the minimum size, the platform id of every floor of the map.preview payload, in its order),
  and "used": whether Smart Patrol uses a saved area in this build (the page's texts follow it);
- check {map_id, rect}: patrol_area.validate of a drawn rectangle (the live check; nothing is written);
- pick {map_id, platform}: patrol_area.area_for_platform and its validation (nothing is written);
- save {map_id, rect}: patrol_area.make_area + patrol_area.save; refused while a run is active;
- clear {map_id}: patrol_area.clear (writes the "no area" state); refused while a run is active.
The reply's text is ALWAYS a JSON object. get / check / pick: their data (ok), a refusal raised as Rejected(<json>).
save / clear: "outcome" verified (ok: true) or refused / not_saved / unverified (Rejected(<json>), ok: false), as
combat.save. Every customer text in a reply is plain words - no coordinates, codes, pins, file paths or internal names
(the foundation's developer reasons go to the log only). The data fields (rectangles in catalog geometry px, platform ids,
the floor -> platform list) are for the editor's drawing and are never shown as text. Nothing here presses a key."""
import json
import logging
import math
from pathlib import Path

from .. import patrol_area as PA
from ..smart_patrol import geograph as GG
from .command_bridge import Rejected

log = logging.getLogger("msbot.ui.patrol_area")

ANY_PHASE = False
COMMANDS = ("get", "check", "pick", "save", "clear")
COORD_MAX = 100000.0          # a rectangle value beyond this is not a map position (the catalog's maps are < 500 px)

# the customer's words (plain; the dialog shows them as they are)
NO_MAP = "Choose your map first."
OTHER_MAP = "The open map has changed. Close this window and open it again."
BAD_ARGS = "The request was not understood. Nothing was changed."
RUNNING = "Smart Patrol is running. Stop it first, then change the patrol area."
NOT_A_PLATFORM = "That is not a platform of this map."
UNREADABLE = "The saved patrol area for this map cannot be read, so it is ignored and the whole map is used."
# ... once Smart Patrol uses the area (app_config.APP_PATROL_AREA_APPROVED; owner OD-3: never the whole map in its place)
UNREADABLE_USED = ("The saved patrol area for this map cannot be read. Smart Patrol does not start on this map until "
                   "you save the area again or clear it.")
OTHER_SCHEMA_USED = ("The patrol area for this map was saved by a newer version of the bot. It is kept unchanged, and "
                     "Smart Patrol does not start on this map until the newer version changes or clears it.")
NOT_SAVED = "Not saved: the patrol area could not be written. The saved area is unchanged."
UNVERIFIED = "Not confirmed: the patrol area could not be checked after saving. Open this window again to see what is saved."
INTERNAL = "Something went wrong. Open this window again to see what is saved."


def _used():
    """Whether Smart Patrol uses a saved area in this build (the page's texts follow it; owner OD-9 / OD-10)."""
    from ..smart_patrol import app_config as AC
    return AC.approved("APP_PATROL_AREA_APPROVED")


def _refused(code, reason, **extra):
    return {"outcome": "refused", "code": code, "reason": reason, **extra}


class _Refuse(Exception):
    def __init__(self, code, reason, **extra):
        super().__init__(reason)
        self.reply = _refused(code, reason, **extra)


class _Outcome(Exception):
    """A write that was tried and failed (not_saved / unverified), in plain words."""

    def __init__(self, kind, text):
        super().__init__(text)
        self.kind, self.text = kind, text


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and abs(v) <= COORD_MAX


def _args(a, keys):
    if not isinstance(a, dict) or set(a) != set(keys):
        raise _Refuse("args", BAD_ARGS)


def _rect(v):
    if not isinstance(v, list) or len(v) != 4 or not all(_num(x) for x in v):
        raise _Refuse("args", BAD_ARGS)
    return [float(x) for x in v]


def _platform(v):
    if not isinstance(v, int) or isinstance(v, bool) or not 0 <= v < 1_000_000:
        raise _Refuse("args", BAD_ARGS)
    return v


def _running(c):
    loop = getattr(getattr(c, "farm", None), "loop", None)
    return bool(loop is not None and loop.snapshot().running)


def _validation(v):
    """The page's form of a patrol_area.Validation: the findings' plain texts with their level (and code, for the
    page's logic only), the rectangle as it would be used and the platforms that count (id, full / partial)."""
    return {"status": v.status, "findings": [{"level": f.level, "code": f.code, "text": f.text} for f in v.findings],
            "rect": None if v.rect is None else [float(x) for x in v.rect],
            "platforms": [{"id": h.id, "state": h.state} for h in v.platforms]}


def _review(v):
    return v is not None and PA.PIN_CHANGED in v.codes


class _Map:
    """What the editor needs of one catalog map: the foundation's Geometry and the platform id of every floor (in the
    order of the geometry file's floors, which is the map.preview payload's order)."""

    def __init__(self, geo, floor_platform):
        self.geo, self.floor_platform = geo, floor_platform

    def editor(self):
        g = self.geo
        return {"extent": [float(x) for x in g.extent], "min": [PA.MIN_W, PA.MIN_H],
                "floor_platform": list(self.floor_platform)}


class PatrolAreaCommands:
    def __init__(self, ctx):
        self.ctx = ctx
        self._cat = None              # the catalog object the cache belongs to
        self._maps = {}               # map id -> _Map or None (no geometry)

    def map_closed(self):
        self._cat, self._maps = None, {}

    # ------------------------------------------------------------------ the map and its geometry
    def _open(self, a, keys):
        """(controller, map id) of a well-formed request for the open window's map; _Refuse otherwise."""
        _args(a, keys)
        mid = a.get("map_id")
        if not isinstance(mid, str) or not PA.MAP_ID.match(mid):
            raise _Refuse("args", BAD_ARGS)
        c = self.ctx.controller
        held = c.settings_map() if c is not None and callable(getattr(c, "settings_map", None)) else None
        if not held or not held.get("id"):
            raise _Refuse("no_map", NO_MAP)
        if held["id"] != mid:
            raise _Refuse("other_map", OTHER_MAP)
        return c, mid

    def _catalog(self, c):
        cat = getattr(getattr(c, "geometry", None), "catalog", None)
        if cat is None:
            from .. import geometry_catalog as GC
            cat = GC.Catalog(GC.ROOT)             # as msbot.ui.map_preview without the lab layer's catalog
        return cat

    def _map(self, c, mid):
        """The map's _Map, or None when it has no usable catalog geometry (cached per catalog object)."""
        cat = self._catalog(c)
        if cat is not self._cat:
            self._cat, self._maps = cat, {}
        if mid not in self._maps:
            self._maps[mid] = self._load(cat, mid)
        return self._maps[mid]

    @staticmethod
    def _load(cat, mid):
        geo = PA.geometry_for(cat, mid)            # the foundation's loader (None: unknown map or no geometry)
        if geo is None:
            return None
        try:                                        # the same file again, for the floor -> platform ids
            j = GG.load(Path(cat.root) / cat.maps[mid]["json"])
            fp = GG.build(j)["platform_of"]
            if PA.geometry_pin(j) != geo.pin or len(fp) != len(j["floors"]):
                raise ValueError("the geometry file changed while it was read")
        except Exception as e:                       # noqa: BLE001 - no editor for this map, explained by the reply
            log.warning("patrol area %s: floor platforms not loaded (%s: %s)", mid, type(e).__name__, e)
            return None
        return _Map(geo, [int(p) for p in fp])

    @staticmethod
    def _no_geometry():
        return PA.validate(None, None).findings[0].text            # the foundation's own words

    # ------------------------------------------------------------------ commands
    def _get(self, a):
        c, mid = self._open(a, ("map_id",))
        m = self._map(c, mid)
        out = {"state": None, "note": None, "rect": None, "validation": None, "review": False,
               "running": _running(c), "geometry": None, "used": _used()}
        if m is None:
            return dict(out, state="no_geometry", note=self._no_geometry())
        r = PA.read(Path(c.store.root), mid)
        out.update(state=r.status, geometry=m.editor())
        if r.status == PA.UNREADABLE:
            log.warning("patrol area %s: %s", mid, r.note)
            out["note"] = UNREADABLE_USED if out["used"] else UNREADABLE
        elif r.status == PA.OTHER_SCHEMA:
            out["note"] = OTHER_SCHEMA_USED if out["used"] else PA.OTHER_SCHEMA_NOTE
        elif r.status == PA.LOADED:
            v = PA.validate(r.area, m.geo)
            out.update(rect=[float(x) for x in r.area.rect], validation=_validation(v), review=_review(v))
        return out

    def _check(self, a):
        c, mid = self._open(a, ("map_id", "rect"))
        rect = _rect(a["rect"])
        m = self._map(c, mid)
        if m is None:
            raise _Refuse("no_geometry", self._no_geometry())
        return {"validation": _validation(PA.validate(rect, m.geo))}

    def _pick(self, a):
        c, mid = self._open(a, ("map_id", "platform"))
        pid = _platform(a["platform"])
        m = self._map(c, mid)
        if m is None:
            raise _Refuse("no_geometry", self._no_geometry())
        rect = PA.area_for_platform(m.geo, pid)
        if rect is None:
            raise _Refuse("not_a_platform", NOT_A_PLATFORM)
        return {"rect": [float(x) for x in rect], "validation": _validation(PA.validate(rect, m.geo))}

    def _save(self, a):
        c, mid = self._open(a, ("map_id", "rect"))
        rect = _rect(a["rect"])
        if _running(c):
            raise _Refuse("running", RUNNING)
        m = self._map(c, mid)
        if m is None:
            raise _Refuse("no_geometry", self._no_geometry())
        area, v = PA.make_area(mid, rect, m.geo)
        if area is None:                          # the validation's error, in its own words
            err = next(f.text for f in v.findings if f.level == PA.ERROR)
            raise _Refuse("invalid", err, validation=_validation(v))
        out = PA.save(Path(c.store.root), area)
        if out.get("outcome") == "verified":
            log.info("patrol area %s: saved and read back (%d platform(s))", mid, len(v.platforms))
            back = out.get("area") or {}
            return {"outcome": "verified", "state": PA.LOADED, "rect": back.get("rect"), "validation": _validation(v)}
        return self._failed("save", mid, out)

    def _clear(self, a):
        c, mid = self._open(a, ("map_id",))
        if _running(c):
            raise _Refuse("running", RUNNING)
        out = PA.clear(Path(c.store.root), mid)
        if out.get("outcome") == "verified":
            log.info("patrol area %s: cleared (%s)", mid, out.get("status"))
            return {"outcome": "verified", "state": out.get("status")}
        return self._failed("clear", mid, out)

    @staticmethod
    def _failed(what, mid, out):
        """A foundation outcome other than verified, in plain words (its developer reason to the log only)."""
        kind = out.get("outcome")
        log.warning("patrol area %s: %s %s (%s)", mid, what, kind, out.get("reason"))
        if kind == "refused":               # other_schema / unreadable / bad_area: the foundation's plain sentences
            raise _Refuse(out.get("code") or "refused", out.get("reason") or INTERNAL)
        if kind == "not_saved":
            raise _Outcome("not_saved", NOT_SAVED)
        raise _Outcome("unverified", UNVERIFIED)

    # ------------------------------------------------------------------ the bridge's handlers
    def _run(self, name, fn, a):
        try:
            out = fn(a)
        except _Refuse as e:
            log.warning("patrol_area.%s: refused (%s)", name, e.reply.get("code"))
            raise Rejected(json.dumps(e.reply))
        except _Outcome as e:
            raise Rejected(json.dumps({"outcome": e.kind, "reason": e.text}))
        except Exception:
            log.exception("patrol_area.%s failed", name)
            raise Rejected(json.dumps({"outcome": "unverified" if name in ("save", "clear") else "refused",
                                       "code": "internal", "reason": INTERNAL}))
        return json.dumps(out)

    def patrol_area_get(self, a):
        return self._run("get", self._get, a)

    def patrol_area_check(self, a):
        return self._run("check", self._check, a)

    def patrol_area_pick(self, a):
        return self._run("pick", self._pick, a)

    def patrol_area_save(self, a):
        return self._run("save", self._save, a)

    def patrol_area_clear(self, a):
        return self._run("clear", self._clear, a)


def handlers(ctx):
    """The patrol_area.* commands for CommandBridge.extend (one PatrolAreaCommands per shell)."""
    k = PatrolAreaCommands(ctx)
    return {f"patrol_area.{n}": getattr(k, f"patrol_area_{n}") for n in COMMANDS}
