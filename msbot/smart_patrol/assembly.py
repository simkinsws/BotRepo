"""The ONE assembly of a Smart Patrol session (F-13 slice 1, 2026-12-07; decision D4 of
C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/F13_SMART_PATROL_START_PLAN.md), shared by the lab session tool
(tools/smart_patrol_session.py, moved onto it mechanically: its gates, CLI, behaviour and summary are unchanged) and the
application's Smart Patrol run (msbot/smart_patrol/app_run.py).

Only the parts both need: the recording keyboard, the map's registration, one frame's registration + reference marker,
and the controller + session construction. Everything lab-only stays in the tool (its lab environment defaults, the
gates, the key-release guard, R-B8, the loop, the cleanup and the summary). Nothing here sends a key: the session is
given the InputEngine its caller built. Collaborators are imported inside the functions (resolved at call time), so the
tests' patches of msbot.smart_patrol.controller.Controller / executor.SmartPatrolSession reach them."""
import time
from collections import deque
from dataclasses import replace


class RecordingKeyboard:
    """DRY keyboard: records, never sends (same InputEngine code path as a real run). maxlen None: every event (the lab
    tool counts them for its summary); a number: only the newest maxlen events (the app's no-key run: bounded memory)."""

    def __init__(self, maxlen=None):
        self.events = [] if maxlen is None else deque(maxlen=maxlen)

    def down(self, key):
        self.events.append(("down", key, time.monotonic()))

    def up(self, key):
        self.events.append(("up", key, time.monotonic()))


class NoGeometry(LookupError):
    """The catalog has no valid geometry for the map (and ONLY that: an error while reading a listed map's files is
    not this - it propagates as before)."""


def registration(catalog, map_id):
    """(catalog entry, RegistrationOffset) of catalog map `map_id`; NoGeometry if the catalog has no valid geometry."""
    from .localize import RegistrationOffset
    if not catalog.has(map_id):
        raise NoGeometry(f"map {map_id} has no catalog geometry")
    e = catalog.maps[map_id]
    return e, RegistrationOffset(catalog.root / e["json"], catalog.root / e["png"])


def register(obs, image, reg, minimap_cfg=None, timed=None):
    """(observation, offset) of one frame: the frozen geometry registered on the frame's minimap and Smart Patrol's
    reference marker (localize.reference_marker), exactly as the session tool's loop did. Without a minimap rectangle
    the observation is returned unchanged and the offset is None. minimap_cfg: the profile's minimap settings;
    timed(name, fn): the caller's profiler (the tool's labels 'map: registration' / 'map: reference marker')."""
    from .localize import reference_marker
    timed = timed or (lambda name, fn: fn())
    off = None
    if obs.minimap is not None:
        x1, y1, x2, y2 = (int(v) for v in obs.minimap.rect)
        off = timed("map: registration", lambda: reg(image[y1:y2, x1:x2]))
        obs = timed("map: reference marker", lambda: reference_marker(obs, image, reg, off, minimap_cfg))
    return obs, off


def build(catalog, map_id, farm_cfg, engine, estop, log_dir, sp_cfg, ex_cfg, limits, controller_cls=None, notify=None,
          clock=None):
    """(session, controller, farm_cfg, map_info): the map's geometry with its WZ semantics (map_data.load: the WZ map
    scale, ladder and foothold flags), the controller (controller_cls, default controller.Controller) and the
    SmartPatrolSession on the caller's InputEngine / emergency stop. log_dir None: no session log. notify / clock: the
    session's optional arguments (left at their defaults when None)."""
    from . import executor as EX
    from . import map_data as MAP_DATA
    if controller_cls is None:
        from . import controller as CTL
        controller_cls = CTL.Controller
    geo, farm_cfg, map_info = MAP_DATA.load(catalog, map_id, farm_cfg)
    ctl = controller_cls(geo, farm_cfg, sp_cfg)
    kw = {k: v for k, v in (("notify", notify), ("clock", clock)) if v is not None}
    ses = EX.SmartPatrolSession(ctl, engine, estop, log_dir, ex_cfg, limits, **kw)
    return ses, ctl, farm_cfg, map_info


def no_key_limits(lim):
    """The app's internal no-key run (decision D3): only the open-loop watchdogs are off - no movement while walking,
    no progress, the climb-attempt cap and the session time cap (nothing moves the character, so they cannot hold);
    every other guard (E-stop, Lie Detector, focus, character lost, HP, stale / stalled capture, map) stays."""
    return replace(lim, max_seconds=1e9, max_climb_attempts=None, no_move_s=1e9, no_progress_s=1e9)
