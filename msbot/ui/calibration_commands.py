"""Bridge commands of the React calibration and Monster Wizard screens (V1 React UI, 2026-12-07).

handlers(ctx) -> {"calib.<name>": fn, "monster.<name>": fn}, fn(args: dict) -> detail str. The React shell registers
them with CommandBridge.extend, so they pass the bridge's checks (local page, size <= 2000 characters, rate limit,
JSON shape, a map open, no open prompt) and its audit. Every handler then checks its own arguments strictly (types,
ranges, a rectangle inside the frame) and raises Rejected for anything else: nothing is done then.

ctx (msbot/ui/shell/host.py ExtensionContext): .controller = the classic MainWindow of the open map (read on every
call; a session opened for another controller is dropped), .push(channel, payload), .prompts = msbot.ui.prompts.

The logic is the developer window's, unchanged: msbot.calibration_flow.CalibrationFlow and
msbot.monster_flow.MonsterWizardFlow (the Qt dialogs use the same flows). This module only checks the commands,
asks the flows' questions through ctx.prompts (fail closed: no explicit "yes" = no), sends the state to the page and,
on Save, does what the main window does after its dialog's OK: the controller's profile, the engine's profile and the
controller's own save_profile(). A failure is reported to the page, never raised into the bot. No gameplay command,
no key: the Monster Wizard stops farming when it opens, as the main window's wizard did.

Pictures go to the page in memory only (PNG data URIs); nothing is written to disk except the saved profile.

Channels:
- "calib": the calibration state (full on open / calib.state; afterwards only what changed, keys merge on the page);
- "monster": the Monster Wizard state (the same rule);
- "calib_live": the live check's result (calib.live, calib.live_done; 0.1.3 W2a).
Questions and save results that come after a command's reply arrive on the same channels.

Live check (0.1.3 W2a, read only): after Save the running engine works with the new templates from its next frame
(_save_profile: the controller's profile and engine.set_profile, the engine the VisionWorker runs). The user turns
left and right; calib.live reads what the app ALREADY computed - the VisionWorker's latest result and its engine's
learned name-tag offsets - with no capture, no picture and no recognition of its own, and counts the frames seen with
the saved templates. calib.live_done writes that count as ONE text line (CALIBRATION_LIVE_CHECK) to the app log. No
threshold and no pass / fail: the numbers are shown and recorded; the user judges the picture."""
import base64
import logging
import math
import statistics
import time

import cv2
import numpy as np

from ..calibration_flow import (ADD_PROMPT, METHODS, MINIMAP_MODES, NAME_PROMPT, POINT_TARGETS, SPINS, TARGET_HOW,
                                TARGET_KEYS, TARGET_SHORT, TARGETS, TIP, CalibrationFlow, name_summary, player_summary,
                                short_name)
from ..config import character_key
from ..monster_flow import RECORD_S, SAMPLE_S, STEPS, MonsterWizardFlow
from .command_bridge import Rejected

log = logging.getLogger("msbot.ui.calibration_commands")

MAX_FRAME_W = 1920                # a wider frame is scaled down for the page (the selection stays in frame pixels)
MAX_SHOTS_W = 720                 # the Monster Wizard's screenshot grids, as the dialog shows them
NAME_MAX = 40                     # msbot.config.NAME_RE allows at most 40 characters
CONNECT_FIRST = "Connect to the game first (Connect on the Dashboard) so there is a frame to calibrate on."
CONNECT_WIZARD = "Connect to the game first (Connect on the Dashboard) so the wizard can see the game."
CONNECT_LIVE = "Connect to the game first (Connect on the Dashboard) so the bot can see your character."
LIVE_CHANNEL = "calib_live"
LIVE_KEYS = (character_key("left"), character_key("right"), character_key("name"))
LIVE_COUNTS = ("frames", "found_left", "found_right", "other", "ambiguous", "name_left", "name_right")
LEARNED_MIN = 3                   # the engine uses a learned name offset from 3 values on (engine._learned_name_offsets)


# ---------------------------------------------------------------------------------------------- helpers
def png_uri(bgr, max_w=None):
    """(data URI, scale): the picture as an in-memory PNG, scaled down to max_w when wider."""
    img = np.ascontiguousarray(bgr[..., :3] if bgr.ndim == 3 else bgr)
    scale = 1.0
    if max_w and img.shape[1] > max_w:
        scale = max_w / img.shape[1]
        img = cv2.resize(img, (max_w, max(1, int(round(img.shape[0] * scale)))), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".png", img)
    if not ok:
        raise ValueError("picture could not be encoded")
    return "data:image/png;base64," + base64.b64encode(buf.tobytes()).decode("ascii"), scale


def _frame_payload(seq, bgr):
    src, scale = png_uri(bgr, MAX_FRAME_W)
    return {"id": seq, "width": int(bgr.shape[1]), "height": int(bgr.shape[0]), "scale": scale, "src": src}


def _keys(a, required=(), optional=()):
    if not isinstance(a, dict) or not set(required) <= set(a) or set(a) - set(required) - set(optional):
        raise Rejected("expected " + (", ".join(required) if required else "no arguments")
                       + (f" (optional: {', '.join(optional)})" if optional else ""))


def _int(v, lo, hi, what):
    if not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= hi:
        raise Rejected(f"{what}: a whole number {lo}..{hi}")
    return v


def _rect(a, frame):
    """x1, y1, x2, y2 in frame pixels, inside the frame, at least 2x2 (as a drag on the canvas)."""
    _keys(a, ("x1", "y1", "x2", "y2"))
    h, w = frame.shape[:2]
    x1, x2 = _int(a["x1"], 0, w, "x1"), _int(a["x2"], 0, w, "x2")
    y1, y2 = _int(a["y1"], 0, h, "y1"), _int(a["y2"], 0, h, "y2")
    if x2 - x1 < 2 or y2 - y1 < 2:
        raise Rejected("rectangle: x2 >= x1 + 2 and y2 >= y1 + 2")
    return x1, y1, x2, y2


def _point(a, frame):
    _keys(a, ("x", "y"))
    h, w = frame.shape[:2]
    return _int(a["x"], 0, w - 1, "x"), _int(a["y"], 0, h - 1, "y")


def _name(a):
    _keys(a, ("name",))
    n = a["name"]
    if not isinstance(n, str) or len(n) > NAME_MAX or any(not c.isprintable() for c in n):
        raise Rejected(f"name: at most {NAME_MAX} printable characters")
    return n


def _number(v, name):
    lo, hi, _, _ = SPINS[name]
    if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v) or not lo <= v <= hi:
        raise Rejected(f"{name}: a number {lo}..{hi}")
    return float(v)


def _farming(c):
    f = getattr(c, "farm", None)
    loop = getattr(f, "loop", None) if f is not None else None
    try:
        return loop is not None and loop.snapshot().running
    except Exception:                                       # unknown state: treat as running (fail closed)
        return True


# ---------------------------------------------------------------------------------------------- live check (read only)
def _connected(worker):
    try:
        return worker is not None and bool(worker.running)
    except Exception:
        return False


def _value(v):
    return getattr(v, "value", v)


def _learned(engine):
    """The name-tag offsets (name centre - head x) the running engine learned this session from direct head matches,
    per facing: their median once the engine itself uses them (LEARNED_MIN values), else None; and how many."""
    out = {"left": None, "right": None, "n_left": 0, "n_right": 0}
    d = getattr(engine, "_name_dx", None)
    if not isinstance(d, dict):
        return out
    for f in ("left", "right"):
        try:
            v = [float(x) for x in tuple(d.get(f) or ())]
        except Exception:                                   # changed by the vision thread while read: next poll
            continue
        out["n_" + f] = len(v)
        if len(v) >= LEARNED_MIN:
            out[f] = round(statistics.median(v), 1)
    return out


def _template_refs(profile):
    try:
        return tuple(profile.template(k) for k in LIVE_KEYS)
    except Exception:
        return None


def _same_refs(a, b):
    return a is not None and b is not None and len(a) == len(b) and all(x is y for x, y in zip(a, b))


def _templates_current(c, engine):
    """True when the running engine works with the controller's head and name templates (a saved calibration is
    handed over at the engine's next frame: set_profile -> _pending -> applied at the start of process)."""
    if engine is None or getattr(engine, "_pending", None) is not None:
        return False
    return _same_refs(_template_refs(getattr(engine, "profile", None)), _template_refs(getattr(c, "profile", None)))


def _live_read(c, worker):
    """(payload, observation or None, templates current): the running engine's latest result, read only, fail-soft."""
    out = {"connected": True, "frame_id": None, "age_ms": None, "status": None, "player": None, "name": None,
           "name_dx_learned": _learned(None), "templates_current": False}
    try:
        eng = getattr(worker, "engine", None)
        r = worker.latest()
        o = getattr(r, "obs", None)
        got = {"name_dx_learned": _learned(eng), "templates_current": _templates_current(c, eng)}
        if o is not None:
            thr = getattr(getattr(getattr(eng, "profile", None), "character", None), "name_threshold", None)
            got.update(frame_id=int(o.frame_id), age_ms=int(round(max(0.0, time.monotonic() - o.t) * 1000)),
                       status=_value(o.player_status), player=player_summary(o), name=name_summary(o, thr))
        out.update(got)
        return out, o, got["templates_current"]
    except Exception:
        log.exception("calib.live: the running engine's result could not be read")
        return out, None, False


def live_check_line(profile_name, counts, learned):
    """The ONE log line of a finished live check: what was seen, as text (no threshold, no verdict)."""
    def dx(f):
        v = learned[f]
        return ("-" if v is None else f"{v:+.1f}") + f" (n={learned['n_' + f]})"
    lr = (learned["left"], learned["right"])
    asym = "-" if None in lr else f"{lr[0] - lr[1]:.1f}"
    return (f"CALIBRATION_LIVE_CHECK profile={profile_name!r} frames={counts['frames']} "
            f"head_found_left={counts['found_left']} head_found_right={counts['found_right']} "
            f"other={counts['other']} ambiguous={counts['ambiguous']} name_found_left={counts['name_left']} "
            f"name_found_right={counts['name_right']} name_dx_left={dx('left')} name_dx_right={dx('right')} "
            f"name_dx_asymmetry_l_minus_r={asym}")


REASON = {"calib": "React calibration", "monster": "React monster wizard"}   # D1: the capture's full rate while open
                                                        # (own names: the Qt dialogs use theirs, review m6)


def _want(controller, kind, on):
    """D1 (user-approved 2026-12-08): while a calibration or the Monster Wizard is open, its controller's capture keeps
    its full rate (MainWindow.frames_wanted). Never blocks the command."""
    fw = getattr(controller, "frames_wanted", None)
    if callable(fw):
        try:
            fw(REASON[kind], on)
        except Exception:
            log.exception("capture rate (%s) not changed", kind)


class _Session:
    def __init__(self, controller):
        self.controller = controller
        self.seq = 0
        self.busy = False
        self.message = None                                 # {id, text, error}: the result box (a new id = new)
        self.n = 0
        self.sent = {}                                      # part -> identity of what the page has

    def say(self, text, error=False, extra=None):
        """The result box's message; extra (a refusal's "check", Test's "result") is added to it for the page."""
        self.n += 1
        self.message = {"id": self.n, "text": text, "error": bool(error)}
        for k, v in (extra or {}).items():
            self.message.setdefault(k, v)


# ---------------------------------------------------------------------------------------------- the screens
class Screens:
    """The two React screens' sessions (at most one of them open at a time, as the modal dialogs were)."""

    def __init__(self, ctx, later=None, ticker=None, clock=time.monotonic):
        """later(fn): runs fn after the command's reply (default: ctx.later, else a zero Qt timer). ticker(callback):
        an object with start(ms) / stop() calling callback every SAMPLE_S (default: a Qt timer). clock: the Monster
        Wizard's clock."""
        self.ctx, self.clock = ctx, clock
        self.later = later or getattr(ctx, "later", None) or _qt_later
        self.ticker_factory = ticker or _qt_ticker
        self.calib = self.wizard = None
        self.ticker = None
        self.live = None                                    # the live check's counts (calib.live), or None

    # ------------------------------------------------------------------ common
    def _controller(self):
        c = self.ctx.controller
        if c is None:
            raise Rejected("open a map first")
        return c

    def _session(self, kind):
        s = self.calib if kind == "calib" else self.wizard
        if s is None:
            raise Rejected(("calibration" if kind == "calib" else "the Monster Wizard") + " is not open")
        if s.controller is not self.ctx.controller:          # Change map: the session belonged to the old map
            self._drop(kind)
            raise Rejected("the map changed - open it again")
        return s

    def _ready(self, kind):
        s = self._session(kind)
        if s.busy:
            raise Rejected("busy - wait for the previous action")
        return s

    def _drop(self, kind, push=True, **extra):
        s = self.calib if kind == "calib" else self.wizard
        if s is not None:
            _want(s.controller, kind, False)
        if kind == "calib":
            self.calib = None
        else:
            self.wizard = None
            if self.ticker is not None:
                self.ticker.stop(); self.ticker = None
        if push:
            self._push(kind, dict({"open": False}, **extra))

    def _push(self, channel, payload):
        try:
            self.ctx.push(channel, payload)
        except Exception:
            log.exception("%s state could not be sent to the page", channel)

    def _defer(self, kind, s, what, fn):
        """fn() after the reply (it may ask the user); any failure is reported to the page."""
        current = (lambda: self.calib) if kind == "calib" else (lambda: self.wizard)

        def run():
            try:
                if current() is not s:
                    return                                      # closed meanwhile
                fn()
            except Exception as e:                              # never into the bot
                log.exception("%s: %s failed", kind, what)
                s.say(f"{what} failed ({type(e).__name__}) - see the log.", True)
            finally:
                s.busy = False
                if current() is s:
                    (self._send_calib if kind == "calib" else self._send_wizard)()
        s.busy = True
        try:
            self.later(run)
        except Exception:
            s.busy = False
            raise

    def _save_profile(self, s, profile):
        """As the main window after its dialog's OK: the profile, the engine's profile, the controller's own save.
        Returns an error text, or None when saved."""
        c = self.ctx.controller
        if c is not s.controller:
            return "The map changed while this was open - nothing was saved."
        if _farming(c):
            return "Stop farming first - nothing was saved."
        if c.profile.name != profile.name:
            return f"The active setup is now '{c.profile.name}', not '{profile.name}' - nothing was saved."
        c.profile = profile
        if getattr(c, "engine", None):
            c.engine.set_profile(profile)
        if c.save_profile() is False:
            return "The setup could not be saved (see the message) - the change is active until the bot closes."
        return None

    # ------------------------------------------------------------------ calibration: state
    def _send_calib(self, full=False):
        s = self.calib
        if s is None:
            return
        fl = s.flow
        s.seq += 1
        out = {"open": True, "seq": s.seq, "busy": s.busy, "profile": fl.profile.name, "target": fl.target,
               "monsters": [m.name for m in fl.profile.monsters], "monster": fl.monster,
               "selection": list(fl.sel) if fl.sel else None, "point": list(fl.point) if fl.point else None,
               "marked": [int(v) for v in fl.marked] if fl.marked else None, "selection_text": fl.sel_text,
               "settings": dict(fl.settings), "monster_threshold_enabled": fl.selected_monster() is not None,
               "feet": fl.feet_text(), "undo": bool(fl.undo_stack), "can_grab": fl.grab_frame is not None,
               "message": s.message}
        if full:
            out.update(tip=TIP, add_prompt=ADD_PROMPT, name_max=NAME_MAX,
                       targets=[{"key": k, "label": t, "short": TARGET_SHORT.get(k, t), "how": TARGET_HOW.get(k, t),
                                 "kind": "point" if k in POINT_TARGETS else "rect"} for k, t in TARGETS],
                       options={"methods": [list(m) for m in METHODS],
                                "minimap_modes": [list(m) for m in MINIMAP_MODES],
                                "spins": {k: list(v) for k, v in SPINS.items()}})
        if full or s.sent.get("view") is not fl.view:
            s.sent["view"] = fl.view
            out["frame"] = _frame_payload(s.seq, fl.view)
            out["frame"]["raw"] = fl.view is fl.frame            # False: the drawing of the last Test (display only)
        if full or s.sent.get("templates") is not fl.profile.templates:
            s.sent["templates"] = fl.profile.templates
            out["templates"] = [{"key": k, "label": short_name(k), "width": int(img.shape[1]),
                                 "height": int(img.shape[0]), "src": png_uri(img)[0]} for k, img in fl.templates()]
        self._push("calib", out)

    @staticmethod
    def _calib_said(s, said):
        if said is not None:
            s.say(said.text, said.error, said.extra)

    # ------------------------------------------------------------------ calibration: commands
    def calib_open(self, a):
        _keys(a)
        c = self._controller()
        if self.wizard is not None:
            raise Rejected("close the Monster Wizard first")
        if self.calib is not None and self.calib.controller is c:
            self._send_calib(full=True)
            return "calibration is already open"
        btn = getattr(c, "calib_btn", None)
        if _farming(c) or (btn is not None and not btn.isEnabled()):
            raise Rejected("stop farming first")
        frame = c._current_frame()
        if frame is None and getattr(c, "file_path", None):
            from ..capture import FileSource
            frame = FileSource(c.file_path, scale_to_game=c.scale_chk.isChecked()).grab().image
        if frame is None:
            raise Rejected(CONNECT_FIRST)
        if self.calib is not None:                          # another controller's session is replaced
            _want(self.calib.controller, "calib", False)
        s = self.calib = _Session(c)
        _want(c, "calib", True)
        from .. import client as game_client               # 0.1.7 C1: the bars / areas of the identified client
        fl = s.flow = CalibrationFlow(c.profile, frame, grab_frame=c._current_frame,
                                      client=game_client.calibration_client())
        P = self.ctx.prompts
        fl.confirm = lambda title, text: P.confirm(title, text) is True
        fl.ask_name = lambda default: _strip(P.text_input("Monster name", NAME_PROMPT, value=default, max_len=NAME_MAX))
        self._send_calib(full=True)
        return f"calibration open for '{c.profile.name}'"

    def calib_state(self, a):
        _keys(a)
        if self.calib is None:
            self._push("calib", {"open": False})
            return "calibration is not open"
        self._session("calib")
        self._send_calib(full=True)
        return "state sent"

    def calib_close(self, a):
        _keys(a)
        self._session("calib")
        self._drop("calib")
        return "calibration closed without saving"

    def calib_target(self, a):
        _keys(a, ("key",))
        if a["key"] not in TARGET_KEYS:
            raise Rejected("unknown target")
        s = self._ready("calib")
        s.flow.target = a["key"]
        self._send_calib()
        return f"target {a['key']}"

    def calib_monster(self, a):
        n = _name(a)
        s = self._ready("calib")
        if n not in [m.name for m in s.flow.profile.monsters]:
            raise Rejected("unknown monster")
        s.flow.select_monster(n)
        self._send_calib()
        return "monster selected"

    def calib_rect(self, a):
        s = self._ready("calib")
        s.flow.select_rect(*_rect(a, s.flow.frame))
        self._send_calib()
        return "rectangle selected"

    def calib_point(self, a):
        s = self._ready("calib")
        s.flow.select_point(*_point(a, s.flow.frame))
        self._send_calib()
        return "point selected"

    def calib_clear(self, a):
        _keys(a)
        s = self._ready("calib")
        s.flow.clear_selection()
        self._send_calib()
        return "selection cleared"

    def calib_settings(self, a):
        _keys(a, optional=("method", "char_threshold", "monster_threshold", "interval", "minimap_mode"))
        if not a:
            raise Rejected("no setting given")
        s = self._ready("calib")
        v = {}
        if "method" in a:
            if a["method"] not in dict(METHODS):
                raise Rejected("unknown method")
            v["method"] = a["method"]
        if "minimap_mode" in a:
            if a["minimap_mode"] not in dict(MINIMAP_MODES):
                raise Rejected("unknown minimap mode")
            v["minimap_mode"] = a["minimap_mode"]
        for k in ("char_threshold", "monster_threshold", "interval"):
            if k in a:
                v[k] = _number(a[k], k)
        if "monster_threshold" in v and s.flow.selected_monster() is None:
            raise Rejected("no monster selected")
        s.flow.set_settings(**v)
        self._send_calib()
        return "settings changed (kept when saved)"

    def _calib_action(self, a, what, method, *args):
        """A flow action that may ask the user: after the reply; its message goes to the page."""
        _keys(a)
        s = self._ready("calib")

        def fn():
            self._calib_said(s, getattr(s.flow, method)(*args))
        self._defer("calib", s, what, fn)
        return f"{what} requested"

    def calib_apply(self, a):
        return self._calib_action(a, "apply", "apply")

    def calib_mirror(self, a):
        return self._calib_action(a, "mirror", "mirror_left")

    def calib_undo(self, a):
        return self._calib_action(a, "undo", "undo")

    def calib_grab(self, a):
        return self._calib_action(a, "grab", "grab_new")

    def calib_fix_minimap(self, a):
        return self._calib_action(a, "fix minimap", "fix_minimap")

    def calib_test(self, a):
        return self._calib_action(a, "test", "test")

    def calib_remove_monster(self, a):
        return self._calib_action(a, "remove monster", "remove_monster")

    def calib_add_monster(self, a):
        n = _name(a)
        s = self._ready("calib")
        self._calib_said(s, s.flow.add_monster(n))
        self._send_calib()
        return "add monster"

    def calib_save(self, a):
        _keys(a)
        s = self._ready("calib")

        def fn():
            try:
                p = s.flow.result_profile()
            except ValueError as e:
                s.say(str(e), True); return
            why = self._save_profile(s, p)
            if why:
                s.say(why, True); return
            self._drop("calib", saved=True, message={"id": s.n + 1, "text": f"Calibration saved to '{p.name}'.",
                                                     "error": False})
        self._defer("calib", s, "save", fn)
        return "save requested"

    # ------------------------------------------------------------------ calibration: live check (read only)
    def calib_live(self, a):
        """The running engine's latest result for the live check, on LIVE_CHANNEL: "player" / "name" as Test's
        result, "status", "frame_id", "age_ms", "connected", "name_dx_learned", "templates_current" (the engine
        works with the saved templates) and "check" (the counts since the check began). Read only; never raises
        except to refuse (not connected, bad arguments). {"reset": true} begins the counts again."""
        _keys(a, optional=("reset",))
        reset = a.get("reset", False)
        if not isinstance(reset, bool):
            raise Rejected("reset: true or false")
        c = self._controller()
        w = getattr(c, "worker", None)
        if not _connected(w):
            raise Rejected(CONNECT_LIVE)
        out, o, current = _live_read(c, w)
        out["check"] = self._live_count(c, o, current, out["name"] is not None, reset)
        self._push(LIVE_CHANNEL, out)
        return "live result sent"

    def _live_count(self, c, o, current, named, reset):
        """Counts frames seen with the saved templates only: a new calibration (other templates) or another map
        begins again, and the first frame after the hand-over is not counted (it may come from before it)."""
        refs = _template_refs(getattr(c, "profile", None))
        t = self.live
        if reset or t is None or t["controller"] is not c or not _same_refs(t["refs"], refs):
            t = self.live = dict({k: 0 for k in LIVE_COUNTS}, controller=c, refs=refs, base=None, last=None)
        try:
            if not current or o is None:
                t["base"] = None
            elif t["base"] is None:
                t["base"] = t["last"] = o.frame_id
            elif o.frame_id > t["last"]:
                t["last"] = o.frame_id
                if _value(o.capture) == "OK":
                    t["frames"] += 1
                    pl = o.player
                    if pl is not None and o.player_source == "head" and pl.facing in ("left", "right"):
                        t["found_" + pl.facing] += 1                  # a DIRECT head match in that facing
                        if named:                                     # its name tag found too
                            t["name_" + pl.facing] += 1
                    elif pl is not None:
                        t["other"] += 1                               # tracked, or placed from the name tag
                    if _value(o.player_status) == "AMBIGUOUS":
                        t["ambiguous"] += 1
        except Exception:
            log.exception("calib.live: this frame could not be counted")
        return {k: t[k] for k in LIVE_COUNTS}

    def calib_live_done(self, a):
        """The live check is finished: its counts and the engine's learned name offsets as ONE INFO line in the app
        log (CALIBRATION_LIVE_CHECK). Text only, no threshold; the counts begin again."""
        _keys(a)
        c = self._controller()
        t = self.live
        if t is None or t["controller"] is not c or t["frames"] == 0:
            raise Rejected("nothing to record yet - run the live check first (turn left and right)")
        counts = {k: t[k] for k in LIVE_COUNTS}
        learned = _learned(getattr(getattr(c, "worker", None), "engine", None))
        log.info("%s", live_check_line(getattr(getattr(c, "profile", None), "name", None), counts, learned))
        self.live = None
        self._push(LIVE_CHANNEL, {"recorded": True, "check": counts, "name_dx_learned": learned})
        return "live check recorded in the log"

    # ------------------------------------------------------------------ Monster Wizard: state
    def _send_wizard(self, full=False):
        s = self.wizard
        if s is None:
            return
        fl = s.flow
        s.seq += 1
        out = {"open": True, "seq": s.seq, "busy": s.busy, "step": fl.step, "step_name": STEPS[fl.step],
               "box": list(fl.box) if fl.box else None, "name": fl.name, "sel_info": fl.sel_info,
               "can_continue": fl.can_continue(), "recording": fl.rec_t0 is not None, "rec_value": fl.rec_value,
               "rec_info": fl.rec_info, "analysing": fl.thread is not None, "an_value": fl.an_value,
               "an_info": fl.an_info, "message": s.message}
        if full:
            out.update(record_s=RECORD_S, steps=list(STEPS), name_max=NAME_MAX)
        if full or s.sent.get("frame") is not fl.frame:
            s.sent["frame"] = fl.frame
            out["frame"] = None if fl.frame is None else _frame_payload(s.seq, fl.frame)
        for part in ("review", "result"):
            d = getattr(fl, part)
            if full or s.sent.get(part) is not d:
                s.sent[part] = d
                out[part] = None if d is None else dict(
                    {k: v for k, v in d.items() if k != "image"},
                    image=None if d["image"] is None else png_uri(d["image"], MAX_SHOTS_W)[0])
        self._push("monster", out)

    def wizard_tick(self):
        """Every SAMPLE_S while the wizard is open: the recording and the analysis advance."""
        s = self.wizard
        if s is None:
            return
        if s.controller is not self.ctx.controller:
            self._drop("monster"); return
        try:
            if s.flow.tick():
                self._send_wizard()
        except Exception as e:
            log.exception("Monster Wizard tick failed")
            s.flow.rec_t0 = None
            s.say(f"The wizard stopped ({type(e).__name__}) - nothing was saved.", True)
            self._send_wizard()

    # ------------------------------------------------------------------ Monster Wizard: commands
    def monster_open(self, a):
        _keys(a)
        c = self._controller()
        if self.calib is not None:
            raise Rejected("close calibration first")
        if self.wizard is not None and self.wizard.controller is c:
            self._send_wizard(full=True)
            return "the Monster Wizard is already open"
        w = getattr(c, "worker", None)
        if w is None or not w.running:
            raise Rejected(CONNECT_WIZARD)
        if getattr(c, "farm", None) is not None:
            c.farm.stop_farm("Monster Wizard opened")           # the user fights by hand: the bot must be idle
        if self.wizard is not None:                         # another controller's session is replaced
            _want(self.wizard.controller, "monster", False)
        s = self.wizard = _Session(c)
        _want(c, "monster", True)

        def latest():                                       # the controller's CURRENT capture (it may reconnect)
            wk = getattr(c, "worker", None)
            return wk.latest() if wk is not None else None
        fl = s.flow = MonsterWizardFlow(c.profile, latest, self.clock)
        P = self.ctx.prompts
        fl.confirm = lambda title, text: P.confirm(title, text) is True
        if self.ticker is not None:
            self.ticker.stop()
        self.ticker = self.ticker_factory(self.wizard_tick)
        self.ticker.start(int(SAMPLE_S * 1000))
        self._send_wizard(full=True)
        return f"Monster Wizard open for '{c.profile.name}'"

    def monster_state(self, a):
        _keys(a)
        if self.wizard is None:
            self._push("monster", {"open": False})
            return "the Monster Wizard is not open"
        self._session("monster")
        self._send_wizard(full=True)
        return "state sent"

    def monster_close(self, a):
        _keys(a)
        self._session("monster")
        self._drop("monster")
        return "Monster Wizard closed without saving"

    def _step(self, s, *steps):
        if s.flow.step not in steps:
            raise Rejected(f"not on this step (now: {STEPS[s.flow.step]})")

    def monster_picture(self, a):
        _keys(a)
        s = self._ready("monster"); self._step(s, 0)
        problem = s.flow.take_picture()
        if problem:
            s.say(problem, True)
        else:
            s.message = None
        self._send_wizard()
        return "no picture" if problem else "picture taken"

    def monster_box(self, a):
        s = self._ready("monster"); self._step(s, 0)
        if s.flow.frame is None:
            raise Rejected("take a picture first")
        s.flow.set_box(*_rect(a, s.flow.frame))
        self._send_wizard()
        return "box checked"

    def monster_name(self, a):
        n = _name(a)
        s = self._ready("monster"); self._step(s, 0)
        s.flow.name = n
        self._send_wizard()
        return "name set"

    def monster_next(self, a):
        _keys(a)
        s = self._ready("monster")
        if not s.flow.next():
            raise Rejected("needs a picture, a monster box and a valid name (letters, digits, space, - or _)")
        s.message = None
        self._send_wizard()
        return "step 2"

    def monster_back(self, a):
        _keys(a)
        s = self._ready("monster")
        if not s.flow.back():
            raise Rejected("only from step 2 while not recording")
        self._send_wizard()
        return "step 1"

    def monster_record(self, a):
        _keys(a)
        s = self._ready("monster"); self._step(s, 1)
        if s.flow.rec_t0 is not None:
            raise Rejected("already recording")
        if _farming(s.controller):
            raise Rejected("stop farming first - you fight by hand while recording")
        s.flow.start_recording()
        self._send_wizard()
        return "recording"

    def monster_stop(self, a):
        _keys(a)
        s = self._ready("monster"); self._step(s, 1)
        if s.flow.rec_t0 is None:
            raise Rejected("not recording")
        s.flow.stop_recording()
        self._send_wizard()
        return "analysing"

    def monster_approve(self, a):
        _keys(a)
        s = self._ready("monster"); self._step(s, 3)
        s.flow.approve()
        self._send_wizard()
        return "approved"

    def monster_reject(self, a):
        _keys(a)
        s = self._ready("monster"); self._step(s, 3)
        s.flow.reject_proposal()
        self._send_wizard()
        return "declined"

    def monster_restart(self, a):
        _keys(a)
        s = self._ready("monster"); self._step(s, 4)
        s.message = None
        s.flow.restart()
        self._send_wizard()
        return "record again"

    def monster_save(self, a):
        _keys(a)
        s = self._ready("monster"); self._step(s, 4)
        if not s.flow.ok or not s.flow.chosen:
            raise Rejected("nothing to save - the checks did not pass")

        def fn():
            if not s.flow.save():
                s.say("Not saved."); return
            why = self._save_profile(s, s.flow.result_profile)
            if why:
                s.flow.result_profile = None
                s.say(why, True); return
            self._drop("monster", saved=True, message={"id": s.n + 1, "text": f"Monster '{s.flow.name.strip()}' saved.",
                                                       "error": False})
        self._defer("monster", s, "save", fn)
        return "save requested"


def _strip(v):
    return v.strip() if isinstance(v, str) else None


def _qt_later(fn):
    from PySide6.QtCore import QTimer
    QTimer.singleShot(0, fn)


def _qt_ticker(callback):
    from PySide6.QtCore import QTimer
    t = QTimer()
    t.timeout.connect(callback)
    return t


COMMANDS = ("open", "state", "close", "target", "monster", "rect", "point", "clear", "settings", "apply", "mirror",
            "undo", "grab", "fix_minimap", "test", "add_monster", "remove_monster", "save", "live", "live_done")
WIZARD_COMMANDS = ("open", "state", "close", "picture", "box", "name", "next", "back", "record", "stop", "approve",
                   "reject", "restart", "save")


def handlers(ctx, later=None, ticker=None, clock=time.monotonic):
    """The calib.* and monster.* commands for CommandBridge.extend (one Screens per shell; the handlers are its bound
    methods, so handler.__self__ is the Screens)."""
    sc = Screens(ctx, later, ticker, clock)
    out = {f"calib.{n}": getattr(sc, f"calib_{n}") for n in COMMANDS}
    out.update({f"monster.{n}": getattr(sc, f"monster_{n}") for n in WIZARD_COMMANDS})
    return out
