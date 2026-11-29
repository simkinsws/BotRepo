"""Passive map preview for read-only UI consumers (display only; D49/D50 "geometry-only preview").

Which map: the map the bot is SET UP for (the profile's map pack), resolved to exactly one VALID entry of the local
geometry catalog (geometry_catalog/catalog.json) by its name AND street.
- If no entry or several entries match, there is no preview and the reason is shown.
- This is a picture of the selected map, NOT an identification of what the game shows.
- Nothing here is drawn over the game, and nothing is read by perception, the farm loop, the map guard or any
  safety check.
- The character marker is not placed on the picture: that would need a minimap-to-catalog alignment that is not
  verified here.

The payload (PNG as a data URI, plus the catalog's floor and rope segments in PNG pixel coordinates) is built once
per map and cached."""
import base64
import json
import logging
import struct
from pathlib import Path

log = logging.getLogger("msbot.ui.map_preview")
MAX_PNG_BYTES = 2_000_000


def _key(s):
    return " ".join((s or "").casefold().split())


class MapPreview:
    def __init__(self, catalog=None):
        """catalog: a Catalog, or a callable returning the current one (the lab layer replaces its catalog after a
        title calibration or the geometry toggle - step 6: the preview always uses the current object)."""
        self._source = catalog if callable(catalog) and not hasattr(catalog, "maps") else None
        self._catalog = None if self._source is not None else catalog
        self._resolved = {}           # (pack id, name, region) -> dict
        self._payloads = {}           # map id -> dict
        self.last_id = None

    @property
    def catalog(self):
        if self._source is not None:
            cur = self._source()
            if cur is not None:
                if cur is not self._catalog:
                    self._resolved.clear(); self._payloads.clear()     # another index: no stale picture / match
                    self._catalog = cur
                return cur
        if self._catalog is None:
            from .. import geometry_catalog as GC
            self._catalog = GC.Catalog(GC.ROOT)       # reads the generated index only (no rebuild, no per-frame work)
        return self._catalog

    def resolve(self, pack):
        """{"id", "label", "basis", "reason"} for the selected map pack (or None). Cached."""
        if pack is None:
            out = {"id": None, "label": None, "basis": None, "reason": "This setup has no map selected"}
        else:
            k = (getattr(pack, "id", None), getattr(pack, "name", ""), getattr(pack, "region", ""))
            out = self._resolved.get(k)
            if out is None:
                out = self._resolved[k] = self._match(pack)
        self.last_id = out["id"]
        return out

    def resolve_map(self, identity, pack):
        """The map to DISPLAY. identity = MainWindow.map_identity() (lab) - the live VERIFIED title check, or the map
        recognised at start-up while not connected (basis 'startup'); client-scoped, no pack needed. Lab without an
        identity id: NO picture, with the reason (never a stale map, never a guess from the setup's name - D56).
        Without the lab layer (identity None: Classic): the selected setup by name and street, as before."""
        if identity is not None:
            mid = identity.get("id")
            if not mid:
                why = identity.get("reason")
                out = {"id": None, "label": None, "basis": None,
                       "reason": ("Not connected - the map is shown after Connect" if why == "not connected" else
                                  f"Map not recognised right now ({identity.get('status')}: {why})")}
                self.last_id = None
                return out
            has = self.catalog.has(mid); start = identity.get("basis") == "startup"
            out = {"id": mid if has else None, "label": identity.get("label"), "basis": "startup" if start else "title",
                   "reason": ("Recognised when the bot started (not live)" if start else "Recognised by its map title")
                   + ("" if has else " - no geometry in the catalog for this map")}
            self.last_id = out["id"]
            return out
        return dict(self.resolve(pack))

    def _match(self, pack):
        try:
            cat = self.catalog
            want = (_key(pack.name), _key(getattr(pack, "region", "")))
            hits = [m for m in cat.valid()
                    if (_key(cat.maps[m].get("name")), _key(cat.maps[m].get("street"))) == want]
        except Exception as e:                       # a broken catalog never reaches the bot
            log.warning("map preview: catalog unavailable (%s)", e)
            return {"id": None, "label": None, "basis": None, "reason": "Map catalog unavailable"}
        if len(hits) == 1:
            return {"id": hits[0], "label": cat.label(hits[0]), "basis": "name",
                    "reason": "Matched by map name and street"}
        return {"id": None, "label": None, "basis": None,
                "reason": "No catalog picture for this map" if not hits else
                          f"{len(hits)} catalog maps have this name - no preview"}

    def payload(self, mid):
        """{"id", "label", "w", "h" (geometry), "img_w", "img_h" (picture), "png" (data URI), "floors", "ropes"} or None.
        Cached per map."""
        if mid is None:
            return None
        if mid in self._payloads:
            return self._payloads[mid]
        out = None
        try:
            cat = self.catalog; e = cat.maps[mid]
            png = (Path(cat.root) / e["png"]).read_bytes()
            if len(png) <= MAX_PNG_BYTES and png[:8] == b"\x89PNG\r\n\x1a\n":
                g = json.loads((Path(cat.root) / e["json"]).read_text(encoding="utf-8-sig"))
                iw, ih = struct.unpack(">II", png[16:24])          # PNG IHDR: the picture's real pixel size
                # geometry and picture share one pixel space without scaling, as in msbot.geometry; the catalog allows
                # a <= 1 px rounding difference between the declared w x h and the picture
                out = {"id": mid, "label": cat.label(mid), "w": g["w"], "h": g["h"], "img_w": iw, "img_h": ih,
                       "png": "data:image/png;base64," + base64.b64encode(png).decode("ascii"),
                       "floors": g.get("floors", []), "ropes": g.get("ropes", [])}
            else:
                log.warning("map preview: %s picture rejected (size or format)", mid)
        except Exception as e:
            log.warning("map preview: %s not loaded (%s)", mid, e)
        self._payloads[mid] = out
        return out
