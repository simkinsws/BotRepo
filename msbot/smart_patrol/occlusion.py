"""P-10: the Occlusion Recovery Manager (ORM; 2026-12-04, user-approved architecture; switch
SmartPatrolConfig.located_walk / --located-walk, OFF by default; product mode only - never in strict validation).

Report: C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/P10_OCCLUSION_RECOVERY_MANAGER.md.

The layers stay apart:
  observation   the engine's calibrated recognition (obs.player) and the game's minimap marker - unchanged;
  state         ONE per-tick character state, decided here:
                  RECOGNIZED  obs.player present (the unchanged recognition chain): the only state that verifies
                              anything and the only one that resets the session's character-loss timer;
                  LOCATED     no recognition, but located.LocatedTrack's evidence holds (unique marker, confirmed
                              registration, HP readable, game in front, continuous since a recognition): a WORLD position
                              only - an uncertain estimate. No stance, no screen position, no transition;
                  MISSING     anything else: every key released, nothing sent (unchanged);
  intent        the controller's navigation (mode, leg, goal) - SUSPENDED while the character is not recognized;
  authorization one table for every mode (authorize) and one recovery ladder (below).

The ladder (LOCATED ticks only; the session's unchanged 3 s character-loss stop bounds all of it):
  - patrol (FARM): the located walk (Controller._located_walk) at once, as validated live (37 / 37 reacquired);
  - otherwise, or when that walk cannot go on: no key until the marker has been still for STILL_FRAMES LOCATED ticks
    (in flight, falling, knocked back or climbing: no key) AND START_S has passed since the last RECOGNIZED tick (a
    brief gap in a leg resumes exactly as before - 181 of 189 recorded gaps end within 1 s), then
      rung A: a walk - the bot's own last walk where the marker reads a platform, else toward the nearest spot the
              geometry explains (the Step 1 probe's side rule); held only while the marker moves in x, at most RUNG_S,
              never past that platform's speed-aware turn margin; it ends at once when the reading leaves the
              platform it started on or the marker steps down FALL_PX (a fall or knock-back: no key while falling);
      rung B: the other way, with the same bounds, once the marker is still again;
      rung C: only if both walks ran and neither moved the map x (a standing character walks; a hanging one does
              not): 'down', held only while the marker moves down (bounded by the 3 s stop only);
    then no key.
  Never 'up', a jump, a tap, an attack or a potion. Nothing on a LOCATED tick accepts a level change, confirms or
  changes a platform, refines the calibration or advances the suspended intent.
Budget, at the live tick period p95 0.218 s: stillness (5 ticks, ~1.1 s) + 2 x (RUNG_S + one tick) end both moving
walks by ~2.9 s; walks that do not move end after NO_MOVE_S each, so rung C starts by ~2.5 s - all inside the unchanged
3 s since the last RECOGNIZED tick.

Reacquisition (the next RECOGNIZED tick): if a ladder rung sent a key, the suspended intent is NOT resumed:
Controller.after_occlusion() restarts every confirmation WITHOUT the old climb evidence, makes the stance unknown and
gives up an interrupted travel / climb / jump leg through the existing failure paths. Whatever the unchanged localizer
then confirms elsewhere is 'displaced' - never a verified transition. A gap in which the ladder sent nothing resumes
exactly as before (the short-gap rules are unchanged)."""
from dataclasses import replace

from .located import LocatedTrack, world

STILL_FRAMES = 5      # LOCATED ticks with the marker within STILL_PX in both axes before a ladder rung (the Step 1
STILL_PX = 1.0        # probe's stillness test, in world coordinates); between rungs 2 ticks
START_S = 0.8         # no rung before this long since the last RECOGNIZED tick: a brief gap resumes exactly as before
#                       (identity evidence: with stillness alone a 0.47 s gap at a walk-off take-off lost its leg)
RUNG_S = 0.7          # longest walk rung (both walks inside the 3 s stop at the live p95 tick period)
NO_MOVE_S = 0.5       # a rung ends after this long without movement
MOVED_PX = 0.5        # a world step this large is movement (the marker is quantized to 1 px)
FALL_PX = 2.0         # a downward marker step this large in one tick ends a walk rung (a quantized marker on a
#                       walkable slope steps at most 1 px per tick)
WALKS = ("left", "right")
LOCATED_KEYS = {None, "left", "right", "down"}     # the authorization table's LOCATED row ('down': rung C only)


def other(side):
    return "left" if side == "right" else "right"


class OcclusionManager:
    """per session: the LOCATED evidence chain plus the episode (consecutive ticks without recognition)."""

    def __init__(self, max_gap_s):
        self.track = LocatedTrack(max_gap_s)
        self.note = None                   # this tick's state note for the session log
        self.rungs = 0                     # ladder rungs started this session
        self.seen_t = None                 # session time of the last RECOGNIZED tick
        self._episode()

    def _episode(self):
        self.open = False                  # an episode without recognition is in progress
        self.ladder = False                # the ladder runs (else the patrol's located walk)
        self.acted = False                 # a ladder rung sent a key in this episode -> reassessment at reacquisition
        self.hist = []                     # world positions of this episode's LOCATED ticks
        self.rung = None                   # the rung in progress (dict, see _start)
        self.done = []                     # finished rungs: (name, key, moved); moved None = not run (no room)

    # ------------------------------------------------------------------ character state
    def recognized(self, ctl, obs, offset, now):
        """a RECOGNIZED tick: a LOCATED run may begin here; it ends the episode. Returns the controller's reassessment
        Intent when a ladder rung acted in the episode, else None."""
        self.track.recognized(obs, offset)
        it = ctl.after_occlusion(now, self._last_walk()) if self.open and self.acted else None
        self._episode()
        self.seen_t = now
        return it

    def _last_walk(self):
        """the walk key the ladder pressed last (the bot's own last walk for the controller), or None."""
        if self.rung is not None and self.rung["key"] in WALKS:
            return self.rung["key"]
        return next((key for _, key, moved in reversed(self.done) if key in WALKS and moved is not None), None)

    def unrecognized(self, ctl, obs, offset):
        """True = LOCATED, False = MISSING (self.note says why)."""
        self.open = True
        if not ctl.located_ready():
            self.track.reset()
            self.note = f"no: not in this state ({ctl.mode}" + (", no platform yet" if ctl.platform is None else "") + ")"
            return False
        if not self.track.step(obs, offset):
            self.note = "no: " + self.track.why
            return False
        self.note = "located"
        return True

    # ------------------------------------------------------------------ authorization
    def authorize(self, it):
        """the LOCATED row of the table: a walk, no key, or 'down' as rung C - anything else is refused (no key)."""
        rung_c = self.rung is not None and self.rung["name"] == "C"
        if it.action in LOCATED_KEYS and (it.action != "down" or rung_c):
            return it
        return replace(it, state="PAUSED", action=None, decision=None, keep_walking=None,
                       reason=f"located, not recognized: {it.action} refused - {it.reason}")

    # ------------------------------------------------------------------ recovery
    def act(self, ctl, obs, offset, now, keep_s):
        """the ORM's Intent for a LOCATED tick."""
        self.hist = (self.hist + [world(obs, offset)])[-STILL_FRAMES:]
        if not self.ladder and ctl.mode == "FARM":
            it = ctl.tick(obs, offset, None, now, None, located=True)          # the located walk (validated live)
            if it.state == "LOCATED":
                return self.authorize(it)
            self.ladder = True               # it cannot go on here (another platform, no room, unexplained): the ladder
        ctl.interrupt_observation(keep_s=keep_s)                              # as at a missed character
        return self.authorize(self._ladder(ctl, obs, offset, now))

    def _still(self, n=STILL_FRAMES):
        h = self.hist[-n:]
        return (len(h) >= n and max(p[0] for p in h) - min(p[0] for p in h) <= STILL_PX
                and max(p[1] for p in h) - min(p[1] for p in h) <= STILL_PX)

    def _intent(self, ctl, key, why):
        return ctl.occlusion_intent(key, f"located, not recognized - occlusion recovery: {why}")

    def _ladder(self, ctl, obs, offset, now):
        loc, gx, gy, bounds = ctl.occlusion_position(obs, offset, now)
        if self.rung is not None:
            it = self._continue(ctl, loc, gx, gy, bounds, now)
            if it is not None:
                return it
        if not self.done:
            if not self._still():
                return self._intent(ctl, None, "no key while the marker moves (in flight, falling, climbing or "
                                               "knocked back); the suspended intent waits for a recognition")
            if self.seen_t is None or now - self.seen_t < START_S:
                return self._intent(ctl, None, f"no key in the first {START_S:.1f} s (a brief gap resumes exactly "
                                               f"as before)")
        elif not self._still(2):
            return self._intent(ctl, None, "no key while the marker moves (between rungs)")
        return self._start(ctl, loc, gx, gy, bounds, now)

    def _start(self, ctl, loc, gx, gy, bounds, now):
        names = [d[0] for d in self.done]
        if not names:
            side, why = ctl.occlusion_side(gx, gy, loc)
            name = "A"
        elif names == ["A"]:
            side, why, name = other(self.done[0][1]), "the other way", "B"
        else:
            side = None
        if side is not None:
            if bounds is not None and self._at_end(side, loc.x, bounds):
                self.done.append((name, side, None))                           # not run: no room this way
                return self._start(ctl, loc, gx, gy, bounds, now)
            self._begin(name, side, now, gx, gy, bounds)
            return self._intent(ctl, side, f"rung {name}: walk {side} ({why}), held only while the marker moves, at "
                                           f"most {RUNG_S:.1f} s; {ctl.mode} suspended")
        walks = [d for d in self.done if d[0] in ("A", "B")]
        if names == ["A", "B"] and len(walks) == 2 and all(d[2] is False for d in walks):
            self._begin("C", "down", now, gx, gy, bounds)
            return self._intent(ctl, "down", "rung C: neither walk moved the character - down, held only while the "
                                             "marker moves down")
        return self._intent(ctl, None, "rungs done - no key (the unchanged character-loss stop decides)")

    def _begin(self, name, key, now, gx, gy, bounds):
        """ref: the position of the last response (walk: x; down: y); plat: started on a platform reading."""
        self.rung = dict(name=name, key=key, t0=now, ref=(gx, gy), tref=now, moved=False, x0=gx,
                         plat=bounds is not None, y=gy)
        self.acted = True; self.rungs += 1

    @staticmethod
    def _at_end(side, x, bounds):
        return x is None or (x >= bounds[1] if side == "right" else x <= bounds[0])

    def _continue(self, ctl, loc, gx, gy, bounds, now):
        """the rung in progress: its key while the marker responds; None when it ends (the next rung may start)."""
        r = self.rung
        if r["key"] in WALKS:
            r["moved"] = r["moved"] or abs(gx - r["x0"]) >= MOVED_PX
            if abs(gx - r["ref"][0]) >= MOVED_PX:                              # a walk responds in x only
                r["ref"], r["tref"] = (gx, gy), now
            end = (now - r["t0"] > RUNG_S or now - r["tref"] > NO_MOVE_S
                   or (bounds is not None and self._at_end(r["key"], loc.x, bounds))
                   or (r["plat"] and bounds is None)            # left its platform reading: an end, a fall, a knock-back
                   or gy - r["y"] >= FALL_PX)                   # stepped down: falling (minimap y grows downward)
        else:
            if gy >= r["ref"][1] + MOVED_PX:
                r["ref"], r["tref"], r["moved"] = (gx, gy), now, True
            end = now - r["tref"] > NO_MOVE_S
        r["y"] = gy
        if end:
            self.rung = None
            self.done.append((r["name"], r["key"], r["moved"]))
            return None
        if r["key"] in WALKS:
            seen = "moving" if r["moved"] else "no movement yet"
        else:
            seen = "moving down" if r["moved"] else "no response yet"
        return self._intent(ctl, r["key"], f"rung {r['name']}: {r['key']} ({now - r['t0']:.1f} s, bounded; {seen})")
