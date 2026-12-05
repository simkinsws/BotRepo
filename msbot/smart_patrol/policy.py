"""M3.1 snapshot (C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/M3_POLICY.md; ARCHITECTURE_DECISION_2026-12-04.md 3.2, 4.1).

ONE record per tick of what is known about the observation, built ONCE by snapshot():
  identity     RECOGNIZED  the unchanged recognition chain found the character (obs.player);
               LOCATED     no recognition, but the Occlusion Recovery Manager's evidence chain (located.LocatedTrack,
                           unchanged) locates it by the game's minimap marker - the session's verdict, passed in;
               MISSING     anything else;
  foreground   the game window in front: True / False / None (not known: recordings, tests);
  hp_readable  an HP reading exists;
  sensing      VALID SENSING, the ONE definition (finalize): the game not known to be in the background, a marker, a
               registration offset, and the localizer's verdict confirmed or carried (not 'no marker', 'no minimap' or
               'registration not confirmed'). Stale frames, a MISSING character and (combat sessions) unreadable HP
               never reach the controller: the session pauses first, every key released.
Where: the session (executor.py) builds it at its identity decision, after its stops (unchanged order and clocks; the
character-loss stop keeps its own clock), and passes it to Controller.tick; a direct caller of Controller.tick gets it
from snapshot() on the same arguments. Sensing needs the localizer's verdict, so finalize() sets it ONCE per tick, in
Controller._tick right after Localizer.locate; before that (and on ticks that never get there) it is None, read as
not valid. Nothing here sends, permits or refuses an action."""
from dataclasses import dataclass, replace

RECOGNIZED, LOCATED, MISSING = "RECOGNIZED", "LOCATED", "MISSING"


@dataclass(frozen=True)
class Snapshot:
    identity: str                 # RECOGNIZED / LOCATED / MISSING
    foreground: object = None     # obs.foreground: True / False / None
    hp_readable: bool = False
    sensing: object = None        # None until finalize(); then True / False


def snapshot(obs, located=False):
    """the tick's record. located: the ORM's verdict that a tick WITHOUT recognition is LOCATED (located.py)."""
    identity = LOCATED if located else RECOGNIZED if getattr(obs, "player", None) is not None else MISSING
    return Snapshot(identity, getattr(obs, "foreground", None), getattr(obs, "hp", None) is not None)


def finalize(snap, obs, offset, loc):
    """the snapshot with its sensing validity, from the localizer's verdict `loc` on this tick's (obs, offset)."""
    return replace(snap, sensing=bool(
        obs is not None and snap.foreground is not False and obs.marker is not None and offset is not None
        and loc.offset is not None and loc.status != "MISSING"
        and not loc.reason.startswith("registration not confirmed")))
