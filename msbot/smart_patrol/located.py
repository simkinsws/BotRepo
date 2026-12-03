"""P-10 option (b): LOCATED, never RECOGNIZED (2026-12-03; OFF by default: SmartPatrolConfig.located_walk).

RECOGNIZED  the existing recognition chain found the character on screen (obs.player). Unchanged; nothing here reads
            or changes it.
LOCATED     a tick WITHOUT recognition on which the game's own minimap player marker still locates the character.
            The marker is drawn by the game for every character (no appearance, name or calibration value) and lies
            on the minimap UI, never behind the map's foreground: it survives the foreground vegetation that hides the
            character (P-10, Monkey Swamp I).

A tick is LOCATED only when ALL of these hold:
  - the game is in front;
  - the marker is found and unique (marker status OK: an AMBIGUOUS or missing marker refuses);
  - the registration is confirmed (score >= FLOOR_OK; a carried-over dip does not count);
  - HP is readable and above 0 (a death refuses; the session's HP stop is unchanged);
  - the tick continues an UNBROKEN run of LOCATED ticks that began right after a RECOGNIZED tick;
  - each step of that run is continuous in WORLD coordinates (marker minus registration offset, so a scrolling
    minimap whose raw marker stands still is judged correctly): |dx| <= JX and |dy| <= JY minimap px per tick, at
    most max_gap_s between frames. A knock-back, fall or re-registration jump ends the run until the next recognition.
Measured on 74 recorded sessions, 5 maps (P10_OCCLUSION_INVESTIGATION.md section 7): 130 / 134 occlusions continuous at
these bounds, every larger step real motion, 0 false marker readings in 76,976 ticks.

LOCATED never supplies a screen position or an identity, never resets or extends the character-loss timer (the
session's lost_stop_s counts time since the last RECOGNIZED tick, unchanged) and never refines the calibration."""
from ..observation import Status
from .localize import FLOOR_OK

JX, JY = 3.0, 8.0          # world step bounds per tick (minimap px); the offline evaluation's bounds


def world(obs, offset):
    """(x, y) of the marker in geometry px, or None without a unique marker and a CONFIRMED registration."""
    if (obs is None or obs.marker is None or getattr(obs, "marker_status", Status.OK) != Status.OK
            or offset is None or offset[2] < FLOOR_OK):
        return None
    return obs.marker[0] - offset[0], obs.marker[1] - offset[1]


class LocatedTrack:
    """the evidence chain. recognized() on every RECOGNIZED tick; step() on a tick without recognition (True = LOCATED,
    with the reason it is not otherwise); reset() ends the run (any other tick without recognition)."""

    def __init__(self, max_gap_s=0.8):
        self.max_gap_s = max_gap_s
        self.prev = None                     # (world x, world y, frame t) of the run's last tick
        self.why = None                      # the last refusal (for the log)

    def reset(self):
        self.prev = None

    def recognized(self, obs, offset):
        w = world(obs, offset)
        self.prev = None if w is None else (w[0], w[1], obs.t)

    def step(self, obs, offset):
        why = self._refuse(obs, offset)
        if why is not None:
            self.prev, self.why = None, why
            return False
        w = world(obs, offset)
        self.prev, self.why = (w[0], w[1], obs.t), None
        return True

    def _refuse(self, obs, offset):
        if self.prev is None:
            return "no unbroken run from a recognition"
        if obs.foreground is not True:
            return "game not in front"
        if obs.marker is None or getattr(obs, "marker_status", Status.OK) != Status.OK:
            return "marker missing or not unique"
        if offset is None or offset[2] < FLOOR_OK:
            return "registration not confirmed"
        if obs.hp is None or obs.hp.percent <= 0:
            return "HP not readable"
        x0, y0, t0 = self.prev
        if not 0 < obs.t - t0 <= self.max_gap_s:
            return f"frame gap {obs.t - t0:.2f} s"
        x, y = world(obs, offset)
        if abs(x - x0) > JX or abs(y - y0) > JY:
            return f"marker jumped ({x - x0:+.1f}, {y - y0:+.1f}) px"
        return None
