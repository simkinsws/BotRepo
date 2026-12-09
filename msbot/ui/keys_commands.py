"""Bridge commands of the Keyboard Mapping page (C-3, 2026-12-09; spec
C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/KEYBOARD_MAPPING_FUNCTIONAL_SPEC.md revision 3.3, sections 5.2-5.4; owner
decisions D-2, D-6 (a), D-7 (c)).

handlers(ctx) -> {"keys.<name>": fn}. Every command needs an open map (the bridge's phase rule) and obeys the open-prompt
rule; then each checks its own arguments. Nothing here presses a key, reads the screen or opens a file dialog; the
import commands (keys.capture / import_file / scan / import_drop) are NOT part of this package (D-3, D-4, C-7, C-9).

- keys.catalog {}: pushes (channel "keys_catalog") the layout table (ansi104.1: the 103 codes in wire order, F12 never
  a cell), the item catalog, both versions, the backend-name -> code table and the D-7 label rule. Both are PROVISIONAL
  until C-6 (msbot/assets/keys). Python is the single source the page encodes with.
- keys.state {}: pushes (channel "keys_state") the stored set as read from disk (msbot.character_keys.stored_set: rev 0 /
  -1 / n, roles, items with marks, stamps, calibration_changed), for rev 0 the keys in use today with their source
  (first_from), whether this data folder has a character profile, the role statuses, the allowed / fixed / reserved keys,
  the defaults, the open map's min_hp_pct, whether a run is active and the maps whose saved keys differ (spec 6.2).
- keys.save {target, layout, catalog, base_rev, attack_key, hp_potion_key, hp_potion_pct, items}: synchronous on the Qt
  thread, as onboarding.progress writes its record. Phases P0-P2 (character_keys.save). The reply's text is ALWAYS a
  JSON object with an `outcome`: `verified` is the normal return (ok: true, the values re-read from the file), and
  refused / not_saved / unverified are raised as Rejected(<json>) (ok: false, the command's id kept). The handler's own
  catch-all sits inside; the final raise is outside it.

P0 here (before character_keys.save): the data folder has a character profile (character_profile.enabled), no run is
active (the RUN_LOCKED rule), the exact arguments and versions, the D-7 label rule. The backend's rules on the open map's
configuration as the Start builds it (FarmPanel.window_cfg + the new roles: FarmConfig.validate, session_keys.problems
for combat and HP potions with MP stripped, the session's HP stop) run inside the save, after the stored revision."""
import json
import logging
from dataclasses import replace
from pathlib import Path

from .. import character_keys as CK
from .command_bridge import Rejected

log = logging.getLogger("msbot.ui.keys")

ANY_PHASE = False
CATALOG_CHANNEL = "keys_catalog"
STATE_CHANNEL = "keys_state"
RESERVED_KEYS = ("F12",)                 # the emergency stop: never assignable (estop_vk, S4 untouched)
COMMANDS = ("catalog", "state", "save")


def _no_args(a):
    if a != {}:
        raise Rejected("expected no arguments")


def _running(c):
    loop = getattr(getattr(c, "farm", None), "loop", None)
    return bool(loop is not None and loop.snapshot().running)


class KeysCommands:
    def __init__(self, ctx):
        self.ctx = ctx
        self.seq = 0

    # ------------------------------------------------------------------ sources
    def controller(self):
        c = self.ctx.controller
        if c is None:
            raise Rejected("open a map first")
        return c

    @staticmethod
    def today(c):
        """(attack key, HP potion key, HP potion level, label) the keys in use before the first save (spec 6.2): the
        Smart Patrol map's saved keys, else the window map's, else the defaults."""
        from .. import map_settings as MS
        f, cands = c.farm, []
        try:
            mid, _ = f.smart_patrol_map()
            if mid:
                cands.append(str(mid))
        except Exception:
            log.exception("keys: Smart Patrol map unknown")
        wid = getattr(c, "map_id", None)
        if wid and str(wid) not in cands:
            cands.append(str(wid))
        for m in cands:
            try:
                if MS.exists(c.store, m):
                    cfg = MS.load(c.store, m)[0]
                    if cfg.key_attack in CK.ATTACK_KEYS:
                        return cfg.key_attack, cfg.hp_potion_key, float(cfg.hp_potion_pct), f"map settings {m}"
            except Exception as e:
                log.warning("keys: the saved settings of map %s are unreadable (%s)", m, type(e).__name__)
        d = CK.DEFAULTS
        return d["attack_key"], d["hp_potion_key"], d["hp_potion_pct"], "defaults"

    @staticmethod
    def per_map(c):
        """The saved keys of every map setting and set-up of this data folder (session_keys._farm_files)."""
        from ..smart_patrol import session_keys as SK
        out = []
        for fp in SK._farm_files(c.store.root):
            try:
                v = json.loads(fp.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(v, dict):
                continue
            pct = v.get("hp_potion_pct", CK.DEFAULTS["hp_potion_pct"])
            out.append({"map": fp.parent.name, "kind": "map" if fp.parent.parent.name == "map_settings" else "setup",
                        "attack_key": v.get("key_attack", CK.DEFAULTS["attack_key"]),
                        "hp_potion_key": v.get("hp_potion_key", ""),
                        "hp_potion_pct": float(pct) if isinstance(pct, (int, float)) and not isinstance(pct, bool)
                        else None})
        return out

    @staticmethod
    def statuses(c):
        """When each role is used, from the session settings and the app approvals (spec 3)."""
        from ..smart_patrol import app_config as AC
        s = c.settings_model
        if not getattr(s, "sp_combat", False):
            attack = {"status": "off", "when": "not used now: Combat is Off (Farming)"}
        elif not AC.approved("APP_COMBAT_APPROVED"):
            attack = {"status": "not_approved", "when": "not used: combat is not approved in this version"}
        else:
            attack = {"status": "on", "when": "pressed in bursts while Combat is On"}
        if not getattr(s, "sp_hp_potions", False):
            hp = {"status": "off", "when": "not used now: HP potions are Off (Farming)"}
        elif not AC.approved("APP_POTIONS_APPROVED"):
            hp = {"status": "not_approved", "when": "not used: HP potions are not approved in this version"}
        else:
            hp = {"status": "on", "when": "pressed once when HP is below the level (no key: not used)"}
        return {"attack": attack, "hp_potion": hp,
                "mp_potion": {"status": "not_authorized", "when": "MP potions are not authorized"}}

    def state(self):
        from .. import character_profile as CP
        from ..smart_patrol.executor import ExecConfig
        from ..smart_patrol.session_keys import executor_keys
        from ..farm.config import POTION_KEY_NAMES
        from ..farm.input import SCAN
        c = self.controller()
        root, lay, cat = Path(c.store.root), CK.layout(), CK.catalog()
        s = CK.stored_set(root, lay, cat)
        detail = s.pop("detail")
        if detail:
            log.warning("keys: the keys file is unreadable (%s)", detail)
        if s["rev"] == 0:
            a, h, p, label = self.today(c)
            s.update(attack_key=a, hp_potion_key=h, hp_potion_pct=p, first_from=label)
        x = ExecConfig()
        current = (s["attack_key"], s["hp_potion_key"], s["hp_potion_pct"])
        maps = self.per_map(c)
        self.seq += 1
        s.update(seq=self.seq, profile=CP.enabled(c.store), error=CK.UNREADABLE_TEXT if s["rev"] == -1 else None,
                 roles=self.statuses(c),
                 allowed={"attack": [k for k in CK.ATTACK_KEYS if k not in executor_keys(x)],
                          "hp_potion": list(POTION_KEY_NAMES)},
                 fixed={"left": x.key_left, "right": x.key_right, "up": x.key_up, "down": x.key_down,
                        "jump": x.key_jump},
                 reserved=list(RESERVED_KEYS), pressable=list(SCAN), codes=dict(CK.BACKEND_CODE),
                 defaults=dict(CK.DEFAULTS), min_hp_pct=float(c.farm.window_cfg().min_hp_pct), max_hp_pct=CK.MAX_PCT,
                 running=_running(c), maps=maps,
                 differs=[] if s["rev"] == -1 else
                 [m["map"] for m in maps if (m["attack_key"], m["hp_potion_key"], m["hp_potion_pct"]) != current])
        return s

    def _push_state(self):
        try:
            self.ctx.push(STATE_CHANNEL, self.state())
        except Exception:
            log.exception("keys: the state could not be sent to the page")

    def check(self, c, r):
        """The backend's own rules on the open map's configuration with Roles r, as the Start builds it (K-4): None, or
        (code, reason)."""
        from ..smart_patrol import session_keys as SK
        from ..smart_patrol.executor import ExecConfig, SessionLimits
        cfg = CK.apply(c.farm.window_cfg(), r)
        try:
            cfg.validate()
        except ValueError as e:
            return "configuration", str(e)
        x, plain = ExecConfig(allow_attack=True, key_attack=r.attack_key), replace(cfg, mp_potion_key="")
        why = SK.problems(x, plain, combat=True)
        if r.hp_potion_key:
            why += [w for w in SK.problems(x, plain, potions=True) if w not in why]
            if r.hp_potion_pct <= SessionLimits().min_hp_pct:
                why.append(f"the HP potion level ({r.hp_potion_pct:.0f} %) is at or below the HP safety stop "
                           f"({SessionLimits().min_hp_pct:.0f} %)")
        return ("configuration", "; ".join(why)) if why else None

    def _save(self, a):
        """P0 up to the call of character_keys.save (which never raises). Every exit is an outcome dict."""
        from .. import character_profile as CP
        try:
            c = self.ctx.controller
            if c is None:
                return CK.refused("no_map", "open a map first")
            if not CP.enabled(c.store):
                return CK.refused("no_profile", "This data folder has no character profile")
            if _running(c):
                return CK.refused("running", "stop farming first")
            lay, cat = CK.layout(), CK.catalog()
            req = CK.check_args(a, lay, cat)
            first = self.today(c)[3]
        except CK.Refusal as e:
            return e.reply()
        except Exception as e:
            log.exception("keys.save: the check failed")
            return CK.refused("internal", f"internal error {type(e).__name__}; nothing was written")
        return CK.save(Path(c.store.root), req, lay, cat, check=lambda r: self.check(c, r), first_from=first)

    # ------------------------------------------------------------------ commands
    def keys_catalog(self, a):
        _no_args(a)
        lay, cat = CK.layout(), CK.catalog()
        self.ctx.push(CATALOG_CHANNEL, {
            "layout": {"version": lay.version, "codes": list(lay.codes)},
            "catalog": {"version": cat.version, "items": [x.to_json() for x in cat.items]},
            "codes": dict(CK.BACKEND_CODE), "reserved": list(RESERVED_KEYS),
            "attack_label": {"functions": sorted(CK.ATTACK_LABEL_FUNCTIONS), "kinds": sorted(CK.ATTACK_LABEL_KINDS),
                             "skill_advisory": CK.ATTACK_SKILL_ADVISORY},
            "provisional": True})
        return f"catalog sent ({lay.version}, {cat.version})"

    def keys_state(self, a):
        _no_args(a)
        self.ctx.push(STATE_CHANNEL, self.state())
        return "state sent"

    def keys_save(self, a):
        out = self._save(a)
        if out.get("outcome") == "verified":
            log.info("keys.save: verified, rev %s", out.get("rev"))
            self._push_state()
            return json.dumps(out)
        log.warning("keys.save: %s (%s)", out.get("outcome"), out.get("reason"))
        raise Rejected(json.dumps(out))


def handlers(ctx):
    """The keys.* commands for CommandBridge.extend (one KeysCommands per shell; the handlers are its bound methods)."""
    k = KeysCommands(ctx)
    return {f"keys.{n}": getattr(k, f"keys_{n}") for n in COMMANDS}
