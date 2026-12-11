"""M3 snapshot and policy table (C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/M3_POLICY.md; ARCHITECTURE_DECISION_2026-12-04.md
3.2, 4.1, K5). Hard safety (the session's stops, InputEngine, release guard, grants, the Lie Detector rule) is NOT here.

M3.1 - ONE record per tick of what is known about the observation, built ONCE by snapshot():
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
Where: the session (executor.py) builds it MID-CHAIN, at its identity decision: after the stops up to the
monster-picture stall; the 'character missing' pause, the D47 HP pause and the no-move / no-progress stops follow in
their original order and clocks (the identity decides the missing pause; lead-accepted 2026-12-05). It is passed to
Controller.tick; a direct caller of Controller.tick gets it from snapshot() on the same arguments. Sensing needs the
localizer's verdict, so finalize() sets it ONCE per tick, in Controller._tick right after Localizer.locate; before
that (and on ticks that never get there) it is None, read as not valid. finalize() completes the session's OWN object
in place, so the session and the controller hold ONE record (the same object, never a copy - review MINOR-1); a
controller that does not finalize (a scripted test double) leaves it None.

M3.2 - permit(snap, action, act): ONE pure table of which action classes may go out; it can only remove actions.
act is the controller's Activity (Controller.activity): the policy never reads modes, states or position labels.
  row       RECOGNIZED                                        LOCATED (only if located_allowed)   MISSING
  walk      yes                                               yes                                 no
  vertical  yes                                               'down' only as the rung C in course no
                                                              on a verified platform (M6)
  jump/tap  yes                                               no                                  no
  attack    the combat profile (the attack gate decides)      no                                  no
  potion    patrol / travel / recover / jump approach, on a   no                                  no
            platform (a jump approach: its start platform)
  mp_potion the potion row without recover (0.1.6 C2, M6.3:  no                                  no
            asked only when an MP potion key is configured)
  jump_attack combat profile, patrol, read on a verified          no                                  no
            platform, this tick's jump attack decided with its
            end margin and overhead room (0.1.6 C3, jump_attack.py;
            asked with the attack row; never climb / jump / recover)
located_allowed: the P-10 switch, product profile, not latched. M6 (user-approved 2026-12-06): also before the first
platform (P-10c, was DENY) - there walks only. No key (None) is never refused. First version = the d04cf2f decisions.
The session asks its rows on the FINAL intent (after any filtering) and logs each refusal's reason (asked, the row's
'refused'). M3.3: the vertical row's STANDING evidence is not a row input: Controller._upright decides which rung of
the recovery ladder runs (a 'down' rung, a climb back) - a choice inside the episode; refusing its key here would
leave the episode's rung started but never pressed."""
from dataclasses import dataclass, replace

RECOGNIZED, LOCATED, MISSING = "RECOGNIZED", "LOCATED", "MISSING"
POTION_PHASES = ("patrol", "travel", "recover", "jump approach")
MP_POTION_PHASES = ("patrol", "travel", "jump approach")   # 0.1.6 C2 (M6.3): an MP potion never in a recovery episode
ROWS = {"left": "walk", "right": "walk", "up": "vertical", "down": "vertical", "jump": "jump", "jump_up": "jump",
        "tap_left": "tap", "tap_right": "tap", "attack": "attack", "potion": "potion", "mp_potion": "mp_potion",
        "jump_attack": "jump attack"}


@dataclass
class Snapshot:                   # not frozen: finalize() sets `sensing` once, in place (one shared record, MINOR-1)
    identity: str                 # RECOGNIZED / LOCATED / MISSING
    foreground: object = None     # obs.foreground: True / False / None
    hp_readable: bool = False
    sensing: object = None        # None until finalize(); then True / False


@dataclass(frozen=True)
class Activity:
    """the controller's facts for one tick (Controller.activity)."""
    phase: str = "paused"         # patrol / travel / recover / climb / jump approach / jump air / paused / latched /
    #                               other (a mode / state pair no row lists: refused wherever a phase is required)
    on_platform: bool = False     # the tick's reading is a platform (a jump approach: the leg's start platform)
    verified: bool = False        # a verified platform exists (Controller.platform)
    rung_down: bool = False       # LOCATED: the recovery episode's rung C ('down') is in course
    product: bool = False         # profile: product (recovery, no strict validation); False = strict
    located_walk: bool = False    # profile: the P-10 switch (smart patrol enabled)
    combat: bool = False          # profile: attacks authorised in this session; False = movement-only
    jump_room: bool = False       # 0.1.6 C3: this tick's Intent is the jump attack the controller decided, with its end
    #                               margin and overhead room (jump_attack.JumpAttacks.ready); False without jump attacks


def snapshot(obs, located=False):
    """the tick's record. located: the ORM's verdict that a tick WITHOUT recognition is LOCATED (located.py)."""
    identity = LOCATED if located else RECOGNIZED if getattr(obs, "player", None) is not None else MISSING
    return Snapshot(identity, getattr(obs, "foreground", None), getattr(obs, "hp", None) is not None)


def finalize(snap, obs, offset, loc):
    """sets the snapshot's sensing validity IN PLACE, from the localizer's verdict `loc` on this tick's (obs, offset);
    returns the same object (the session's record, shared with the controller)."""
    snap.sensing = bool(
        obs is not None and snap.foreground is not False and obs.marker is not None and offset is not None
        and loc.offset is not None and loc.status != "MISSING"
        and not loc.reason.startswith("registration not confirmed"))
    return snap


def located_allowed(act):
    """may a tick without recognition be LOCATED at all (the ORM asks before the tick; the LOCATED row again)."""
    return act.located_walk and act.product and act.phase != "latched"


def permit(snap, action, act):
    """(ok, why): may `action` (an Intent action, '+'-joined tokens, or 'potion') go out? why names the refused row."""
    if action is None:
        return True, ""
    toks = action.split("+")
    row = "+".join(ROWS.get(t, t) for t in toks)
    if snap.identity == LOCATED:
        if located_allowed(act) and (action in ("left", "right") or (action == "down" and act.rung_down
                                                                     and act.verified)):   # M6: never before a platform
            return True, ""
        return False, f"located, not recognized: {row} refused ({action})"
    if snap.identity != RECOGNIZED:
        return False, f"not recognized: {row} refused ({action})"
    if action == "potion" and not (act.on_platform and act.phase in POTION_PHASES):
        return False, f"potion refused: {act.phase}" + ("" if act.on_platform else ", not read on a platform")
    if action == "mp_potion" and not (act.on_platform and act.phase in MP_POTION_PHASES):
        return False, f"MP potion refused: {act.phase}" + ("" if act.on_platform else ", not read on a platform")
    if "attack" in toks and not act.combat:
        return False, "attack refused: movement-only profile"
    if "jump_attack" in toks and not (len(toks) == 1 and act.combat and act.phase == "patrol" and act.on_platform
                                      and act.verified and act.jump_room):
        return False, (f"jump attack refused: {act.phase}" + ("" if act.combat else ", movement-only profile")
                       + ("" if act.on_platform and act.verified else ", not read on a verified platform")
                       + ("" if act.jump_room else ", no jump attack decided with its room on this tick"))
    return True, ""


def asked(snap, action, act, refused):
    """permit(...)[0]; a refusal's reason is appended to the list `refused` (the session row's record, MINOR-4)."""
    ok, why = permit(snap, action, act)
    if not ok:
        refused.append(why)
    return ok


def filtered(it, snap, act):
    """the Intent with a refused action removed: PAUSED, no key, the refusal named."""
    ok, why = permit(snap, it.action, act)
    return it if ok else replace(it, state="PAUSED", action=None, decision=None, keep_walking=None,
                                 reason=f"{why} - {it.reason}")
