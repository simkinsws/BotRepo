"""Monster observations for Smart Patrol from R-B8 (primary) or the engine search, as ONE interface.
Both sources deliver msbot.observation.MonsterObs; only status / timing differ (verified offline 2026-11-29).
`picture_t` = capture time of the analysed picture (R-B8 frame_t, engine t - monsters_age_s)."""
from dataclasses import dataclass


@dataclass(frozen=True)
class MonsterView:
    source: str                   # "rb8" | "engine"
    ok: bool                      # the source produced a usable list
    monsters: tuple               # MonsterObs (screen px, feet_y included)
    picture_t: float              # capture time of the analysed picture (monotonic s)
    frame_id: int = -1

    def age(self, now):
        return now - self.picture_t


NO_PICTURE_T = -1e9            # I1 (2026-12-01): unknown capture time -> never fresh (S6 fails closed)
FUTURE_TOL_S = 0.05            # C1: a picture dated later than now (beyond rounding) comes from another clock: invalid


def usable(mv, now, max_age_s):
    """C1 (2026-12-02): ONE definition of a usable monster picture, shared by the controller's S6 and the session's
    perception-stall guard: the source produced a list, the picture is at most max_age_s old and not dated in the
    future (a capture time from another clock would otherwise pass S6 for ever)."""
    return mv is not None and mv.ok and -FUTURE_TOL_S <= mv.age(now) <= max_age_s


def from_rb8(result):
    """the result's detection time is NOT the picture's age: without a frame_t (Diagnostics.start with a 2-tuple
    get_frame) the age would be understated by the detection time (0.2-0.35 s, I0) - so it counts as not fresh."""
    t = result.frame_t if result.frame_t is not None else NO_PICTURE_T
    return MonsterView("rb8", result.status in ("ok", "partial"), tuple(result.monsters), t, result.frame_id)


def from_engine(obs):
    st = getattr(obs.monsters_status, "value", obs.monsters_status)
    return MonsterView("engine", st in ("OK", "TOO_MANY"), tuple(obs.monsters), obs.t - (obs.monsters_age_s or 0.0),
                       obs.monsters_frame_id)
