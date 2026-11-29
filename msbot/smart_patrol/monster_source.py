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


def from_rb8(result):
    t = result.frame_t if result.frame_t is not None else result.t
    return MonsterView("rb8", result.status in ("ok", "partial"), tuple(result.monsters), t, result.frame_id)


def from_engine(obs):
    st = getattr(obs.monsters_status, "value", obs.monsters_status)
    return MonsterView("engine", st in ("OK", "TOO_MANY"), tuple(obs.monsters), obs.t - (obs.monsters_age_s or 0.0),
                       obs.monsters_frame_id)
