"""0.1.6 "Combat & Job Support", package C3 = M6.4 (jump attack in place) + M6.5 (moving jump attack), OFFLINE, phase A
(C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/V016_COMBAT_JOB_SUPPORT_PROPOSAL.md, revision 3: C3 row, R2.2, R2.3).
Live use needs JUMP_ATTACK_LIVE_APPROVED True AND a run authorization that NAMES CAPABILITY ("jump_attack"); fail closed
otherwise. 0.1.6 release (owner D-a, 2026-12-13): both (app_config.c2_authorize); the combat test builds before.
Phase B (the C2 pattern of the combat skill / MP potions): ONE switch in combat.json's optional "jump_attack" field
(combat_config.jump_on, 0.1.6 settings: ON BY DEFAULT - missing = ON, [] = off, an older list of kinds = ON); ON = every
kind (configured); lists are parsed by parse_kinds; setup() is the ONE rule that turns
requested kinds into a run's ExecConfig.jump_attack - combat on, the live constant, the run authorization naming
CAPABILITY, and the jump key (Alt, fixed: no new key, no Keyboard Mapping change), both walk keys and the attack key in
the session's keys AND the key-release guard's list; anything else is off with a note (fail closed). The app
(app_config.resolve / jump_live, app_run) asks only while the constant is True and authorizes by name through
app_config.c2_authorize (0.1.6: grants it); the lab session tool (--jump-attack) through c2_authorized (no lab grant
can name it today). Readiness / Farming text: combat_config.jump_attack_text, readiness.jump_attack.

What a jump attack is: ONE gated sequence inside the farm loop's own attack gate (FarmLoop._attack, the ONLY attack path;
its rules - facing turn first, interval, max turn taps, max bursts per target, the observation-after-the-last-key rule -
are unchanged). When the gate presses its attack key (the basic attack or the C2 skill key it chose: never a specific
skill), the press is preceded, in the same call, by the jump part:
  in_place  (M6.4)  the jump pulse (the fixed jump key, Alt), then the attack pulse;
  advance   (M6.5)  the walk key toward the target held (kept, never re-pressed, when the approach already holds it),
                    the jump pulse, the attack pulse, then every key released;
  retreat   (M6.5)  the walk key AWAY from the target held, the jump pulse, that key released, one turn tap toward the
                    target in the air (the gate's own turn_tap_s), the attack pulse.
A gate call that only turns, waits or refuses sends no jump. If the jump (or the retreat's turn) is not sent, the attack
is not sent either (no burst). The keys are the session's own (the jump key, the two walk keys, the attack key the gate
presses), each checked against the session's key list; the existing InputEngine pulse / hold_set / release only - no new
input primitive. The jump obeys the executor's existing jump rate limit (jump_every_s): no jump attack is DECIDED while
that limit would refuse the jump (review F1; the controller side reads the session's executor), so the sequence's own
rate-limit refusal is defence in depth - and a refusal before any key never drops the approach's kept walk key (its
key-up and the next tick's re-press would be the double tap KEY_GAP_S prevents). A sent jump is the bot's own Step 2
cause (Controller._cause_t), set by JumpAttacks.sent - never by a refused sequence (review F7).

When (PROVISIONAL, kept simple, documented): an enabled kind is used whenever its conditions hold, else the decision is
unchanged (the standing attack / the approach walk):
  retreat   the planner's ATTACK on a target within CONTACT_PX whose side is KNOWN from the observation (dx != 0; review
            F6: on overlap the planner's direction is the facing, so the retreat's sides come from dx, never from the
            facing) AND agrees with the planner's direction (review N1: a monster BEHIND the character never retreats
            - the gate records the decision's direction as its burst direction, so a disagreeing retreat would leave
            it believing the character faces the wrong way: a spurious turn tap after landing), and this tick's attack
            range still reaches it from the landing spot (|dx| + measured speed x the airtime, in screen px) - in
            practice a long-range attack only;
  in_place  the planner's ATTACK, with the turn margin to both ends and no refusing floor over the body span
            (+- BODY_PX; R2 below), AND either the character AT REST - the marker still in both axes AND no walk key
            of the bot
            within KEY_GAP_S (review M1: a still marker alone may be a walk that has not shown yet) - or (J1, S3
            revision 2) room for the carry - a jump while still gliding carries the glide through the airtime -
            exactly as a moving kind: a measured speed, the moving end margin and no refusing floor over the carry
            span (R2);
  advance   the planner's APPROACH to a target at most the measured speed x ADVANCE_S (screen px) beyond this tick's
            attack range, within the attack height band, on a FRESH monster list (S6 + S7, the planner observation's
            monsters_fresh: the burst then has K1 case A evidence, never a cached list): the approach becomes an attack
            decision (S7 mark and sightings as for its own ATTACK); the planner's engagement memory (last_attack_t /
            engaged_dir) is written only once its burst was actually SENT (review F2, JumpAttacks.sent): a refused or
            interval-blocked advance leaves it unchanged (else the next approach would stand in the engagement hold).
J3: a decided attack (ATTACK / APPROACH) that gets no jump attack keeps ONE short reason (rate limit, observation age,
identity / platform / episode / leg, a reachable floor N px above, no room to the platform end, kind off, ...) in the
row's 'jump_attack' note of that tick (take_note); no log line per tick.
Every kind needs (Controller state, this tick): RECOGNIZED, product mode, patrol (FARM) with no recovery episode, a
GENUINE platform reading of the current platform (no stance-held, carried or 'between surfaces' reading), a trusted
height (T1's rule for jumps), a fresh frame (max_obs_age_s), no jump attack still landing, and:
  end margin  in place at rest: the speed-aware turn margin (D72, Controller._turn_margin) on BOTH sides;
              moving (and an in-place jump NOT at rest: the moving margin): the turn margin + measured speed x
              (AIR_S + AIR_MARGIN_S + the frame's age) on BOTH sides. A moving kind (and an in-place jump not at rest)
              needs a MEASURED walking speed (max of Controller.walk_speed / walk_speed_steady, never assumed); with
              none it is not used.
              R1 (owner, 2026-12-12; revised after the review: a WZ chain "wall" is any vertical foothold - mostly a
              ledge's downward stub - never evidence of a barrier): NO margin toward a VERIFIED MAP-EDGE END
              (map_edges), for jump attacks only - the end of the geometry's walkable span (World.span_at) where
              (1) the end lies within the WZ TOL of the map's foothold extent on that side (x_extent: the min / max x
              of ALL WZ footholds, walls included - msbot.wz_map.x_extent, map_data "x_extent", World.map_edge; the
              game keeps the character within its footholds' extent [H]; S5: pushed toward Monkey Forest I's right
              ground end on 246 ticks, never past marker x 111.5 of 112.9, no fall [M]), (2) no floor lies lower
              than that end point within max(the carry bound - the turn margin + measured speed x (AIR_S +
              AIR_MARGIN_S + age) -, BODY_PX + PUSH_PX) of it horizontally, (3) the end was not contradicted in this
              session: a jump attack whose end or carry margin it waived (the plan records which end) that landed on
              a LOWER platform makes that one floor end UNCERTAIN for the rest of the session (per end, not
              map-wide; one warning in msbot.log and the row note). Every other end - an interior ledge, a floor
              below, a map without x_extent (a sidecar before schema 3) - is UNCERTAIN: its margin is unchanged. The
              row note says "at the map edge (WZ)" when a map-edge end waived a margin. Navigation, patrol turns,
              drops and walk-offs are unchanged (they never read it);
  overhead    REACH, not proximity (S3 revision 2): a floor of another platform blocks only when, over the span the
              character occupies during the jump (in place at rest: +- BODY_PX; moving: the carry span), it lies more
              than 0.05 above the current floor and at most the jump's reach = the measured UN-BUFFED rise (Step 0,
              no jump buff: Controller.jump_px) + the jump planner's own MARGIN (jumps.MARGIN) above it - one-way
              platforms are passed while rising and landed on while descending; a floor beyond reach (a rope-only
              platform) or only beside the span never blocks. Jump buffs (Haste) raise the jump by an UNMEASURED
              amount, so a floor slightly beyond reach can still be landed on: the existing displaced path, a
              recoverable displacement (never verified). R2 (owner, 2026-12-12, amended): that strict rule refuses
              ADVANCE and RETREAT always, the in-place kinds (at rest and moving) only while R2 is off; otherwise an
              in-place jump attack is refused by a floor above ONLY when that floor's own platform is cooling down
              (LANDED_COOLDOWN_S, fixed, restarted by a later landing): a jump attack landed on it. No other platform,
              open ground or map edge is affected;
  keys        a walk key the sequence presses anew (the advance's when not already held, both of the retreat's) only if
              the bot's last walk (Controller._last_walk) and the gate's last turn tap are KEY_GAP_S old: Cosmic's
              double-tap movement skill (owner 2026-12-11) must not be triggered by a re-press.
Landing (verified, never assumed): after a jump is sent the jump attack is pending. FARM ticks on the same platform
within AIR_S give no key (WAIT 'landing'; the policy reads them as 'jump air': the potion rows refuse there);
airborne ticks read off the platform and pause through the existing pipeline (no key). The first FARM tick on the
SAME platform after AIR_S - three consecutive genuine platform readings (Controller._confirm) - verifies the landing; a landing on another platform goes through the EXISTING S4 path
(Controller._displaced: re-plan from there) and is counted as 'landed elsewhere', never verified. No new recovery path.
decide() is the ONE place that settles a landing; watch() never settles, verifies or clears one.
R2's landing rules (owner, 2026-12-12, corrected after S7: a teleport is judged by a SUDDEN position jump, not by the
total sideways distance - S7's knock-back drifted about 13 px off a platform's end in 0.9 s and fell onto a low
platform, continuously): a landing elsewhere is EXPLAINED when the landed platform's floor (at the landing x) lies at or
below the take-off floor (any horizontal distance: drift plus a fall - ordinary knock-back, the displaced path alone,
never verified, no cooldown), or above it within the jump's reach (ctl.jump_px + jumps.MARGIN, floors_above's reach; any
horizontal distance: a push can carry the character during the rise) - only such a platform ABOVE cools down
(LANDED_COOLDOWN_S). It is UNEXPLAINED - R2 off for the rest of the session (the strict rule everywhere), ONE warning in
msbot.log and the row note - when that floor lies ABOVE beyond the jump's reach (or the take-off floor is unknown), or,
on any controller tick while the jump attack is landing (watch), the localization or the registration is lost (no valid
sensing) or uncertain (carried over), or the position JUMPS between two consecutive readings: a horizontal step beyond
max(TELEPORT_STEP_PX, TELEPORT_SPEED x their capture-time interval). The existing safety responses (displaced path,
pauses, stops) are exactly those without R2.
Policy: the row 'jump_attack' (policy.permit): RECOGNIZED, combat profile, patrol, read on a verified platform, and this
tick's jump attack decided with its room (Activity.jump_room). Never LOCATED / MISSING, on a rope, in a jump leg, in a
recovery episode or paused (airborne). The session re-checks the live constant, the named authorization, the decided
plan and the keys at execution (defence in depth): any refusal sends NOTHING (never the jump or the attack alone).
Every number marked PROVISIONAL is an assumption, never a measurement of this character; [M] marks measured values."""
import logging
import math
from dataclasses import dataclass, replace

from ..farm.input import PulseResult
from ..farm.planner import OVERLAP_PX, Decision, State
from . import jumps as JM
from . import policy as P

log = logging.getLogger("msbot.smart_patrol")

JUMP_ATTACK_LIVE_APPROVED = True    # 0.1.6 release (owner D-a 2026-12-13; test builds since 2026-12-12)
CAPABILITY = "jump_attack"          # the run authorization's name (app_config.APP_C2_CAPABILITIES)
ACTION = "jump_attack"              # the Intent action of a decided jump attack (the executor's own route)
KINDS = ("in_place", "advance", "retreat")

AIR_S = 2 * JM.APEX_S               # [M] airtime of the jump: apex 0.27-0.30 s measured live (Step 0, FSoE, one
#                                     character, no jump buff) -> 0.56 s up and down to the same floor
AIR_MARGIN_S = 0.25                 # PROVISIONAL: added to the airtime for the end margin - jump-raising buffs (Haste on
#                                     the lab character) lengthen the airtime by an UNMEASURED amount, plus landing latency
ADVANCE_S = 0.4                     # PROVISIONAL: the advance's extra reach is the measured speed x this (screen px) -
#                                     ONE character's Lucky Seven observation ([M], proposal R2.2): the stars leave about
#                                     0.4 s after the press, while a walking jump keeps the walking speed ([M], Step 0)
CONTACT_PX = OVERLAP_PX             # PROVISIONAL: 'contact' = the planner's overlap (15 screen px: a monster this close
#                                     counts on either side); not measured as a damage distance
BODY_PX = 1.5                       # PROVISIONAL (review M2): the span (+-, minimap px) an in-place jump at rest
#                                     occupies. The game lands the character by its foothold x (assumed, as the jump
#                                     planner's model); its minimap x is uncertain by marker quantization 0.5 + the
#                                     learned offset's quantization 0.5 (controller.CAL_WINDOW_MINIMAP_PX) plus the
#                                     measured per-map coarse-x bias of about 1 px (M1c Phase A: FSoE -1.00, HHG II
#                                     -0.95, MS1 up to -1.4), rounded to the body width (calib/fight.BODY_HALF_W, 22
#                                     screen px / 16 = 1.4; one character's art)
KEY_GAP_S = 0.5                     # PROVISIONAL: a walk key is pressed anew only this long after the last walk / turn
#                                     tap (2.5 x session_checks.DOUBLE_TAP_S; Cosmic's double-tap window is unmeasured)
LANDED_COOLDOWN_S = 30.0            # owner-set (R2, 2026-12-12): after a jump attack landed on a platform, no in-place
#                                     jump attack under THAT platform for this long (fixed; a later landing restarts it)
PUSH_PX = 8.0                       # PROVISIONAL (R2): the sideways push (minimap px) a hit may give the character in
#                                     the air - S5 (Monkey Forest I, 2026-12-12) measured mid-air pushes of 3-6 px [M];
#                                     R1: no floor lower than a map-edge end within max(the carry bound, BODY_PX + this)
TELEPORT_STEP_PX = 4.0              # PROVISIONAL (R2, owner 2026-12-12): a teleport is a SUDDEN position jump - between
TELEPORT_SPEED = 30.0               # two consecutive readings while a jump attack is landing, a horizontal step beyond
#                                     max(TELEPORT_STEP_PX, TELEPORT_SPEED x their capture-time interval) (minimap px;
#                                     px/s) is unexplained. Basis [M]: S7's knock-back (Monkey Forest I, 2026-12-12)
#                                     drifted 1-2 px per frame, about 14 px/s (13 px in 0.9 s); walking 7-11.5 px/s (the
#                                     lab character with and without Haste). Horizontal only: falls are fast vertically
#                                     and ordinary.
#                                     Fixed minimap px / px/s: every catalog map has scale 16; a map with another WZ
#                                     scale would need these derived from its scale, like jump_px.


def live():
    """the live lock, read where it is used (tests patch the module constant)."""
    return bool(JUMP_ATTACK_LIVE_APPROVED)


def authorized(authorize):
    """(ok, why) of the run authorization BY NAME (assembly._authorized: only an explicit (True, ...) allows)."""
    from .assembly import _authorized
    return _authorized(authorize, CAPABILITY)


def _walk_keys(ex):
    return {"left": ex.key_left, "right": ex.key_right}


def parse_kinds(value):
    """(kinds, why) of a configuration's list or an option's comma-separated text: every name one of KINDS, none
    twice, returned in KINDS order; () for nothing. why None when valid, else (kinds ()) what is wrong."""
    if value is None:
        return (), None
    if isinstance(value, str):
        items = [s.strip() for s in value.split(",") if s.strip()]
    elif isinstance(value, (list, tuple)):
        items = list(value)
    else:
        return (), "not a list of jump attack kinds"
    bad = [k for k in items if not isinstance(k, str) or k not in KINDS]
    if bad:
        return (), f"unknown jump attack kinds {bad} (known: {', '.join(KINDS)})"
    if len(set(items)) != len(items):
        return (), "a jump attack kind is listed twice"
    return tuple(k for k in KINDS if k in items), None


def configured(data_root):
    """the kinds a run may set up from the character's combat.json: every kind while its one switch is on
    (combat_config.jump_on: ON by default - no file or no field -, off by []), else (); a file that cannot be read or
    used: () (combat_config.read never raises)."""
    from .. import combat_config as CC
    cfg, note = CC.read(data_root)
    return KINDS if CC.jump_on(cfg, note) else ()


def setup(kinds, combat, keys, guard_keys, authorize, ex):
    """(kinds, note): the jump attacks a run may set up (ExecConfig.jump_attack), else () with the note why (None when
    none were requested). ex: the session's ExecConfig (its jump key - Alt, fixed -, walk keys and attack key); keys:
    the keys this configuration can press (session_keys); guard_keys: the key-release guard's list. Order: combat, the
    live constant, the run authorization naming CAPABILITY (asked only after the constant allowed it; only an explicit
    (True, ...) allows), then every key in both lists. Fail closed: jump attacks only, never combat."""
    kinds = tuple(kinds or ())
    if not kinds:
        return (), None
    off = "jump attacks off (standing attacks are used): "
    if not combat:
        return (), off + "they need combat"
    if not live():
        return (), off + "not approved for this build (JUMP_ATTACK_LIVE_APPROVED is False)"
    ok, why = authorized(authorize)
    if not ok:
        return (), off + why
    need = (ex.key_jump, ex.key_left, ex.key_right, ex.key_attack)
    bad = [f"keys {m} are not this session's keys" for m in [sorted({k for k in need if k not in keys})] if m]
    bad += [f"keys the key-release guard would not release: {m}"
            for m in [sorted({k for k in need if k not in guard_keys})] if m]
    if bad:
        return (), off + "; ".join(bad)
    return kinds, f"jump attacks: {', '.join(kinds)} (jump key {ex.key_jump!r}, fixed)"


def refusal(ex, gate):
    """why the requested jump attacks (ExecConfig.jump_attack) are NOT set up in a session, or None (all of: a combat
    session with the attack gate, known kinds, the live constant, the named authorization, the gate turning with the
    walk keys, and the jump, walk and attack keys in the session's key list)."""
    kinds = tuple(ex.jump_attack or ())
    bad = [k for k in kinds if k not in KINDS]
    if bad:
        return f"unknown jump attack kinds {bad}"
    if not ex.allow_attack or gate is None:
        return "not a combat session (no attack gate)"
    if not live():
        return "JUMP_ATTACK_LIVE_APPROVED is False"
    ok, why = authorized(ex.authorize)
    if not ok:
        return why
    gc = getattr(gate, "cfg", None)
    if gc is None or not hasattr(gate, "engine") or (gc.key_left, gc.key_right) != (ex.key_left, ex.key_right):
        return "the attack gate does not turn with the session's walk keys"
    need = [ex.key_jump, ex.key_left, ex.key_right, gc.key_attack]
    missing = sorted({k for k in need if k not in tuple(ex.session_keys or ())})
    if missing:
        return f"keys {missing} are not this session's keys"
    return None


def refused(ses, it):
    """defence in depth at execution (the session, before the gate): why THIS jump attack must not go out, or None."""
    ja = getattr(ses.ctl, "jattack", None)
    if ja is None:
        return "jump attacks are not set up in this session"
    if not live():
        return "JUMP_ATTACK_LIVE_APPROVED is False"
    ok, why = authorized(ses.ex.cfg.authorize)
    if not ok:
        return why
    if not ja.ready(it):
        return "no jump attack was decided on this tick"
    if ses.attack_gate is None or getattr(it, "decision", None) is None:
        return "no farm-loop decision"
    return None


@dataclass(frozen=True)
class Plan:
    kind: str                     # in_place | advance | retreat
    toward: str                   # the target's side: 'left' | 'right'
    away: str                     # the other side
    decision: object              # the Decision the Intent carries (identity: this tick's plan only)
    t: float
    x: float = None               # R2: the take-off reading's map x (Loc.x) and its frame's capture time (obs.t: the
    cap: float = None             # first reading of watch's per-frame rule), the take-off floor's y (None: unknown -
    y: float = None               # nothing explains a landing elsewhere), and R1's verified map-edge ends (side, end x)
    edges: tuple = ()             # that waived an end or carry margin


class JumpAttacks:
    """the controller's side, one per session (set by the session only when refusal() is None). ex: the session's
    executor - its jump rate limit (last_jump, cfg.jump_every_s, the session's clock) is asked before a jump attack is
    decided; None decides none (fail closed)."""

    def __init__(self, kinds, scale, ex):
        self.kinds, self.scale, self.ex = tuple(kinds), float(scale), ex
        self.counts = {k: {"decided": 0, "jumped": 0, "bursts": 0} for k in self.kinds}
        self.landed, self.elsewhere = 0, 0
        self.cool, self.explained, self.r2_off = {}, 0, None   # R2 (session-long): platform -> end of its landed
        #   cooldown; explained landings elsewhere; why R2 is off (the strict reach rule everywhere), None while on
        self.untrusted = set()   # R1 (session-long): (platform, side, end x) of map-edge ends a lower landing
        #                          contradicted
        self.reset()

    def reset(self):
        self.plan = None; self.pending = None; self._note = None   # pending: (kind, platform, t of the jump, Plan)
        self._wait = None                                           # the reason of this tick's landing WAIT
        self._edges = ()                                            # _choose: the map-edge ends that waived its margin
        self._last = None                                           # watch: (capture time, x) of the last reading

    def _add(self, text):
        """one more part of this tick's row note (take_note)."""
        self._note = (self._note + "; " if self._note else "") + text

    # ------------------------------------------------------------------------------------------------- decision
    def decide(self, ctl, d, obs, loc, now):
        """Controller._farm, after the planner: the landing of a pending jump attack, then this tick's choice. obs is the
        planner's observation (its monsters_fresh). Returns the decision to act on: d unchanged, a WAIT while landing,
        or a jump attack decision (action ACTION)."""
        self.plan, self._wait = None, None
        if self.pending is not None:
            kind, p0, t0, pl = self.pending
            if ctl.platform != p0:            # S4 already re-planned from there (Controller._displaced): never verified
                q = ctl.platform
                self.pending, self.elsewhere = None, self.elsewhere + 1
                self._add(f"{kind} jump attack from platform {p0}: landed on platform {q} - displaced, re-planned "
                          f"(not verified)")
                xq = loc.x if loc is not None and loc.x is not None else None if pl is None else pl.x
                h = (None if pl is None or pl.y is None or xq is None      # R2: the landed floor's height above the
                     else pl.y - ctl.world.surface_y(q, xq))               # take-off floor (minimap px; < 0: lower)
                reach = ctl.jump_px + JM.MARGIN                           # floors_above's reach
                if self.r2_off is not None:                               # R2 already off (this landing or earlier):
                    self._add(f"landed on platform {q}: R2 off - not classified")   # no explained / cooldown count
                elif h is not None and h <= 0.05:                         # level or below, any distance: knock-back
                    self.explained += 1
                    self._add("explained (a floor level with or below the take-off): ordinary knock-back - no cooldown")
                elif h is not None and h <= reach:                        # above within reach, any distance: a later
                    self.explained += 1                                   # landing restarts its cooldown
                    self.cool[q] = now + LANDED_COOLDOWN_S
                    self._add(f"explained (a floor above within the jump's reach): no in-place jump attack under "
                              f"platform {q} for {LANDED_COOLDOWN_S:.0f} s")
                elif h is None:
                    self._unexplained(f"landed on platform {q}, the take-off floor unknown")
                else:
                    self._unexplained(f"landed on platform {q}, {h:.1f} minimap px above the take-off floor, beyond "
                                      f"the jump's reach ({reach:.1f})")
                if pl is not None and pl.edges and h is not None and h < -0.05:  # R1: a map-edge end it waived,
                    self._contradicted(p0, q, pl.edges)                         # contradicted by a LOWER landing
            elif now - t0 < AIR_S:
                self._wait = f"jump attack: landing ({now - t0:.2f} of {AIR_S:.2f} s airtime) - no key"
                return Decision(State.WAIT, self._wait, frame_id=d.frame_id, obs_t=d.obs_t)
            else:
                self.pending, self.landed = None, self.landed + 1
                self._add(f"{kind} jump attack: landing verified on platform {p0} ({now - t0:.2f} s after the jump)")
        kind, why = self._choose(ctl, d, obs, loc, now)
        if kind is None:
            if why is not None:                   # J3: the decided attack's reason, in this tick's note
                self._add(f"no jump attack: {why}")
            return d
        if why is not None:                       # R1: an end margin waived at a verified map-edge end
            self._add(why)
        self.counts[kind]["decided"] += 1
        if kind == "advance":                 # the approach becomes an attack (the planner's engagement memory is
            #                                   written only once its burst is sent: JumpAttacks.sent, review F2)
            d = replace(d, state=State.ATTACK, reason=f"{d.reason}: jump attack advancing", action=ACTION)
        else:
            d = replace(d, action=ACTION)     # the reason stays the planner's (K1 case B reads it)
        toward = ("right" if d.dx > 0 else "left") if kind == "retreat" else d.direction   # F6: the observed side
        self.plan = Plan(kind, toward, "left" if toward == "right" else "right", d, now, loc.x, obs.t,
                         ctl.world.surface_y(ctl.platform, loc.x), self._edges)
        return d

    def _choose(self, ctl, d, obs, loc, now):
        """(kind, why): the kind to use, or (None, the short reason none is - J3) for an attack decision (ATTACK /
        APPROACH with a target and a side); (None, None) for any other decision."""
        if d.state not in (State.ATTACK, State.APPROACH) or d.target is None or d.direction not in ("left", "right"):
            return None, None
        if ctl.snap.identity != P.RECOGNIZED:
            return None, "character not recognized"
        if not ctl._product() or ctl.mode != "FARM" or ctl.leg is not None or ctl.jleg is not None:
            return None, "not in patrol"
        if ctl.episode is not None:
            return None, "recovery episode"
        if ctl.platform is None or not ctl.height_trusted:
            return None, "no platform with a trusted height"
        if not (loc.status == "PLATFORM" and loc.platform == ctl.platform and not loc.reason and loc.x is not None):
            return None, "no genuine platform reading"
        if obs is None or obs.player is None or obs.marker is None:
            return None, "no character or marker"
        age = max(0.0, now - obs.t)
        if age > ctl.farm_cfg.max_obs_age_s:
            return None, f"observation {age:.2f} s old"
        if self.ex is None:
            return None, "no jump rate limit owner"
        wait = self.ex.cfg.jump_every_s - (now - self.ex.last_jump)
        if wait > 0:
            return None, f"jump rate limit ({wait:.1f} s)"   # F1: the executor's jump rate limit would refuse the jump
        c, x = ctl.planner.cfg, loc.x
        a, b = ctl._span(ctl.platform, x)
        turn = ctl._turn_margin()
        v = max(ctl.walk_speed, ctl.walk_speed_steady)                     # measured, never assumed
        move = turn + v * (AIR_S + AIR_MARGIN_S + age)
        (el, er), gs = self.map_edges(ctl, x, max(move, BODY_PX + PUSH_PX), self.untrusted)   # R1: verified map-edge
        room = min(math.inf if el else x - a, math.inf if er else b - x)                    # ends need no margin
        carry = self._carry(ctl, x, v, room, move, now)                    # None: a moving jump has room (the carry)
        rested = ctl._last_walk is None or now - ctl._last_walk[1] >= KEY_GAP_S

        def take(kind, need):
            """the chosen kind; R1's note when a map-edge end waived the margin `need` (an uncertain end never does)."""
            ends = [side for side, r in (("left", x - a), ("right", b - x)) if r < need]
            self._edges = tuple((side, gs[0] if side == "left" else gs[1]) for side in ends)   # the plan records them
            return kind, (f"{kind} at the map edge (WZ): the {' and '.join(ends)} end's margin waived "
                          f"({min(x - a, b - x):.1f} < {need:.1f} minimap px)" if ends else None)
        if d.state == State.ATTACK:
            if ("retreat" in self.kinds and carry is None and rested and 0 < abs(d.dx) <= CONTACT_PX   # F6: a known
                    and (d.dx > 0) == (d.direction == "right")                      # side, N1: the planner's (in front)
                    and abs(d.dx) + v * (AIR_S + AIR_MARGIN_S) * self.scale <= c.attack_range_px):
                return take("retreat", move)
            if "in_place" not in self.kinds:
                return None, "in place: off"
            if room < turn:
                return None, f"no room to the platform end ({room:.1f} < {turn:.1f} minimap px)"
            hit = self._overhead(ctl, x, BODY_PX, now, r2=True)            # R2: in place, only a cooling platform
            if hit is not None:
                return None, self._above(hit, now, "")
            still = ctl._marker_still()
            if still and rested:                        # at rest (review M1: still AND no walk key within KEY_GAP_S)
                return take("in_place", turn)
            moving = self._carry(ctl, x, v, room, move, now, r2=True)      # J1: moving, with room for the carry
            if moving is None:
                return take("in_place", move)
            return None, (f"moving: {moving}" if not still else f"a walk key within {KEY_GAP_S:.1f} s: {moving}")
        if "advance" not in self.kinds:
            return None, "advance: off"
        if carry is not None:
            return None, carry
        if obs.monsters_fresh is not True:
            return None, "monster list not fresh"
        if abs(d.target.feet_y - obs.player.feet_y) > c.attack_dy_px:
            return None, "target outside the attack height band"
        reach = c.attack_range_px + v * ADVANCE_S * self.scale
        if abs(d.dx) > reach:
            return None, f"target beyond the advance reach ({abs(d.dx):.0f} > {reach:.0f} px)"
        if not (ctl._prev_walk == d.direction or rested):
            return None, f"a new walk key within {KEY_GAP_S:.1f} s (double-tap risk)"
        return take("advance", move)

    def _carry(self, ctl, x, v, room, move, now=None, r2=False):
        """why a jump carried by the walking speed has no room (the moving kinds, the moving in-place jump), or None:
        a measured speed, the moving end margin on both sides (room: a verified map-edge end's side counts as
        unlimited, R1) and no refusing floor above over the carry span (_overhead)."""
        if not v > 0:
            return "no measured walking speed"
        if room < move:
            return f"no room for the carry ({room:.1f} < {move:.1f} minimap px)"
        hit = self._overhead(ctl, x, move, now, r2)
        if hit is not None:
            return self._above(hit, now, " within the carry span")
        return None

    def _overhead(self, ctl, x, half, now, r2):
        """(height, platform) of the floor above that refuses this jump over x +- half, or None. The strict reach rule
        (advance and retreat always; every kind while R2 is off): any floor within reach (floors_above), platform None.
        R2 (the in-place kinds): ONLY a platform a jump attack landed on, within its LANDED_COOLDOWN_S - another
        reachable floor, open ground and map edges are unaffected."""
        above = self.floors_above(ctl, x, half)
        if not (r2 and self.r2_off is None):
            return (min(above.values()), None) if above else None
        cool = {q: h for q, h in above.items() if self.cool.get(q, -math.inf) > now}
        if not cool:
            return None
        q = min(cool, key=cool.get)
        return cool[q], q

    def _above(self, hit, now, where):
        h, q = hit
        if q is None:
            return f"a floor {h * self.scale:.0f} px above{where} (within jump reach)"
        return (f"a floor {h * self.scale:.0f} px above{where}: landed on it, under it again in "
                f"{self.cool[q] - now:.0f} s")

    @staticmethod
    def floors_above(ctl, x, half):
        """{platform: height} for every other platform with a floor a jump could land on over x +- half: the lowest
        height (minimap px, >= 0) above the current floor of such a part -
        more than 0.05 above the current floor and at most the jump's reach (ctl.jump_px, the measured UN-BUFFED rise of
        Step 0, + jumps.MARGIN) above it (floors beyond reach never count; a jump buff's unmeasured extra rise can still
        land on one slightly beyond: the existing displaced path, recoverable, and R2's unexplained landing)."""
        w, p = ctl.world, ctl.platform
        y0 = w.surface_y(p, x)
        top, lo, hi = y0 - (ctl.jump_px + JM.MARGIN), x - half, x + half
        out = {}
        for q, segs in w.segs.items():
            if q == p:
                continue
            for sa, ya, sb, yb in segs:
                l, r = max(sa, lo), min(sb, hi)
                if l > r:
                    continue
                ys = [ya + (yb - ya) * ((u - sa) / (sb - sa) if sb > sa else 0.0) for u in (l, r)]
                if min(ys) < y0 - 0.05 and max(ys) > top:
                    h = max(0.0, y0 - max(ys))
                    out[q] = min(out.get(q, h), h)
        return out

    @classmethod
    def blocker(cls, ctl, x, half):
        """the lowest height of floors_above, or None when there is none (the strict reach rule)."""
        above = cls.floors_above(ctl, x, half)
        return min(above.values()) if above else None

    @classmethod
    def clear(cls, ctl, x, half):
        """no floor of another platform within the jump's reach above the current floor over x +- half (blocker)."""
        return cls.blocker(ctl, x, half) is None

    @staticmethod
    def map_edges(ctl, x, dist, untrusted=()):
        """R1: ((left, right), span) - True on a side whose end of the current platform's walkable span (the
        geometry's: World.span_at; returned as span) is a VERIFIED map-edge end: (1) it lies at the map's WZ foothold
        extent on that side (World.map_edge: within the WZ TOL of x_extent; never without x_extent), (2) no floor lies
        lower than that end point anywhere within dist (max(this tick's carry bound, BODY_PX + PUSH_PX): a jump attack
        carries, and a hit pushes, no farther) of it horizontally - any other platform's, or this platform's outside
        this span -, and (3) (platform, side, end x) is not in untrusted (a lower landing contradicted it:
        _contradicted). Else False: the end is UNCERTAIN and its margins are unchanged."""
        w, p = ctl.world, ctl.platform
        span = w.span_at(p, x)
        out = []
        for side in ("left", "right"):
            e = w.map_edge(p, x, side)
            if e is not None and (p, side, round(e[0], 3)) in untrusted:
                e = None                                                    # contradicted this session: uncertain
            if e is not None:
                lo, hi = e[0] - dist, e[0] + dist
                for q, segs in w.segs.items():
                    for sa, ya, sb, yb in segs:
                        if (q == p and sa <= span[1] + 1e-9 and sb >= span[0] - 1e-9) or max(sa, lo) > min(sb, hi):
                            continue                                        # this span's own floor / outside dist
                        l, r = max(sa, lo), min(sb, hi)
                        if max(ya + (yb - ya) * ((u - sa) / (sb - sa) if sb > sa else 0.0)
                               for u in (l, r)) > e[1] + 0.05:
                            e = None; break                                 # a floor below: uncertain
                    if e is None:
                        break
            out.append(e is not None)
        return tuple(out), span

    def watch(self, ctl, loc, now, cap=None):
        """R2's unexplained-landing safeguard, on EVERY controller tick while a jump attack is landing
        (Controller._tick, before any decision; no key, nothing else changes): the localization or the registration
        lost (no valid sensing: policy.finalize) or uncertain (carried over) after the jump, or a SUDDEN position jump,
        turns R2 off (_unexplained). The sudden jump (owner, 2026-12-12, after S7): between two consecutive readings -
        the take-off reading (Plan.x / Plan.cap), then every reading with valid sensing, not carried, a map x and a
        capture time (cap: the frame's obs.t; a repeated or older frame is no step) - a horizontal step |x2 - x1| beyond
        max(TELEPORT_STEP_PX, TELEPORT_SPEED x (t2 - t1)). Never the total sideways distance: knock-back drifts and
        falls continuously (S7: 1-2 px per frame, about 13 px in 0.9 s).
        Review M1 (as re-checked): the checks PAUSE while this tick's reading is a GENUINE reading of the take-off
        platform p0 after the airtime - valid sensing, RECOGNIZED or LOCATED, a PLATFORM reading of p0 with no reason
        (registration confirmed, not carried) while the controller is on p0, from a frame CAPTURED (cap: the frame's
        obs.t, never the tick time - a slow tick can carry a frame from before the rise) at or after t0 + AIR_S. Any
        other reading (airborne, UNCERTAIN, another platform, registration carried, no valid sensing) is judged as
        before; with an unknown capture time the sensing / carried checks still run and the step check is skipped. A
        paused reading still becomes the last reading of the per-frame rule.
        watch() never settles, verifies or clears a landing: decide() does."""
        if self.pending is None or self.r2_off is not None:
            return
        _, p0, t0, pl = self.pending
        paused = (cap is not None and cap >= t0 + AIR_S and ctl.snap.identity in (P.RECOGNIZED, P.LOCATED)
                  and ctl.snap.sensing is True and loc.status == "PLATFORM" and not loc.reason
                  and loc.platform == p0 and ctl.platform == p0)           # on the take-off platform after the airtime
        if ctl.snap.sensing is not True:                                # (never while paused)
            return self._unexplained("localization or registration lost after the jump")
        if (loc.reason or "").startswith("registration carried"):
            return self._unexplained("registration uncertain after the jump (carried over)")
        last = self._last
        if cap is None or loc.x is None or (last is not None and cap <= last[0]):
            return                                                      # no step: an unknown time / x, the same frame
        self._last = (cap, loc.x)
        if paused or last is None:
            return
        dx, dt = abs(loc.x - last[1]), cap - last[0]
        if dx > max(TELEPORT_STEP_PX, TELEPORT_SPEED * dt):
            self._unexplained(f"a sudden jump of {dx:.1f} minimap px in {dt:.2f} s between frames")

    def _contradicted(self, p, q, edges):
        """R1: a jump attack from platform p whose end or carry margin the verified map-edge ends `edges` ((side, end
        x)) waived landed on the LOWER platform q - the map-edge evidence is contradicted: those floor ends are UNCERTAIN
        for the rest of the session (per end, not map-wide; today's protection there). ONE warning and the row note."""
        ends = [(p, side, round(e, 3)) for side, e in edges if (p, side, round(e, 3)) not in self.untrusted]
        if not ends:
            return
        self.untrusted.update(ends)
        why = (f"a jump attack at the map edge (WZ) of platform {p} landed lower, on platform {q}: "
               + " and ".join(f"the {side} end (x {e:.1f})" for _, side, e in ends)
               + " no longer trusted as a map edge for the rest of the session (uncertain)")
        log.warning("jump attacks: %s", why)
        self._add(why)

    def _unexplained(self, why):
        """R2 off for the rest of the session (the strict reach rule everywhere): ONE warning, and the row note. The
        existing safety responses (displaced path, localization pauses and stops) act as they do without it."""
        if self.r2_off is not None:
            return
        self.r2_off = why
        log.warning("jump attacks: unexplained landing (%s) - no jump attack under any reachable floor for the rest "
                    "of the session", why)
        self._add(f"unexplained jump-attack landing ({why}): no jump attack under any reachable floor for the rest of "
                  f"the session")

    def ready(self, it):
        """THIS tick's decided jump attack (the Intent carries the plan's own Decision object)."""
        return (self.plan is not None and it is not None and it.action == ACTION
                and getattr(it, "decision", None) is self.plan.decision)

    def landing(self, it):
        """a patrol tick inside a jump attack's airtime: the Intent is the landing WAIT decide() returned on this tick
        (no key). Controller.activity reads it as 'jump air', so the potion rows refuse there (as P-12's jump legs: never
        after the press)."""
        return (self.pending is not None and it is not None and it.state == "WAIT" and self._wait is not None
                and it.reason == self._wait)

    # ------------------------------------------------------------------------------------------------ execution
    def sent(self, ctl, plan, jumped, burst, now):
        """the sequence's result: a sent jump makes its landing pending on the controller's platform (also without a
        burst) and is the bot's own Step 2 cause (Controller.tick's rule for up / down / jump; review F7: never set by a
        refused sequence); a sent advance burst writes the planner's engagement memory (review F2: never a decision
        alone)."""
        if jumped:
            self.counts[plan.kind]["jumped"] += 1
            self.pending = (plan.kind, ctl.platform, now, plan)
            self._last = None if plan.cap is None or plan.x is None else (plan.cap, plan.x)   # watch: the take-off
            ctl._cause_t, ctl._walked_t = now, None
            ctl.stance = None if ctl.stance == ("stand", None) else ctl.stance
        if burst:
            self.counts[plan.kind]["bursts"] += 1
            if plan.kind == "advance":
                ctl.planner.last_attack_t, ctl.planner.engaged_dir = now, plan.toward

    def take_note(self):
        n, self._note = self._note, None
        return n

    def summary(self):
        return {"kinds": list(self.kinds), "counts": self.counts, "landed": self.landed, "landed_elsewhere": self.elsewhere,
                "landed_elsewhere_explained": self.explained, "reachable_floors_off": self.r2_off,
                "edges_untrusted": sorted(self.untrusted),
                "pending": None if self.pending is None else self.pending[0]}


class Sequence:
    """the session's side of ONE attack-gate call: a no-op unless this tick's Intent is a ready jump attack. prepare()
    replaces the gate route's release_all (the advance keeps its held walk key: no re-press); inside `with`, the gate's
    engine is wrapped for that one call, so its attack pulse becomes the sequence; turn taps and refusals pass through."""

    def __init__(self, ses, it):
        self.ses = ses
        ja = getattr(ses.ctl, "jattack", None)
        self.plan = ja.plan if ja is not None and it is not None and it.action == ACTION and ja.ready(it) else None
        self.note, self.jumped, self.burst, self.done, self._eng = "", False, False, False, None

    def _walk(self, side):
        return _walk_keys(self.ses.ex.cfg)[side]

    def prepare(self):
        e, p = self.ses.engine, self.plan
        if p is not None and p.kind == "advance" and self._walk(p.toward) in e.held:
            e.hold_set({self._walk(p.toward)}, self.ses.ex.cfg.lease_s)    # the approach's walk runs on (no re-press)
        else:
            e.release_all()                                                 # no walking key during a turn tap / burst

    def __enter__(self):
        if self.plan is not None:
            g = self.ses.attack_gate
            self._eng = g.engine
            g.engine = _GateEngine(self, self._eng)
        return self

    def __exit__(self, *exc):
        if self._eng is not None:
            self.ses.attack_gate.engine, self._eng = self._eng, None        # the gate's own engine again, always
            if self.jumped or self.burst:
                self.ses.ctl.jattack.sent(self.ses.ctl, self.plan, self.jumped, self.burst, self.ses.clock())
        return False

    def _fresh(self, key, now):
        """a walk key may be pressed anew: the bot's last walk and the gate's last turn tap are KEY_GAP_S old."""
        ctl, g = self.ses.ctl, self.ses.attack_gate
        w = getattr(ctl, "_last_walk", None)
        if w is not None and now - w[1] < KEY_GAP_S:
            return False
        tt, td = getattr(g, "_turn_t", None), getattr(g, "_turn_dir", None)
        return not (tt is not None and td in ("left", "right") and self._walk(td) == key and now - tt < KEY_GAP_S)

    def run(self, eng, key, seconds):
        """the sequence in place of the gate's attack pulse; returns the attack pulse's result (or a refusal)."""
        ses, p = self.ses, self.plan
        ex, keys, now = ses.ex, tuple(ses.ex.cfg.session_keys or ()), ses.clock()
        c = ex.cfg
        first = (self._walk(p.toward) if p.kind == "advance" else self._walk(p.away) if p.kind == "retreat" else None)
        turn = self._walk(p.toward) if p.kind == "retreat" else None
        steps = []       # what went out, in order (session_checks.jump_attack_downs reads it): '<walk> held' = a new
        #                  key-down, '<walk> kept held' = the approach's held key (no new key-down), 'jump sent',
        #                  'turn <walk> sent' (a key-down), 'attack sent' (a key-down; '(<why>)' added when its result
        #                  is not the plain one, e.g. interrupted by F12) or 'attack not sent (<why>)'

        kept = p.kind == "advance" and first in eng.held      # prepare() kept the approach's running walk key

        def no(why, keep=False):
            """keep: a refusal before any key of the sequence leaves the approach's kept walk key on its lease (F1: a
            key-up here and the next tick's re-press would be a double tap); every other refusal releases all."""
            keep = keep and kept
            if not keep:
                eng.release_all()
            tail = [f"{first} kept (no key-up: its lease runs on)"] if keep else []
            self.note = f"; jump attack {p.kind}: " + ", ".join(steps + [why] + tail) + " - no burst"
            return PulseResult(False, f"jump attack refused ({why})", key)
        if key not in keys:
            return no(f"attack key {key!r} is not one of this session's keys", keep=True)
        if now - ex.last_jump < c.jump_every_s:
            return no("jump rate-limited", keep=True)                     # (defence in depth: _choose asks it first)
        for k in (first, turn):
            if k is not None and k not in eng.held and not self._fresh(k, now):
                return no(f"{k!r} pressed again within {KEY_GAP_S:.2f} s (double-tap movement skill risk)", keep=True)
        if first is not None:
            new = first not in eng.held
            r = eng.hold_set({first}, c.lease_s)
            if not r.sent:
                return no(f"{first!r} not held ({r.reason})")
            steps.append(f"{first} held" if new else f"{first} kept held")
        j = eng.pulse(c.key_jump, c.jump_pulse_s)
        if not j.sent:
            return no(f"jump not sent ({j.reason})")
        ex.last_jump, self.jumped = ses.clock(), True
        steps.append("jump sent")
        if turn is not None:
            eng.release(first)
            t = eng.pulse(turn, ses.attack_gate.cfg.turn_tap_s)
            if not t.sent:
                return no(f"turn {turn!r} in the air not sent ({t.reason})")
            steps.append(f"turn {turn} sent")
        r = eng.pulse(key, seconds)
        eng.release_all()
        self.burst = r.sent
        plain = str(r.reason).startswith("sent")                 # InputEngine.pulse's own 'sent (...)' result
        steps.append(("attack sent" + ("" if plain else f" ({r.reason})")) if r.sent else f"attack not sent ({r.reason})")
        self.note = f"; jump attack {p.kind}: " + ", ".join(steps)
        log.info("jump attack %s: %s", p.kind, self.note)
        return r


class _GateEngine:
    """the gate's engine for one call: its attack pulse runs the sequence once; everything else is the real engine."""

    def __init__(self, seq, eng):
        self._seq, self._eng = seq, eng

    def __getattr__(self, name):
        return getattr(self._eng, name)

    def pulse(self, key, seconds):
        s = self._seq
        if s.done or key in _walk_keys(s.ses.ex.cfg).values():       # the gate's turn taps pass through
            return self._eng.pulse(key, seconds)
        s.done = True
        return s.run(self._eng, key, seconds)
