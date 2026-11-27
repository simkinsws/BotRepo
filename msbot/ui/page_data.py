"""Read-only data for the React screens other than the Dashboard (UI migration milestone after phase 3).

One JSON-safe dict, built on the Qt main thread from the SAME objects the Qt pages read. Nothing here changes the
bot, and nothing is computed that the bot does not already have.
- maps: the selected map, its catalog preview reference, the geometry catalog with title evidence, the user
  calibration state and the geometry layer state.
- settings: the SettingsModel values (the alert channel only as set / not set: it is private), the farm settings
  (FarmConfig), the capture source and the profile.
- monsters: the profile's monsters as the Qt Monsters page shows them (picture, name, hunting, pose group,
  template size, threshold, feet). Pictures are cached per profile signature.
- logs: the last LOG_LINES lines of the log view, parsed like the Qt Logs page.
- diagnostics: the capture, the recognition table (the colours the Qt Diagnostics page maps to dots), the
  emergency stop and the geometry layer.

The StatusService publishes this at most once per second and only on change (pages channel)."""
import base64
import logging
from dataclasses import asdict

log = logging.getLogger("msbot.ui.page_data")
LOG_LINES = 200
GOOD, BAD = (205, 240, 205), (250, 215, 205)              # classic status-table colours (as the Qt Diagnostics page)


def _png_uri(img, max_w=200, max_h=90):
    import cv2
    import numpy as np
    bgr = np.ascontiguousarray(img[..., :3]); k = min(max_w / bgr.shape[1], max_h / bgr.shape[0], 4.0)
    im = cv2.resize(bgr, (max(1, int(bgr.shape[1] * k)), max(1, int(bgr.shape[0] * k))),
                    interpolation=cv2.INTER_NEAREST if k > 1 else cv2.INTER_AREA)
    ok, buf = cv2.imencode(".png", im)
    return "data:image/png;base64," + base64.b64encode(buf.tobytes()).decode("ascii") if ok else None


class PageData:
    def __init__(self, window, map_preview):
        self.w, self.mp = window, map_preview
        self._mon_sig, self._mon = None, []

    # ---------------------------------------------------------------- sections
    def maps(self):
        c = self.w.classic; f = c.farm
        pack = f.expected_map()
        cat = self.mp.catalog
        store = getattr(cat, "user_titles", None)
        rows = []
        for mid in sorted(cat.maps):
            e = cat.maps[mid]
            user = store.status("cosmic", mid) if store is not None and mid in store.map_ids("cosmic") else None
            rows.append({"id": mid, "label": cat.label(mid), "status": e.get("status"), "floors": e.get("floors"),
                         "ropes": e.get("ropes"), "warnings": len(e.get("warnings") or []),
                         "errors": len(e.get("errors") or []), "titles": sorted((e.get("titles") or {}).keys()),
                         "user_title": user})
        packs = getattr(f, "_all_packs", None) or []          # the packs the map guard already loaded (no reload)
        geo = getattr(c, "geometry", None); gt = getattr(c, "geo_title", None)
        return {"selected": None if pack is None else {"id": pack.id, "name": pack.name, "region": getattr(pack, "region", ""),
                                                        "status": getattr(pack, "status", ""), "title": pack.title is not None},
                "preview": self.mp.resolve(pack), "catalog": rows,
                "packs": [{"id": p.id, "name": p.name, "region": p.region, "status": p.status, "title": p.title is not None}
                          for p in packs],
                "geometry": None if geo is None else {"enabled": geo.enabled, "status": geo.status, "reason": geo.reason},
                "title_check": None if gt is None else {"status": gt.state.status, "map_id": gt.state.map_id},
                "lab": geo is not None}

    def settings(self):
        c = self.w.classic; f = c.farm
        v = c.settings_model.values()
        topic = v.pop("alert_topic", "")
        v["alert_channel"] = "set" if topic.strip() else "not set"      # the channel name itself is private
        return {"bot": v, "farm": {k: x for k, x in asdict(f.cfg).items() if isinstance(x, (int, float, str, bool, type(None)))},
                "capture": {"source": c.source_box.currentText(), "window_title": c.title_edit.text(),
                            "file": bool(getattr(c, "file_path", None))},
                "profile": c.profile.name}

    def monsters(self):
        from ..config import monster_key
        c = self.w.classic; p = c.profile; pack = c.farm.expected_map()
        sig = (p.name, tuple((m.name, m.enabled, m.threshold, m.feet_offset, m.group) for m in p.monsters),
               tuple(sorted(p.templates)), getattr(pack, "id", None))
        if sig != self._mon_sig:                              # pictures encoded once per configuration
            out = []
            for m in p.monsters:
                t = p.template(monster_key(m.name, "left"))
                t = t if t is not None else p.template(monster_key(m.name, "right"))
                pic = pack.photos.get(m.name) if pack is not None else None
                src = pic if pic is not None else t
                try:
                    uri = _png_uri(src) if src is not None else None
                except Exception as e:
                    log.warning("monster picture %s not encoded: %s", m.name, e); uri = None
                out.append({"name": m.name, "enabled": m.enabled, "group": m.group, "threshold": m.threshold,
                            "feet_offset": m.feet_offset, "template": f"{t.shape[1]}x{t.shape[0]}" if t is not None else None,
                            "picture": uri})
            self._mon_sig, self._mon = sig, out
        return {"profile": p.name, "list": self._mon, "hunted": sum(1 for m in p.monsters if m.enabled)}

    def logs(self):
        from .modern.logs_page import parse
        out, b = [], self.w.classic.log_view.document().lastBlock()
        while b.isValid() and len(out) < LOG_LINES:
            if b.text().strip():
                out.append(list(parse(b.text())))
            b = b.previous()
        return out[::-1]

    def diagnostics(self):
        c = self.w.classic; t = c.table; rows = []
        for i in range(t.rowCount()):
            cells = [t.item(i, j).text() if t.item(i, j) else "" for j in range(3)]
            bg = t.item(i, 1).background().color().getRgb()[:3] if t.item(i, 1) else None
            rows.append({"name": t.verticalHeaderItem(i).text(), "value": " - ".join(x for x in cells if x) or "-",
                         "state": "ok" if bg == GOOD else "bad" if bg == BAD else "none"})
        w = c.worker; r = w.latest() if w is not None and w.running else None
        geo = getattr(c, "geometry", None)
        return {"connected": bool(w is not None and w.running), "fps": round(r.fps, 1) if r is not None else None,
                "frame": list(r.obs.frame_size) if r is not None and getattr(r.obs, "frame_size", None) else None,
                "capture": r.obs.capture.value if r is not None else None,
                "source": c.source_box.currentText(), "window_title": c.title_edit.text(),
                "recognition": rows, "estop": {"latched": c.farm.estop.latched, "reason": c.farm.estop.reason},
                "geometry": None if geo is None else {"enabled": geo.enabled, "status": geo.status, "reason": geo.reason}}

    def build(self):
        out = {}
        for name in ("maps", "settings", "monsters", "logs", "diagnostics"):
            try:
                out[name] = getattr(self, name)()
            except Exception as e:                           # one broken section never hides the others or the bot
                log.warning("page data %s failed: %s", name, e); out[name] = {"error": str(e)}
        return out
