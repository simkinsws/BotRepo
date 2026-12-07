"""The four INDEPENDENT facts about a catalog map, and the map status of Smart Patrol, for the map chooser and the map
screens (release 0.1.3, user 2026-12-07). Display only: read once, never per frame, and nothing here is a farming,
map-guard, registration or safety decision - Smart Patrol's identity rules (FarmPanel.sp_identity) and the registration
start gate decide alone.

The facts are shown SEPARATELY, each from its own source, and never merged into one "supported" label:
- geometry:    the geometry catalog has VALID geometry for the map (geometry_catalog.Catalog.has);
- recognition: the map has a recognition title for the client (geometry_catalog.recognition_titles: the built-in
               catalog titles + the linked lab titles; in the lab also the user's confirmed calibrations) - the bot can
               recognise it automatically from its minimap title;
- monsters:    the R-B8 monster catalog lists monsters for the map: each monster's meta.json "maps" list, the index
               rb8.catalog builds its references from (read once, no image loaded). The folder is the one the app's
               R-B8 reads (RB8_CATALOG, else rb8.diagnostics.DEFAULT_CATALOG: the bundled copy in a frozen build, the
               lab's folder from source). Without it Smart Patrol cannot recognise monsters to attack there;
- validated:   an accepted integrated Smart Patrol lab validation exists for the map (LAB_VALIDATED, below).
No text here calls a map verified: only the title check (recognised) or Smart Patrol's start gate can confirm one."""
import json
import logging
import os
from pathlib import Path

log = logging.getLogger("msbot.map_facts")

# The maps with an integrated Smart Patrol lab validation (input, combat, HP potions, native) that the user accepted
# with documented limitations: The Forest South of Ellinia 100040000 and Henesys Hunting Ground II 104040001.
# Evidence: C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/V3_INTEGRATION_VALIDATION_REPORT.md (2 x 300 s on each map; its
# recorded verdict stays FAIL by the K1 rule, which the user recorded as a specification mismatch, not a product
# defect), and the same two maps in V2_LAB_VALIDATION_REPORT.md / VM2_LAB_VALIDATION_REPORT.md (accepted with
# documented limitations). The lead's rule (2026-12-07): every other map shows "not validated". Change only with new
# accepted lab evidence (a reviewed commit).
LAB_VALIDATED = frozenset({"100040000", "104040001"})
UNKNOWN_ROW = "unknown_map"                                  # = maplib.UNKNOWN_MAP_ID: "my map is not listed"

_RB8 = {}                                                    # str(folder) -> {map id: monster count}


def rb8_root():
    """The R-B8 catalog folder the application's R-B8 reads (msbot.ui.main_window / farm_panel)."""
    from rb8.diagnostics import DEFAULT_CATALOG
    return Path(os.environ.get("RB8_CATALOG", DEFAULT_CATALOG))


def rb8_maps(root=None):
    """{map id (9 digits): number of monsters listed} from every <root>/<monster id>/meta.json "maps" list (rb8.catalog's
    own index rule, rb8.catalog.map_key). Read once per folder; a missing folder or unreadable file only leaves maps
    out (logged): a map without an entry has no monster data."""
    root = Path(root) if root is not None else rb8_root()
    key = str(root)
    if key not in _RB8:
        from rb8.catalog import map_key
        got = {}
        try:
            metas = sorted(root.glob("[0-9]*/meta.json")) if root.is_dir() else []
        except OSError:
            metas = []
        for p in metas:
            try:
                maps = json.loads(p.read_text(encoding="utf-8-sig")).get("maps", [])
                for k in {map_key(m) for m in maps if isinstance(m, (int, str))} - {None}:
                    got[k] = got.get(k, 0) + 1
            except (OSError, ValueError, AttributeError) as e:
                log.warning("R-B8 monster data %s unreadable (%s): its maps are left out", p, e)
        if not metas:
            log.warning("R-B8 monster catalog not found at %s: no map has monster data", root)
        _RB8[key] = got
    return _RB8[key]


def recognition_ids(catalog, client):
    """The map ids the bot can recognise automatically for `client` (geometry_catalog.recognition_titles)."""
    from . import geometry_catalog as GC
    return frozenset(m for m, _ in GC.recognition_titles(catalog, client))


def facts(catalog, mid, titled, rb8):
    """The four facts of map `mid`: {"geometry": bool, "recognition": bool, "monsters": int, "validated": bool}.
    titled: recognition_ids(...); rb8: rb8_maps()."""
    return {"geometry": bool(catalog.has(mid)), "recognition": mid in titled, "monsters": int(rb8.get(mid, 0)),
            "validated": mid in LAB_VALIDATED}


def fact_texts(f):
    """[{"key", "ok", "text"}] - each fact in words, in a fixed order (never colour alone, never one merged label)."""
    n = f["monsters"]
    return [
        {"key": "geometry", "ok": f["geometry"],
         "text": "Map geometry: yes" if f["geometry"] else "Map geometry: no - Smart Patrol cannot run here"},
        {"key": "recognition", "ok": f["recognition"],
         "text": "Recognised automatically (minimap title)" if f["recognition"]
         else "Not recognised automatically - choose it by hand"},
        {"key": "monsters", "ok": n > 0,
         "text": f"Monster data: {n} monster type{'s' if n != 1 else ''}" if n > 0
         else "No monster data - Smart Patrol cannot recognise monsters to attack here"},
        {"key": "validated", "ok": f["validated"],
         "text": "Validated in the lab (with known limitations)" if f["validated"]
         else "Not validated in the lab"},
    ]


def summary(rows):
    """The chooser's summary line over its catalog rows (each with "facts" = fact_texts): counts per fact, never one
    "supported" number."""
    maps = [r for r in rows if r.get("kind") == "catalog"]
    on = lambda k: sum(1 for r in maps if any(x["key"] == k and x["ok"] for x in r["facts"]))   # noqa: E731
    g, v = on("geometry"), on("validated")
    return (f"{g} map{'s have' if g != 1 else ' has'} geometry data; {v} {'are' if v != 1 else 'is'} validated in "
            f"the lab; the others have not been validated. {on('recognition')} can be recognised automatically from "
            f"the minimap title; {on('monsters')} have monster data for Smart Patrol.")


# ------------------------------------------------------------------ Smart Patrol's map status (the map screens)
def sp_status(c, client="cosmic"):
    """The map Smart Patrol would use and how it is known, for the Maps page and the Smart Patrol tile - read only
    (FarmPanel.sp_identity, the window's start-up record); None when the window has no Smart Patrol identity. Keys:
    state - recognised | recognised_startup | chosen | wrong | none; id, label (or None); text (the full sentence);
    tile (the short form); facts (fact_texts of the map, [] without one).
    Never "verified" unless the title check verified it: a map chosen by hand stays "chosen by hand, not verified"
    until Smart Patrol's start checks (its minimap title, or the registration start gate) pass."""
    f = getattr(c, "farm", None)
    if f is None or not callable(getattr(f, "sp_identity", None)):
        return None
    st, mid, shown = f.sp_identity()
    cat = f._sp_catalog()
    titled = recognition_ids(cat, client)
    label = f._map_label(mid) if mid else None
    start = getattr(c, "startup_map", None) or {}
    at_start = bool(mid) and start.get("id") == mid and not start.get("chosen")    # recognised by the start-up check
    if st == "ok":
        state, text = "recognised", "Recognised from the minimap title (checked live)"
    elif st == "wrong":
        state = "wrong"
        text = (f"Wrong map - the game shows {f._map_label(shown)}. Smart Patrol does not start while the game shows "
                f"another map (use Change map).")
    elif not mid or not cat.has(mid):
        state = "none"
        text = ("No map data - Smart Patrol runs only on a map with map geometry: one it recognises from the minimap "
                "title, or one you choose with Change map." if not mid else
                "No map data - this map has no map geometry, so Smart Patrol cannot run here.")
    elif at_start and st == "unseen":
        state = "recognised_startup"
        text = ("Recognised from the minimap title when the bot started, but the title is not visible now - Smart "
                "Patrol needs to see it at Start")
    elif at_start:
        state = "recognised_startup"
        text = "Recognised from the minimap title when the bot started (not live - checked again after Connect)"
    elif mid in titled:
        state = "chosen"
        text = ("Chosen by hand, not verified - Smart Patrol needs to see this map's minimap title at Start, before "
                "any key")
    else:
        state = "chosen"
        text = ("Chosen by hand, not verified - Smart Patrol checks it against the minimap geometry at Start, before "
                "any key")
    tile = {"recognised": "recognised (minimap title)", "recognised_startup": "recognised at start, not live",
            "chosen": "chosen by hand, not verified", "wrong": "wrong map",
            "none": "no map data"}[state]
    return {"state": state, "id": mid, "label": label, "text": text, "tile": f"{label} - {tile}" if label else tile,
            "facts": fact_texts(facts(cat, mid, titled, rb8_maps())) if mid else []}
