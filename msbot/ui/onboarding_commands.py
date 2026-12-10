"""Bridge commands of the onboarding wizard (release 0.1.3, package W2; plan
C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/RELEASE_0_1_3_PLAN.md section 0.3 "Package W", approved by the user 2026-12-07;
step map C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/poc_out/onboarding_013/w1/STEP_MAP.md).

handlers(ctx) -> {"onboarding.<name>": fn}. ANY_PHASE: the welcome, connection and map steps also run while the map
chooser shows. Every command passes the bridge's checks (msbot/ui/command_bridge.py), then checks its own arguments
and raises Rejected for anything else: nothing is done then.

The wizard ORCHESTRATES existing mechanisms. Nothing here captures a picture, recognises, calibrates or sends a key:
- readiness is msbot.readiness.evaluate, through FarmPanel.sp_readiness while a map is open (phase "main"), asked WITH
  game input (check_input=True, review M-3: where Smart Patrol cannot send game input, the mandatory item game_input is
  unavailable and Finish stays closed - the Final check never says "Setup complete" then). While the
  chooser shows (phase "pre_main") only the profile items that readiness can judge without a picture or a map
  (PROFILE_ITEMS) are evaluated, on the saved character profile (msbot.character_profile); each carries scope "profile"
  and the report scope "profile";
- the page does the steps with the existing commands: calib.* (calibration_commands), settings.set / farm.save /
  farm.potion (keys), map.choose / map.detect / map.change, capture.connect;
- progress: ONE app setting, "onboarding" in config.json, written with ConfigStore.set_app_value. It is an own writer
  (config.OWN_APP_KEYS), so the controller's older copy of the app settings (MainWindow.save_app) never undoes it.
  Record: {"done": [step ids], "completed": bool, "completed_at": epoch s or None, "head": fingerprint or None}.

Commands:
- onboarding.state {}: read-only; pushes the state.
- onboarding.progress {step, done}: records whether the user passed a step (readiness.STEPS; "final" is recorded only
  by onboarding.complete). The steps that need the open map (NEEDS_MAIN) are refused while the chooser shows.
- onboarding.open {step?}: asks the page to open the wizard at `step` (default: the start step). This is the "Fix
  this" entry (readiness item "fix") and Settings' "Open setup". A step that needs the open map, asked while the chooser
  shows, opens at the first step this phase allows, with the reason (note).
- onboarding.complete {}: records completion only under the Finish rule (finish_open) on the current sources: readiness
  says Start is possible (evaluate's start_ok) AND the calibration items (FINISH_ITEMS) are ready. Otherwise it is
  refused and the reply names the first item still open.

First-run rule (state "auto_open"; the page applies it once the account allows a session): a mandatory SETUP item
(AUTO_ITEMS) is action_required, or completion is not recorded for a profile that is not valid. The connection and the
map the game shows are states of the moment, not of the setup: they never force the wizard on a valid setup (K-3).
Head change: the record keeps a fingerprint of the head templates. When the open map's head differs from it, the steps
of readiness.redo_after("appearance") (feet, then name tag) count as not done and completion as not recorded. state
stays read-only: the record is corrected at the next write.

Channel "onboarding": the full state after every command (see state())."""
import hashlib
import logging
import time

import numpy as np

from .. import readiness as RD
from .command_bridge import Rejected

log = logging.getLogger("msbot.ui.onboarding")

ANY_PHASE = True
KEY = "onboarding"                         # the app setting (config.json; config.OWN_APP_KEYS)
CHANNEL = "onboarding"
PRE_STEPS = ("welcome", "connection", "map")                               # any phase
NEEDS_MAIN = tuple(s for s in RD.STEPS if s not in PRE_STEPS)              # calibration grabs from the connected window
# the readiness items each step shows and fixes (every item whose "fix" can name the step)
STEP_ITEMS = {"welcome": (), "connection": ("connection",), "map": ("map", "minimap"),
              "appearance": ("character_head",), "feet": ("character_feet",), "name": ("character_name",),
              "bars": ("hp_bar", "mp_bar"), "keys": ("keys",), "final": ()}
# readiness items judged from the profile alone (no picture, no map): the only ones evaluated outside "main"
PROFILE_ITEMS = ("minimap", "character_head", "character_feet", "character_name", "hp_bar", "mp_bar")
# mandatory SETUP items whose action_required opens the wizard by itself (first-run rule)
AUTO_ITEMS = ("minimap", "character_head", "character_feet", "hp_bar", "mp_bar", "keys")
# the calibration items Finish needs READY (the Finish rule, finish_open): head (left and right), feet, HP and MP bars
FINISH_ITEMS = ("character_head", "character_feet", "hp_bar", "mp_bar")
REQUEST_S = 10.0                           # an onboarding.open request is shown with the state for this long


def _keys(a, required=(), optional=()):
    if not isinstance(a, dict) or not set(required) <= set(a) or set(a) - set(required) - set(optional):
        raise Rejected("expected " + (", ".join(required) if required else "no arguments")
                       + (f" (optional: {', '.join(optional)})" if optional else ""))


def _step(v):
    if not isinstance(v, str) or v not in RD.STEPS:
        raise Rejected("unknown step")
    return v


# ---------------------------------------------------------------------------------------------- record
def empty_record():
    return {"done": [], "completed": False, "completed_at": None, "head": None}


def read_record(store):
    """The saved record, checked (anything unreadable counts as not saved)."""
    raw = store.load_app().get(KEY)
    rec = empty_record()
    if isinstance(raw, dict):
        done = raw.get("done")
        if isinstance(done, list):
            rec["done"] = [s for s in RD.STEPS if any(s == x for x in done)]
        rec["completed"] = raw.get("completed") is True
        t = raw.get("completed_at")
        rec["completed_at"] = float(t) if isinstance(t, (int, float)) and not isinstance(t, bool) else None
        h = raw.get("head")
        rec["head"] = h if isinstance(h, str) and h else None
    return rec


def write_record(store, rec):
    store.set_app_value(KEY, {"done": [s for s in RD.STEPS if s in rec["done"]], "completed": bool(rec["completed"]),
                              "completed_at": rec["completed_at"], "head": rec["head"]})


def head_print(profile):
    """A fingerprint of the head templates (character_left / _right), or None when neither exists."""
    if profile is None:
        return None
    imgs = [(k, profile.template(k)) for k in ("character_left", "character_right")]
    if all(t is None for _, t in imgs):
        return None
    h = hashlib.sha256()
    for k, t in imgs:
        h.update(k.encode())
        if t is None:
            h.update(b"-")
        else:
            a = np.ascontiguousarray(t)
            h.update(f"{a.shape}{a.dtype}".encode()); h.update(a.tobytes())
    return h.hexdigest()[:16]


def effective(rec, head):
    """The record as it holds for the current head (head_print of the open map's profile; None = not known here):
    after a head change the redo_after("appearance") steps are not done and completion is not recorded."""
    out = dict(rec, done=list(rec["done"]), redo=[])
    if head is not None and rec["head"] is not None and head != rec["head"]:
        redo = RD.redo_after("appearance")
        out["done"] = [s for s in out["done"] if s not in redo and s != "final"]
        out.update(completed=False, completed_at=None, redo=list(redo))
    return out


# ---------------------------------------------------------------------------------------------- state
def profile_report(profile):
    """Outside "main": readiness of the profile items only (no picture, no map), each marked scope "profile"."""
    rep = RD.evaluate(profile, obs=None, connected=None)
    items = [dict(i, scope="profile") for i in rep["items"] if i["id"] in PROFILE_ITEMS]
    blocking = [i["id"] for i in items if i["level"] == RD.MANDATORY and i["status"] == RD.ACTION]
    return {"items": items, "start_ok": None, "blocking": blocking, "scope": "profile"}


def steps_of(report, done):
    """[{id, title, level, needs_main, items, state}] in readiness.STEPS order. state: failing (a mandatory item
    action_required) / done (every item ready, or passed and nothing failing) / recommended (a recommended item not set)
    / skipped (that, passed) / todo."""
    by_id = {i["id"]: i for i in report.get("items", [])}
    out = []
    for s in RD.STEPS:
        items = [by_id[i] for i in STEP_ITEMS[s] if i in by_id]
        failing = any(i["level"] == RD.MANDATORY and i["status"] == RD.ACTION for i in items)
        advised = any(i["level"] == RD.RECOMMENDED and i["status"] == RD.ACTION for i in items)
        valid = bool(items) and all(i["status"] == RD.READY for i in items)
        state = ("failing" if failing else "done" if valid else ("skipped" if s in done else "recommended") if advised
                 else "done" if s in done else "todo")
        level = (None if s in ("welcome", "final") else
                 "recommended" if items and all(i["level"] == RD.RECOMMENDED for i in items) or s == "name"
                 else "required")
        out.append({"id": s, "title": RD.STEP_TITLES[s], "level": level, "needs_main": s in NEEDS_MAIN,
                    "items": [i["id"] for i in items], "state": state})
    later = any(x["state"] in ("done", "skipped") for x in out[1:-1])
    out[0]["state"] = "done" if "welcome" in done or later else "todo"
    return out


def finish_open(report):
    """The Finish rule: the items that keep Finish (and the completion record) closed, in report (wizard) order. Finish
    needs BOTH (a) readiness says Start is possible - evaluate's start_ok, whose "blocking" items (a mandatory item
    action_required, or unavailable: review M-3's game input) are named here - and (b) every calibration item of FINISH_ITEMS is READY. Any other not_verified
    item never blocks (readiness's own rule). A FINISH_ITEMS item the report lacks counts as not ready. finish_ok adds
    start_ok itself."""
    items = report.get("items", [])
    blocking = set(report.get("blocking") or ())
    out = [i for i in items if i["id"] in blocking or (i["id"] in FINISH_ITEMS and i["status"] != RD.READY)]
    seen = {i["id"] for i in items}
    return out + [{"id": k, "label": k, "reason": "not checked"} for k in FINISH_ITEMS if k not in seen]


def finish_ok(report):
    """Finish is possible and completion may be recorded: start_ok is True and nothing is open (finish_open)."""
    return report.get("start_ok") is True and not finish_open(report)


def finish_refusal(report):
    """The short reason Finish is refused, naming the first item still open; None when finish_ok."""
    if finish_ok(report):
        return None
    still = finish_open(report)
    if not still:
        return "setup not complete - Smart Patrol cannot start yet"
    more = len(still) - 1
    return (f"setup not complete - {still[0]['label']}: {still[0]['reason']}"
            + (f" ({more} more item{'s' if more > 1 else ''} to fix)" if more else ""))


def start_of(steps, phase):
    """(the step the wizard starts at, note): the first failing step, else the first one still to do (final when all
    are done). One that needs the open map while the chooser shows: the first pre-map step not done (the map step when
    all are), with the reason."""
    order = [s for s in steps if s["id"] != "final"]
    target = (next((s for s in order if s["state"] == "failing"), None)
              or next((s for s in order if s["state"] in ("todo", "recommended")), None))
    sid = target["id"] if target is not None else "final"
    return reach(steps, sid, phase)


def reach(steps, sid, phase):
    if phase == "main" or sid not in NEEDS_MAIN:
        return sid, None
    pre = next((s["id"] for s in steps if s["id"] in PRE_STEPS and s["state"] != "done"), "map")
    return pre, f"{RD.STEP_TITLES[sid]} needs your map open: choose your map in the Map step first."


def build_state(report, rec, phase, head=None):
    """The pushed state (pure): {phase, steps, done, completed, redo, start, start_note, auto_open, can_finish,
    finish_blocking (item ids), finish_note (why Finish cannot be judged here, or None), report}."""
    eff = effective(rec, head)
    steps = steps_of(report, eff["done"])
    start, note = start_of(steps, phase)
    items = report.get("items", [])
    action = [i for i in items if i["id"] in AUTO_ITEMS and i["level"] == RD.MANDATORY and i["status"] == RD.ACTION]
    profile_valid = not any(i["id"] in PROFILE_ITEMS and i["level"] == RD.MANDATORY and i["status"] == RD.ACTION
                            for i in items)
    full = report.get("scope") == "full" and not report.get("error")
    still = finish_open(report) if full else []
    can_finish = full and finish_ok(report)
    steps[-1]["state"] = ("failing" if any(s["state"] == "failing" for s in steps[:-1])
                          else "done" if eff["completed"] and can_finish else "todo")
    return {"phase": phase, "steps": steps, "done": eff["done"], "completed": eff["completed"], "redo": eff["redo"],
            "start": start, "start_note": note,
            "auto_open": bool(action) or (not eff["completed"] and not profile_valid),
            "can_finish": can_finish, "finish_blocking": [i["id"] for i in still],
            "finish_note": None if full else (report.get("error") or "The final check needs your map open and the game "
                                                                     "connected."),
            "report": report}


# ---------------------------------------------------------------------------------------------- the commands
class Onboarding:
    def __init__(self, ctx, store=None, clock=time.monotonic):
        """store: the user data store while no map is open (default: msbot.maplib.user_store(), the shell's store);
        with a map open the controller's own store is used."""
        self.ctx, self.clock = ctx, clock
        self._user_store = store
        self.request = None                         # the latest onboarding.open: {id, step, note, t}
        self.n = self.seq = 0

    # ------------------------------------------------------------------ sources
    def phase(self):
        return "main" if self.ctx.controller is not None else "pre_main"

    def store(self):
        c = self.ctx.controller
        if c is not None and getattr(c, "store", None) is not None:
            return c.store
        if self._user_store is None:
            from .. import maplib
            self._user_store = maplib.user_store()
        return self._user_store

    def profile(self):
        """The profile the engine recognises with (main), else the saved character profile (or an empty one)."""
        c = self.ctx.controller
        if c is not None:
            return c.profile
        from .. import character_profile as CP
        from ..config import Profile
        p = CP.load(self.store())
        return p if p is not None else Profile()

    def report(self):
        """(report, error text or None). Never raises."""
        try:
            if self.phase() == "main":
                rep = dict(self.ctx.controller.farm.sp_readiness(check_input=True), scope="full")   # M-3: + input
            else:
                rep = profile_report(self.profile())
            return rep, None
        except Exception as e:
            log.exception("onboarding: the readiness report failed")
            why = f"the readiness check failed ({type(e).__name__})"
            return {"items": [], "start_ok": None, "blocking": [], "scope": "error", "error": why}, why

    def _client(self):
        try:
            from .. import client as game_client
            return game_client.describe()
        except Exception:
            log.exception("onboarding: client description failed")
            return None

    def state(self):
        rep, err = self.report()
        main = self.phase() == "main"
        head = head_print(self.profile()) if main and not err else None
        s = build_state(rep, read_record(self.store()), self.phase(), head)
        req = self.request
        self.seq += 1
        s.update(seq=self.seq, client=self._client(), error=err,
                 request=None if req is None or self.clock() - req["t"] > REQUEST_S
                 else {k: req[k] for k in ("id", "step", "note")})
        return s

    def _push(self):
        try:
            s = self.state()
        except Exception:
            log.exception("onboarding: state failed")
            s = {"error": "the setup state could not be read", "seq": self.seq}
        try:
            self.ctx.push(CHANNEL, s)
        except Exception:
            log.exception("onboarding state could not be sent to the page")
        return s

    def _save(self, change):
        """Read the record, correct it for the current head, change(rec), write it. Main only knows the head."""
        st = self.store()
        head = head_print(self.profile()) if self.phase() == "main" else None
        rec = effective(read_record(st), head)
        rec.pop("redo", None)
        change(rec)
        if head is not None:
            rec["head"] = head
        try:
            write_record(st, rec)
        except OSError as e:
            log.warning("onboarding progress not saved: %s", e)
            raise Rejected("the setup progress could not be saved") from None

    # ------------------------------------------------------------------ commands
    def onboarding_state(self, a):
        _keys(a)
        self._push()
        return "state sent"

    def onboarding_progress(self, a):
        _keys(a, ("step", "done"))
        step, done = _step(a["step"]), a["done"]
        if not isinstance(done, bool):
            raise Rejected("done: true or false")
        if step == "final":
            raise Rejected("the final step is recorded by onboarding.complete")
        if step in NEEDS_MAIN and self.phase() != "main":
            raise Rejected(f"{RD.STEP_TITLES[step]} needs your map open")

        def change(rec):
            rec["done"] = [s for s in RD.STEPS if (s == step and done) or (s != step and s in rec["done"])]
            if not done:
                rec.update(completed=False, completed_at=None)
                rec["done"] = [s for s in rec["done"] if s != "final"]
        self._save(change)
        self._push()
        return f"{step} {'done' if done else 'not done'}"

    def onboarding_open(self, a):
        _keys(a, optional=("step",))
        want = _step(a["step"]) if "step" in a else None
        s = self.state()
        step, note = (s["start"], s["start_note"]) if want is None else reach(s["steps"], want, s["phase"])
        self.n += 1
        self.request = {"id": self.n, "step": step, "note": note, "t": self.clock()}
        self._push()
        return f"setup opens at {step}" + (f" ({note})" if note else "")

    def onboarding_complete(self, a):
        _keys(a)
        if self.phase() != "main":
            raise Rejected("open your map first: the final check needs the open map and the game")
        rep, err = self.report()
        if err:
            self._push()
            raise Rejected(f"setup not completed: {err}")
        why = finish_refusal(rep)
        if why:
            self._push()
            raise Rejected(why)

        def change(rec):
            rec["done"] = [s for s in RD.STEPS if s in rec["done"] or s == "final"]
            rec.update(completed=True, completed_at=time.time())
        self._save(change)
        self._push()
        return "setup complete"


COMMANDS = ("state", "progress", "open", "complete")


def handlers(ctx, store=None, clock=time.monotonic):
    """The onboarding.* commands for CommandBridge.extend (one Onboarding per shell; the handlers are its bound
    methods). The object has no farm_start_blocked(): the wizard blocks a farm start only through the calibration
    session it opens (calibration_commands)."""
    ob = Onboarding(ctx, store, clock)
    return {f"onboarding.{n}": getattr(ob, f"onboarding_{n}") for n in COMMANDS}
