"""Read-only data for the React screens other than the Dashboard (UI migration milestone after phase 3).

One JSON-safe dict, built on the Qt main thread from the SAME objects the Qt pages read. Nothing here changes the
bot, and nothing is computed that the bot does not already have.
- maps: the selected map, its catalog preview reference, the geometry catalog with title evidence, the user
  calibration state and the geometry layer state.
- settings: the SettingsModel values (the alert channel only as set / not set: it is private), the farm settings
  (FarmConfig), the capture source, the profile and the game client (msbot.client.describe()).
- monsters: the profile's monsters as the Qt Monsters page shows them (picture, name, hunting, pose group,
  template size, threshold, feet). Pictures are cached per profile signature.
- logs: the last LOG_LINES lines of the log view, parsed like the Qt Logs page.
- diagnostics: the capture, the recognition table (the colours the Qt Diagnostics page maps to dots), the
  emergency stop and the geometry layer.
- farming: edges, the character's minimap x and the Qt Farming page's own messages, combat values (SettingsModel),
  emergency stop.
- K-5 (Keyboard Mapping, D-2): while the character's keys file is in force (msbot.character_keys) the attack key shown
  (farming.combat, settings.bot) and Smart Patrol's HP potion are the character's role keys, read once per change of
  the file (its stamp); an unreadable file shows null plus keys_note, never the combo's value; settings.farm then
  omits the inactive per-map key fields.
- 0.1.6 C1: farming.combat_skill, the "Combat skill" control's data (combat_config.page), read once per change of
  combat.json or the keys file; null without a character profile. Display only: nothing presses the skill in C1.
- alerts: the phone channel as on / off and valid / invalid (never the name); v0.1.7: the notification preferences and
  the last notification's delivery status.

The StatusService publishes this at most once per second and only on change (pages channel)."""
import base64
import logging
from dataclasses import asdict

log = logging.getLogger("msbot.ui.page_data")
# K-5: the per-map key fields, inactive while the character's keys file is in force (not shown in settings.farm)
MAP_KEY_FIELDS = ("key_attack", "hp_potion_key", "hp_potion_pct", "mp_potion_key", "mp_potion_pct")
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


from .. import client as game_client  # noqa: E402
from ..maplib import UNKNOWN_MAP_ID as UNKNOWN_SETUP  # noqa: E402

def _identity(c):
    """A1/A2: the one displayed map identity (MainWindow.map_identity), or None."""
    fn = getattr(c, "map_identity", None)
    return fn() if callable(fn) else None


def _sp_status(c):
    """0.1.3: Smart Patrol's map and how it is known (map_facts.sp_status: recognised / chosen by hand, not verified /
    wrong / no map data, with the map's four facts) while a Smart Patrol mode is chosen or running AND the window shows
    the catalog identity (map_facts.cosmic_view: the lab or an identified Cosmic client); None otherwise - a FarmLoop
    mode, Classic or a client not identified keep the legacy setup lines (a release build is always in a Smart Patrol
    mode). Display only; never raises."""
    from ..settings_model import SMART_PATROL_MODES
    try:
        f = c.farm; loop = getattr(f, "loop", None)
        snap = loop.snapshot() if loop is not None else None
        mode = snap.mode if snap is not None and snap.running else getattr(getattr(c, "settings_model", None), "mode", None)
        if mode not in SMART_PATROL_MODES:
            return None
        from .. import map_facts as MF
        return MF.sp_status(c)
    except Exception:
        log.exception("Smart Patrol map status unreadable (display only)")
        return None


def basic_range_px():
    """INV-79 (0.1.6 C1): the basic attack's range in px, as the combat profile labels it built-in (the generic profile
    has the same value), shown read-only in customer builds; None when it cannot be read. Read only."""
    from .. import combat_profile as P
    try:
        v = P.value(P.profile().entry(P.BASIC), "range_px")
        return v.value if v is not None else None
    except Exception as e:
        log.warning("basic attack range unreadable: %s", e)
        return None


class PageData:
    def __init__(self, window, map_preview, customerPresentation=None):
        from .. import release
        self.w, self.mp = window, map_preview
        self.customerPresentation = (release.customer_presentation() if customerPresentation is None
                                     else bool(customerPresentation))
        self._mon_sig, self._mon = None, []

    # ---------------------------------------------------------------- sections
    def maps(self):
        c = self.w.classic; f = c.farm
        pack = f.expected_map()
        cat = self.mp.catalog
        store = getattr(cat, "user_titles", None)
        # the geometry layer as a lab display (its toggle exists); since F-13 completion the layer object exists in
        # every configuration (Smart Patrol's overlay), but the maps page's geometry / calibration rows stay lab-only
        geo = getattr(c, "geometry", None) if getattr(c, "geometry_chk", None) is not None else None
        client = getattr(c, "GEO_CLIENT", None) if geo is not None else None   # the controller's own client, if any
        rows = []
        for mid in sorted(cat.maps):
            e = cat.maps[mid]
            user = (store.status(client, mid) if store is not None and client and mid in store.map_ids(client)
                    else None)
            rows.append({"id": mid, "label": cat.label(mid), "status": e.get("status"), "floors": e.get("floors"),
                         "ropes": e.get("ropes"), "warnings": len(e.get("warnings") or []),
                         "errors": len(e.get("errors") or []), "titles": sorted((e.get("titles") or {}).keys()),
                         "user_title": user})
        packs = getattr(f, "_all_packs", None) or []          # the packs the map guard already loaded (no reload)
        gt = getattr(c, "geo_title", None)
        return {"selected": None if pack is None else {"id": pack.id, "name": pack.name, "region": getattr(pack, "region", ""),
                                                        "status": getattr(pack, "status", ""), "title": pack.title is not None,
                                                        "unknown": pack.id == UNKNOWN_SETUP},
                "observed": c.map_observed() if callable(getattr(c, "map_observed", None)) else None,
                "identity": _identity(c),
                "preview": self.mp.resolve_map(_identity(c), pack), "catalog": rows,
                "packs": [{"id": p.id, "name": p.name, "region": p.region, "status": p.status, "title": p.title is not None}
                          for p in packs],
                "geometry": None if geo is None else {"enabled": geo.enabled, "status": geo.status, "reason": geo.reason},
                "title_check": None if gt is None else {"status": gt.state.status, "map_id": gt.state.map_id},
                "lab": geo is not None,
                "smart_patrol": _sp_status(c)}

    def character_keys(self):
        """K-5: (roles, keys_note, in force) of the character's keys file, read once per change of its stamp (NIT-2):
        no file -> (None, None, False); unreadable -> (None, USER_TEXT, True), the parser's detail in the log."""
        from .. import character_keys as CK
        root = self.w.classic.store.root
        st = CK.stamp(root)
        if st is None:
            return None, None, False
        key = (str(root), st)
        if getattr(self, "_ck_key", None) != key:
            try:
                r, note = CK.roles_in(root), None
            except CK.CharacterKeysError as e:
                log.warning("character keys unreadable: %s", e)
                r, note = None, CK.USER_TEXT
            if r is None and note is None:                     # removed since the stamp was read
                return None, None, False
            self._ck_key, self._ck = key, (r, note)
        r, note = self._ck
        return r, note, True

    def _attack_key(self, v):
        """(attack key shown, keys_note): the character's while its keys file is in force (null when unreadable),
        else the session combo's value."""
        r, note, force = self.character_keys()
        return (r.attack_key if r is not None else None, note) if force else (v["attack_key"], None)

    def settings(self):
        c = self.w.classic; f = c.farm
        v = c.settings_model.values()
        topic = v.pop("alert_topic", "")
        v["alert_channel"] = "set" if topic.strip() else "not set"      # the channel name itself is private
        v["attack_key"], v["keys_note"] = self._attack_key(v)
        v["basic_range_px"] = basic_range_px()             # INV-79: what a customer build shows as "Range: automatic"
        hide = MAP_KEY_FIELDS if self.character_keys()[2] else ()
        return {"bot": v, "farm": {k: x for k, x in asdict(f.cfg).items()
                                   if isinstance(x, (int, float, str, bool, type(None))) and k not in hide},
                "capture": {"source": c.source_box.currentText(), "window_title": c.title_edit.text(),
                            "file": bool(getattr(c, "file_path", None))},
                "profile": self._setup_profile(c, v),          # BL-07 (0.1.7): the Dashboard's "Map settings" name
                "character": self.character(),
                "client": game_client.describe(),               # the Game client card (msbot.client)
                "rb8": None if self.customerPresentation else self.rb8(),
                "run_logs": self.run_logs()}                    # 0.1.6 D-2: the "Detailed run logs" switch

    def _setup_profile(self, c, v):
        """BL-07 (0.1.7): Settings' "Setup (profile)" row names the same setup as the Dashboard's "Map settings" row. In a
        Smart Patrol mode that is the map whose settings the window holds (status_service._setup_for), never the legacy
        "unknown_map" setup, which read "No farming setup"; None (shown "—") when no map is held. Other modes: the
        legacy profile, unchanged. Display only."""
        from ..settings_model import SMART_PATROL_MODES
        if v.get("mode") not in SMART_PATROL_MODES:
            return c.profile.name
        from .status_service import _setup_for
        s = _setup_for(c, v["mode"], None)
        return s["name"] if s else None

    def run_logs(self):
        """0.1.6 D-2, display only: the user's saved choice ("setting": true / false / null = never chosen), what the
        NEXT Start uses by msbot.release.detailed_diagnostics ("on", "why"), the consent text the switch asks for, and
        whether a run is going (it keeps the mode it started with). None when it cannot be read."""
        from .. import release
        try:
            c = self.w.classic
            f = c.store.root / "config.json"
            try:
                st = f.stat(); key = (st.st_mtime_ns, st.st_size)
            except OSError:
                key = None
            if getattr(self, "_diag_key", ()) != key:             # config.json read again only when it changed
                self._diag_key, self._diag_setting = key, release.load_detailed(c.store)
            setting = self._diag_setting
            on, why = release.detailed_diagnostics(setting)
            loop = c.farm.loop
            return {"on": on, "why": why, "setting": setting, "consent": release.DETAILED_CONSENT,
                    "running": bool(loop is not None and loop.snapshot().running)}
        except Exception as e:
            log.warning("detailed diagnostics state unreadable: %s", e)
            return None

    def rb8(self):
        """R-B8 diagnostics state (lab only; None elsewhere): chosen, running, last map / status / references /
        boxes / detection time. Display only."""
        c = self.w.classic
        if self.customerPresentation:
            return None
        if getattr(c, "rb8_chk", None) is None:
            return None
        d = getattr(c, "rb8", None); r = d.latest() if d is not None and d.running else None
        return {"available": True, "running": bool(d is not None and d.running),
                "error": getattr(d, "error", None) if d is not None else None,
                "map": r.map_id if r else None, "status": r.status if r else None, "refs": r.refs if r else None,
                "boxes": len(r.monsters) if r else None, "ms": round(r.ms) if r else None}

    def character(self):
        """Step 4: the map-independent character profile (status only; thumbnails of the visual references)."""
        from .. import character_profile as CP
        c = self.w.classic
        return CP.status(c.store, c.profile) if CP.enabled(c.store) else None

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
        from .log_parse import parse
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
        geo = getattr(c, "geometry", None) if getattr(c, "geometry_chk", None) is not None else None   # lab display
        return {"connected": bool(w is not None and w.running), "fps": round(r.fps, 1) if r is not None else None,
                "frame": list(r.obs.frame_size) if r is not None and getattr(r.obs, "frame_size", None) else None,
                "capture": r.obs.capture.value if r is not None else None,
                "source": c.source_box.currentText(), "window_title": c.title_edit.text(),
                "file": getattr(c, "file_path", None), "scale": c.scale_chk.isChecked(),
                "source_index": c.source_box.currentIndex(),
                "recognition": rows, "estop": {"latched": c.farm.estop.latched, "reason": c.farm.estop.reason},
                "geometry": None if geo is None else {"enabled": geo.enabled, "status": geo.status, "reason": geo.reason}}

    def farming(self):
        """As the Qt Farming page: edges, position, the same messages, combat values (model), emergency stop."""
        c = self.w.classic; f = c.farm; cfg = f.cfg; v = c.settings_model.values()
        o = f._obs() if c.worker is not None else None
        x = float(o.marker[0]) if o is not None and o.marker is not None else None
        inside = (None if None in (cfg.left_bound, cfg.right_bound, x)
                  else cfg.left_bound - 1 <= x <= cfg.right_bound + 1)
        if cfg.left_bound is None or cfg.right_bound is None:
            where = "Stand at each end of your platform in the game and set the LEFT and RIGHT edges."
        elif x is None:
            where = "Your position (the dot) shows while the bot is connected to the game."
        else:
            where = ("You are inside the farming area." if inside else
                     "You are OUTSIDE the farming area - the bot walks back in first.")
        saved = f._bounds_key(cfg) == f._saved_bounds
        none = cfg.left_bound is None and cfg.right_bound is None
        saved_msg = None if (saved and none) else (("Edges saved" if saved else "Edges changed - press Save farm settings "
                                                    "to keep them") if not none else
                                                   "Edges cleared - press Save farm settings to keep this")
        return {"area": {"left": cfg.left_bound, "right": cfg.right_bound, "x": x, "left_y": cfg.left_bound_y,
                         "right_y": cfg.right_bound_y},
                "inside": inside, "where": where, "saved": saved, "saved_msg": saved_msg,
                "combat": dict(zip(("attack_key", "keys_note"), self._attack_key(v)),
                               attack_range_px=v["attack_range_px"], platform_tol_px=v["platform_tol_px"]),
                "keys": [f.attack_key.itemData(i) for i in range(f.attack_key.count())],   # the Qt combo's choices
                "estop": {"latched": f.estop.latched, "reason": f.estop.reason},
                # step 6: whose values these are vs the map the game shows now (never switched automatically)
                "values_for": c.settings_map() if callable(getattr(c, "settings_map", None)) else None,
                "observed": c.map_observed() if callable(getattr(c, "map_observed", None)) else None,
                "identity": _identity(c),
                "identity_values": self.identity_values(),
                "smart_patrol": self.smart_patrol(),
                "combat_skill": self.combat_skill()}

    def combat_skill(self):
        """0.1.6 C1: the "Combat skill" control's data (combat_config.page: the saved setting, its Keyboard Mapping
        lookup, the choices, the ranges with their source labels, the basic attack's range, the MP potion lookup), read
        once per change of combat.json or the keys file (their stamps). None without a character profile or when it
        cannot be read (logged; the page then shows no control). Read only."""
        from .. import character_keys as CK
        from .. import character_profile as CPF
        from .. import combat_config as CC
        from .. import combat_profile as P
        key = None
        try:
            store = self.w.classic.store
            if not CPF.enabled(store):
                return None
            root = store.root
            key = (str(root), CC.stamp(root), CK.stamp(root))
            if getattr(self, "_cs_key", None) != key:
                self._cs_key, self._cs = None, None
                self._cs = CC.page(root, P.profile(), CK.catalog(), CK.layout().codes)
                self._cs_key = key
            return self._cs
        except Exception as e:
            # cached with its key (as smart_patrol's unreadable keys): logged once per change of either file
            log.warning("combat skill data unreadable: %s", e)
            self._cs_key, self._cs = key, None
            return None

    def smart_patrol(self):
        """F-13 completion: the Smart Patrol session settings for the Farming page - the minutes, the five capabilities
        (on / off, approved for the app), the HP potion key and level of the map Smart Patrol would run on (that map's
        settings: what the run reads), MP potions as the app's MP state, and whether a run is active (then every change is
        refused). Read only. 0.1.6 settings: the potion also carries that map's MP potion level ("mp_pct"; 0.1.6 key
        scope P2: only the FALLBACK - a run uses the character's saved level, combat_config.page "mp_potion_pct", and
        this one only while none is saved, assembly.combat_extras); "mp_potions" follows app_config.mp_text (the live
        constant AND the run authorization)."""
        from ..farm.config import POTION_KEY_NAMES
        from ..smart_patrol import app_config as AC
        c = self.w.classic; f = c.farm; v = c.settings_model.values()
        caps = [{"name": "sp_" + cap, "label": label, "on": bool(v.get("sp_" + cap)), "approved": AC.approved(const)}
                for cap, const, label in AC.CAPABILITIES]
        mid, why = f.smart_patrol_map() if callable(getattr(f, "smart_patrol_map", None)) else (None, None)
        potion = None
        if mid:
            from .. import character_keys as CK
            from .. import map_settings as MS
            try:                                                   # review minor 6: an unreadable map setting shows a
                fp = MS.folder(c.store, mid) / "farm.json"         # fallback state, never an error in the page
                key = (mid, fp.stat().st_mtime_ns if fp.is_file() else None, CK.stamp(c.store.root))
                if getattr(self, "_sp_key", None) != key:          # read once per map / per save (K-5: or keys file)
                    self._sp_key = None
                    cfg, src = MS.load(c.store, mid)
                    try:
                        roles = CK.roles(c.store)                  # K-5: the character's keys while in force
                    except CK.CharacterKeysError as e:
                        # review NIT 1: cached with its key, so an unreadable keys file is read and logged once per
                        # change of either file (the key holds both stamps), not on every page tick
                        log.warning("Smart Patrol: the character's keys are unreadable: %s", e)
                        self._sp_key, self._sp_pot = key, None
                    else:
                        if roles is not None:
                            cfg, src = CK.apply(cfg, roles), CK.SOURCE
                        self._sp_key, self._sp_pot = key, {"key": cfg.hp_potion_key, "pct": cfg.hp_potion_pct,
                                                           "attack_key": cfg.key_attack, "source": src,
                                                           "mp_pct": cfg.mp_potion_pct}   # P2: the fallback MP level
                if self._sp_pot is None:                           # the character's keys file is unreadable
                    why = (f"Your character's keys could not be read ({CK.CharacterKeysError.__name__}); the HP potion "
                           f"setting is not shown. Smart Patrol refuses to start until they can be read.")
                else:
                    potion = dict(self._sp_pot, map=mid, label=f._map_label(mid) if hasattr(f, "_map_label") else mid)
            except Exception as e:
                log.warning("Smart Patrol map settings of %s unreadable: %s", mid, e)
                self._sp_key = None; potion = None
                why = (f"The saved settings of this map could not be read ({type(e).__name__}); the HP potion "
                       f"setting is not shown. Smart Patrol refuses to start until they can be read.")
        loop = f.loop
        return {"minutes": v.get("sp_minutes"), "capabilities": caps, "potion": potion, "potion_keys": list(POTION_KEY_NAMES),
                "map_refusal": why, "mp_potions": AC.mp_text(),            # 0.1.6 C2: from MP_POTION_LIVE_APPROVED
                "running": bool(loop is not None and loop.snapshot().running),
                "max_minutes": int(AC.MAX_SECONDS // 60), "min_minutes": int(AC.MIN_SECONDS // 60),
                "presets": list(AC.PRESET_MINUTES)}                # 0.1.6 D-1: the ONE preset list (app_config)

    def identity_values(self):
        """Step 7: the DISPLAYED map's own saved values (or its defaults) when they are not the values the bot holds -
        read only (map_settings.peek); the active configuration is never changed. None when not applicable."""
        c = self.w.classic
        ident = _identity(c); held = c.settings_map() if callable(getattr(c, "settings_map", None)) else None
        mid = ident.get("id") if ident else None
        if not mid or (held is not None and held["id"] == mid):
            return None
        from .. import map_settings as MS
        f = MS.folder(c.store, mid) / "farm.json"
        key = (mid, f.stat().st_mtime_ns if f.is_file() else None)
        if getattr(self, "_iv_key", None) != key:                 # read once per map / per save
            cfg, src = MS.peek(c.store, getattr(c, "GEO_CLIENT", None), mid)
            self._iv_key, self._iv = key, {"id": mid, "label": ident.get("label"), "source": src,
                                           "area": {"left": cfg.left_bound, "right": cfg.right_bound,
                                                    "left_y": cfg.left_bound_y, "right_y": cfg.right_bound_y}}
        return self._iv

    def alerts(self):
        """As the Qt Alerts page, without the channel name (private): on / off and whether the name is valid. v0.1.7:
        the notification preferences (run_notices.prefs), the periodic status choices and the delivery status of the
        last notification (run_notices.Delivery: kind, label, at, state "sending" / "sent" / "failed", detail)."""
        from .. import notify
        from .. import run_notices as RN
        f = self.w.classic.farm
        t = self.w.classic.settings_model.alert_topic.strip()
        prefs = f.notify_prefs() if callable(getattr(f, "notify_prefs", None)) else None
        delivery = getattr(f, "delivery", None)
        return {"channel": "set" if t else "not set", "valid": bool(t) and notify.valid_topic(t),
                "last_test": getattr(self.w, "_alert_test", None), "prefs": prefs,
                "status_minutes": list(RN.STATUS_MINUTES),
                "last": delivery.last() if delivery is not None else None}

    def build(self):
        out = {}
        for name in ("maps", "settings", "monsters", "logs", "diagnostics", "farming", "alerts"):
            try:
                out[name] = getattr(self, name)()
            except Exception as e:                           # one broken section never hides the others or the bot
                log.warning("page data %s failed: %s", name, e); out[name] = {"error": str(e)}
        return out
