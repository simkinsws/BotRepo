"""P-10: the Occlusion Recovery Manager (ORM; 2026-12-04, user-approved architecture; switch
SmartPatrolConfig.located_walk / --located-walk, OFF by default; product mode only - never in strict validation).

Report: C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/P10_OCCLUSION_RECOVERY_MANAGER.md.

The layers stay apart:
  observation   the engine's calibrated recognition (obs.player) and the game's minimap marker - unchanged;
  state         ONE per-tick character state, recorded in the tick's policy.Snapshot (M3.1; LOCATED: unrecognized):
                  RECOGNIZED  obs.player present (the unchanged recognition chain): the only state that verifies
                              anything and the only one that resets the session's character-loss timer;
                  LOCATED     no recognition, but located.LocatedTrack's evidence holds (unique marker, confirmed
                              registration, HP readable, game in front, continuous since a recognition): a WORLD position
                              only - an uncertain estimate. No stance, no screen position, no transition;
                  MISSING     anything else: every key released, nothing sent (unchanged);
  intent        the controller's navigation (mode, leg, goal) - SUSPENDED while the character is not recognized;
  authorization one table for every mode (authorize) and one recovery ladder (below).

The ladder (LOCATED ticks only; M2.2: run by the ONE recovery episode, Controller._hidden - this module keeps the
LOCATED evidence, the per-occlusion stillness history and ladder flag, the authorization row, the event counts and the
ladder's constants; the session's unchanged 3 s character-loss stop bounds all of it):
  - patrol (FARM): the located walk (Controller._located_walk) at once, as validated live (37 / 37 reacquired);
  - otherwise, or when that walk cannot go on: no key until the marker has been still for STILL_FRAMES LOCATED ticks
    (in flight, falling, knocked back or climbing: no key) AND START_S has passed since the last RECOGNIZED tick (a
    brief gap in a leg resumes exactly as before - 181 of 189 recorded gaps end within 1 s), then
      rung A: a walk - the bot's own last walk where the marker reads a platform, else toward the nearest spot the
              geometry explains (the Step 1 probe's side rule); held only while the marker moves in x, at most RUNG_S,
              never past that platform's speed-aware turn margin; it ends at once when the reading leaves the
              platform it started on or the marker steps down FALL_PX (a fall or knock-back: no key while falling);
      rung B: the other way, with the same bounds, once the marker is still again (2 ticks);
      rung C: only if both walks ran and their Responses (judged at the release, response.py located=True) are 'none'
              (a standing character walks; a hanging one does not): 'down', held only while the marker moves down;
    then no key.
  Never 'up', a jump, a tap, an attack or a potion. Nothing on a LOCATED tick accepts a level change, confirms or
  changes a platform, refines the calibration or advances the suspended intent.
Budget, at the live tick period p95 0.218 s: stillness (5 ticks, ~1.1 s) + 2 x (RUNG_S + one tick) end both moving
walks by ~2.9 s; walks that do not move end after NO_MOVE_S each, so rung C starts by ~2.5 s - all inside the unchanged
3 s since the last RECOGNIZED tick.

Reacquisition (the next RECOGNIZED tick): if a LOCATED rung started in the episode, the suspended intent is NOT
resumed: Controller.after_occlusion() (the episode's one reassessment) restarts every confirmation WITHOUT the old climb
evidence, makes the stance unknown and gives up an interrupted travel / climb / jump leg through the existing failure
paths; the episode's LOCATED cycle ends there (one budget) and the episode stays open until a confirmed platform.
Whatever the unchanged localizer then confirms elsewhere is 'displaced' - never a verified transition. A gap in which
no rung started resumes exactly as before (the short-gap rules are unchanged)."""
from dataclasses import replace

from .located import LocatedTrack, world

STILL_FRAMES = 5      # LOCATED ticks with the marker within STILL_PX in both axes before a ladder rung (the Step 1
STILL_PX = 1.0        # probe's stillness test, in world coordinates); between rungs 2 ticks
START_S = 0.8         # no rung before this long since the last RECOGNIZED tick: a brief gap resumes exactly as before
#                       (identity evidence: with stillness alone a 0.47 s gap at a walk-off take-off lost its leg)
RUNG_S = 0.7          # longest walk rung (both walks inside the 3 s stop at the live p95 tick period)
NO_MOVE_S = 0.5       # a rung ends after this long without movement
FALL_PX = 2.0         # a downward marker step this large in one tick ends a walk rung (a quantized marker on a
#                       walkable slope steps at most 1 px per tick)
LOCATED_KEYS = {None, "left", "right", "down"}     # the authorization table's LOCATED row ('down': rung C only)


class OcclusionManager:
    """per session: the LOCATED evidence chain, the per-occlusion evidence the episode's ladder reads (consecutive ticks
    without recognition), the authorization row and the event counts."""

    def __init__(self, max_gap_s):
        self.track = LocatedTrack(max_gap_s)
        self.note = None                   # this tick's state note for the session log
        self.rungs = 0                     # LOCATED ladder rungs started this session (counted by the controller)
        self.seen_t = None                 # session time of the last RECOGNIZED tick
        self._occlusion()

    def _occlusion(self):
        self.ladder = False                # the ladder runs (else the patrol's located walk)
        self.hist = []                     # world positions of this occlusion's LOCATED ticks
        self.down = False                  # the episode's rung C ('down') is in progress (set by the controller)

    # ------------------------------------------------------------------ character state
    def recognized(self, ctl, obs, offset, now):
        """a RECOGNIZED tick: a LOCATED run may begin here; it ends the occlusion. Returns the controller's reassessment
        Intent when a LOCATED rung started in the recovery episode, else None."""
        self.track.recognized(obs, offset)
        ep = ctl.episode
        it = ctl.after_occlusion(now) if ep is not None and ep.hid is not None else None
        self._occlusion()
        self.seen_t = now
        return it

    def unrecognized(self, ctl, obs, offset):
        """True = LOCATED, False = MISSING (self.note says why)."""
        if not ctl.located_ready():
            self.track.reset()
            self.note = f"no: not in this state ({ctl.mode}" + (", no platform yet" if ctl.platform is None else "") + ")"
            return False
        if not self.track.step(obs, offset):
            self.note = "no: " + self.track.why
            return False
        self.note = "located"
        self.hist = (self.hist + [world(obs, offset)])[-STILL_FRAMES:]
        return True

    def still(self, n=STILL_FRAMES):
        """the marker stayed within STILL_PX in both axes (world) over this occlusion's last n LOCATED ticks."""
        h = self.hist[-n:]
        return (len(h) >= n and max(p[0] for p in h) - min(p[0] for p in h) <= STILL_PX
                and max(p[1] for p in h) - min(p[1] for p in h) <= STILL_PX)

    # ------------------------------------------------------------------ authorization
    def authorize(self, it):
        """the LOCATED row of the table: a walk, no key, or 'down' as rung C - anything else is refused (no key)."""
        if it.action in LOCATED_KEYS and (it.action != "down" or self.down):
            return it
        return replace(it, state="PAUSED", action=None, decision=None, keep_walking=None,
                       reason=f"located, not recognized: {it.action} refused - {it.reason}")
