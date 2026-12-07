"""The application's Smart Patrol run (F-13 slice 1, 2026-12-07; plan
C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/F13_SMART_PATROL_START_PLAN.md).

SmartPatrolRun is the INTERNAL no-key run (mode "smart_patrol_dry", development / lab only): Smart Patrol driven by the
application's own capture, with the FarmLoop interface the farm panel and the screens already read (start / stop /
snapshot, a FarmStatus). It is the offline validation vehicle of the app path; game input from the app is slice 2.

What it is built from - nothing new:
  - the ONE session assembly (assembly.py, shared with the lab session tool): the map's registration, one frame's
    registration + reference marker, the controller + SmartPatrolSession;
  - the production profile (profile.product, movement only, no combat) and the default farm settings, exactly as the
    tool's movement-only session;
  - an InputEngine on assembly.RecordingKeyboard ONLY: key events are recorded (bounded), never sent. This module never
    imports or builds the real keyboard, the key-release guard, the F12 hotkey poller or an input owner (a static test
    checks its imports and names);
  - the session limits with only the open-loop watchdogs off (assembly.no_key_limits, decision D3): nothing moves the
    character, so 'no movement while walking', 'no progress', the climb cap and the time cap cannot hold. Every other
    guard of the session stays: the emergency stop, the Lie Detector, focus (a background frame pauses), character
    lost, HP, stale / stalled capture and the map registration.

Thread: one daemon thread ticks the session at most every TICK_S on NEW frames; a repeated frame is ticked again only
once it is older than the session's stale_s, so the stale-observation pause and the capture-stall stop still work.
SmartPatrolSession is not thread-safe (R10): decide() and stop() are serialised by one lock, and the thread is joined
outside it. snapshot() reads a copy under its own lock (any thread)."""
import logging
import threading
import time
from collections import deque
from dataclasses import dataclass, replace
from pathlib import Path

from ..farm.loop import FarmStatus
from . import assembly

log = logging.getLogger("msbot.smart_patrol")

NO_KEY_MODE = "smart_patrol_dry"
TICK_S = 0.1                    # at most 10 decisions per second
EVENTS_MAX = 2000               # recorded (never sent) key events kept: bounded memory
LD_REASON = "LIE DETECTOR"      # the session's own Lie Detector stop reason starts with it (status_view reads it too)
_REGISTER = object()            # decide(): register the frame's minimap here (the default)


def _new_log_dir(root):
    """A NEW folder for one run's session log: two Starts in the same second never share (overwrite) one."""
    base = "app_session_" + time.strftime("%Y%m%d-%H%M%S")
    root = Path(root); root.mkdir(parents=True, exist_ok=True)
    for n in range(1, 1000):
        d = root / (base if n == 1 else f"{base}_{n}")
        try:
            d.mkdir()
            return d
        except FileExistsError:
            continue
    raise OSError(f"no free session log folder for {base} in {root}")


@dataclass
class SmartPatrolStatus(FarmStatus):
    """FarmStatus (what the screens read) + the Smart Patrol facts of the run."""
    navigation: str = "smart_patrol"
    map_id: str = ""
    verified: int = 0           # accepted level changes with their strict evidence (verified=True)
    unverified: int = 0         # accepted level changes WITHOUT it: never counted as a success


class SmartPatrolRun:
    def __init__(self, latest, catalog, map_id, estop, minimap_cfg=None, notify=None, clock=time.monotonic,
                 log_root=None):
        """latest() -> the capture's newest result (obs, image) or None (VisionWorker.latest); catalog: the geometry
        catalog; map_id: a catalog map id WITH geometry (the caller checked it); estop: the application's emergency
        stop; minimap_cfg: the profile's minimap settings (reference marker); notify(text): the panel's stop notice
        (farm-loop parity); log_root: a folder for the session log (None: no log written)."""
        self.latest, self.catalog, self.map_id, self.estop = latest, catalog, str(map_id), estop
        self.minimap_cfg, self.notify, self.clock, self.log_root = minimap_cfg, notify, clock, log_root
        self.engine = self.session = self.ctl = self.map_info = self._reg = None
        self._ld_image = None           # the frame on which the session's OWN Lie Detector check stopped the run
        self.status = SmartPatrolStatus(map_id=self.map_id)
        self._tick_lock = threading.Lock(); self._status_lock = threading.Lock()
        self._stop_ev = threading.Event(); self._thread = None; self._ended = False

    # ---------------------------------------------------------------- control (UI thread)
    def prepare(self, mode=NO_KEY_MODE):
        """Build the session (no thread, no watchdog): the closed-loop tests drive decide() themselves."""
        if mode != NO_KEY_MODE:
            raise ValueError(f"mode {mode!r} is not available for the app's Smart Patrol run")
        from ..farm.config import FarmConfig
        from ..farm.input import InputEngine
        from . import profile as PROFILE
        _, self._reg = assembly.registration(self.catalog, self.map_id)
        self.engine = InputEngine(assembly.RecordingKeyboard(maxlen=EVENTS_MAX), lambda: True, self.estop,
                                  clock=self.clock)
        sp_cfg, ex_cfg, limits = PROFILE.product(combat=False)
        log_dir = None if self.log_root is None else _new_log_dir(self.log_root)
        self.session, self.ctl, _, self.map_info = assembly.build(
            self.catalog, self.map_id, FarmConfig(), self.engine, self.estop, log_dir, sp_cfg, ex_cfg,
            assembly.no_key_limits(limits), clock=self.clock)
        for n in self.map_info["notes"]:
            log.info("smart patrol run: %s", n)
        with self._status_lock:
            self.status = SmartPatrolStatus(mode=mode, running=True, state="-", reason="starting",
                                            attempted="nothing sent: no-key run", map_id=self.map_id)
            self._ld_image = None
        self._ended = False

    def start(self, mode):
        """Build the session and start the decision thread. Only the internal no-key mode exists here."""
        self.prepare(mode)
        self.engine.start_watchdog()                    # releases (recorded) held keys when their lease runs out
        self._stop_ev.clear()
        self._thread = threading.Thread(target=self._run, name="smart-patrol-app", daemon=True)
        self._thread.start()
        log.info("smart patrol run started (no keys are sent): map %s", self.map_id)

    def stop(self, reason="stopped by user"):
        """End the run (idempotent; any thread): the thread is told to end and joined OUTSIDE the decision lock, then
        the session stops (it keeps its first stop reason) and every recorded key is released."""
        self._stop_ev.set()
        th = self._thread
        if th is not None and th is not threading.current_thread():
            th.join(2.0)
        self._thread = None
        self._end(reason)

    def snapshot(self):
        with self._status_lock:
            return replace(self.status, latency_ms=deque(self.status.latency_ms))

    def take_lie_detector(self):
        """The frame on which the session's OWN Lie Detector check (executor, every LD_CHECK_S) stopped this run, ONCE
        (then None). The farm panel raises its alarm and phone push for it (F-13 review M1): the session's check can
        latch before the panel's, and the panel alerts once whichever saw it first. Final once stop() has returned
        (stop waits for a decision in progress)."""
        with self._status_lock:
            image, self._ld_image = self._ld_image, None
        return image

    # ---------------------------------------------------------------- decisions (run thread, or tests)
    def decide(self, obs, image=None, offset=_REGISTER):
        """ONE Smart Patrol decision on observation `obs` (its frame `image`). offset: the minimap registration
        (dx, dy, score) when the caller already has it (the closed-loop mock); by default it is computed here from the
        frame exactly as the lab tool does (assembly.register). Returns the session's record, or None once ended."""
        with self._tick_lock:
            if self._ended or self.session is None:
                return None
            if offset is _REGISTER:
                obs, offset = (assembly.register(obs, image, self._reg, self.minimap_cfg) if image is not None
                               else (obs, None))
            before = self.session.stopped
            rec = self.session.tick(obs, offset, None, image=image)
            self._show(rec)
            why = self.session.stopped
            if why and not before and image is not None and str(why).startswith(LD_REASON):
                with self._status_lock:
                    self._ld_image = image              # the panel alerts for it (take_lie_detector)
        if why:
            self._end(why, own=True)
        return rec

    def _show(self, rec):
        state = rec.get("state") or "PAUSED"              # a guard's pause (focus, stale, missing) has no intent
        reason = rec.get("reason") if rec.get("state") else rec.get("sent")
        lc = rec.get("level_change")
        with self._status_lock:
            s = self.status
            s.state, s.reason = state, str(reason or "")
            s.attempted = f"nothing sent (no-key run): {rec.get('sent') or '-'}"
            if lc:
                if rec.get("verified"):
                    s.verified += 1
                else:
                    s.unverified += 1

    def _end(self, why, own=False):
        with self._tick_lock:
            if self._ended:
                return
            self._ended = True
            self._stop_ev.set()
            if self.session is not None:
                self.session.stop(why)                  # keeps the session's own first reason; releases every key
                why = self.session.stopped or why
            if self.engine is not None:
                self.engine.stop_watchdog()             # also releases every (recorded) held key
            with self._status_lock:
                if self.status.running:
                    self.status.running = False; self.status.stopped_reason = why
        log.info("smart patrol run stopped: %s", why)
        if own and self.notify is not None:             # the run stopped BY ITSELF: the panel's notice (farm parity)
            try:
                self.notify(why)
            except Exception:
                log.exception("smart patrol stop notice failed")

    def _run(self):
        last_id, last_t = None, None
        stale_s = self.session.lim.stale_s
        try:
            while not self._stop_ev.is_set():
                r = self.latest()
                obs = getattr(r, "obs", None)
                now = self.clock()
                if obs is None or (obs.frame_id == last_id and now - obs.t <= stale_s):
                    self._stop_ev.wait(0.02); continue
                if last_t is not None and now - last_t < TICK_S:
                    self._stop_ev.wait(TICK_S - (now - last_t)); continue
                last_id, last_t = obs.frame_id, now
                if self.decide(obs, getattr(r, "image", None)) is None:
                    return
        except Exception as e:                          # never leave a (recorded) key held on an error
            log.exception("smart patrol run error")
            self._end(f"error: {type(e).__name__}: {e}", own=True)
