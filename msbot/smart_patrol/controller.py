"""Smart Patrol controller: localisation -> navigator -> EXISTING farm Planner (unchanged) per platform -> Intent.

Per confirmed platform the existing planner runs with that platform's frozen-geometry span as its boundaries and with
the R-B8 monster list (picture age instead of "matched on this frame"). When the planner has nothing to do and the
platform is scanned, the navigator's next leg is executed: TRAVEL to the rope x, align, CLIMB, accept the level change
only onto the expected platform. The session executor consumes these intents.

Safety rules:
  S1 disabled by default -> PAUSED, no action.            S2 position unknown / unconfirmed -> PAUSED (no grace).
     Product mode: ONE bounded recovery episode (M1, _recover: start-up, the Step 1 probe; M2.1: the edge rule and
     the step back choose its first rung) instead of a silent pause; invalid sensing (no marker, registration not
     confirmed) sends no key but the step back anchored on a genuine platform reading (113ecf1, unchanged).
  S3 climb only verified links of the current region.     S4 unexpected landing -> latch in Stage 2 validation.
  S5 abandon a failed local grab in recovery mode. A stuck, overdue or wrong-rope climb latches in strict validation
     and is abandoned in product mode (D70); each abandon of a rope since its last verified traversal doubles its
     cooldown (M1b completion; never avoided for the rest of the session).
  S6 monster data older than max_monster_age_s -> no new target / attack from that list (planner WAIT). Existing
     cached-list rule (planner.decide): only a monster HP bar found in the CURRENT frame (at most max_obs_age_s old)
     within attack reach may still be attacked.
  S7 after an attack, the next attack needs a monster picture captured AFTER it (the same cached-list rule applies).
  S8 once latched, only reset() (a new Start) clears it."""
import math
import statistics
from collections import deque
from dataclasses import dataclass, replace

from ..farm.planner import Planner, State
from ..observation import Status
from . import area as AREA
from . import geograph as GG
from . import jumps as JM
from . import policy as P
from . import sightings as SG
from .localize import BAND, CARRY_S, FLOOR_OK, H_MAX, H_MIN, ROPE_X, Localizer
from .monster_source import usable
from .response import FELL_PX, MOVED_PX, SETTLE_N, Response

END_MARKER_PX = 0.5      # marker quantization at a rope end: whole minimap pixels
CAUSE_S = 1.5            # Step 2: a stance change needs the bot's own up / down / jump within this window. The same
#                          window as session_checks.CAUSE_S (the P2 check judges the controller by it; a test pins both)
from .navigator import Leg, Navigator
from .occlusion import FALL_PX, NO_MOVE_S, RUNG_S, START_S
from .rope_screen import TOP_COARSE_UNCERTAINTY_MINIMAP_PX, TOP_ROWS, screen_x
from .world import World


ABOVE_PX = 150           # = rope_screen.entry_hit's band above the head (client px); tests/test_smart_patrol_anchor checks it
CAL_WINDOW_MINIMAP_PX = 1.0   # calibrated top-entry search half-width: marker quantization 0.5 + learned-offset quantization 0.5


def rope_identity(ropes, leg, hit_x, player_x, marker, offset, height, scale):
    """Screen anchor (ALIGNMENT_ARCHITECTURE_NOTE.md, approach B): is the leg's rope the ONLY rope of the map that can
    explain a screen hit? Candidates = ropes whose vertical extent overlaps the band the detector inspects (taken
    generously: up = from ABOVE_PX above the marker down to the feet; down = from the feet to TOP_ROWS[1] below) and
    whose implied coarse bias b = (predicted screen x - hit x) / scale lies within the registration uncertainty
    (rope_screen.TOP_COARSE_UNCERTAINTY_MINIMAP_PX). A detector hit - even several consistent ones - is not identity.
    Returns (ok, b in minimap px, reason)."""
    gy = marker[1] - offset[1]; feet = gy + (height or 0.0)
    lo, hi = (feet, feet + TOP_ROWS[1] / scale) if leg.direction == "down" else (gy - ABOVE_PX / scale, feet)
    cands = []
    for r in ropes:
        if r["top"] <= hi and r["bottom"] >= lo:
            b = (player_x + (r["x"] + offset[0] - marker[0]) * scale - hit_x) / scale
            if abs(b) <= TOP_COARSE_UNCERTAINTY_MINIMAP_PX:
                cands.append((r["i"], b))
    if len(cands) != 1:
        return False, None, f"ambiguous: {len(cands)} ropes explain the hit"
    if cands[0][0] != leg.rope:
        return False, None, f"the hit is rope {cands[0][0]}, not rope {leg.rope}"
    return True, cands[0][1], "unique"


JG_SETTLE_S = 0.3   # s: J2 - no lining-up tap / walk this long before the press (glide 2-3 px at 11.5 px/s, ~0.25 s;
                    # the whole-pixel marker alone cannot show a short slide, review S3)
TAP_REACH_S = 0.15  # s: M1b platform-end bound - a tap FROM REST moves at most walk speed x this (PROVISIONAL; MEASURED: 49
                    # recorded from-rest taps, displacement / (walk speed x scale) max 0.124 s, median 0.055 s; a tap the
                    # same way within turn_stop_s of a move carries the momentum: up to 0.35 s, so that case uses the turn
                    # margin instead). M1B_ROPE_ALIGNMENT_REPORT.md 1.3; never tuned to a test
PLAYER_X_SPREAD_PX = 8.0   # screen px: the recognized character x vs its physical x (fine_offset_px note: -5..+8 measured
                           # on Mushroom Garden) - the end bound's uncertainty when the screen measures the rope this tick
# M1b completion (F-B, 2026-12-04; M1B_ROPE_ALIGNMENT_REPORT.md 0.9): a WALK toward a platform end must stop before it on
# the LIVE timing. The session loop is synchronous, so the frame decided on is as old as its processing, and the key
# stays held until the next decision. A walk therefore needs room for v x (the frame's actual age + the next decision
# interval + the stop); a tap acts only from rest, where the frame's age does not matter.
NEXT_TICK_S = 0.24     # s: the next decision interval a walk must survive - two live ticks (MEASURED: >= 0.24 s on 1.4 %
                       # of 2,953 recorded TRAVEL intervals, p99 0.257 s; the user's live envelope: two-tick delays are
                       # in it). poc_out/m1b/fb_tick_quantiles.log
WALK_STOP_S = 0.125    # s: a released walk glides on at most this long (MEASURED runs 6 / 7: 0-1 px at 7-9 px/s)
MARKER_LAG_S = 0.04    # s: the minimap marker trails the sprite of the same frame (MEASURED 0.02-0.04 s, 14 recorded
                       # walking episodes, poc_out/m1b/fb_marker_lag.log) - added when the position comes from the marker
DETECT_HALF_PX = 24    # screen px: rope_screen.detect's own half window (J2's above-head search), for the decoy cover;
                       # the cover looks up to one structure apart (CAL_WINDOW) + one window (2 x 24 px) beside the hit
DOWN_PRESSES = 3       # v016 N-a: down presses per visit of a down leg, each from a different spot (product mode;
                       # strict validation keeps 0.1.5's one retry: 2 presses)
ROPE_COOLDOWN_MAX_X = 8      # product: each failure of a route (rope, or jump edge: M4.1) since its last verified traversal
                             # doubles its hold, up to x8 (60 -> 480 s) (PROVISIONAL: a failed attempt costs ~10-25 s)


@dataclass(frozen=True)
class SmartPatrolConfig:
    enabled: bool = False             # S1: feature off by default
    confirm_frames: int = 3           # same platform this many frames before it counts
    max_monster_age_s: float = 0.8    # R-B8 picture age limit (measured p95 ~0.8 s)
    align_px: float = 0.5             # |marker x - rope x| (minimap px) to start a climb
    tap_px: float = 2.0               # closer than this to the rope: short taps instead of holding
    climb_no_move_s: float = 0.8      # no marker progress along the rope this long = failed attempt
    recovery: bool = True             # ordinary disturbances recover (abandon a leg / re-plan when displaced);
                                      # False = strict stage-2 harness behaviour (every such event latches)
    rope_cooldown_s: float = 60.0     # an abandoned rope is not planned again for this long
    fine_align_px: float = 4.0        # screen px: |rope screen x - character screen x| to start a climb
    fine_offset_px: float = 0.0       # character x minus rope x when lined up (ASSUMPTION; measured -5..+8 on MG)
    climb_timeout_s: float = 6.0      # whole climb = this + rope length / climb_min_px_s (from the geometry)
    climb_min_px_s: float = 3.0       # slowest climbing speed assumed (measured MG: ~6 minimap px/s)
    travel_timeout_s: float = 20.0    # walking to the rope
    movement_only: bool = False       # stage 2: monsters ignored (patrol / travel / climb only, never ATTACK)
    jump_grab: bool = False           # rope entry by one jump + up where "up" alone cannot reach (OFF by default)
    stand_jump_grab: bool = False     # J2: with jump_grab, enter such ropes by a STANDING jump-grab (stationary lining up,
                                      # then up + jump) instead of the walking one (O2 3/3, O3 0/5); OFF by default
    grab_reach_px: float = 1.0        # rope bottom <= this above the floor: "up" alone grabs it      (ASSUMPTION)
    jump_reach_px: float = 7.0        # rope bottom <= this: reachable with jump-grab                    (ASSUMPTION)
    grab_window_s: float = 1.2        # time to get onto the rope after a jump-grab before it counts as failed
    edge_stuck_s: float = 1.0         # walking without marker progress this long = a PHYSICAL edge (turn there)
    travel_stuck_s: float = 2.0       # blocked this long on the way to a rope -> latched stop
    min_move_px: float = 0.3
    max_tap_flips: int = 8            # tap direction changes at one rope before a latched stop (oscillation backstop)          # marker x change that counts as progress (minimap px)
    level_tol_px: float = 20.0        # local geometry filter: monster feet within this (screen px) of the current
                                      # platform's surface at the monster's position (= the planner's platform_tol_px)
    validate_transitions: bool = False  # Stage 2 requires screen alignment and observed travel along the planned rope
    step_after_s: float = 1.0         # a navigation pause this long (fresh frames, no key) -> ONE bounded step back (D70)
    step_s: float = 1.0               # longest walking step back (a rope step: that rope's own climb limit)
    startup_wait_s: float = 2.0       # start-up: no calibration sample for this long -> the recovery episode opens (M1)
    turn_stop_s: float = 0.35         # the character keeps moving this long after a turn decision (one frame + the game's
                                      # stop; runs 6 / 7: 0-1 px at 7-9 px/s, 2-3 px at 11.5 px/s with Haste): the patrol
                                      # turns max(edge_lookahead_px, measured walking speed x this) before a platform end
    jump_up: bool = True              # T1: verified jump-up from platforms NO rope reaches (msbot/smart_patrol/jumps.py);
                                      # product / recovery mode only - never in strict validation
    jump_tries: int = 2               # failed attempts per jump edge before it is held back (M4.1: the rope rule)
    jump_runup_px: float = 2.5        # side jump: run-up behind the take-off point (shortened to fit the platform)
    jump_leg_s: float = 12.0          # a whole jump leg (approach + jump + landing) - then abandoned
    drops: bool = True                # T2: planned drops (drop-through, walk-off; msbot/smart_patrol/jumps.py) - only into
                                      # the same no-dead-end component, only when the rope round has nothing new left;
                                      # product / recovery mode only - never in strict validation
    exit_drops: bool = True           # dead-end exits (2026-12-03, Monkey Swamp I): a platform group that nothing leads
                                      # into and that has no exit of its own keeps its drops whose landing reaches the
                                      # main network (patrol only; the same-component rule leaves such a start trapped)
    monster_goals: bool = True        # F1: idle on an empty platform -> go where monsters were recognised (sightings.py);
                                      # product mode only - never in strict validation, movement-only or without recovery
    stand_side_jumps: bool = False    # J1 (experimental, OFF: live HHG II 1 -> 7 0/3, 8 -> 2 3/5): a side jump from a
                                      # STANDSTILL wherever jumps.stand_side_window has an interval; otherwise running
    rope_jumps: bool = True           # N1: monster-goal jumps may also START on a platform that has a rope (the same jump
                                      # edges, physics, goal margin, verification and avoidance as F1's other jumps); the
                                      # T1 stepping-stone escape keeps its rule. Only where monster goals are on
    probe_after_s: float = 2.0        # Step 1 (product mode): a pause with VALID sensing, the marker still and no other
                                      # handler acting this long -> the next probe (recorded silent freezes >= 7.4 s;
                                      # start-up calibration waits <= 4.6 s are not interrupted: samples still arrive)
    probe_cycles: int = 3             # the ONE budget of a recovery episode, start-up included (M1, _recover): cycles of
                                      # walk A, walk B only if A did not move, 'down' only after two 'none' walks; then
                                      # the session ends with a FUNCTIONAL stop - bounded, never a silent pause (start-
                                      # up: none while the calibration samples; bounded as long as its height converges)
    located_walk: bool = False        # P-10 (OFF by default): the Occlusion Recovery Manager (occlusion.py, 2026-12-04;
                                      # option (b)'s located walk, 2026-12-03, is its patrol rung). On a tick the SESSION
                                      # marks LOCATED (located.py: no recognition, the game's marker continuous since the
                                      # last recognition) the navigation intent is suspended and only the ORM's bounded,
                                      # marker-verified rungs may send a key (walks; 'down' only if no walk moved). Product
                                      # mode only (policy.located_allowed); the character-loss stop is unchanged
    explore_unseen: bool = False      # INV-80 (OFF by default; offline evaluation prototype, INV80_DESIGN.md): only where
                                      # monster goals are on. The memory keeps when each platform was last in view; an
                                      # idle bot takes, at most once per sightings.EXPLORE_GAP_S (start to start) and
                                      # before monster goals, ONE exploration trip toward the platform out of view
                                      # longest (>= UNSEEN_S)
                                      # over the same goal transitions and guards (a fight on the way pauses it; it ends
                                      # once that platform is in view, after EXPLORE_TRIP_MAX_S, or as any goal ends; a
                                      # platform EXPLORE_FAILS trips did not see is no exploration goal for
                                      # EXPLORE_OFF_S); the M5 progress goal picks the platform out of view longest
                                      # instead of the nearest. No new key, transition or guard
    patrol_area: tuple = None         # Restricted Patrol Area (0.1.7, area.py; OFF = None = today's navigation): the
                                      # saved rectangle (x0, y0, x1, y1) in catalog geometry px. Product mode only
                                      # (never in strict validation or without recovery). Patrol, rope round, T1 / T2
                                      # and goals target its platforms only; outside platforms are transit; outside, the
                                      # way back comes first, and area.OUTSIDE_MAX_S outside ends the run with a
                                      # functional stop (OD-1..OD-4). Start-up, recovery, legs and every stop unchanged


@dataclass(frozen=True)
class Intent:
    state: str                        # PAUSED | LATCHED | WAIT | APPROACH | ATTACK | SEARCH | TRAVEL | CLIMB | RECOVER |
                                      # LOCATED (P-10 option (b): a walk while located, not recognized)
    action: str = None                # None | left | right | tap_left | tap_right | attack | up | down
    reason: str = ""
    platform: int = None
    leg: object = None
    accepted_level_change: tuple = None   # (from, to) when a climb ended on its expected platform
    recovered: str = None             # "abandoned" (failed local operation) | "displaced" (unexpected known position) | "edge" (unexplained just past an end) | "step back" (bounded step out of a navigation pause) | "startup step" / "probe" (a rung of the M1 recovery episode at start-up / in a valid-sensing pause)
    verified: bool = None             # an accepted climb with the strict evidence: observed climbing + arrival at the rope's x
    decision: object = None           # ATTACK only (I1, 2026-12-01): the farm Planner's Decision (direction, target, dx) -
                                      # the session's attack step turns toward the target first (farm loop rules)
    keep_walking: str = None          # C1 (2026-12-02): WAIT with no new information - the bot's own running walk this way
                                      # ("left" / "right") may continue on its lease, NOT renewed (farm loop parity)


@dataclass
class Episode:
    """M1: ONE recovery episode for a navigation pause (start-up, the Step 1 probe; M2.1: the edge rule's and the step
    back's rung is its first). Opened by _recover, closed by a confirmed platform, the latch or reset(). One ladder, one
    budget (probe_cycles)."""
    t0: float
    cycles: int = 0                   # closed cycles
    rung: str = "A"                   # next rung of the current cycle: 'A' | 'B' | 'down'
    side_a: str = None                # walk A's direction in this cycle
    none_at: tuple = None             # (gx, gy, rope) where walk A of this cycle answered 'none'
    retried: bool = False             # the current rung is the one repeat after 'unknown'
    walk_down: bool = False           # R-walk ('down' after two 'none' walks at start-up) used: once per episode
    act: list = None                  # the rung in progress: [cause, kind, key, t0, limit, ref (gx, gy), tref, rope]
    resp: Response = None             # its Response (None once judged)
    seen_down: bool = False           # a 'down' rung saw the downward response
    hid: list = None                  # M2.2: this occlusion's LOCATED rungs [(name, key, result or None = not run)];
    #                                   set = a LOCATED rung acted (the ORM's 'acted'): the reassessment is due
    id: int = 0                       # M2.3: the controller's episode number (the session log's 'episode')


class Controller:
    jattack = None       # 0.1.6 C3: the session's jump_attack.JumpAttacks, set only when they are set up (else None)
    planner_obs = None   # 0.1.6 C2: (tick time, the planner's observation) of the last FARM tick that ran the planner

    def __init__(self, geojson, farm_cfg, cfg=SmartPatrolConfig()):
        self.cfg, self.farm_cfg = cfg, farm_cfg
        self.world = World(geojson); self.loc = Localizer(geojson)
        self.jump_px = JM.rise_px(farm_cfg.screen_px_per_minimap_px)       # measured physics (Step 0), map scale
        # J2: a STANDING jump-grab is planned only where the measured jump (minus its margin) plus the grab reach gets
        # there; the walking jump-grab keeps its own reach (unchanged)
        reach = (min(cfg.jump_reach_px, self.jump_px - JM.MARGIN + cfg.grab_reach_px) if cfg.stand_jump_grab
                 else cfg.jump_reach_px)
        self.nav = Navigator(self.world, cfg.grab_reach_px, reach, cfg.jump_grab)
        self.jump_edges = JM.edges(self.world, self.jump_px - JM.MARGIN) if cfg.jump_up else {}
        # platforms with an ACCESSIBLE rope leg (the navigator's own rule; review: a rope whose bottom is out of reach
        # is no way out) - jump legs start only elsewhere and lead only here
        self.rope_platforms = {p for p in self.world.spans if any(True for _ in self.nav._edges(p))}
        # N1 (2026-12-03): monster-goal jump edges from platforms WITH a rope - the jump edges above within the goal
        # margin (sightings.GOAL_JUMP_MARGIN, as every F1 jump); empty unless monster goals are on. Only goals start them
        self.rope_jumps = {}
        if cfg.rope_jumps and self._goals_on():
            lim = self.jump_px - JM.MARGIN - SG.GOAL_JUMP_MARGIN
            for p, es in self.jump_edges.items():
                keep = [e for e in es if e.rise <= lim] if p in self.rope_platforms else []
                if keep:
                    self.rope_jumps[p] = keep
        # T2: planned drops, kept only inside a strongly connected component of the EXECUTABLE transitions (rope legs,
        # T1 jumps from rope-less platforms, drops; with N1 also its jumps): a drop never leads where the bot cannot come
        # back from. drop_edges_base: the set without N1 (the frozen F0 reachable-idle measure keeps using it)
        self.drop_edges = self.drop_edges_base = {}
        self.exit_drops = {}                               # dead-end exits (patrol only, see _exit_drops)
        if cfg.drops:
            de = JM.drop_edges(self.world, self.jump_px - JM.MARGIN)
            g = {p: [q for q, _, _ in self.nav._edges(p)] for p in self.world.spans}
            for p, es in self.jump_edges.items():
                if p not in self.rope_platforms:
                    g.setdefault(p, []).extend(e.to for e in es)
            for p, es in de.items():
                g.setdefault(p, []).extend(e.to for e in es)
            self.drop_edges = self.drop_edges_base = self._scc_drops(de, g)
            self.exit_drops = self._exit_drops(de, g) if cfg.exit_drops else {}
            if self.rope_jumps:
                for p, es in self.rope_jumps.items():
                    g[p] = g[p] + [e.to for e in es]
                self.drop_edges = self._scc_drops(de, g)
        # N1 excursion (review, 2026-12-03): the drops N1 adds are the way BACK from where a goal route led, so the
        # ordinary patrol (T2) takes them only on such an excursion - from a goal route's verified transition out of
        # n1_home until the bot stands in n1_home again. n1_home: the platforms from which today's
        # transitions (rope legs, T1 jumps from rope-less platforms, today's drops) lead to the start of an N1 jump.
        # Elsewhere, e.g. a session started up there, the patrol keeps today's drop set. Goals may use every kept drop
        # (their way-back guard counts them: a route from n1_home to them begins an excursion when it leaves n1_home).
        self.n1_home = frozenset()
        if self.rope_jumps:
            rev = {p: [] for p in self.world.spans}
            for p in self.world.spans:
                outs = [q for q, _, _ in self.nav._edges(p)] + [e.to for e in self.drop_edges_base.get(p, ())]
                if p not in self.rope_platforms:
                    outs += [e.to for e in self.jump_edges.get(p, ())]
                for q in outs:
                    rev[q].append(p)
            seen, dq = set(self.rope_jumps), deque(self.rope_jumps)
            while dq:
                for v in rev[dq.popleft()]:
                    if v not in seen:
                        seen.add(v); dq.append(v)
            self.n1_home = frozenset(seen)
        # INV-77 (v016 N-c; CLIMBABLE_ENTRY_SIMPLIFICATION.md 3c): routes that are the ONLY link between groups of
        # platforms keep the plain cooldown (_hold); HHG II rope 3, the top group's one link, was held back 73 % of 12 min
        self.sole_links = self._sole_links()
        # Restricted Patrol Area (area.py): None = OFF, every hook skipped. The transition sets above stay built from
        # the WHOLE graph (outside platforms are transit); only the round's targets are the area's platforms
        self.area = None
        if cfg.patrol_area is not None and not cfg.validate_transitions and cfg.recovery:
            self.area = AREA.AreaPolicy(self.world, cfg.patrol_area)
            self.nav.targets = self.area.allowed_set
        self.planner = Planner(farm_cfg); self._ep_n = 0    # M2.3: the last episode id, per controller (a plain int)
        self.reset()

    def _sole_links(self):
        """route keys - ('rope', i) for both legs of a rope, _ekey(e) for a jump / drop edge - of today's executable
        transitions (accessible rope legs, T1 jumps from rope-less platforms, kept drops and dead-end exits; never N1's
        goal jumps) without which some platform the route starts from no longer reaches every platform it reached."""
        g = {p: [(q, ("rope", r)) for q, r, _ in self.nav._edges(p)] for p in self.world.spans}
        for p in self.world.spans:
            es = list(self.drop_edges_base.get(p, ())) + list(self.exit_drops.get(p, ()))
            g[p] += [(e.to, self._ekey(e)) for e in es + (list(self.jump_edges.get(p, ()))
                                                           if p not in self.rope_platforms else [])]

        def reach(p, skip):
            seen, dq = {p}, deque([p])
            while dq:
                for q, k in g.get(dq.popleft(), ()):
                    if k != skip and q not in seen:
                        seen.add(q); dq.append(q)
            return seen
        starts = {}
        for p, es in g.items():
            for _, k in es:
                starts.setdefault(k, set()).add(p)
        return frozenset(k for k, ps in starts.items() if any(reach(p, k) != reach(p, None) for p in ps))

    def _exit_drops(self, de, g):
        """{p: [drop edges]} out of DEAD-END platform groups: a strongly connected component of g that no edge enters
        from outside (only a start, an unmodelled fall or an N1 goal jump puts the bot there; the patrol can never come
        back) and that has no executable exit (rope leg, rope-less T1 jump, kept drop) of its own. Its drops are kept
        only when they land IN the main network (the largest component) - never a new trap (review). Generic: geometry
        and the executable graph only."""
        comp = JM.scc(list(self.world.spans), g)
        entered = {comp[v] for u, vs in g.items() for v in vs if comp[u] != comp[v]}
        size = {}
        for p in self.world.spans:
            size[comp[p]] = size.get(comp[p], 0) + 1
        main = max(size, key=lambda k: (size[k], -k))
        ex = {p: [q for q, _, _ in self.nav._edges(p)] for p in self.world.spans}            # today's executable graph
        for p, es in self.jump_edges.items():
            if p not in self.rope_platforms:
                ex[p] += [e.to for e in es]
        for p, es in self.drop_edges_base.items():
            ex[p] += [e.to for e in es]
        rev = {p: [] for p in self.world.spans}
        for u, vs in ex.items():
            for v in vs:
                rev[v].append(u)
        to_main, dq = {p for p in self.world.spans if comp[p] == main}, deque(p for p in self.world.spans
                                                                             if comp[p] == main)
        while dq:
            for u in rev[dq.popleft()]:
                if u not in to_main:
                    to_main.add(u); dq.append(u)
        out = {}
        for c in set(comp.values()) - entered - {main}:
            group = [p for p in self.world.spans if comp[p] == c]
            if any(comp[q] != c for p in group for q in ex[p]):
                continue                                                  # it has an exit of its own: unchanged
            for p in group:
                keep = [e for e in de.get(p, ()) if comp[e.to] != c and comp[e.to] == main]
                if keep:
                    out[p] = keep
        return out

    def _scc_drops(self, de, g):
        """{p: [drop edges]} of de whose start and landing lie in the same strongly connected component of g."""
        comp, out = JM.scc(list(self.world.spans), g), {}
        for p, es in de.items():
            keep = [e for e in es if comp.get(p) == comp.get(e.to)]
            if keep:
                out[p] = keep
        return out

    def reset(self):
        self.latched = None; self.platform = None; self.cand = (None, 0)
        self.mode = "FARM"; self.leg = None; self.mode_t = None; self.progress = None; self.attempts = 0
        self.climb_advanced = False; self.end_t = None
        self.anchor, self._anchor_key, self._anchor_bs = None, None, []   # screen anchor of the current leg (M1b: the
        #                                                    identity-checked hits also give the PROVISIONAL held target)
        self._nd = None                                    # (up leg, last distance to its rope px, screen-measured?)
        self._up_leg = None                                # the up leg for which up was held in the final approach
        self.climb_offsets = []                            # this session's marker x - (rope x + dx) while climbing
        self._tried = []                                   # this visit's down presses: (map cell, screen d or None)
        self._refused = []                                 # this visit's map cells the platform-end bound refused
        self._cover = {}                                   # decoy cover of the held target: side -> (target, room taken)
        self._blind_t = None                               # since when a tap waits for the screen (review W1)
        self.last_attack_t = -1e9; self.planner.reset(); self.ys = []; self.gys = []; self.last_loc = None
        self._s7_prev = None                               # S7 mark before the last ATTACK decision (no_burst restores it)
        self.drop_seen = set()                             # T2: platforms arrived on in this coverage round
        self.jy0 = None; self.jleft = None                 # T2 walk-off: start height; last frame on the start platform
        self._kw_side = None                               # side of the bot's own running FARM walk (keep_walking)
        self._still = False; self._last_plat = None        # (platform, geometry x, time) of the last reading on it
        self.gxs = []
        self._seen_t = None; self._gap_keep = None          # last localized frame; climb evidence pending a short gap
        self.edges = {}; self.walk = None; self.flips = 0; self.last_tap = None; self.abandoned = None            # physical edges found by walking (platform, side) -> geometry x
        self.abandon_count = {}                            # rope -> legs abandoned there since its last verified climb
        self.abandoned_t = None                            # when the last climb was abandoned
        self._sure = None                                  # (platform, x, marker y, t): last GENUINE platform reading
        self._pause_t = None; self._last_walk = None       # start of the current navigation pause; (side, t) of the
        #                                                    bot's last walk key
        self.mxs = []                                      # raw marker x of the last frames (with self.ys: marker still)
        self.walk_speed = 0.0                              # measured walking speed (minimap px/s), never assumed
        self._steady = []; self.walk_speed_steady = 0.0     # T1: median of FULL-window (>= 0.9 s) measurements - short
                                                           # walks from rest read low (live HHG II 4.6 vs 10.3), single
                                                           # quantized readings high (model 12.9 vs 11.5)
        self.episode = None                                # M1: the recovery episode (Episode) or None
        self._stand_ref = None                             # M1: map position that supports the stance ('stand', None)
        self._run = []; self._prev_walk = self._wrun = self._walked_t = None   # speed run, last walk; M3.3 evidence
        self.height_trusted = False                        # T1: height confirmed at a spot with ONE floor height in range
        self.jleg = None; self.jphase = None; self.jt = None; self.jt0 = None; self.jx = None   # the jump leg in progress
        self.jrun = None                                   # marker x where the current side-jump run began
        self.jwin = None                                   # J1: (lo, hi) take-off interval of a standing side jump
        self._jg_t = None                                  # J2: when the standing jump-grab was pressed
        self.jump_fail, self.jump_blocked, self.jump_until = {}, set(), {}   # misses per jump edge; edges held back (until)
        self.funnel = None                                 # F0: (tick time, funnel) of the last FARM tick (measurement)
        self.stance = self._stand_t = self._run_t = None   # Step 2: ('stand', p) | ('hang', rope) | None (unknown); M1:
        #                                                    ('stand', None) = standing, surface not yet known - see
        self._cause_t = None                               # _stance; when the bot last sent up / down / a jump
        self.sightings = SG.Memory(); self.goal = None     # F1: recent sightings; (goal platform, since) of a route
        self._hist = deque(maxlen=48); self._sight_fid = None   # F1: bot positions of the last FARM ticks; last picture
        self._idle_since = None                            # F1: (platform, since) of the current idle stretch
        self._progress_t, self._stood = None, {}           # M5: last session progress; platform -> last tick stood on
        self._explore_t, self.goal_note = -1e9, None       # INV-80: last exploration trip's start; (t, goal decision)
        self._trip, self._trip_go_t = None, -1e9           # INV-80: the exploration goal in force; its last leg's start
        self._trip_hit = None                              # INV-80 R2: (target, start) of a trip that ARRIVED, verified
        self.jump_chain = False                            # arrived by a verified jump: a rope-less stepping stone is
                                                           # left at once (no scan - tiny pieces are where turns fall)
        self.n1_trip = False                               # N1 excursion in progress (the patrol may take N1's drops)
        self._outside_t = None                             # patrol area (OD-4): first FARM tick outside it, since the
        #                                                    last FARM or LOCATED tick inside (None: inside, or no area)
        self._area_last = None                             # patrol area (F1): the last platform stood on inside it
        self.snap, self._occ = P.snapshot(None), None      # M3.1: this tick's policy.Snapshot; its ORM (LOCATED)
        if self.jattack is not None:
            self.jattack.reset()                           # 0.1.6 C3: no plan, no pending landing

    # ------------------------------------------------------------------ helpers
    def _latch(self, why):
        self.latched = why; self.mode = "FARM"; self.leg = None
        return Intent("LATCHED", None, why, self.platform)

    def _pause(self, why):
        return Intent("PAUSED", None, why, self.platform, self.leg)

    def interrupt_observation(self, keep_s=0.0):
        """A sample gap breaks consecutive platform and arrival confirmations. The observed-climb evidence
        (climb_advanced) survives only if the next localized frame follows the last one within keep_s (the executor
        passes its stale-observation limit for a missed character; every other caller clears it at once). M3-G run 3:
        a 0.3 s character-detection gap at the ladder top discarded a climb observed for 1.9 s, so the correct arrival
        latched as unverified. The arrival itself is still confirmed afterwards by the unchanged platform rules."""
        self.last_loc = None
        self.cand = (None, 0)
        self.ys = []; self.gys = []; self.gxs = []; self.mxs = []
        self._pause_t = None                                # a step back needs consecutive fresh frames; the start-up
        #                                                     wait restarts (it counts from _pause_t)
        self._interrupt_rung(self._seen_t)                  # M1: a rung in progress is released; its result is unknown
        self.stance = None if self.stance == ("stand", None) else self.stance   # M1: needs unbroken evidence
        self._run = []; self._wrun = None                   # walking speed / M3.3 walk evidence: consecutive frames only
        self._kw_side = None                                # the session released the keys: no walk runs on
        if self._cause_t is not None and self._seen_t is not None and self._seen_t - self._cause_t <= CAUSE_S:
            self.stance = None                              # Step 2: the response to the bot's own up / down / jump may
            #  fall into this gap unseen (a grab): the stance is unknown until the next confirmed platform (review M1)
        if keep_s > 0 and self.climb_advanced:
            self._gap_keep = keep_s if self._gap_keep is None else min(self._gap_keep, keep_s)
        else:
            self.climb_advanced = False; self._gap_keep = None

    def _settled(self, obs):
        """the marker y has not moved over the last confirm_frames frames (key held): off the rope."""
        ys = self.ys[-self.cfg.confirm_frames:]
        return len(ys) >= self.cfg.confirm_frames and max(ys) - min(ys) < 0.25

    def _confirm(self, loc):
        """stable platform id after confirm_frames consecutive PLATFORM frames, else None."""
        if loc.status != "PLATFORM":
            self.cand = (None, 0); return None
        p, n = self.cand
        self.cand = (loc.platform, n + 1 if p == loc.platform else 1)
        return loc.platform if self.cand[1] >= self.cfg.confirm_frames else None

    def _product(self):
        return self.cfg.recovery and not self.cfg.validate_transitions

    def _standing(self, cause):
        """Step 2: the stance says 'standing on the current platform' and nothing since could have changed it (product
        mode). Patrol, travel to a leg, and a jump leg still walking to its take-off point (the character stands on
        the start platform there too: replay of M3-G run 2 - held in patrol but not in the leg's approach, the leg
        waited 12 s for a confirmed position without a key). Not in a climb, not once a jump leg has pressed (its
        own landing rules), and never in a walk-off leg: walking off the end IS its cause."""
        to_take_off = (self.mode == "JUMP" and self.jphase in ("approach", "run") and self.jleg is not None
                       and self.jleg.kind != "off")
        return (self._product() and self.platform is not None and self.stance == ("stand", self.platform)
                and not cause and (self.mode in ("FARM", "TRAVEL") or to_take_off))

    def activity(self, it=None, combat=False):
        """M3.2: this tick's facts for the policy table (policy.Activity), after the tick from its Intent (before it,
        it=None: profile, latch and platform only). 'jump approach' (P-12, 2026-12-04): a jump leg's APPROACH with this
        tick's reading on its start platform (Step 2 stance included) - never from the press on (every press sets 'fly'
        in the same tick), never in a side jump's 'run' (a potion pulse could skip the ~2 px press window); a walk-off
        counts until its fall SHOWS (1-2 ticks past the edge can still read the start platform)."""
        s, m, L, j = None if it is None else it.state, self.mode, self.last_loc, self.jleg
        ph = ("latched" if s == "LATCHED" or (s is None and self.latched) else "paused" if s == "PAUSED" else
              "climb" if s == "CLIMB" else
              ("jump approach" if m == "JUMP" and j is not None and self.jphase == "approach" else "jump air")
              if s == "JUMP" else
              ("recover" if s == "RECOVER" else "patrol" if m == "FARM" else "travel") if m in ("FARM", "TRAVEL")
              else "climb" if m == "CLIMB" else "other")      # review MINOR-5: no row allows 'other' (as 'jump air')
        if ph == "patrol" and self.jattack is not None and self.jattack.landing(it):
            ph = "jump air"                                   # C3: a jump attack's airtime (as P-12: never after a press)
        on = L is not None and L.status == "PLATFORM" and (ph != "jump approach" or L.platform == j.start)
        return P.Activity(ph, on, self.platform is not None, self._occ is not None and self._occ.down, self._product(),
                          self.cfg.enabled and self.cfg.located_walk, combat,
                          self.jattack is not None and self.jattack.ready(it))   # C3: this tick's jump attack + room

    def _stance(self, obs, loc, cause):
        """STEP 2 - a state estimate that needs evidence (ARCHITECTURE_REVIEW_2026-12-03.md section 8; STEP2 report).
        The localizer labels one frame from position alone; its ROPE is a fall-through ('no floor here, a rope within
        ROPE_X'), and platform ends have zero tolerance while the coarse x is biased 0.7-1.4 px. The stance changes only
        with a cause and a response:
          - standing on p: a confirmed platform (_confirm);
          - hanging on r: cause AND response - the climb key (the bot's own up / down; a jump-grab includes up) and
            OBSERVED climbing on the leg's rope (climb_advanced: the map y moved >= 0.5 px the climb's way). A ROPE
            reading alone is not a response: J2's in-air readings and a standing spot past a platform end read ROPE
            too (review M2). Until the response, the climb rules decide (bounded by climb_no_move_s / the abandon);
          - unknown: at the start (the start-up handlers keep their own rules), and after a sensing gap or invalid
            sensing within CAUSE_S of a cause (the response may have been missed; review M1).
        While the stance is 'standing on the current platform' and no cause occurred, a ROPE or unexplained reading
        (valid sensing only: never 'registration not confirmed' / no offset) is held as that platform when its floor
        still explains the marker: height within BAND, x within END_TOL of the floor's ends (Localizer.stand_fit). A
        fall, jump or knock-back moves the marker off that floor height, so the raw reading takes over again. Returns
        the held Loc, or None (the raw reading stands). Product mode only; strict validation is unchanged."""
        if self.mode == "CLIMB" and self.leg is not None and self.climb_advanced:
            self.stance = ("hang", self.leg.rope)
        elif cause and (loc.offset is None or loc.reason.startswith("registration not confirmed")):
            self.stance = None      # deliberately NOT snap.sensing (MINOR-3): identity - this check ignores foreground
        if (not self._standing(cause) or obs is None or obs.marker is None or loc.offset is None
                or not (loc.status == "ROPE" or loc.reason.startswith(("between surfaces", "no surface below")))):
            return None
        h = self.loc.height()
        gx, gy = obs.marker[0] - loc.offset[0], obs.marker[1] - loc.offset[1]
        fit = self.loc.stand_fit(self.platform, gx, gy, h) if h is not None else None
        if fit is None or fit > BAND:
            return None
        was = f"rope {loc.rope}" if loc.status == "ROPE" else loc.reason
        return replace(loc, status="PLATFORM", platform=self.platform, x=gx, y=None, rope=None, verified_link=None,
                       reason=f"stance: standing on platform {self.platform} (read {was}; no up / down / jump since)")

    def _span(self, p, gx):
        """walkable span of the platform, narrowed to the physical edges found while walking (the game can stop the
        character before the geometry's end - live 2c, Mushroom Garden ground, right end)."""
        a, b = self.world.span_at(p, gx) or self.world.spans[p][0]
        return max(a, self.edges.get((p, "left"), a)), min(b, self.edges.get((p, "right"), b))

    def _walked(self, act, x, now):
        """track a continuous walk; True when the marker made no progress for stuck_s while walking the same way."""
        if act not in ("left", "right"):
            self.walk = None; return 0.0
        w = self.walk
        if w is None or w[0] != act or abs(x - w[1]) >= self.cfg.min_move_px:
            self.walk = (act, x, now); return 0.0
        return now - w[2]

    def _track_speed(self, loc, stable, now):
        """Walking speed (minimap px/s) from VALID walking frames only (run 7: with Haste the character walked
        11.1-11.7 px/s, before 7-9 px/s; a fixed turn margin let it run over open platform ends). A run continues only on
        consecutive frames on the same confirmed platform, with an unchanged HORIZONTAL registration offset (a horizontal
        scroll or re-registration cannot fake movement; a vertical scroll - run 7 platform 2: dy -35 -> -40 while walking -
        does not affect x), the previous decision a plain walk the same way and the marker moving that way - a fall, jump
        or knock-back breaks the run. Speed = distance / time over the run's last 0.4-1.0 s; it is kept until the next
        valid run, so buffs, classes and equipment are measured, never assumed."""
        if not (loc.status == "PLATFORM" and stable is not None and stable == self.platform and loc.x is not None
                and loc.offset is not None and self._prev_walk in ("left", "right")):
            self._run = []
            return
        if self._run:
            _, x0, dx0, side0 = self._run[-1]
            d = loc.x - x0
            if dx0 != loc.offset[0] or side0 != self._prev_walk or (d < -0.5 if side0 == "right" else d > 0.5):
                self._run = []
        self._run = [s for s in self._run if now - s[0] <= 1.0] + [(now, loc.x, loc.offset[0], self._prev_walk)]
        t0, x0 = self._run[0][:2]
        if now - t0 >= 0.4:
            self.walk_speed = abs(loc.x - x0) / (now - t0)
            if now - t0 >= 0.9:
                self._steady = (self._steady + [self.walk_speed])[-60:]
                if len(self._steady) >= 3:
                    self.walk_speed_steady = statistics.median(self._steady)

    def _walk_proof(self, obs, loc, now):
        """M3.3 standing evidence (K2) for _upright: the bot's plain walk moved the map x >= MOVED_PX its key's way from the
        more forward of the run's first TWO readings, HELD on SETTLE_N later frames (each equal or further, |dy| < FELL_PX;
        one bad frame, the anchor too, never counts), valid RECOGNIZED ticks, one x offset; dated by its 1st frame."""
        w, side = self._wrun, self._prev_walk
        if not self._valid_tick() or side not in ("left", "right"):
            self._wrun = None; return
        gx, gy, s = obs.marker[0] - loc.offset[0], obs.marker[1] - loc.offset[1], (1 if side == "right" else -1)
        if w is None or w[3] != loc.offset[0] or w[4] != side:     # t0, x0, y0, offset x, side, held (None: 2nd due), last d
            self._wrun = [now, gx, gy, loc.offset[0], side, None, 0.0]; return
        if w[5] is None:
            w[1], w[5] = s * max(s * w[1], s * gx), 0; return
        d = (gx - w[1]) * s; w[5:] = (w[5] + 1 if d >= max(MOVED_PX, w[6]) and abs(gy - w[2]) < FELL_PX else 0), d
        self._walked_t = w[0] if w[5] >= SETTLE_N else self._walked_t

    def _turn_margin(self):
        """the speed-aware turn margin (D72: a walk glides on after release): max(edge_lookahead_px, speed x turn_stop_s)."""
        return max(self.farm_cfg.edge_lookahead_px, self.walk_speed * self.cfg.turn_stop_s)

    def _patrol_span(self, p, gx):
        """the patrol span (the planner's turn points, the scan): _span, clipped to the patrol area on an allowed
        platform (area.py; OFF: _span). Take-offs, drops, rope alignment and jump attacks keep the unclipped _span."""
        a, b = self._span(p, gx)
        return (a, b) if self.area is None else self.area.span(p, a, b, self._turn_margin())

    def _planner_cfg(self, p, gx, off):
        a, b = self._patrol_span(p, gx)
        ya, yb = self.world.surface_y(p, a), self.world.surface_y(p, b)
        la = self._turn_margin()
        return replace(self.farm_cfg, left_bound=a + off[0], right_bound=b + off[0],
                       left_bound_y=ya + off[1], right_bound_y=yb + off[1], edge_lookahead_px=la)

    # ------------------------------------------------------------------ main
    # --- the Occlusion Recovery Manager's entry points (occlusion.py) ---------------------------------------------
    def occlusion_position(self, obs, offset, now):
        """a LOCATED ladder tick: where the game's marker puts the character - an uncertain estimate. Read WITHOUT a
        calibration sample; nothing here confirms or changes a platform or advances the suspended intent. Returns
        (loc, gx, gy, bounds): bounds = (left, right) turn points of the platform the marker reads (a PLATFORM reading
        with no reason; the patrol's speed-aware margin), else None. now=None on purpose: the localizer's registration
        carry-over clock is left exactly as a missed character leaves it (a LOCATED tick is always >= FLOOR_OK, so the
        reading is the same)."""
        loc = self.loc.locate(obs.marker, offset, prefer=self.platform, now=None, sample=False)
        self.last_loc = loc
        gx, gy = obs.marker[0] - offset[0], obs.marker[1] - offset[1]
        bounds = None
        if loc.status == "PLATFORM" and not loc.reason and loc.x is not None and loc.platform is not None:
            a, b = self._span(loc.platform, loc.x)
            la = self._turn_margin()
            bounds = (a + la, b - la)
        return loc, gx, gy, bounds

    def occlusion_side(self, gx, gy, loc):
        """(side, why) of the ladder's first walk: before the first platform (M6, P-10c) the start-up walk's side where
        it has one; on a platform reading the bot's own last walk (the located walk's rule), else toward the nearest
        spot the geometry explains (the Step 1 probe's side rule)."""
        s = self._startup_side(gx, gy, False) if self.platform is None and self.loc.height() is None else None
        if s is not None:
            return s[0], f"toward the nearest spot where a sample is possible ({s[1]:.1f} px)"
        if loc.status == "PLATFORM" and not loc.reason:
            if self._last_walk is not None:
                return self._last_walk[0], "the bot's own last walk"
            return self.planner.search_dir, "the patrol's search direction"
        return self._probe_side(gx, gy)

    def occlusion_intent(self, key, why):
        """a LOCATED ladder Intent: state LOCATED, the suspended leg kept for the log (never advanced here)."""
        return Intent("LOCATED", key, f"located, not recognized - occlusion recovery: {why}", self.platform, self.leg)

    def after_occlusion(self, now):
        """the recovery episode's ONE reassessment, at the first RECOGNIZED tick after a LOCATED rung acted (M2.2; the
        ORM calls it): the suspended intent is NOT resumed. Every confirmation restarts WITHOUT the old climb evidence (a
        transition the occlusion interrupted can never be verified), the stance is unknown until a confirmed platform,
        and an interrupted leg is given up through the existing failure paths (travel / climb: the rope's abandon count
        - its cooldown doubles; jump: one failed attempt of that edge). The episode's LOCATED cycle ends here, its ONE
        count (it replaced an interrupted M1 cycle; its rung in progress is given up); the episode stays open until a
        confirmed platform. The unchanged localizer and confirmation then decide where the character is; another
        platform is 'displaced' (re-planned, never verified). The walk rungs were the bot's own last walk (_hidden); no
        step back may reverse a walk from before the occlusion until the next genuine platform reading (review m2, as
        the Step 1 probe's SF1). Returns that Intent (for the log and the session's event counts) or None in patrol."""
        self.interrupt_observation()                               # keep_s 0: no climb evidence survives
        self.stance = None; self.walk = None; self._walked_t = None     # M3.3: rung C's 'down' sets no _cause_t
        self._sure = self.abandoned_t = None    # M2.1 (was the flag _stepped): the step back's anchors - a genuine
        #   platform reading (set again by the next one) and an abandoned climb - never date from before the occlusion
        ep = self.episode
        if ep is not None and ep.hid is not None:
            self._close_cycle(ep); ep.hid = ep.act = ep.resp = None
        why = f"{self.mode.lower()} interrupted by an occlusion recovery - not resumed"
        if self.mode == "CLIMB":
            it = self._climb_failed(why, now); self.abandoned_t = None   # (nor this interrupted climb: no climb back)
        elif self.mode == "TRAVEL":
            it = self._abandon(why, now)
        elif self.mode == "JUMP" and self.jleg is not None:
            it = self._jump_attempt_failed(why, now, retry=False)
        else:
            return None
        self.goal = None                                           # F1: a failed transition ends a goal
        return it

    def tick(self, obs, offset, monsters, now, fine=None, located=False, keep_s=0.0, snap=None):
        """obs: engine Observation (marker, player); offset: (dx, dy, floor_on_edge) or None; monsters: MonsterView or
        None; now: monotonic s. Returns an Intent. Never sends anything.
        snap (M3.1): this tick's policy.Snapshot, the session's; without one it is built by the same policy.snapshot
        from these arguments. Identity and sensing validity are read only from it (self.snap).
        located (P-10 option (b)): the session found NO character on screen but the game's marker locates it
        (located.py): the session's OcclusionManager (its per-occlusion evidence), else False. obs.player
        is then None - the controller never receives a character it did not recognize. In patrol the located walk (a
        plain walk; anything else is turned into a pause); when it cannot go on, in any other mode, or before the first
        platform (M6, P-10c: walk rungs only), the recovery episode's LOCATED ladder (_hidden, M2.2) - before any mode
        dispatch. A LOCATED tick never changes or establishes the platform,
        starts, continues or accepts a leg or a climb (review B1). Only where policy.located_allowed; the policy's
        LOCATED row filters the result. keep_s: the missed-character interrupt's (the executor's stale_s)."""
        self.funnel = None                                    # F0: set only on a FARM tick (measurement, never read back)
        self.snap = snap if snap is not None else P.snapshot(obs, bool(located))
        occ = self._occ = located if self.snap.identity == P.LOCATED else None
        if occ is not None:                                   # M1: no valid response - a rung in progress ends 'unknown'
            self._interrupt_rung(now); self._wrun = None      # (not the episode's LOCATED rung); the stance before a
            self.stance = None if self.stance == ("stand", None) else self.stance   # platform is unsupported
            if not P.located_allowed(self.activity()):        # (M3.3 MINOR-2: no walk run; no key recorded below)
                self._prev_walk = None; return self._pause("located, not recognized: nothing to do in this state")
            if self.mode != "FARM" or occ.ladder or self.platform is None:   # M6 (P-10c): before the first platform
                return self._hidden(obs, offset, now, occ, keep_s)           # too - nothing here confirms a platform
        it = self._tick(obs, offset, monsters, now, fine)
        if occ is not None:                                   # the policy's LOCATED row: walks only (no rung C here)
            it = P.filtered(it, self.snap, replace(self.activity(it), rung_down=False))
        if (self.n1_home and self.goal is not None and it.accepted_level_change and it.verified is not False
                and it.accepted_level_change[0] in self.n1_home and it.accepted_level_change[1] not in self.n1_home):
            self.n1_trip = True                               # N1: a goal route left n1_home (verified): an excursion
        if (self._trip is not None and it.accepted_level_change and it.verified is True
                and it.accepted_level_change[1] == self._trip[0]):
            self._trip_hit = self._trip[:2]                   # INV-80 R2: a VERIFIED arrival on the trip's target - the
            #   trip succeeded; booked as seen when its goal ends (_book_trip). An unverified one never counts
        if (it.recovered in ("abandoned", "displaced", "step back", "probe") or it.state == "LATCHED"
                or (it.accepted_level_change and it.verified is False)):
            self.goal = None                                  # F1: a failed, unexpected or unverified transition ends a
            #  goal (a jump leg's own retry within jump_tries is the same transition and keeps it)
        self._book_trip(now)                                  # INV-80 R2: an exploration trip ended (any way)
        self._trip = self.goal if self.goal is not None and self.goal[2:] == ("explore",) else None
        self._progress(now)
        if it.state not in ("SEARCH", "WAIT", "APPROACH", "ATTACK"):
            self._idle_since = None                           # F1: idle time is counted on FARM ticks only
        if it.state == "PAUSED" and occ is None:              # how long the bot has been paused (fresh frames only;
            self._pause_t = now if self._pause_t is None else self._pause_t   # a LOCATED tick never counts towards the
        else:                                                 # step back / probe, as a missing character does not)
            self._pause_t = None
        if it.state != "RECOVER":
            self._interrupt_rung(now)                         # M1: another intent took the keys: the rung is unknown
        toks = (it.action or "").replace("tap_", "").replace("jump_up", "jump+up").split("+")   # (executor: jump_up
        #  holds up + one jump pulse; the controller does not emit it today - review minor 3)
        if {"up", "down", "jump"} & set(toks):
            self._cause_t, self._walked_t = now, None         # Step 2: the bot's own up / down / jump - a cause
            self.stance = None if self.stance == ("stand", None) else self.stance   # M1: ends with a vertical key
        side = "left" if "left" in toks else "right" if "right" in toks else None
        if side is not None:
            self._last_walk = (side, now)                     # the bot's own last walk (the way it came)
        self._prev_walk = it.action if it.action in ("left", "right") else None   # plain walk (speed measurement)
        if it.keep_walking is None:                          # C1: the side of the bot's own running FARM walk
            self._kw_side = it.action if it.state in ("APPROACH", "SEARCH") and it.action in ("left", "right") else None
        if self.platform is not None:
            self.drop_seen.add(self.platform)                # T2 coverage round
        if occ is not None and it.state != "LOCATED":        # the located walk cannot go on here: the episode's ladder
            occ.ladder = True                                # for the rest of this occlusion
            return self._hidden(obs, offset, now, occ, keep_s)
        return it

    def no_burst(self):
        """C1 (S7 semantics, 2026-12-02): the session sent NO attack burst for the last ATTACK decision (the farm-loop
        gate only turned, waited for the interval / swing / a newer frame, or refused). S7 counts from a SENT burst:
        the decision's mark is withdrawn, so the next attack does not wait for a picture that nothing has changed.
        S6 and the picture-after-the-last-burst rule are unchanged."""
        if self._s7_prev is not None:
            self.last_attack_t, self._s7_prev = self._s7_prev, None

    def _keep_walk(self, d, obs, now):
        """C1 keep_walking parity (the farm loop's 'still walking', loop.py): a planner WAIT that carries no new
        information (cached monster picture, search delay) lets the bot's OWN running FARM walk continue on its lease -
        the session keeps exactly that key, never renews it. Combat sessions only (movement-only is unchanged); only on
        a FRESH frame (an old frame's marker is not trusted near an end); never within 2 x the speed-aware turn margin
        of the platform end in that direction (the farm loop's _near_edge). Returns the side or None."""
        side = self._kw_side
        if (self.cfg.movement_only or side is None or d.state != State.WAIT or not d.keep_walking
                or obs is None or obs.marker is None or now - obs.t > self.farm_cfg.max_obs_age_s):
            return None
        c = self.planner.cfg
        mx, la = obs.marker[0], 2 * c.edge_lookahead_px
        if (side == "right" and (c.right_bound is None or mx >= c.right_bound - la)) or \
                (side == "left" and (c.left_bound is None or mx <= c.left_bound + la)):
            return None
        return side

    def _tick(self, obs, offset, monsters, now, fine=None):
        if not self.cfg.enabled:
            return self._pause("smart patrol disabled")
        if self.latched:
            return Intent("LATCHED", None, self.latched, self.platform)
        self.jump_blocked -= {k for k, u in self.jump_until.items() if u <= now}   # M4.1: a held jump edge returns
        self._check_stand(obs, offset)                       # M1: the stance before a platform needs unbroken support
        sn = self.snap                                       # M3.1: identity and frame facts from the tick's snapshot
        standing = (self.stance == ("stand", None) and self.platform is None and self.loc.height() is None
                    and sn.foreground is not False and sn.identity == P.RECOGNIZED)   # valid frames only
        loc = self.loc.locate(obs.marker if obs is not None else None, offset, prefer=self.platform, now=now,
                              sample=sn.identity != P.LOCATED,   # P-10 (b): a LOCATED tick never refines the calibration
                              standing=standing)             # M1: a standing character's sample is valid at a rope
        self.snap = P.finalize(sn, obs, offset, loc)         # M3.1: sensing validity, set ONCE per tick, here
        valid = self._valid_tick()
        if self.jattack is not None:                         # 0.1.6 R2: a landing jump attack's unexplained-landing
            self.jattack.watch(self, loc, now,               # safeguard (jump_attack.py; never a key) with the
                               None if obs is None else obs.t)   # frame's capture time
        self.stance = None if self.stance == ("stand", None) and not valid else self.stance
        ep = self.episode                                    # M1: every tick feeds the Response of a rung, also after
        if ep is not None and ep.resp is not None:           # its release (the marker trails the character)
            xy = (obs.marker[0] - loc.offset[0], obs.marker[1] - loc.offset[1]) if valid else (None, None)
            ep.resp.feed(*xy, valid, now)
        if (loc.status == "PLATFORM" and not loc.reason and self.platform is not None and loc.platform == self.platform
                and obs is not None and obs.marker is not None):
            self._sure = (loc.platform, loc.x, obs.marker[1], now)   # genuine: registration confirmed, not carried
        if self._gap_keep is not None:                       # after a detection gap: was it short enough?
            if self._seen_t is None or now - self._seen_t > self._gap_keep:
                self.climb_advanced = False
            self._gap_keep = None
        self._seen_t = now
        self.ys = (self.ys + [obs.marker[1]])[-10:] if obs is not None and obs.marker is not None else []
        self.mxs = (self.mxs + [obs.marker[0]])[-10:] if obs is not None and obs.marker is not None else []
        # map-space marker height: the minimap scrolls to follow the character, so the marker alone can stand still
        # while the character moves (M2-V run 2: marker y 52.5 through a whole ladder descent)
        self.gys = (self.gys + [loc.y])[-10:] if loc.y is not None else []
        still = (len(self.gys) >= self.cfg.confirm_frames
                 and max(self.gys[-self.cfg.confirm_frames:]) - min(self.gys[-self.cfg.confirm_frames:]) < 0.25)
        n = self.cfg.confirm_frames             # standing still in BOTH axes (a jump-grab can keep the height, O3 run A)
        self.gxs = (self.gxs + [loc.x])[-10:] if loc.x is not None else []
        self._still = still and len(self.gxs) >= n and max(self.gxs[-n:]) - min(self.gxs[-n:]) < 0.25
        cause = self._cause_t is not None and now - self._cause_t <= CAUSE_S
        held = self._stance(obs, loc, cause)
        if held is not None:
            loc = held
        elif (loc.status == "UNCERTAIN" and self.platform is not None and loc.x is not None and loc.y is not None
                and still and (self._standing(cause) or not self.loc.near_rope(loc.x, loc.y))):
            # (a rope at this height only: M3-G runs 3b/3c - rope 1 hangs ~44 px higher on another level at the same x)
            # STANDING STILL over the current platform where the frozen floor is a little off (M2-V run 2: 1.5 px at
            # the right end of Ant Tunnel I platform 3 after a knock-back; the mock's platform 0 near x 36: 1.6 px).
            # The established marker height stays (Localizer); a map-space height that does not change is neither a
            # jump nor a fall, and no rope is near: the character stands on that platform. Before, such spots only resolved by corrupting
            # the height for the rest of the session.
            # Step 2: where the stance says 'standing on this platform' (no up / down / jump since), the rope guard is
            # replaced by that evidence - a character cannot hang without pressing up or down. Elsewhere (strict
            # validation, a climb or jump leg, a stance that is hanging or unknown) the guard is unchanged.
            fb = self.loc.floor_below(loc.x, loc.y)
            if fb is not None and fb[1] == self.platform and H_MIN <= fb[0] <= H_MAX:
                loc = replace(loc, status="PLATFORM", platform=self.platform, reason="")
        self.last_loc = loc
        if self.mode == "CLIMB":
            r = self.world.links[self.leg.rope]
            limit = self.cfg.climb_timeout_s + (r["bottom"] - r["top"]) / self.cfg.climb_min_px_s
            if now - self.mode_t > limit:
                return self._climb_failed(f"climb on rope {self.leg.rope} did not finish within {limit:.0f} s", now)
        else:
            self.climb_advanced = False; self.end_t = None
        if (self.mode == "CLIMB" and not self.cfg.validate_transitions and loc.status == "PLATFORM"
                and loc.platform not in (self.leg.start, self.leg.to)
                and abs(loc.x - self.leg.x) <= ROPE_X):
            # passing a platform's height while still at the rope's x (e.g. MG rope 4 beside floating platform 5):
            # still climbing, not a level change
            loc = replace(loc, status="ROPE", rope=self.leg.rope, y=obs.marker[1] - loc.offset[1], verified_link=True)
        stable = self._confirm(loc); self._run_t = now if self.cand[1] == 1 else self._run_t   # the run's 1st frame
        if stable is not None:                               # a confirmed platform closes the recovery episode (M1)
            self.episode = None
            self.stance, self._stand_t = ("stand", stable), self._run_t   # Step 2: confirmed standing (M2.3c: the
            #   evidence dates from the run's FIRST frame - a run begun before an up / down / jump proves nothing after it)
        if (stable is not None and not self.height_trusted and loc.status == "PLATFORM" and not loc.reason
                and obs is not None and obs.marker is not None
                and self._single_floor(loc.x, obs.marker[1] - loc.offset[1])):
            self.height_trusted = True       # T1 dependency: never a jump leg on a height that is only ambiguous
        self._track_speed(loc, stable, now); self._walk_proof(obs, loc, now)
        if loc.status == "PLATFORM" and self.platform is not None and loc.platform == self.platform:
            self._last_plat = (self.platform, loc.x, now)
        if stable is not None and self.platform is not None and stable != self.platform:      # S4
            if self.snap.identity == P.LOCATED:              # P-10 (b): another platform is re-planned only after a
                return self._pause(f"located, not recognized: the marker reads platform {stable} - re-planned only "
                                   f"after a recognition")   # recognition (review M2, 9d7e091)
            if self.mode == "JUMP":
                return self._jump_landed(stable, loc, obs, now)
            if (self.cfg.validate_transitions and self.mode == "CLIMB" and stable == self.leg.to
                    and (not self.climb_advanced or abs(loc.x - self.leg.x) > ROPE_X)):
                return self._latch(f"unverified arrival on platform {stable} via rope {self.leg.rope}")
            if self.mode == "CLIMB" and stable == self.leg.to and not self._settled(obs):
                # looks like the target platform but the marker still moves while the climb key is held: still on
                # the rope (climbing down passes the platform's marker height before the rope ends) - keep climbing
                return Intent("CLIMB", self.leg.direction, f"near platform {stable}: still moving, keep climbing",
                              self.platform, self.leg)
            if self.mode == "CLIMB" and stable == self.leg.to:
                ok = self.climb_advanced and abs(loc.x - self.leg.x) <= ROPE_X     # product mode: recorded, not required
                if ok:              # F-A (M1b completion): a VERIFIED traversal shows the rope is usable - earlier
                    self.abandon_count.pop(self.leg.rope, None)       # abandons there no longer escalate its cooldown
                self.abandoned = None
                frm, self.platform = self.platform, stable
                self.mode, self.leg, self.attempts = "FARM", None, 0
                self.planner.reset(); self.nav.arrive(stable)
                return Intent("WAIT", None, f"climb done: platform {frm} -> {stable}", stable, accepted_level_change=(frm, stable),
                              verified=ok)
            return self._displaced(stable, f"unsanctioned level change: platform {self.platform} -> {stable}")
        if stable is not None and self.platform is None:
            self.platform = stable; self.nav.arrive(stable)
        if (self.mode == "TRAVEL" and self.leg is not None and self.leg.direction == "up" and loc.status == "ROPE"
                and loc.rope == self.leg.rope and loc.verified_link and not self._standing(cause)):
            # natural entry: up is held during the final approach, so the game can grab THE LEG'S rope before the
            # "reached" decision - that is the climb (an unplanned rope stays unhandled here: recovery milestone)
            # Step 2 (product mode): never while the stance is 'standing here' with no up / down / jump since - a grab
            # needs one. Monkey Swamp I session 2: a ROPE reading while lining up a J2 leg with walk taps (no up) was
            # taken for a grab and pre-empted the jump; the character stood on platform 13 (operator-confirmed). An
            # unknown stance (after a gap, review M1) enters as before; the climb rules then check the response.
            self.mode, self.mode_t, self.progress = "CLIMB", now, None
        if self.mode == "CLIMB":
            return self._climb(obs, loc, now)
        if self.mode == "JUMP":
            return self._jump(obs, loc, stable, now)
        if self.platform is None or stable is None:                                             # S2
            if self.snap.identity == P.LOCATED:              # P-10 (b): no recovery step without recognition
                self.walk = None
                if loc.status == "PLATFORM" and loc.platform == self.platform and not loc.reason:
                    # the marker reads the current platform; its confirmation restarts after a gap: no key, the
                    # LOCATED run goes on (else brief recognitions in cover could never start a located walk)
                    return Intent("LOCATED", None, f"located, not recognized: confirming platform {self.platform} - "
                                  f"no key", self.platform)
                return self._pause(f"located, not recognized: position {loc.status.lower()}" +   # anything else ends
                                   (f": {loc.reason}" if loc.reason else "") + " - no recovery step")   # the run
            rec = self._recover(obs, offset, loc, now)       # ONE recovery episode (M1 start-up and Step 1 probe; M2.1
            if rec is not None:                              # edge and step back: its first rung)
                return rec
            if loc.status == "ROPE" and loc.height is None:
                return self._pause("calibrating marker height: the character is at a rope")
            return self._pause(f"position {loc.status.lower()}" + (f": {loc.reason}" if loc.reason else "") +
                               ("" if loc.status != "PLATFORM" else " (confirming platform)"))
        if self.mode == "TRAVEL":
            return self._travel(obs, loc, now, fine)
        return self._farm(obs, loc, monsters, now, fine)

    # --- T1 jump-up legs (msbot/smart_patrol/jumps.py) ------------------------------------------------------------
    def _single_floor(self, gx, gy):
        """ONE floor height below this map position up to H_MAX (every floor the localizer lists, also those closer
        than H_MIN: a piece 0.9 px below the marker must not hide), and it explains the established height."""
        g = [d for d, _ in self.loc.floors_below(gx, gy) if d <= H_MAX]
        h = self.loc.height()
        return bool(g) and max(g) - min(g) <= BAND and h is not None and abs(g[0] - h) <= BAND

    def _start_jump(self, p, loc, now):
        """T1: from a platform NO verified rope reaches, the first jump of the fewest-jumps path to a platform with a
        rope link. Only with a trusted height (confirmed at a spot with one floor height in range: the accepted
        floor-piece start-up limitation never leads to a jump), never in strict validation, and a side jump only with
        a measured walking speed."""
        if (not self.cfg.jump_up or self.cfg.validate_transitions or not self.cfg.recovery or not self.height_trusted
                or p in self.rope_platforms or not self.jump_edges):
            return None
        e = JM.escape(p, self._t1_edges(), self._homes(), frozenset(self.jump_blocked),
                      feasible=lambda e: e.kind == "stand" or self._side_plan(e) is not None)
        if e is None or e.start != p:
            return None
        plan = (e.x, None) if e.kind == "stand" else self._side_plan(e)
        if plan is None:
            return None                                         # no landing at this walking speed: stay (re-checked)
        a, b = self._span(p, loc.x)
        if not a + 0.3 <= plan[0] <= b - 0.3:
            return None                                         # not at this speed (re-checked later, never blocked)
        return self._begin_jump(e, p, loc, now, plan[0], win=plan[1])

    def _side_plan(self, e):
        """(take-off x, standing interval or None) of the side jump e at the measured walking speed, or None. J1: from
        a standstill where jumps.stand_side_window has an interval; otherwise the running side jump (unchanged)."""
        v = self.walk_speed_steady
        if v < 3.0:
            return None
        span = self._span(e.start, (self.world.spans[e.start][0][0] + self.world.spans[e.start][-1][1]) / 2)
        if self.cfg.stand_side_jumps:
            w = JM.stand_side_window(e, v, self.jump_px, span)
            if w is not None:
                return (w[0] + w[1]) / 2, w
        tx = JM.takeoff(e, v, self.jump_px, span)
        return None if tx is None else (tx, None)

    def _begin_jump(self, e, p, loc, now, tx, why="", win=None):
        """start the jump leg e from p, taking off at tx (shared by T1 and monster goals); win: J1's standing interval."""
        self.mode, self.jleg, self.jphase, self.jt0, self.jt, self.jx = "JUMP", e, "approach", now, None, tx
        self.jwin = win; self.flips, self.last_tap, self.walk = 0, None, None   # (no walk before the leg: review m-4)
        # the leg's time budget includes the walk to the take-off point (review: from the far end of a long platform
        # the walk alone took 14-22 s and a timeout was counted as a failed jump)
        self.jt0 = now + abs(loc.x - tx) / max(self.walk_speed, 3.0)
        kind = "standing side" if win is not None else e.kind
        return Intent("JUMP", None, f"{why}jump leg: platform {p} -> {e.to} ({kind} jump, rise {e.rise:.1f} of "
                      f"{self.jump_px:.1f} px, take-off x {tx:.1f})", p)

    def _start_drop(self, p, loc, obs, now):
        """T2: a planned drop from the scanned platform p, only when the rope round has nothing new left from here and
        (on a rope-less platform) no T1 escape exists; only into the no-dead-end component (drop_edges), only onto a
        platform not seen in this coverage round (the round restarts when no unseen target is left anywhere seen).
        Preference: a drop-through before a walk-off (no drift), then the longer target, then the lower id. Same trust,
        validation and recovery gates as T1; a walk-off only at a walking speed its landing range covers and never where
        walking found a physical edge before the end. The drops N1 adds only on an N1 excursion (self.n1_trip)."""
        drops = self.drop_edges if self.n1_trip else self.drop_edges_base
        if p in self.exit_drops:                                         # a dead-end group: its ways out (patrol only),
            drops = {**drops, p: list(drops.get(p, ())) + self.exit_drops[p]}   # besides drops inside the group
        if (not drops or self.cfg.validate_transitions or not self.cfg.recovery or not self.height_trusted
                or p not in drops or self.nav.has_unvisited(p)):
            return None
        if p not in self.rope_platforms and JM.escape(p, self._t1_edges(), self._homes(),
                                                      frozenset(self.jump_blocked)) is not None:
            return None                                          # T1 leads home from here
        ok = lambda e: self._ekey(e) not in self.jump_blocked and (e.kind == "drop" or (              # noqa: E731
            self.walk_speed_steady <= JM.OFF_SPEED and (e.start, e.direction) not in self.edges))
        exits = self.exit_drops.get(p, ())                               # (never held back by the coverage round)
        cand = [e for e in drops[p] if ok(e) and (e.to not in self.drop_seen or e in exits) and self._target(e.to)]
        if not cand:                                             # (patrol area: landings on its platforms only)
            if not any(ok(e) and e.to not in self.drop_seen and self._target(e.to)
                       for s in self.drop_seen for e in drops.get(s, ())):
                self.drop_seen = {p}                             # nothing unseen is reachable by a drop: a new round,
            return None                                          # and the rope round goes first (no drop this time)
        length = lambda q: sum(b - a for a, b in self.world.spans[q])                                    # noqa: E731
        e = min(cand, key=lambda e: (e.kind != "drop", -length(e.to), e.to))
        tx = e.x
        a, b = self._span(p, loc.x)
        if e.kind == "drop" and not a + 0.3 <= tx <= b - 0.3:
            return None
        return self._begin_drop(e, p, loc, now, tx)

    def _begin_drop(self, e, p, loc, now, tx, why=""):
        """start the drop leg e from p at tx (shared by T2 and monster goals)."""
        self.mode, self.jleg, self.jphase, self.jt, self.jx = "JUMP", e, "approach", None, tx
        self.jwin = None; self.flips, self.last_tap = 0, None
        self.jt0 = now + abs(loc.x - tx) / max(self.walk_speed, 3.0)  # the budget starts after the walk (as T1)
        self.jy0, self.jleft, self.walk = None, None, None
        how = "drop-through" if e.kind == "drop" else f"walk-off at the {e.direction} end"
        return Intent("JUMP", None, f"{why}drop leg: platform {p} -> {e.to} ({how}, {e.drop:.1f} px down, x {tx:.1f})", p)

    # --- F1 monster-directed patrol (sightings.py; PRODUCT_EFFECTIVENESS_PROPOSAL.md revision 3, 6.2) -------------
    def _goal_arrival(self, p):
        """F1: on the goal platform the route ends; the platform is farmed normally (no stepping-stone escape)."""
        if self.goal is not None and p == self.goal[0]:
            self.goal = None; self.jump_chain = False

    def _progress(self, now):
        """M5: the session's progress clock, position part - the session's start, and standing on a platform not stood
        on for SG.NEW_W s (the first one included; any confirmed platform: a position signal, never a claim that a
        transition succeeded). A transition between recently stood platforms is not progress (A11: repetitive
        traversal). The attack part is last_attack_t: the S7 mark, withdrawn by no_burst() when no burst went out
        (kills are not observable per tick) - see _last_progress."""
        p = self.platform
        if self._progress_t is None or (p is not None and now - self._stood.get(p, -1e9) > SG.NEW_W):
            self._progress_t = now
        if p is not None:
            self._stood[p] = now

    def _last_progress(self):
        return None if self._progress_t is None else max(self._progress_t, self.last_attack_t)

    def _n1_arrival(self, p):
        """N1: standing in n1_home again ends the excursion (the patrol keeps today's drop set from here)."""
        if self.n1_trip and p in self.n1_home:
            self.n1_trip = False

    def _goals_on(self):
        """product mode only: never in strict validation, without recovery or in movement-only sessions."""
        return (self.cfg.monster_goals and not self.cfg.validate_transitions and self.cfg.recovery
                and not self.cfg.movement_only)

    def _explore_on(self):
        """INV-80: exploration only where monster goals are on (its switch is OFF by default)."""
        return self.cfg.explore_unseen and self._goals_on()

    # --- Restricted Patrol Area (area.py; OFF: self.area None - every hook below answers as without it) -------------
    def _target(self, q):
        """q may be a patrol target (a goal, a T2 landing): with a patrol area only its platforms (OD-2, OD-5)."""
        return self.area is None or self.area.allowed(q)

    def _homes(self):
        """T1's escape targets: the platforms with an accessible rope leg - with a patrol area only its own (OD-7: a
        rope-less platform of the area with no such escape is farmed, never left)."""
        return self.rope_platforms if self.area is None else self.rope_platforms & self.area.allowed_set

    def _t1_edges(self):
        """the jump edges T1's escape search may use: all (OFF: a rope platform is always a target there, so it is never
        crossed); with a patrol area none FROM a rope platform, so a rope platform outside the area is never crossed
        on the way to one inside it (review F2: it would jump out of the area)."""
        if self.area is None:
            return self.jump_edges
        return {u: es for u, es in self.jump_edges.items() if u not in self.rope_platforms}

    def _in_area(self, p, x):
        """the walkable piece of platform p at map x is inside the patrol area (review M1: a piece the clip misses is
        outside, never the whole unclipped span). The GEOMETRY piece, as _span finds it, not _span itself: the physical
        edges found while walking can leave _span empty or inverted (left 24.5 > right 22.5 in recorded sessions), and
        a whole-map area then read the character as outside."""
        a, b = self.world.span_at(p, x) or self.world.spans[p][0]
        return self.area.inside(p, a, b)

    def _area_step(self, p, loc, obs, now, fine):
        """a FARM tick on confirmed platform p with a patrol area (OD-1..OD-4). Returns (intent or None, stray):
          inside (this walkable piece meets the area, _in_area): (None, None) - patrol and goals as always (on the
            area's targets); a return route has arrived;
          outside (OD-1): no farming and no new goal. The way back comes first, at once: a T1 chain crossing this
            rope-less platform goes on to its target (review F1); else the route of a goal in progress (its target is
            the area's: transit, OD-2), else the rope round's target (navigator aim), else the nearest platform of the
            area but not the one just left while another is reachable (no ping-pong) - over the goal transitions of
            sightings.edges (cool-downs and holds included) plus the dead-end exits, its first transition checked as
            for goals; the leg starts NOW (no idle wait, no fight). No route: (None, stray text) - _farm walks this
            platform without monsters, goals or patrol legs ("no known way back") and re-plans on the next tick. A
            pending jump attack lands first (the same walk). An INV-80 trip replaced by a return is not booked.
          OUTSIDE_MAX_S (PROVISIONAL) after the first outside tick without an inside one: the functional stop (_latch,
          the Step 1 class; the executor releases every key). Every safety stop runs before this and keeps priority."""
        if self._in_area(p, loc.x):
            self._outside_t, self._area_last, self.nav.aim = None, p, None
            if self.goal is not None and self.goal[2:] == ("return",):
                self.goal = None; self.jump_chain = False        # back inside: farmed normally (as a goal's arrival)
            return None, None
        if self._outside_t is None:
            self._outside_t = now
        out_s = now - self._outside_t
        if out_s >= AREA.OUTSIDE_MAX_S:
            return self._latch(f"outside the patrol area for {out_s:.0f} s without getting back (limit "
                               f"{AREA.OUTSIDE_MAX_S:.0f} s, PROVISIONAL) - functional stop, not a safety stop: "
                               f"platform {p}"), None
        if self._airborne():
            return None, "outside the patrol area - landing first"
        if self.goal is None and self.jump_chain and p not in self.rope_platforms:   # (review F1) a T1 chain crossing
            it = self._start_jump(p, loc, now)                   # this platform goes on to its target in the area
            if it is not None:
                return replace(it, reason=f"outside the patrol area - in transit: {it.reason}"), None
        fwd, _ = SG.edges(self, now, n1=self.n1_trip or p in self.n1_home)
        for s, es in self.exit_drops.items():                    # a dead-end group's ways out (patrol only today)
            fwd[s] = fwd[s] + [(e.to, "drop", e) for e in es if self._ekey(e) not in self.jump_blocked]
        aim = self.nav.aim if self.area.allowed(self.nav.aim) else None   # (review F1) the rope round's target
        prefer = self.goal[0] if self.goal is not None else aim
        res = self.area.plan_return(p, fwd, feasible=lambda kind, e: self._goal_feasible(kind, e, p, loc),
                                    prefer=prefer, avoid=self._area_last)
        if res is None:
            if self.goal is not None and self.goal[2:] == ("return",):
                self.goal = None
            return None, "outside the patrol area - no known way back"
        q = res["goal"]
        if self.goal is None or q != self.goal[0]:
            if self._trip is not None and self.goal == self._trip:
                self._trip = self._trip_hit = None               # (review M3) the area ended this INV-80 trip: no miss
            self.goal = (q, now, "return")                       # (a goal route whose target is unreachable ends)
        why = (f"outside the patrol area - {'in transit' if self.goal[2:] != ('return',) else 'returning'} to "
               f"platform {q} ({res['transitions']} transitions, {out_s:.0f} s outside) - ")
        nxt, kind, e = res["first"]
        if kind == "rope":
            rope, d = e
            r = self.world.links[rope]
            leg = Leg(rope, r["x"], d, p, nxt, self.nav.entry(rope, d))
            self.mode, self.leg, self.mode_t, self.attempts = "TRAVEL", leg, now, 0
            self._anchor_key, self._up_leg = None, None
            self.flips, self.last_tap = 0, None
            it = self._travel(obs, loc, now, fine)
            return replace(it, reason=why + it.reason), None
        if kind == "jump":
            tx, win = self._jump_plan(e, loc)
            return self._begin_jump(e, p, loc, now, tx, why, win), None
        return self._begin_drop(e, p, loc, now, self._drop_tx(e, loc), why), None

    def _airborne(self):
        """0.1.6 C3: a jump attack is pending (sent, its landing not yet verified): the character may be in the air."""
        return self.jattack is not None and self.jattack.pending is not None

    def _book_trip(self, now):
        """INV-80 R2: the exploration trip in force (self._trip) ended - the goal is no longer it, whatever ended it.
        Booked as seen when its platform was IN VIEW in a picture taken after the trip began, or when the trip ARRIVED
        on it by a VERIFIED transition (self._trip_hit, set in tick()). The goal ends on the tick after the arrival
        (_goal_arrival) and sightings come from FARM ticks only, so without that an arrival was booked as a miss. An
        unverified arrival is neither (review NIT-2): a miss unless in view. Never with the switch OFF (no trip)."""
        if self._trip is not None and self.goal != self._trip:
            q, t0 = self._trip[:2]
            self.sightings.explored(q, now, self.sightings.last_seen.get(q, -1e9) > t0 or self._trip_hit == (q, t0))
            self._trip = self._trip_hit = None

    def _sight(self, raw, obs, loc, now):
        """F1 sightings of this FARM tick: remember where the bot stood, and place the monsters of a NEW usable picture
        with the bot's position at that picture's capture time (never the current one: up to ~4 px apart at Haste).
        INV-80: the platforms in view in that picture (sightings.in_view; its size: this frame's - R-B8 analyses whole
        frames of the same client window; an unknown size (0, 0) marks nothing)."""
        p, sc = self.platform, self.farm_cfg.screen_px_per_minimap_px
        if obs.player is None or loc.x is None:
            return
        self._hist.append((now, p, loc.x, self.world.surface_y(p, loc.x), obs.player.x, obs.player.feet_y,
                           self._airborne()))
        if raw is None or raw.frame_id == self._sight_fid or not usable(raw, now, self.cfg.max_monster_age_s):
            return
        self._sight_fid = raw.frame_id
        h = min(self._hist, key=lambda e: abs(e[0] - raw.picture_t))
        if abs(h[0] - raw.picture_t) > 0.25:
            return                                                    # no position known at that moment
        hp, hx, hy, px, py = h[1:6]
        if (self._explore_on() and all(obs.frame_size) and abs(h[0] - raw.picture_t) <= SG.VIEW_PAIR_S
                and not (len(h) > 6 and h[6]) and not self._airborne()):
            # review MINOR-2: hy is the FLOOR under the character but py its sprite's feet - equal only when it stands
            # on the floor. So no view while a jump attack is pending (now, or at the paired tick), and only with a
            # picture paired within VIEW_PAIR_S (the monster placement below keeps its 0.25 s)
            self.sightings.saw(SG.in_view(self.world, hx, hy, px, py, *obs.frame_size, sc), raw.picture_t)
        tol = self.cfg.level_tol_px / sc
        for m in raw.monsters:
            gx, gy = hx + (m.x - px) / sc, hy + (m.feet_y - py) / sc
            q = SG.place(self.world, gx, gy, tol)
            if q is not None:
                self.sightings.add(q, raw.picture_t, raw.frame_id, gx)

    def _goal_feasible(self, kind, e, p, loc):
        """the first transition of a goal can start NOW - the same checks its own starter applies."""
        if kind == "rope":
            return True
        if not self.height_trusted:
            return False
        return (self._jump_tx(e, loc) if kind == "jump" else self._drop_tx(e, loc)) is not None

    def _jump_tx(self, e, loc):
        plan = self._jump_plan(e, loc)
        return None if plan is None else plan[0]

    def _jump_plan(self, e, loc):
        """(take-off x, J1 standing interval or None) of the jump e from where the bot stands now, or None."""
        plan = (e.x, None) if e.kind == "stand" else self._side_plan(e)
        if plan is None:
            return None
        a, b = self._span(e.start, loc.x)
        return plan if a + 0.3 <= plan[0] <= b - 0.3 else None

    def _drop_tx(self, e, loc):
        if e.kind == "off":
            ok = self.walk_speed_steady <= JM.OFF_SPEED and (e.start, e.direction) not in self.edges
            return e.x if ok else None
        a, b = self._span(e.start, loc.x)
        return e.x if a + 0.3 <= e.x <= b - 0.3 else None

    def _goal_step(self, p, loc, obs, now, fine):
        """F1: on an idle tick (no target on this platform), go toward a platform with recent sightings - or continue a
        goal route already started. M5: with no monster goal plannable after SG.STALL_S without session progress, a
        PROGRESS goal (self.goal[2] 'progress'): a platform not stood on for SG.NEW_W s, over the same transitions,
        way-back guard, feasibility check and trips rule. None: today's behaviour runs unchanged.
        INV-80 (explore_unseen): before monster goals, at most once per SG.EXPLORE_GAP_S (start to start: the next trip
        may follow a long one at once), an EXPLORATION goal (self.goal[2] 'explore'): the platform out of view longest
        (>= SG.UNSEEN_S; tie: fewer transitions), over the same transitions and guards. A fight on the way PAUSES it
        (R1): the platform is farmed normally (no patrol leg meanwhile, _farm) and the trip resumes once it is idle for
        SG.LEAVE_AFTER_S - at once on a jump chain's rope-less stepping stone. It ends once that platform was in view
        (its purpose), when no route is plannable, after SG.EXPLORE_TRIP_MAX_S, or as every goal ends; _book_trip
        records how (R2: two trips that did not see a platform suppress it for exploration). The progress goal then
        picks the platform out of view longest (tie: fewer transitions); it keeps M5's rule - a fight ends it."""
        en_route = self.goal is not None
        if not en_route and now - self._idle_since[1] < SG.LEAVE_AFTER_S:
            return None
        progress = en_route and self.goal[2:] == ("progress",)
        explore = en_route and self.goal[2:] == ("explore",)
        if progress and self.last_attack_t > self.goal[1]:     # M5: fought since the route began - farm here
            self.goal = None; self.jump_chain = False            # normally (as on arrival: no stepping-stone escape)
            return None
        if explore and (self.sightings.last_seen.get(self.goal[0], -1e9) > self.goal[1]
                        or now - self.goal[1] >= SG.EXPLORE_TRIP_MAX_S):
            self.goal = None                                     # INV-80: in view now - the normal choice resumes; or
            return None                                          # the trip took too long (R1)
        if (explore and self.last_attack_t > self._trip_go_t and now - self._idle_since[1] < SG.LEAVE_AFTER_S
                and not (self.jump_chain and p not in self.rope_platforms)):
            return None                                          # INV-80 R1: a fight here PAUSES the trip until this
            #   platform is idle again (as before any goal); _farm starts no patrol leg meanwhile (review MAJOR-1). Not
            #   on a rope-less stepping stone of a jump chain: the trip resumes at once there, as any goal route does
        last = self._last_progress()
        seen = {q: n for q, n in self.sightings.live(now).items() if q != p and self._target(q)}   # (OD-5: the area's)
        if progress or explore:
            live = {self.goal[0]: 0}                             # a progress / exploration route needs no sightings
        elif en_route:                                           # the route in progress: not cut by the trips rule
            live = {q: n for q, n in seen.items() if q == self.goal[0]}
            if not live:
                self.goal = None                                     # its sightings expired: today's behaviour
                return None
        else:
            live = {q: n for q, n in seen.items() if not self.sightings.suppressed(q, now)}
        unseen = {} if en_route or not self._explore_on() or now - self._explore_t < SG.EXPLORE_GAP_S else {
            q: s for q, s in self.sightings.unseen([q for q in self.world.spans if q != p and self._target(q)],
                                                   now).items()
            if s >= SG.UNSEEN_S and not self.sightings.suppressed(q, now)
            and not self.sightings.explore_off(q, now)}                          # INV-80: exploration candidates
        stalled = not en_route and last is not None and now - last >= SG.STALL_S
        if not live and not stalled and not unseen:
            return None
        fwd, back = SG.edges(self, now, n1=self.n1_trip or p in self.n1_home)   # (reads `now` itself: the navigator's
        #  clock is untouched; N1's drops only where the patrol will take them)
        feasible = lambda kind, e: self._goal_feasible(kind, e, p, loc)                                # noqa: E731
        res = SG.plan(p, unseen, fwd, back, feasible=feasible) if unseen else None
        explore = explore or res is not None
        if res is None:
            res = SG.plan(p, live, fwd, back, feasible=feasible) if live else None
        if res is None and stalled:                              # M5: nothing to fight within reach - move on
            progress = True
            new = [q for q in self.world.spans if q != p and now - self._stood.get(q, -1e9) > SG.NEW_W
                   and not self.sightings.suppressed(q, now) and self._target(q)]
            age = self.sightings.unseen(new, now) if self._explore_on() else {}   # INV-80: out of view longest
            res = SG.plan(p, {q: age.get(q, 0) for q in new}, fwd, back, feasible=feasible)
        if res is None:
            self.goal = None
            return None
        q, n = res["goal"], res["monsters"]
        if not en_route:
            self.sightings.trip(q, now)
            self._book_trip(now)                                 # (an earlier trip still in force: booked first)
            self.goal = (q, now, "explore" if explore else "progress") if explore or progress else (q, now)
            self._trip = self.goal if explore else self._trip    # review NIT-1: booked even if it ends this tick
            self._explore_t = now if explore else self._explore_t   # EXPLORE_GAP_S runs START TO START (MINOR-3)
            if self._explore_on():                               # review MINOR-1: OFF writes no note (rows = base)
                self.goal_note = (now, {"kind": "explore" if explore else "progress" if progress else "monster",
                                        "to": q, "top": [[g, round(m), t] for g, m, t in res["top"]],
                                        "since_progress": None if last is None else round(now - last)})
        nxt, kind, e = res["first"]
        self._trip_go_t = now if explore else self._trip_go_t   # INV-80 R1: fights before this leg do not pause it
        out = self.sightings.unseen([q], now).get(q, 0.0) if explore else 0.0
        why = (f"explore goal: platform {q} (out of view {out:.0f} s, {res['transitions']} transitions) - " if explore
               else f"progress goal: platform {q} (no progress for {now - last:.0f} s, "
               f"{res['transitions']} transitions) - " if progress else
               f"monster goal: platform {q} ({n} seen, {res['transitions']} transitions) - ")
        if kind == "rope":
            rope, d = e
            r = self.world.links[rope]
            leg = Leg(rope, r["x"], d, p, nxt, self.nav.entry(rope, d))
            self.mode, self.leg, self.mode_t, self.attempts = "TRAVEL", leg, now, 0
            self._anchor_key, self._up_leg = None, None
            self.flips, self.last_tap = 0, None
            it = self._travel(obs, loc, now, fine)
            return replace(it, reason=why + it.reason)
        if kind == "jump":
            tx, win = self._jump_plan(e, loc)
            return self._begin_jump(e, p, loc, now, tx, why, win)
        return self._begin_drop(e, p, loc, now, self._drop_tx(e, loc), why)

    @staticmethod
    def _ekey(e):
        """failure / avoidance key of a jump leg: T1 jumps per (start, to) as before; T2 drops per (start, to, kind) -
        a down-jump the game ignores must not also block the walk-off between the same platforms."""
        return (e.start, e.to) if e.kind in ("stand", "side") else (e.start, e.to, e.kind)

    @staticmethod
    def _what(e):
        return "drop" if e.kind in ("drop", "off") else "jump"

    def _air(self, e):
        """expected airtime of a jump leg: a jump's 2 x apex, a drop's free fall over its height."""
        return JM.fall_s(e.drop, self.jump_px) if e.kind in ("drop", "off") else 2 * JM.APEX_S

    def _jump(self, obs, loc, stable, now):
        """the jump leg in progress: walk to the take-off point (a side jump: from a short run-up behind it), jump,
        hold the direction through the air (side jump), then wait for a SETTLED landing (_jump_landed decides)."""
        e, ph, air = self.jleg, self.jphase, self._air(self.jleg)
        if now - self.jt0 > self.cfg.jump_leg_s:                     # (budget starts after the walk) one failed attempt
            return self._jump_attempt_failed(f"jump leg {e.start} -> {e.to} did not finish within "
                                             f"{self.cfg.jump_leg_s:.0f} s", now, retry=False)
        if e.kind == "off" and ph == "approach":                    # T2 walk-off: walk until the fall SHOWS
            if loc.status == "PLATFORM" and loc.platform == e.start:
                self.jleft = now                                     # still on the start platform (take-off time)
                if self.jy0 is None and loc.y is not None:
                    self.jy0 = loc.y                                 # map-space height on the start platform
            if self.jy0 is not None and loc.y is not None and loc.y >= self.jy0 + 1.0:
                self.jphase, self.jt = "fly", now                    # falling: release (the drift range covers it)
                return Intent("JUMP", None, f"walk-off {e.start} -> {e.to}: falling", self.platform)
            if loc.x is None:                                        # no position this frame: keep the walk (bounded
                return Intent("JUMP", e.direction, "walk-off leg: position missing - walking on", self.platform)
            if self._walked(e.direction, loc.x, now) >= self.cfg.edge_stuck_s:   # by the leg budget and the backstop)
                if loc.status == "PLATFORM" and loc.platform == e.start:
                    self.edges[(e.start, e.direction)] = loc.x       # a physical edge before the end: no walk-off here
                return self._jump_attempt_failed(f"walk-off {e.start} -> {e.to}: walking {e.direction} does not "
                                                 f"move", now, retry=False)
            return Intent("JUMP", e.direction, f"walk-off leg: walking off the {e.direction} end of platform {e.start} "
                          f"(x {e.x:.1f})", self.platform)
        if ph in ("approach", "run"):
            if loc.status != "PLATFORM" or loc.platform != e.start:
                return Intent("JUMP", None, "jump leg: waiting for a confirmed position on the start platform",
                              self.platform)
            tx = self.jx
            win = self.jwin if e.kind == "side" else None                         # J1: a standing side jump
            if e.kind in ("stand", "drop") or win is not None:                    # T2 drop-through: the same approach
                lo, hi = (e.lo, e.hi) if win is None else win
                m = min(1.0, max(0.0, (hi - lo) / 2 - 0.5))          # >= 1 px inside: coarse x bias, glide
                if win is not None:                                  # J1: the interval already holds over the speed
                    m = 0.0                                          # band (a 1 px inner interval never settled at Haste)
                # v016 N-d: the rope entries' positioning (_step: taps only from rest, direction changes bounded) and a
                # window never narrower than one step - the marker's whole pixel or a tap's reach from rest - where the
                # interval allows (0.1.5 session 20261211-140831, drop 9 -> 0: a tap on every tick around a 1 px
                # window oscillated 39.5 <-> 43.5 for 12 s until the leg budget ran out)
                step = max(1.0, max(self.walk_speed, self.walk_speed_steady) * TAP_REACH_S)
                m = min(m, max(0.0, (hi - lo - step) / 2))
                settled = self.flips >= 2 and abs(loc.x - tx) <= step   # as _line_up: taps back and forth around the
                if not (lo + m <= loc.x <= hi - m or settled):           # take-off = the closest reachable spot
                    near = abs(loc.x - tx) <= self.cfg.tap_px + (                # J1: taps well before a side interval
                        self.walk_speed_steady * JM.STOP_S if win is not None else 0.0)   # (lag + glide, review)
                    side = "left" if loc.x > tx else "right"
                    return self._step(("tap_" if near else "") + side, side, now, loc,
                                      f"jump leg: to the take-off interval {lo + m:.1f}..{hi - m:.1f}", "JUMP", None,
                                      lambda k: self._jump_attempt_failed(
                                          f"jump leg {e.start} -> {e.to}: " + (
                                              f"cannot line up at the take-off ({self.flips} direction changes)"
                                              if k == "flips" else f"walking {side} does not move"), now, retry=False))
                if not self._at_rest(now):                           # from rest, as a rope entry's press
                    return Intent("JUMP", None, "jump leg: standing still at the take-off point", self.platform)
                self.jphase, self.jt = "fly", now
                if e.kind == "drop":                                              # 'down' held + one jump pulse
                    return Intent("JUMP", "down+jump", f"drop: drop-through {e.start} -> {e.to}", self.platform)
                if win is not None:                                               # direction + jump from a standstill
                    return Intent("JUMP", f"{e.direction}+jump",
                                  f"jump: standing side jump {e.start} -> {e.to} at x {loc.x:.1f}", self.platform)
                return Intent("JUMP", "jump", f"jump: standing jump {e.start} -> {e.to}", self.platform)
            s = 1 if e.direction == "right" else -1
            a, b = self._span(e.start, loc.x)
            rx = min(max(tx - s * self.cfg.jump_runup_px, a + 0.3), b - 0.3)     # run-up start, on the platform
            if ph == "approach":                       # any spot behind the take-off point within the run-up will do
                behind = -(loc.x - tx) * s
                if not 0.5 <= behind <= self.cfg.jump_runup_px + 1.5:
                    return Intent("JUMP", "left" if loc.x > rx else "right",
                                  f"jump leg: to the run-up start x {rx:.1f}", self.platform)
                self.jphase, self.jrun = "run", loc.x                            # the run starts HERE, this frame
                return Intent("JUMP", e.direction, f"jump leg: run-up toward x {tx:.1f}", self.platform)
            # diagnostic only (J1b, rejected live: the frame age at the press was 27-32 ms): logged, not used
            age = max(now - obs.t, 0.0) if obs is not None else 0.0
            if (loc.x - tx) * s > 1.0:                                           # past the window: run up again
                self.jphase = "approach"
                return Intent("JUMP", None, f"jump leg: past the take-off point x {tx:.1f} - running up again",
                              self.platform)
            # fire only once the run is UNDER WAY toward the take-off (>= 0.5 px moved in the jump direction since it
            # began): a frame read while still walking back to the run-up start could fire a reversed, early jump
            # (model, 10.3 px/s + 1 px bias: 13 -> 14 started 2 px early and fell short)
            if ((loc.x - tx) * s >= -self.walk_speed_steady * 0.1 and self.jrun is not None
                    and (loc.x - self.jrun) * s >= 0.5):                         # one frame of latency
                self.jphase, self.jt = "fly", now
                return Intent("JUMP", f"{e.direction}+jump", f"jump: side jump {e.start} -> {e.to} at x {loc.x:.1f} "
                              f"(frame {age * 1000:.0f} ms old)", self.platform)
            return Intent("JUMP", e.direction, f"jump leg: run-up toward x {tx:.1f}", self.platform)
        if ph == "fly" and now - self.jt < air + 0.05:
            return Intent("JUMP", e.direction if e.kind == "side" else None, "jump: in the air", self.platform)
        self.jphase = "land"
        if (stable == e.start and now - self.jt >= air + 0.3 and self._marker_still()
                and loc.status == "PLATFORM" and loc.platform == e.start):
            return self._jump_attempt_failed(f"{self._what(e)} {e.start} -> {e.to}: landed back on platform {e.start}",
                                             now)
        if now - self.jt > air + 2.0:                                            # unexplained: leave JUMP mode now
            return self._jump_attempt_failed(f"{self._what(e)} {e.start} -> {e.to}: no settled landing", now,
                                             retry=False)
        return Intent("JUMP", None, "jump: landing", self.platform)

    def _jump_landed(self, stable, loc, obs, now):
        """S4 during a jump leg: VERIFIED only on the target platform, after the airtime, with the character still and
        the target the ONLY floor at the established height there (mid-air readings never count, Step 0 saw two)."""
        e = self.jleg
        if self.jt is None and e.kind == "off" and self.jleft is not None:
            self.jt = self.jleft                             # a short walk-off landed before its fall showed
        if stable == e.to and self.jt is not None:
            if now - self.jt < self._air(e) + 0.15 or not self._marker_still():   # airtime + input latency
                return Intent("JUMP", None, f"jump: on platform {stable}? confirming the landing", self.platform)
            h = self.loc.height(); gy = obs.marker[1] - loc.offset[1]
            on = {q for d, q in self.loc.floors_below(loc.x, gy) if h is not None and abs(d - h) <= BAND}
            if on == {e.to}:
                frm, self.platform = self.platform, stable
                self.mode, self.jleg, self.jphase = "FARM", None, None; self.jump_fail.pop(self._ekey(e), None)   # M4.1
                self.jump_chain = stable not in self.rope_platforms and e.kind in ("stand", "side")   # a drop target
                self.planner.reset(); self.nav.arrive(stable)                                   # is patrolled (T2)
                return Intent("WAIT", None, f"{'drop' if e.kind in ('drop', 'off') else 'jump'} done: platform {frm} "
                              f"-> {stable}", stable,
                              accepted_level_change=(frm, stable), verified=True)
        tail = self._missed(e, now)[1] if stable != e.to else ""    # during the leg any other landing is a FAILED attempt
        self.mode, self.jleg, self.jphase = "FARM", None, None      # (review: a missed side jump fell ... jumped forever)
        return self._displaced(stable, f"{self._what(e)} leg: landed on platform {stable}, not verified as platform "
                                       f"{e.to}{tail}")

    def _missed(self, e, now):
        """a miss on jump edge e; from jump_tries misses since its last verified jump the edge is HELD BACK by _hold, never
        removed (M4.1: V2 FSoE, a session-long block stranded the bot on the ground). Returns (misses, the log's note)."""
        k = self._ekey(e); n = self.jump_fail[k] = self.jump_fail.get(k, 0) + 1
        if n < self.cfg.jump_tries:
            return n, ""
        hold = self._hold(n - self.cfg.jump_tries + 1, k); self.jump_blocked.add(k); self.jump_until[k] = now + hold
        return n, f" (edge held back for {hold:.0f} s)"

    def _hold(self, n, key=None):
        """s a failed route (rope or jump edge) is held back after its n-th failure since its last verified traversal;
        a sole link between platform groups (v016 N-c) always the plain cooldown, never the doubling."""
        if self.cfg.validate_transitions or key in self.sole_links:
            return self.cfg.rope_cooldown_s
        return self.cfg.rope_cooldown_s * min(2 ** (n - 1), ROPE_COOLDOWN_MAX_X)

    def _jump_attempt_failed(self, why, now, retry=True):
        n, tail = self._missed(self.jleg, now)
        if n >= self.cfg.jump_tries or not retry:
            if n < self.cfg.jump_tries:                     # leave JUMP mode, the edge may be tried again later
                self.mode, self.jleg, self.jphase, self.walk = "FARM", None, None, None
                return Intent("WAIT", None, f"{why} - attempt {n} of {self.cfg.jump_tries}, jump leg ended",
                              self.platform, recovered="abandoned")
            return self._jump_failed(why + tail, now)
        self.jphase, self.jt, self.jt0 = "approach", None, now; self.flips, self.last_tap, self.walk = 0, None, None
        return Intent("JUMP", None, f"{why} - attempt {n} of {self.cfg.jump_tries}, trying again", self.platform)

    def _jump_failed(self, why, now):
        """an ordinary failed operation (D70): the edge is held back (_missed), patrol continues."""
        self.mode, self.jleg, self.jphase, self.walk = "FARM", None, None, None
        self.nav.reached = set(); self.jump_chain = False
        return Intent("WAIT", None, f"{why} - jump leg abandoned", self.platform, recovered="abandoned")

    def _edge_choice(self, loc, now):
        """D68 bounded recovery (M3-G run 2, The Forest South of Ellinia): scanning to the far end of a platform, the
        character stood where the coarse position falls just beyond the platform's stored end ('between surfaces');
        the pause then froze it (no keys -> no new evidence). Only a TEMPORARY platform ambiguity qualifies: the
        registration is confirmed or carried (a lost registration reads 'registration not confirmed' and still pauses),
        the map-space position is still in both axes (not a jump, fall or knock-back), the position lies beyond the
        stored end of the platform the character was last read on (not a gap inside it), patrol mode, and that last
        reading is at most CARRY_S old (never stale information). The end is recorded as a physical edge at that last
        position - the existing edge mechanism, so the scan does not walk there again - and the character steps back.
        M2.1: a CHOICE of the recovery episode's first rung (strict validation issues it directly, as before; _recover).
        Keeps no state: returns (key back, why, edge record ((platform, side), x)) or None."""
        lp = self._last_plat
        if (self.mode != "FARM" or lp is None or lp[0] != self.platform or loc.status != "UNCERTAIN"
                or not loc.reason.startswith("between surfaces") or loc.x is None or not self._still
                or now - lp[2] > CARRY_S):
            return None
        a, b = self.world.span_at(self.platform, lp[1]) or self.world.spans[self.platform][0]
        if a <= loc.x <= b:
            return None
        side = "left" if loc.x < a else "right"
        why = (f"position unexplained just beyond the {side} end of platform {self.platform} (standing still): edge "
               f"recorded at {lp[1]:.1f}, stepping back")
        return ("right" if side == "left" else "left"), why, ((self.platform, side), lp[1])

    def _marker_still(self):
        """the raw minimap marker has not moved in EITHER axis over the last confirm_frames frames: not walking, jumping,
        falling or being knocked back (a jump-grab can keep the height while x moves: O3 run A, 17.4-17.7 s)."""
        n = self.cfg.confirm_frames
        xs, ys = self.mxs[-n:], self.ys[-n:]
        return len(xs) >= n and len(ys) >= n and max(xs) - min(xs) < 0.25 and max(ys) - min(ys) < 0.25

    def _step_choice(self, obs, offset, loc, now):
        """D68/D70 unified recovery: a navigation pause must not become permanent (M3-G run 4: 'registration not
        confirmed' while standing still froze the session for good; on a known rope outside a climb the bot paused
        until the watchdog). ONE bounded step back the way the bot came per episode, after step_after_s of pause on
        consecutive fresh frames with the marker still:
          - on a KNOWN rope (the localizer's own ROPE reading of a verified link) within CARRY_S of an abandoned climb,
            never while _upright (I3, M2.3c): the reverse of that climb (back where it came from), its climb limit;
          - otherwise only if this platform was GENUINELY confirmed (registration confirmed, not carried) at most
            CARRY_S ago, the minimap marker is still on that floor (marker y within one pixel) and the bot itself walked
            within CARRY_S: the reverse of that walk for at most step_s, and the spot that failed becomes the scan's
            turn point there (the existing edge mechanism; partial coverage is acceptable). In travel the leg is
            abandoned (_start_rung: the existing mechanism, cooldown).
        Never moves on: a low-confidence map match alone, stale or missing observations (the executor does not tick
        then), a missing marker or registration offset, an unknown rope or direction, strict validation, start-up.
        Never a success: no level change is accepted from a step; a level change after it is 'displaced'.
        M2.1: a CHOICE of the recovery episode's first rung - the rung runs through Response and ends as soon as a
        platform reads again, the marker stops moving (climb_no_move_s) or its limit expires (_recover_continue).
        Keeps no state: returns ('step', kind 'walk' | 'climb', key, limit, rope, why, edge record or None) or None."""
        mk = obs.marker if obs is not None else None
        if (self.platform is None or self._pause_t is None or now - self._pause_t < self.cfg.step_after_s
                or mk is None or offset is None or not self._marker_still()):
            return None
        if loc.status == "ROPE":
            ab = self.abandoned
            if (not loc.verified_link or ab is None or self.abandoned_t is None
                    or now - self.abandoned_t > CARRY_S or self._upright()):
                return None                    # unknown rope or direction, or standing: never a blind climb
            act = "down" if ab.direction == "up" else "up"
            return ("step", "climb", act, self._climb_limit(self.world.links[loc.rope]), loc.rope,
                    f"on rope {loc.rope} after the abandoned climb on rope {ab.rope}: climbing back {act}", None)
        s, w = self._sure, self._last_walk
        if (loc.status != "UNCERTAIN" or s is None or s[0] != self.platform or now - s[3] > CARRY_S
                or abs(mk[1] - s[2]) > 1.0 or w is None or now - w[1] > CARRY_S):
            return None                                            # not reliably established: stay paused
        act = "right" if w[0] == "left" else "left"
        a, b = self._span(self.platform, s[1])
        why = (f"position not established ({loc.reason}); last confirmed on platform {self.platform} at "
               f"{s[1]:.1f} {now - s[3]:.1f} s ago: stepping back {act}")
        return "step", "walk", act, self.cfg.step_s, None, why, ((self.platform, w[0]), s[1]) if a < s[1] < b else None
        #                                                          (the scan turns at the last confirmed spot)

    def _calibratable(self, gx, gy):
        """the start-up WALK TARGET: the nearest floor below lies within the a-priori range H_MIN..H_MAX and no rope
        reaches this height within ROPE_X. L2: deliberately the broad range, not the calibration band - with the band, a
        character hanging 7-9 px above a floor found no walk target and stayed paused (66 recorded rope starts)."""
        b = self.loc.floor_below(gx, gy)
        return b is not None and H_MIN <= b[0] <= H_MAX and not self.loc.near_rope(gx, gy)

    # --- Step 1 (poc_readiness/ARCHITECTURE_REVIEW_2026-12-03.md): no silent pause on valid sensing -----------------
    # (valid sensing: the tick's policy.Snapshot, M3.1 - one definition, policy.finalize)
    def _probe_side(self, gx, gy):
        """(side, why) of the first walk of a probe cycle: toward the nearest spot (<= 6 px) where the geometry explains
        the marker - a floor at the established marker height (the localizer's own platform test), or before the height
        is established the start-up calibration rule; failing that back the way the bot came, or toward the last
        platform's middle."""
        h = self.loc.height()

        def explained(x):
            if h is None:
                return self._calibratable(x, gy)
            return any(d <= BAND for d in self.loc.floors_at_height(x, gy, h).values())
        for k in range(1, 13):
            d = 0.5 * k
            lft, rgt = explained(gx - d), explained(gx + d)
            if lft != rgt:
                return ("left" if lft else "right"), f"toward a spot the geometry explains ({d:.1f} px)"
            if lft:
                break                                                # both sides: no preference from the geometry
        if self._last_walk is not None:
            return ("right" if self._last_walk[0] == "left" else "left"), "back the way the bot came"
        if self._last_plat is not None:
            a, b = self._span(self._last_plat[0], self._last_plat[1])
            return ("right" if gx < (a + b) / 2 else "left"), f"toward the middle of platform {self._last_plat[0]}"
        return "right", "no hint from the geometry"

    def _probe_still(self):
        """not moving on its own: the raw marker stayed within one pixel in both axes over the last 5 frames (review: a
        one-pixel flicker must not keep the probe - and so its bound - from ever starting; the watchdog counts any
        0.5 px change as progress). Walking, falling and knock-backs move further than that in 5 frames."""
        xs, ys = self.mxs[-5:], self.ys[-5:]
        return len(xs) >= 5 and len(ys) >= 5 and max(xs) - min(xs) <= 1.0 and max(ys) - min(ys) <= 1.0

    # --- M1 (ARCHITECTURE_DECISION_2026-12-04.md section 8): ONE recovery episode, one ladder, one budget ------------
    def _upright(self):
        """I3 ('down' rungs, climb back): ('stand', None), or ('stand', platform) / _walk_proof after _cause_t."""
        c, t = self._cause_t, self._stand_t if self.stance == ("stand", self.platform) else None
        return self.stance == ("stand", None) or any(e is not None and (c is None or c < e) for e in (t, self._walked_t))

    def _valid_tick(self):
        """a tick a Response may judge (M1 contract 1.5): the tick's snapshot - valid sensing, a RECOGNIZED character."""
        return self.snap.sensing is True and self.snap.identity == P.RECOGNIZED

    def _interrupt_rung(self, now):
        """a rung in progress lost its evidence (gap, LOCATED tick, another intent): released now, result 'unknown'."""
        ep = self.episode
        if ep is not None and ep.resp is not None and ep.resp.phase != "done" and not ep.resp.located:   # (M2.2: a
            ep.resp.invalidate(now if now is not None else ep.resp.t0)   # LOCATED rung ends by its rules or the reassessment)

    def _check_stand(self, obs, offset):
        """('stand', None) - standing, surface not yet known (an ESTIMATE, never verified): cleared by any map-position
        change >= MOVED_PX while no rung runs (knock-back, flicker). Checked BEFORE the localizer may sample at a rope."""
        if self.stance != ("stand", None) or (self.episode is not None and self.episode.resp is not None):
            return
        mk = obs.marker if obs is not None else None
        if mk is None or offset is None or self._stand_ref is None:
            self.stance = None
        elif abs(mk[0] - offset[0] - self._stand_ref[0]) + abs(mk[1] - offset[1] - self._stand_ref[1]) >= MOVED_PX:
            self.stance = None

    def _startup_side(self, gx, gy, standing):
        """(side, distance) of the nearest spot <= 6 px where a sample is possible (_calibratable; while standing a
        calibration floor only - rope zones no longer block its sample); on a tie away from the nearest rope; or None."""
        def ok(x):
            return self.loc.calibration_floor(x, gy) is not None if standing else self._calibratable(x, gy)
        for k in range(1, 13):
            d = 0.5 * k
            lft, rgt = ok(gx - d), ok(gx + d)
            if lft and rgt:
                rope = min(self.loc.g["ropes"], key=lambda q: abs(q["x"] - gx), default=None)
                return ("right" if rope is None or gx >= rope["x"] else "left"), d
            if lft or rgt:
                return ("left" if lft else "right"), d
        return None

    def _recover(self, obs, offset, loc, now):
        """ONE recovery episode for a navigation pause, the ONLY owner of its keys (start-up + the Step 1 probe; contract:
        C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/M1_STARTUP_READINESS_REPORT.md section 1; M2.1: the edge rule and the step
        back choose its FIRST rung - poc_readiness/M2_RECOVERY_OWNER.md). Opens at once with the edge rule's walk back
        (_edge_choice), after step_after_s of pause with the step back (_step_choice: also on 'registration not
        confirmed', anchored on a genuine reading), else after startup_wait_s (start-up) or probe_after_s (pause) of
        pause, the marker still (or within 1 px: a flicker must not keep the bound from starting); never in strict
        validation (there only the edge rule's own step, as before) or without recovery, on invalid sensing, LOCATED,
        nor at start-up on a merely carried registration. ONE budget: a step back or edge walk is walk A of cycle 1, a
        climb back closes cycle 1; nothing opens a second episode before it closes. At start-up the calibration owns
        the decision while it makes progress: no rung starts - at the opening or later - within startup_wait_s of its
        last sample (sample_t) or where its rule samples with the current stance (Localizer.samples_here).
        Rungs, each after the previous Response is done: walk A toward an explainable spot; walk B the other way after A
        answered 'none'; 'down' after A and B answered 'none' at the same spot, never upright (_upright), before a
        platform only on that verified rope and once per episode (R-walk). No floor below the marker is NOT evidence of
        hanging (a standing marker shows none at a platform end): every 'down' needs the walks' behavioural evidence.
        'down' before a platform also needs the registration confirmed and the marker strictly still; it is held only
        while the position moves down, and a response proves a response, not hanging. Never 'up' (but the step back's
        climb back after an abandoned 'down') or a jump. 'moved' / 'fell' close the cycle; a walk's 'unknown' repeats
        once. probe_cycles cycles, then the FUNCTIONAL stop. Never a transition."""
        if self.cfg.validate_transitions or not self.cfg.recovery:   # no episode: the edge rule's step as before
            e = self._edge_choice(loc, now)
            if e is None:
                return None
            self.edges[e[2][0]] = e[2][1]; self.walk = None
            return Intent("SEARCH", e[0], e[1], self.platform, recovered="edge")
        if self.snap.identity == P.LOCATED:
            return None
        ep = self.episode
        if ep is not None and ep.resp is not None:
            if ep.resp.phase != "done":
                return self._recover_continue(obs, offset, loc, now)   # the rung in progress goes first
            self._judge_rung(ep)
        if ep is None:                                  # M2.1: the edge rule (at once) or the step back (step_after_s)
            e = self._edge_choice(loc, now)             # chooses the first rung where it applies
            ch = ("edge", "walk", e[0], self.cfg.step_s, None, e[1], e[2]) if e else self._step_choice(obs, offset,
                                                                                                       loc, now)
            if ch is not None:
                cause, kind, key, limit, rope, why, edge = ch
                if edge is not None:
                    self.edges[edge[0]] = edge[1]
                ep = self.episode = Episode(now, side_a=key if kind == "walk" else None, id=self._ep_n + 1)
                it = self._start_rung(ep, cause, kind, rope, None, limit, obs.marker[0] - loc.offset[0],
                                      obs.marker[1] - loc.offset[1], now, why, key=key)
                ep.resp.valid = self._valid_tick()   # K1 (review F2): opened on an invalid tick -> only 'unknown'
                return it                            # (its position mixes two offsets)
        if not self.snap.sensing or loc.status == "PLATFORM":
            return None
        first, startup = self.platform is None, self.platform is None and self.loc.height() is None
        confirmed, still = offset[2] >= FLOOR_OK, self._marker_still()
        if (startup and not confirmed) or not ((startup and still) or self._probe_still()):
            return None                    # start-up: a CONFIRMED registration (base parity); moving on its own: wait
        gx, gy = obs.marker[0] - loc.offset[0], obs.marker[1] - loc.offset[1]
        standing = self.stance == ("stand", None)   # walk evidence; Step 2's ('stand', p) survives a grab (probe test)
        st = self.loc.sample_t
        if startup and ((st is not None and now - st < self.cfg.startup_wait_s)
                        or self.loc.samples_here(gx, gy, standing)):
            return None    # the calibration decides while it samples, or samples here from the next tick: no rung
        if ep is None:
            if self._pause_t is None or now - self._pause_t < (self.cfg.startup_wait_s if startup
                                                               else self.cfg.probe_after_s):
                return None
            ep = self.episode = Episode(now, id=self._ep_n + 1)
        rope = loc.rope if loc.status == "ROPE" and loc.verified_link and loc.rope in self.world.links else None
        if ep.rung == "down":
            na = ep.none_at
            same = na is not None and abs(gx - na[0]) < MOVED_PX and abs(gy - na[1]) < MOVED_PX
            if self._upright() or not same or (first and (ep.walk_down or rope is None or rope != na[2] or not confirmed
                                                    or not still)):
                self._close_cycle(ep)                               # no 'down' here: the cycle ends without it
        where = f"{loc.status.lower()}" + (f" ({loc.reason})" if loc.reason else "")
        if ep.cycles >= self.cfg.probe_cycles:
            return self._latch(f"recovery exhausted (functional stop, not a safety stop): position {where} still "
                               f"unexplained after {ep.cycles} probe cycles with valid sensing")
        cause = "startup" if startup else "pause"
        tag = "start-up" if startup else f"probe {ep.cycles + 1}.{'AB'.find(ep.rung) + 1 or 3}"
        if ep.rung == "down":
            q = (self.world.links[rope] if rope is not None else
                 next((q for q in self.loc.g["ropes"] if abs(gx - q["x"]) <= ROPE_X and q["top"] - 6 <= gy <= q["bottom"]),
                      None))
            ep.walk_down = ep.walk_down or first                    # R-walk: once per episode before a platform
            why = (f"start-up: descent attempt on rope {rope} (neither walk moved; 'down' is held only while the "
                   f"position answers by moving down)" if first else
                   f"{tag}: position {where} for {now - ep.t0:.1f} s: down (neither walk moved the character)")
            return self._start_rung(ep, cause, "down", rope, None if q is None else q["x"],
                                    self.cfg.climb_timeout_s if q is None else self._climb_limit(q), gx, gy, now, why)
        if ep.rung == "A" and not (ep.retried and ep.side_a is not None):
            s = self._startup_side(gx, gy, standing) if startup else None
            ep.side_a, hint = ((s[0], f"toward the nearest spot where a sample is possible ({s[1]:.1f} px)") if s
                               else self._probe_side(gx, gy))
        else:
            hint = "repeated: the result was unknown" if ep.rung == "A" else "the other way"
        act = ep.side_a if ep.rung == "A" else ("right" if ep.side_a == "left" else "left")
        why = (f"start-up: no calibration sample possible here ({loc.reason or loc.status.lower()}); walking {act} "
               f"({hint})" if startup else f"{tag}: position {where} for {now - ep.t0:.1f} s: {act} ({hint})")
        return self._start_rung(ep, cause, "walk", rope, None, self.cfg.step_s, gx, gy, now, why, key=act)

    def _climb_limit(self, r):
        return self.cfg.climb_timeout_s + (r["bottom"] - r["top"]) / self.cfg.climb_min_px_s

    def _close_cycle(self, ep):
        ep.cycles += 1; ep.rung = "A"; ep.side_a = None; ep.none_at = None; ep.retried = False

    def _start_rung(self, ep, cause, kind, rope, rope_x, limit, gx, gy, now, why, key="down"):
        ep.act = [cause, kind, key, now, limit, (gx, gy), now, rope, rope_x]
        ep.resp = Response(key, gx, gy, now); ep.seen_down = False; self._ep_n = max(self._ep_n, ep.id)   # (its id: taken)
        self.walk = None
        if self.mode == "TRAVEL":                                   # the leg cannot go on from an unknown position
            why += "; " + self._abandon("travel interrupted: position not established", now).reason
        self._sure = self.abandoned_t = None   # SF1 (review F1): a rung CONSUMES the step back's anchors (also the abandon's
        #  abandoned_t; a TRAVEL abandon leaves self.abandoned None) - no step back until the next GENUINE platform reading
        return Intent("RECOVER", key, why, self.platform,
                      recovered={"startup": "startup step", "pause": "probe", "step": "step back", "edge": "edge"}[cause])

    def _recover_continue(self, obs, offset, loc, now):
        """the rung in progress keeps its key until (start-up walk) the first step in its direction, or while standing a
        calibration floor; (pause, edge or step back walk; climb back) a PLATFORM reading; ('down') PLATFORM or off the
        rope; always: climb_no_move_s without movement, its limit, an invalid tick (a step back: no marker, offset or
        position - its own rule, the anchor is a genuine reading; its Response is then 'unknown'). Then it is released
        and its Response settles (_recover judges)."""
        ep = self.episode; r = ep.resp
        cause, kind, key, t0, limit, ref, tref, rope, rope_x = ep.act
        name = ("start-up descent attempt" if kind == "down" and self.platform is None else   # before a platform: R-walk
                "probe down" if kind == "down" else
                {"startup": "start-up step", "pause": "probe walk", "step": "step back", "edge": "edge step back"}[cause])
        if r.phase == "acting":
            if cause == "step":
                end = obs is None or obs.marker is None or offset is None or loc.offset is None or loc.status == "MISSING"
            else:
                end = not r.valid or not self._valid_tick()
            end = end or now - t0 > limit
            if not end:
                gx, gy = obs.marker[0] - loc.offset[0], obs.marker[1] - loc.offset[1]
                if kind == "down":
                    if gy >= ref[1] + MOVED_PX:
                        ref, tref, ep.seen_down = (gx, gy), now, True
                    end = loc.status == "PLATFORM" or (rope_x is not None and abs(gx - rope_x) > ROPE_X)
                else:
                    if abs(gx - ref[0]) + abs(gy - ref[1]) >= MOVED_PX:
                        ref, tref = (gx, gy), now
                    if cause != "startup":
                        end = loc.status == "PLATFORM"
                    elif self.stance == ("stand", None):
                        end = self.loc.calibration_floor(gx, gy) is not None
                    else:
                        end = (gx - r.x0) * (-1.0 if key == "left" else 1.0) >= MOVED_PX
                end = end or now - tref > self.cfg.climb_no_move_s
            if not end:
                ep.act = [cause, kind, key, t0, limit, ref, tref, rope, rope_x]
                seen = (("downward response observed" if ep.seen_down else "no response yet") if kind == "down"
                        else "bounded")
                return Intent("RECOVER", key, f"{name} {key} ({now - t0:.1f} s, {seen})", self.platform)
            r.release(now)
        return Intent("RECOVER", None, f"{name} {key} released: settling ({now - r.t_rel:.1f} s; judged when the "
                      f"position is still)", self.platform)

    def _judge_rung(self, ep):
        """a finished rung's Response sets the stance before a platform and the next rung (contract 1.2, 1.3). Standing:
        a valid, settled walk that moved >= MOVED_PX its way (a hanging character cannot) FOLLOWING A FLOOR - one
        platform below both ends at the same height within 1 px (slopes: FSoE 14; crossing pieces: FSoE 8 over 21), read
        over the marker pixel (floors_in_pixel: at a stored end the marker can lie past it; no floor is no evidence)."""
        r, (cause, kind, key) = ep.resp, ep.act[:3]
        ep.resp = None
        res = r.result
        f0, f1 = self.loc.floors_in_pixel(r.x0, r.y0), self.loc.floors_in_pixel(*r.last)
        stand_ok = (kind == "walk" and r.valid and r.settled and self.platform is None      # (product only: _recover)
                    and self.loc.height() is None
                    and any(p0 == p1 and abs(g1 - g0) <= 1.0 for g0, p0 in f0 for g1, p1 in f1))
        moved = r.dx * (-1.0 if key == "left" else 1.0) >= MOVED_PX
        if stand_ok and (moved or (res == "none" and self.stance == ("stand", None))):
            self.stance, self._stand_ref = ("stand", None), r.last
        elif self.stance == ("stand", None):
            self.stance = None
        if res == "unknown" and kind == "walk" and not ep.retried:
            ep.retried = True                                       # the same walk once more
            return
        ep.retried = False
        if kind == "walk" and res == "none" and ep.rung == "A":
            ep.rung, ep.none_at = "B", (r.last[0], r.last[1], ep.act[7])
        elif kind == "walk" and res == "none" and ep.rung == "B":
            ep.rung = "down"                                        # _recover checks the spot and the rules
        else:
            self._close_cycle(ep)

    def _hidden(self, obs, offset, now, occ, keep_s):
        """M2.2: a LOCATED tick outside the located walk goes to the ONE recovery episode before any mode dispatch (never
        _climb, _jump or _travel: review B1) - the ORM's validated ladder and constants (occlusion.py docstring), on the
        game's marker only. First the missed-character interrupt, as before (no confirmation is built on a LOCATED
        tick). Before the first rung: STILL_FRAMES still ticks and START_S since the last RECOGNIZED tick; between
        rungs 2 still ticks. A: a walk to occlusion_side; B: the other way (also after A moved); C: 'down' only on a
        verified platform (never before the first one, M6), if both walks ran, their Responses (judged at the release,
        K1) are 'none' and not _upright; then no key. Walks are held while the marker moves in x, at most RUNG_S, and
        end after NO_MOVE_S without movement, at the platform's turn margin (none before the first platform), when the
        reading leaves the platform reading it started on or steps down FALL_PX; 'down' is held while
        the marker moves down. One episode, one budget: at most one LOCATED cycle per occlusion; it replaces an M1 cycle
        the occlusion interrupted and counts once, at the reassessment; no latch here. No leg is given up while hidden."""
        self.interrupt_observation(keep_s=keep_s); self._prev_walk = None    # M3.3 MINOR-2: the rung's key is not it
        occ.down = False
        loc, gx, gy, bounds = self.occlusion_position(obs, offset, now)

        def at_end(side):
            return loc.x is None or (loc.x >= bounds[1] if side == "right" else loc.x <= bounds[0])
        ep = self.episode
        if ep is not None and ep.resp is not None and ep.resp.located:       # the LOCATED rung in progress
            _, kind, key, t0, _, ref, tref, plat, _ = ep.act
            r = ep.resp
            if kind == "walk":
                fall = gy - r.last[1] >= FALL_PX                             # stepped down: falling (y grows down)
                if abs(gx - ref[0]) >= MOVED_PX:                             # a walk responds in x only
                    ref, tref = (gx, gy), now
                still = now - tref > NO_MOVE_S
                end = (still or now - t0 > RUNG_S or (bounds is not None and at_end(key)) or (plat and bounds is None)
                       or fall)                                              # (left its platform reading: an end, a
            else:                                                            # fall, a knock-back)
                if gy >= ref[1] + MOVED_PX:
                    ref, tref = (gx, gy), now
                still = end = now - tref > NO_MOVE_S
            r.feed(gx, gy, True, now)                                        # a LOCATED reading: valid (r.located)
            name = "ABC"[len(ep.hid)]
            if not end:
                ep.act[5], ep.act[6] = ref, tref; occ.down = key == "down"
                seen = (("moving" if r.far else "no movement yet") if kind == "walk" else
                        ("moving down" if tref > t0 else "no response yet"))
                return self.occlusion_intent(key, f"rung {name}: {key} ({now - t0:.1f} s, bounded; {seen})")
            r.release(now, still)
            ep.hid.append((name, key, r.result)); ep.act = ep.resp = None
        done = [] if ep is None or ep.hid is None else ep.hid
        if not done:
            if not occ.still():
                return self.occlusion_intent(None, "no key while the marker moves (in flight, falling, climbing or "
                                                   "knocked back); the suspended intent waits for a recognition")
            if occ.seen_t is None or now - occ.seen_t < START_S:
                return self.occlusion_intent(None, f"no key in the first {START_S:.1f} s (a brief gap resumes exactly "
                                                   f"as before)")
        elif not occ.still(2):
            return self.occlusion_intent(None, "no key while the marker moves (between rungs)")
        while len(done) < 2 and [d[0] for d in done] == ["A"][:len(done)]:
            side, why = (self.occlusion_side(gx, gy, loc) if not done else
                         ("right" if done[0][1] == "left" else "left", "the other way"))
            if bounds is None or not at_end(side):
                return self._hidden_rung(ep, done, side, now, gx, gy, bounds, occ,
                                         f"rung {'AB'[len(done)]}: walk {side} ({why}), held only while the marker "
                                         f"moves, at most {RUNG_S:.1f} s; {self.mode} suspended")
            done = done + [("AB"[len(done)], side, None)]                     # not run: no room this way
        if ([d[0] for d in done] == ["A", "B"] and all(d[2] == "none" for d in done) and not self._upright()
                and self.platform is not None):                              # M6: no vertical key before a platform
            return self._hidden_rung(ep, done, "down", now, gx, gy, bounds, occ, "rung C: neither walk moved the "
                                     "character - down, held only while the marker moves down")
        return self.occlusion_intent(None, "rungs done - no key (the unchanged character-loss stop decides)")

    def _hidden_rung(self, ep, done, key, now, gx, gy, bounds, occ, why):
        """start a LOCATED rung in the episode (opened here if none); never a latch on a LOCATED tick."""
        if ep is None or ep.hid is None:    # the first LOCATED rung of this occlusion: its cycle REPLACES an interrupted
            if ep is not None and ep.cycles >= self.cfg.probe_cycles:   # M1 one - counted once, at the reassessment
                return self.occlusion_intent(None, f"recovery budget used ({ep.cycles} cycles) - no key (the unchanged "
                                                   f"character-loss stop decides)")
            ep = self.episode = ep or Episode(now, id=self._ep_n + 1)
        ep.hid = done
        ep.act = ["located", "down" if key == "down" else "walk", key, now, RUNG_S, (gx, gy), now, bounds is not None,
                  None]
        ep.resp = Response(key, gx, gy, now, located=True)
        occ.rungs += 1; occ.down = key == "down"; self._ep_n = max(self._ep_n, ep.id)   # (its id: taken)
        if key != "down":
            self._last_walk = (key, now)                                     # the bot's own last walk
        return self.occlusion_intent(key, why)

    def _farm(self, obs, loc, monsters, now, fine=None):
        p, off = self.platform, loc.offset
        if self.snap.identity == P.LOCATED:                          # P-10 (b): no planner, monsters, goals or legs
            if self.area is not None and p is not None and loc.x is not None and self._in_area(p, loc.x):
                self._outside_t = None                               # (review M2) inside, if only located
            return self._located_walk(p, loc, now)
        self._goal_arrival(p); self._n1_arrival(p)
        stray = None                                                 # patrol area, outside with no route: the reason
        if self.area is not None:
            it, stray = self._area_step(p, loc, obs, now, fine)
            if it is not None:
                return it
        self.planner.cfg = self._planner_cfg(p, loc.x, off)
        if self.cfg.movement_only or stray:                          # stage 2: patrol / travel / climb only (and a
            #                                                          patrol area's outside walk: no monster target)
            from .monster_source import MonsterView
            monsters = MonsterView("movement-only", True, (), now, -1)
            obs = replace(obs, monster_bars=())                    # HP bars found in this frame are monsters too
        seen = []                                                    # F0 funnel: (gx, gy, why) per recognised monster
        raw = monsters
        monsters = self._on_platform(obs, loc, monsters, seen)
        po = self._obs_for_planner(obs, monsters, now)
        self.planner_obs = (now, po)          # 0.1.6 C2: the planner's observation of this tick (read, never changed:
        #                                       the skill's MP check looks for a close monster in its list)
        d = self.planner.decide(po, now, facing=obs.player.facing if obs.player else None)
        if self.jattack is not None:                             # 0.1.6 C3 (jump_attack.py): a pending landing, or
            d = self.jattack.decide(self, d, po, loc, now)       # this tick's jump attack; else d unchanged
        fun = (now, self._funnel(raw, po, obs, seen, now))       # logged only on the planner's own decisions below
        if self._goals_on() and not stray:
            self._sight(raw, obs, loc, now)
        engaged = d.state in (State.APPROACH, State.ATTACK) or d.reason.startswith("holding")
        kw = self._keep_walk(d, obs, now)                            # C1: the running walk may continue on its lease
        # a continued walk keeps its stuck tracking (the next real walk decision measures it), nothing else changes
        stuck = False if kw else self._walked(d.action, loc.x, now) >= self.cfg.edge_stuck_s
        if (stuck and not self.cfg.validate_transitions and self.abandoned is not None
                and abs(loc.x - self.abandoned.x) <= ROPE_X):
            # walking does not move right where a climb was just abandoned: the grab DID happen late - the character
            # hangs on that rope (unexpected state change, recoverable): finish the climb instead of a false edge
            leg, self.abandoned = self.abandoned, None
            self.mode, self.leg, self.mode_t, self.progress, self.walk = "CLIMB", leg, now, None, None
            return Intent("CLIMB", leg.direction, f"on rope {leg.rope} after all (late grab): climbing {leg.direction}",
                          p, leg, recovered="late grab")
        if stuck:                                                                               # physical edge
            self.edges[(p, d.action)] = loc.x; self.walk = None
            self.nav.observe(p, loc.x, False, span=self._patrol_span(p, loc.x))
            self.funnel = fun
            return Intent("WAIT", None, f"physical edge: walking {d.action} does not move (minimap x "
                          f"{obs.marker[0]:.1f}) - turning there", p)
        self.nav.observe(p, loc.x, engaged, span=self._patrol_span(p, loc.x))
        if stray:                                                    # outside the patrol area, no way back (OD-1):
            return Intent(d.state.value, d.action, f"{stray}: {d.reason}", p, keep_walking=kw)   # walk, no farming
        if d.state == State.ATTACK:
            self._s7_prev, self.last_attack_t = self.last_attack_t, now   # S7 mark (no_burst() withdraws it)
            self.sightings.attacked(p)
        idle = d.state == State.SEARCH or (d.state == State.WAIT and d.reason.startswith("no monster"))
        if self._goals_on():                                         # F1 (sightings.py): leave an empty platform
            if not idle:
                self._idle_since = None
            else:
                if self._idle_since is None or self._idle_since[0] != p:
                    self._idle_since = (p, now)
                if now - self._idle_since[1] >= SG.CLEAR_S:          # nothing here although it is on screen
                    half = SG.screen_half_w(getattr(obs, "frame_size", None)) / self.farm_cfg.screen_px_per_minimap_px   # 400 at 800 px
                    self.sightings.clear(p, loc.x - half, loc.x + half)
                it = self._goal_step(p, loc, obs, now, fine)
                if it is not None:
                    return it
        if idle and self.jump_chain and p not in self.rope_platforms and self.goal is None:   # T1: keep escaping
            it = self._start_jump(p, loc, now)
            if it is not None:
                return it
        if idle and self.nav.scanned and self.goal is None:   # (INV-80 review MAJOR-1: never under a paused trip)
            it = self._start_drop(p, loc, obs, now)                                             # T2: planned drop
            if it is not None:
                return it
            leg = self.nav.next_leg(p, now)
            if leg is not None:                                                                 # S3: verified only
                self.mode, self.leg, self.mode_t, self.attempts = "TRAVEL", leg, now, 0
                self._anchor_key, self._up_leg = None, None                                     # learn afresh
                self.flips, self.last_tap = 0, None
                return self._travel(obs, loc, now, fine)
            it = self._start_jump(p, loc, now)                                                  # T1: no rope out
            if it is not None:
                return it
        self.funnel = fun                                            # F0: not on a tick that starts a leg instead
        return Intent(d.state.value, d.action, d.reason, p, decision=d if d.state == State.ATTACK else None,
                      keep_walking=kw)

    def _located_walk(self, p, loc, now):
        """P-10 option (b), a LOCATED patrol tick: walk along the platform the marker confirms - a PLATFORM reading of
        the current platform with no reason, as the patrol itself accepts it (the existing marker-only standing-still
        and stance rules included; a carried registration never reaches here, located.py refuses it). No planner,
        monsters, goal, drop, jump or rope leg. It turns before the ends with the patrol's speed-aware margin. A walk
        that does not move the marker for edge_stuck_s turns around, but records NO physical edge: open-loop replays of
        both recorded P-10 stops (the recorded character stood still) recorded edges on both sides at one x, which
        would shrink the platform to a point for the rest of the session. Direction: the bot's own last walk (the way it
        was moving), else the patrol's search direction. Every intent here is state LOCATED (a walk, or a turn with
        no key); any other outcome is a pause, which ends the session's LOCATED run. The aim is only to leave what
        hides the character: recognized again, the normal patrol decides."""
        if loc.status != "PLATFORM" or loc.platform != p or loc.reason or loc.x is None:
            self.walk = None
            return self._pause(f"located, not recognized: the marker does not confirm platform {p} "
                               f"({loc.reason or loc.status.lower()})")
        a, b = self._span(p, loc.x)
        la = self._turn_margin()

        def at_end(s):
            return loc.x >= b - la if s == "right" else loc.x <= a + la
        side = self._last_walk[0] if self._last_walk is not None else self.planner.search_dir
        if at_end(side):
            side = "left" if side == "right" else "right"
        if at_end(side):
            self.walk = None
            return self._pause(f"located, not recognized: no room to walk on platform {p}")
        if self._walked(side, loc.x, now) >= self.cfg.edge_stuck_s:                   # does not move: turn around
            self.walk = None; self._last_walk = ("left" if side == "right" else "right", now)
            return Intent("LOCATED", None, f"located, not recognized: walking {side} does not move (map x "
                          f"{loc.x:.1f}) - turning around (no edge recorded)", p)
        return Intent("LOCATED", side, f"located, not recognized (game minimap marker only): walking {side} on "
                      f"platform {p} - no attack, rope, climb or jump", p)

    def _on_platform(self, obs, loc, mv, seen=None):
        """LOCAL geometry awareness (no global monster mapping): keep a monster only if its feet are where the current
        platform's surface is at its horizontal offset (screen dx / measured map scale, relative to the character).
        Removes monsters on stacked platforms that the planner's slope allowance would otherwise accept.
        seen (F0, measurement only): receives (map x, map y, "own" | "ends" | "level") per monster; what is kept is
        unchanged."""
        if mv is None or obs.player is None:
            return mv
        p, sc = self.platform, self.farm_cfg.screen_px_per_minimap_px
        y0 = self.world.surface_y(p, loc.x)
        keep = []
        for m in mv.monsters:
            gx = loc.x + (m.x - obs.player.x) / sc
            if self.world.span_at(p, gx) is None:
                if seen is not None:
                    seen.append((gx, y0 + (m.feet_y - obs.player.feet_y) / sc, "ends"))
                continue                                              # beyond the platform: not reachable by walking
            expect = (self.world.surface_y(p, gx, near=y0) - y0) * sc
            ok = abs((m.feet_y - obs.player.feet_y) - expect) <= self.cfg.level_tol_px
            if ok:
                keep.append(m)
            if seen is not None:
                seen.append((gx, y0 + (m.feet_y - obs.player.feet_y) / sc, "own" if ok else "level"))
        return replace(mv, monsters=tuple(keep))

    def _funnel(self, raw, po, obs, seen, now):
        """F0 (2026-12-03, measurement only; nothing reads it back): what this FARM tick's decision could see - the
        recognised monsters (raw picture), how many the platform test kept or set aside and why, the HP bars, and
        whether the planner received the list as fresh. Map positions are geometry px (the localizer's frame)."""
        if raw is None:
            return {"rec": None}
        if raw.source == "movement-only":                      # nothing was looked for: not 'nothing seen'
            return {"rec": None, "movement_only": True}
        return {"rec": len(raw.monsters), "fid": raw.frame_id, "age": round(raw.age(now) * 1000.0),
                "fresh": bool(getattr(po, "monsters_fresh", False)),
                "own": sum(1 for s in seen if s[2] == "own"), "ends": sum(1 for s in seen if s[2] == "ends"),
                "level": sum(1 for s in seen if s[2] == "level"), "bars": len(getattr(obs, "monster_bars", ()) or ()),
                "mons": [[round(x, 1), round(y, 1), w] for x, y, w in seen]}

    def _obs_for_planner(self, obs, mv, now):
        """the engine observation with the R-B8 list; 'fresh' = young enough (S6) and captured after the last attack (S7)."""
        if mv is None:
            return replace(obs, monsters=(), monsters_status=Status.SKIPPED, monsters_detail="no monster source yet")
        fresh = usable(mv, now, self.cfg.max_monster_age_s) and mv.picture_t > self.last_attack_t   # S6 (C1: one
        # definition with the session's stall guard; a picture dated in the future is invalid) and S7
        return replace(obs, monsters=mv.monsters, monsters_status=Status.OK if mv.ok else Status.ERROR,
                       monsters_detail=f"{mv.source} picture {mv.age(now) * 1000:.0f} ms old", monsters_fresh=fresh,
                       monsters_age_s=round(mv.age(now), 3), monsters_frame_id=mv.frame_id)

    def _travel(self, obs, loc, now, fine=None):
        leg, off = self.leg, loc.offset
        if now - self.mode_t > self.cfg.travel_timeout_s:
            return self._abandon(f"could not reach rope {leg.rope} within {self.cfg.travel_timeout_s:.0f} s", now)
        if self.platform != leg.start:
            return self._abandon(f"travel left platform {leg.start}", now)
        # SCREEN ANCHOR (approach B): the coarse estimate (whole-pixel marker + registration) and the screen disagree by
        # the residual registration bias (live Ant Tunnel I: +0.7 px). Switching between them at |dx| = 1.0 made them
        # fight. Once the leg's rope has been seen, identity-checked (rope_identity) and consistent on confirm_frames
        # hits, the coarse dx AND the detector's window centre are corrected by that bias; kept for this leg and
        # registration offset (also while the rope is hidden), reset otherwise. Gates and thresholds are unchanged.
        key = (leg, off[0], off[1])
        if key != self._anchor_key:
            self._anchor_key, self._anchor_bs, self.anchor = key, [], None
            self._cover, self._blind_t = {}, None    # the decoy cover is reset with the held target (review N2)
        # J2 (2026-12-03): a rope / ladder out of reach of 'up' (entry jump_up) is entered by a STANDING jump-grab:
        # the stationary lining up of the descents, then up + jump from a standstill (standing jumps never failed
        # live; the walking jump-grab went 0/5 in O3)
        jg = leg.direction == "up" and leg.entry == "jump_up" and self.cfg.stand_jump_grab
        if leg.direction == "down" or jg:
            return self._line_up(obs, loc, now, leg, jg, fine)
        # NATURAL up entry (D63, unchanged by M1b): the confirmed anchor only, the screen asked within one marker pixel
        b = self.anchor or 0.0
        dx = (leg.x + off[0]) - obs.marker[0] - b
        probe = replace(leg, x=leg.x - b) if b else leg
        rx = fine(probe) if fine is not None and abs(dx) <= 1.0 and obs.player is not None else None
        if rx is not None and self.anchor is None:
            self._learn_anchor(obs, loc, leg, rx)
        if self.cfg.validate_transitions and abs(dx) <= 1.0 and rx is None:
            return self._abandon(f"no screen measurement at rope {leg.rope}", now)
        return self._travel_up(obs, loc, now, leg, dx, rx)

    def _line_up(self, obs, loc, now, leg, jg, fine):
        """STATIONARY lining up under the leg's rope (down legs; J2 jump-grab legs), then down / up + jump.
        M1b (2026-12-04, poc_readiness/M1B_ROPE_ALIGNMENT_REPORT.md): ONE held target and a platform-end bound.
          - The rope's position is ONE estimate: this session's climb calibration (descents / J2, self-calibrated from
            the game holding the character at the rope's x: Ant Tunnel I ~-0.65, FSoE ~-1.35 minimap px - learned, never
            assumed) when it exists; otherwise the confirmed screen anchor; otherwise PROVISIONALLY the median of the
            last identity-checked hits (from the FIRST hit; only hits taken AT REST are used: while the character moves
            the whole-pixel marker lags 1-2 ticks); otherwise the bare coarse prior. Before M1b the coarse branch
            steered toward the biased prior until the anchor had 3 hits while the screen steered toward the rope (V1
            vine 10: 5 reversals; Ant Tunnel I O3 run C; patched for descents only by a 'seen once' rule, now
            replaced).
          - The detector is asked EVERY tick at that estimate; once it comes from the screen or the calibration, down
            legs search only CAL_WINDOW_MINIMAP_PX around it (one structure held: Ant Tunnel IV, two structures 35 px
            apart won in turn). J2's above-head window is the frozen detector's own.
          - Both sources move alike (a walk beyond tap_px, else a tap); the press windows are unchanged.
          - The FINE phase acts only FROM REST (_at_rest: J2's press rule): every tap and both presses wait until the
            character stands still, so they act on a current measurement (the whole-pixel marker lags 1-2 ticks; a
            tap glides on with the momentum; MEASURED live: 16 of 51 descent presses taken while moving missed).
          - Every walk / tap toward an end of the start platform must leave room for its own reach. The end is located
            from the ROPE (frozen geometry: rope-to-end distance) and the character's distance from the rope (screen
            this tick, else the held estimate): a uniform marker bias cancels and is never assumed (report 1.4).
            A walk needs the speed-aware turn margin, else it becomes a tap; a tap (from rest) reaches walk speed x
            TAP_REACH_S (PROVISIONAL, MEASURED) - without that room the leg is given up through the existing abandon
            (V1: a walk and a momentum tap carried the character off a log 1.2 px beyond the vine, into the grass)."""
        off, scale = loc.offset, self.farm_cfg.screen_px_per_minimap_px
        cal = self.climb_offset()
        if cal is not None:
            b, held = -cal, "climb-calibrated"
        elif self.anchor is not None:
            b, held = self.anchor, "screen"
        elif self._anchor_bs:
            b, held = statistics.median(self._anchor_bs[-self.cfg.confirm_frames:]), "screen"   # PROVISIONAL
        else:
            b, held = 0.0, None
        # minimap px from the character to the held target (the base's arithmetic, so |dx| == tap_px decides as before)
        dx = ((leg.x + cal + off[0]) - obs.marker[0]) if cal is not None else ((leg.x + off[0]) - obs.marker[0] - b)
        probe = replace(leg, x=leg.x - b, window=CAL_WINDOW_MINIMAP_PX if held else None)   # (the detector applies
        #  the window to down legs only: J2's above-head search keeps the frozen detector's own +-24 px)
        rx = fine(probe) if fine is not None and obs.player is not None else None
        if rx is not None and cal is None and self.anchor is None and self._at_rest(now):
            # learned only from a hit taken AT REST: the target compares the marker with the screen, and while the
            # character moves (or glides after a release) the whole-pixel marker lags 1-2 ticks (review m1, 2026-12-04;
            # replaces 'the previous decision was not a walk', which still let the tick right after a release learn)
            self._learn_anchor(obs, loc, leg, rx)
        if (self.cfg.validate_transitions and abs(dx) <= 1.0 and rx is None and (cal is None or jg)
                and self._at_rest(now)):   # (J2: D67 is approved for descents only - a jump-grab keeps the screen
            #  requirement in strict validation, review S4)
            # (with a climb-calibrated estimate the descent may proceed without a screen hit - a ladder top is not a
            # continuous line; acceptance still needs observed rope travel and the confirmed platform)
            # M1b: judged from rest, like the press it guards (presses come only from rest). While the character still
            # moves, the whole-pixel marker lags and the held window can sit beside the rope (review m3, 2026-12-04:
            # simulated strict descents abandoned 2x as often on this alone)
            return self._abandon(f"no screen measurement at rope {leg.rope}", now)
        # DOWN ENTRY BY FEEDBACK (v016 N-a; CLIMBABLE_ENTRY_SIMPLIFICATION.md 3a): a missed down press is retried only
        # from a DIFFERENT spot - at most DOWN_PRESSES presses per visit, each from rest (_press) and inside the
        # platform-end bound below. With a screen reading of the rope now and at every missed press the spot is judged
        # on screen (M1b's retry rule below, unchanged); otherwise by map cell (_next_cell: the held target's cell,
        # then both neighbouring cells). The same spot is never pressed twice. Product mode only: strict validation
        # keeps 0.1.5's one retry (_failed), judged on screen against that press (review m-1).
        tried = self._tried if self.attempts > 0 and not jg else []        # this visit's missed presses: (cell, d)
        d = None if rx is None else rx + self.cfg.fine_offset_px - screen_x(obs.player)   # INV-78: the physical x
        mx = obs.marker[0] - off[0]           # map x of the marker: a minimap scroll within a visit moves no spot (m-2)
        by_cell = (not self.cfg.validate_transitions and bool(tried)
                   and (d is None or any(f is None for _, f in tried)))
        if rx is not None:
            self._blind_t = None                                           # the screen measured the rope
        if by_cell:
            u = CAL_WINDOW_MINIMAP_PX if held else TOP_COARSE_UNCERTAINTY_MINIMAP_PX
            cell = self._next_cell(mx + dx, mx)                            # (the held target, map coordinates)
            if cell is None:
                return self._abandon(f"no untried spot left under rope {leg.rope}", now)
            if abs(mx - cell) < 0.25:
                return self._press(leg, now, jg, f"map cell {cell:.1f}", spot=(mx, d),
                                   say=f"at rope {leg.rope} (press {self.attempts + 1} of {DOWN_PRESSES}, map cell "
                                       f"{cell:.1f}): {leg.entry or leg.direction} to platform {leg.to}")
            dist, side = cell - mx, "right" if cell > mx else "left"
            why, flip_why = f"to rope {leg.rope}: press {self.attempts + 1} from map cell {cell:.1f}", None
        elif rx is not None:
            # FINE (screen): the rope is visible next to the character - line up in screen px (no minimap guessing)
            dist = d / scale
            # the retry after a failed down press (M1b completion, F-A, 2026-12-04): from any spot inside the press window
            # that lies toward the rope's centre from the missed one OR across it - never again from the missed spot or
            # farther out on its side. The base asked for a CLOSER spot (|d| < |d_miss|): from-rest taps move whole steps
            # (mock 4 screen px; live median 5.5, max 14.5), so after a miss near the centre no closer spot was reachable
            # and the taps alternated across the rope until max_tap_flips gave a reachable rope up (mock 101040001 seed
            # 2: avoided for the session, the bot stranded). v016 N-a: against every missed press of the visit (strict:
            # 0.1.5's rule - one retry, none against a press the screen did not measure)
            retry_ok = all(d * f < f * f if f else d != 0 for _, f in tried if f is not None)
            if abs(d) <= self.cfg.fine_align_px and retry_ok:
                return self._press(leg, now, jg, f"screen {d:+.0f} px", spot=(mx, d), say=f"at rope "
                                   f"{leg.rope} (screen {d:+.0f} px): {leg.entry or leg.direction} to platform {leg.to}")
            side = "right" if d > 0 or (d == 0 and self.last_tap == "tap_right") else "left"
            why, u = f"lining up on rope {leg.rope} by screen ({d:+.0f} px)", PLAYER_X_SPREAD_PX / scale
            flip_why = f"cannot line up under rope {leg.rope} on screen"
        else:
            # the live marker moves in whole minimap pixels (live 2c: 19.5 / 20.5 around a rope at 19.9): when the
            # taps start to go back and forth around the rope, that IS the closest reachable position - climb from
            # there (a tighter tolerance on retries alone could never be met; it tapped left / right forever)
            settled = self.flips >= 2 and abs(dx) <= 1.0
            if abs(dx) <= self.cfg.align_px / (1 + self.attempts) or settled:
                return self._press(leg, now, jg, f"{dx:+.1f} minimap px" + (f", offset {cal:+.2f}" if cal is not None
                                                                            else ""), spot=(mx, None),
                                   say=f"at rope {leg.rope}" + (f" (climb-calibrated estimate, offset {cal:+.2f})"
                                                                if cal is not None else "")
                                   + f": {leg.entry or leg.direction} to platform {leg.to}")
            dist, side = dx, "right" if dx > 0 else "left"
            why = f"to rope {leg.rope} ({dx:+.1f} minimap px), then {leg.direction} to {leg.to}"
            u = CAL_WINDOW_MINIMAP_PX if held else TOP_COARSE_UNCERTAINTY_MINIMAP_PX
            flip_why = None
        act = side if abs(dist) > self.cfg.tap_px else "tap_" + side
        # PLATFORM-END BOUND (M1b): room between the character and the start platform's end on `side`; a walk there
        # needs room for its own stop on the live timing (F-B), else it becomes a tap
        span = self.world.span_at(leg.start, leg.x)
        room = la = None
        unchecked = False                     # the room was taken with the identity tolerance (no cover result yet)
        v = max(self.walk_speed, self.walk_speed_steady)
        if span is not None:
            la = self._turn_margin()
            # F-B (2026-12-04): the turn margin covers a stop decided on a normal tick; a walk also needs the frame's
            # ACTUAL age (now - capture; + the marker's own lag when the screen measured nothing this tick), the next
            # decision interval up to two live ticks and the glide. MEASURED, report 0.9.
            t_obs = getattr(obs, "t", None)
            age = (max(0.0, now - t_obs) if t_obs is not None else 0.0) + (MARKER_LAG_S if rx is None else 0.0)
            need = max(la, v * (age + NEXT_TICK_S + WALK_STOP_S)) if act == side else (v * TAP_REACH_S if v > 0 else la)

            def room_at(dist_):
                at = leg.x - dist_                                   # the character, in the rope's geometry frame
                return (at - span[0] if side == "left" else span[1] - at) - u
            room = room_at(dx if by_cell else dist)              # (a cell retry: measured from the held target)
            if rx is not None and cal is None and fine is not None and room < need + (
                    CAL_WINDOW_MINIMAP_PX + 2 * DETECT_HALF_PX / scale):
                # DECOY COVER (M1b completion, 2026-12-04): before this session's climb calibration a hit's identity is
                # unproven - rope_identity admits any structure within the coarse uncertainty, and the held target is the
                # first one seen at rest. If another structure that identity accepts lies nearer the character in the
                # move's direction, the character may stand that much nearer the end: the bound takes the nearer one
                # (simulated: a look-alike 35 px beyond the rope, 0.4 px inside the end, was held and a tap carried the
                # character off; base GRAB, 4a03ede FELL). Never steers, never learns; the frozen detector, asked once
                # more beside the held hit, only where the bound could bind. The result is kept, per direction, for
                # the ticks on which the screen sees nothing - while the target stays on the same structure.
                d2 = self._nearer_structure(obs, loc, leg, rx, side, fine)
                bh = (leg.x + off[0] - obs.marker[0]) - d / scale    # the target this hit stands for (review note:
                self._cover[side] = (bh, 0.0 if d2 is None else abs(d - d2) / scale)   # not the prior's b)
                room -= self._cover[side][1]
            elif rx is None and cal is None and held == "screen":
                # a tick without a screen hit, the target held from unproven hits (review M1, 2026-12-04): the nearer
                # structure the cover found on this leg's last screen tick in this direction, for the same held
                # structure (within one structure, CAL_WINDOW; review N2); none checked yet -> the identity check's
                # own tolerance instead of one structure (the held hit may be any structure it admits). That one only
                # turns a walk into a tap; it never gives a leg up (review N1): a tap waits for the screen instead
                c = self._cover.get(side)
                k = c[1] if c is not None and abs(c[0] - b) <= CAL_WINDOW_MINIMAP_PX else None
                unchecked = k is None
                room -= k if k is not None else TOP_COARSE_UNCERTAINTY_MINIMAP_PX - u
            if act == side and room < need:
                act = "tap_" + side
        if act.startswith("tap_"):
            # FINE PHASE FROM REST (M1b): a tap acts, like the press, only on a position measured at rest. While the
            # character still moves the whole-pixel marker lags 1-2 ticks - the held window then sits beside the rope
            # (a second structure 35 px away wins) - and a tap glides on with the momentum (up to 1.8 px)
            if not self._at_rest(now):
                self.walk = None
                near = room is not None and room < la
                return Intent("TRAVEL", None, f"{why}: settling" + (f" - {room:.1f} px to the {side} end of platform "
                                                                     f"{leg.start}" if near else ""), self.platform, leg)
            reach = v * TAP_REACH_S if v > 0 else la                 # a tap FROM REST (MEASURED); unmeasured: the margin
            if room is not None and room < reach:
                self.walk = None
                if unchecked:                 # no key until the screen measures the rope again, for travel_stuck_s at
                    self._blind_t = now if self._blind_t is None else self._blind_t     # most (review W1), then the
                    if now - self._blind_t < self.cfg.travel_stuck_s:                   # abandon as before
                        return Intent("TRAVEL", None, f"{why}: waiting for the screen - {room:.1f} px to the {side} "
                                      f"end of platform {leg.start} on the identity tolerance", self.platform, leg)
                if by_cell:                    # that cell is out of reach: the other neighbour first (review m-3)
                    self._refused.append(cell)
                    if self._next_cell(mx + dx, mx) is not None:
                        return Intent("TRAVEL", None, f"{why}: out of reach - {room:.1f} px to the {side} end of "
                                      f"platform {leg.start}, another cell", self.platform, leg)
                return self._abandon(f"cannot line up under rope {leg.rope} without nearing the {side} end of "
                                     f"platform {leg.start} ({room:.1f} px left, a tap reaches {reach:.1f})", now)
        return self._step(act, side, now, loc, why, "TRAVEL", leg, lambda k: self._abandon(
            (flip_why or f"cannot line up under rope {leg.rope} ({self.flips} direction changes)") if k == "flips"
            else f"blocked on the way to rope {leg.rope} (walking {side} does not move)", now))

    def _step(self, act, side, now, loc, why, mode, leg, fail):
        """ONE positioning step (v016 N-d; CLIMBABLE_ENTRY_SIMPLIFICATION.md 3d), shared by rope entries (_line_up) and
        jump / drop take-offs (_jump): `act` walks when far, else taps - a tap only FROM REST (_at_rest: the whole-pixel
        marker lags 1-2 ticks and a tap glides on), every change of the tap direction counted; max_tap_flips gives the
        attempt up (fail('flips')), as does a walk that does not move for travel_stuck_s (fail('stuck')). The caller
        decides the move and its own bounds; the move is recorded for _at_rest."""
        if act.startswith("tap_"):
            if not self._at_rest(now):
                self.walk = None
                return Intent(mode, None, f"{why}: settling", self.platform, leg)
            if self.last_tap is not None and act != self.last_tap:
                self.flips += 1
            self.last_tap = act
            if self.flips >= self.cfg.max_tap_flips:                                           # backstop
                return fail("flips")
        if self._walked(act, loc.x, now) >= self.cfg.travel_stuck_s:
            return fail("stuck")
        self._last_walk = (side, now)       # the lining-up move, read by _at_rest (replaces the base's _jg_move_t; tick
        #  records the same (side, time) for every walk / tap intent - kept here so the alignment is self-contained)
        return Intent(mode, act, why, self.platform, leg)

    def _travel_up(self, obs, loc, now, leg, dx, rx):
        """NATURAL up entry (D63 / D65; real O1 play: 5/6 rope-5 grabs during natural movement, 29/30 up presses made
        while walking grabbed - the game snaps the character onto the rope). Walk toward the rope without stopping;
        once the leg's rope is in front (the existing 1-minimap-px gate, screen-measured and identity-checked) up is
        held while walking, and a jump-up rope also gets the jump when the rope is REACHED: the screen distance changed
        sign, is not larger than the last step (measured online), or is inside fine_align_px. No stationary alignment,
        no taps, no launch constant. Up is not held over the whole way: that grabs the first rope passed."""
        scale = self.farm_cfg.screen_px_per_minimap_px
        d = (rx + self.cfg.fine_offset_px - screen_x(obs.player)) if rx is not None else dx * scale   # screen px to the rope
        src = rx is not None                       # compare like with like: screen with screen, coarse with coarse
        near = abs(dx) <= 1.0
        seen = self._nd is not None and self._nd[0] == leg and self._nd[2]
        if near and not src and seen:
            # rope briefly hidden next to the character: the coarse estimate (+-half a marker pixel = +-8 px) may not
            # turn the character; keep walking toward where the screen last saw the rope
            d = self._nd[1]
        prev = self._nd[1] if self._nd is not None and self._nd[0] == leg and self._nd[2] == src else None
        if src or not seen or not near:
            self._nd = (leg, d, src)
        side = "right" if d > 0 else "left"
        reached = near and (abs(d) <= self.cfg.fine_align_px
                            or (prev is not None and prev != 0 and (prev > 0) != (d > 0))
                            or (prev is not None and abs(d) < abs(prev) and abs(d) <= abs(d - prev)))
        if reached:
            self.mode, self.mode_t, self.progress = "CLIMB", now, None
            return Intent("CLIMB", self._entry(leg, side, jump=True), f"reached rope {leg.rope} walking ({d:+.0f} px): "
                          f"{leg.entry or leg.direction} to platform {leg.to}", self.platform, leg)
        if self._walked(side, loc.x, now) >= self.cfg.travel_stuck_s:
            if (self._up_leg == leg and leg.entry != "jump_up" and self.attempts == 0
                    and abs(loc.x - leg.x) <= ROPE_X):
                # BOTTOM GRAB (real O2 runs 1-2, Ant Tunnel I ladder 3): up was held in the final approach and the game
                # grabbed the ladder at its bottom. A rope / ladder reached by up alone starts at floor level, so the
                # marker y does not change and the position still reads as the start platform; walking does nothing
                # on a rope or ladder. Walking that does not move AT the leg's rope after up was held = hanging on it:
                # climb. The climb rules still need observed rope travel and the expected platform; a miss walks
                # through once more and then abandons. Not for a jump rope (hanging there reads as ROPE), not away
                # from the rope, not twice in one leg.
                self.mode, self.mode_t, self.progress, self.walk = "CLIMB", now, None, None
                return Intent("CLIMB", self._entry(leg, side, jump=False), f"walking {side} does not move at rope "
                              f"{leg.rope} after up was held: hanging at its bottom - climbing to platform {leg.to}",
                              self.platform, leg)
            return self._abandon(f"blocked on the way to rope {leg.rope} (walking {side} does not move)", now)
        if near:
            self._up_leg = leg                     # up is held from here on: the game may grab the rope at any moment
        return Intent("TRAVEL", self._entry(leg, side, jump=False) if near else side,
                      f"walking to rope {leg.rope} ({d:+.0f} px), then {leg.entry or leg.direction} to {leg.to}",
                      self.platform, leg)

    def _jg_air(self, leg, now):
        """J2: within the airtime of this leg's standing jump-grab press."""
        return (leg.entry == "jump_up" and self.cfg.stand_jump_grab and self._jg_t is not None
                and now - self._jg_t <= 2 * JM.APEX_S + 0.15)

    def _at_rest(self, now):
        """standing still for a stationary press: the raw marker still over confirm_frames AND no lining-up walk / tap
        for JG_SETTLE_S (the whole-pixel marker alone cannot show a short slide, J2 review S3)."""
        return self._marker_still() and not (self._last_walk is not None and now - self._last_walk[1] < JG_SETTLE_S)

    def _press(self, leg, now, jg, where, say=None, spot=None):
        """lined up under the leg's rope: the stationary entry's press - J2 up + jump (one pulse) or down - ONLY from a
        standstill: the raw marker still over confirm_frames and no lining-up walk / tap for JG_SETTLE_S.
        M1b (2026-12-04): one press rule for both stationary entries (J2 had it; descents pressed on the first tick the
        estimate read aligned). A press while the character still moves acts on a stale position - the whole-pixel
        marker lags 1-2 ticks and a tap glides on. MEASURED on the recorded live descents: 16 of 51 presses with the
        marker moving at the press 'did not get onto' the rope (run 6 117.2 s: the marker moved on 1 px right after
        the press, the retry from rest climbed); M1B_ROPE_ALIGNMENT_REPORT.md 1.6."""
        if not self._at_rest(now):
            return Intent("TRAVEL", None, f"{'jump-grab' if jg else 'down'}: standing still under rope {leg.rope} "
                          f"({where})", self.platform, leg)
        self.mode, self.mode_t, self.progress = "CLIMB", now, None
        self.flips, self.last_tap = 0, None
        if jg:
            self._jg_t = now
            return Intent("CLIMB", "up+jump", f"jump-grab at rope {leg.rope} from a standstill ({where}): to platform "
                          f"{leg.to}", self.platform, leg)
        if self.attempts == 0:                                              # a new visit (v016 N-a)
            self._tried, self._refused = [], []
        self._tried = self._tried + [spot]                                  # this visit's press spots
        return Intent("CLIMB", leg.entry or leg.direction, say, self.platform, leg)

    def _next_cell(self, t, m):
        """v016 N-a: the map cell (the marker's whole pixel + 0.5, minus the integer registration offset) of the next
        down press of this visit without a screen reading: the held target t's own cell c, then both neighbours c - 1
        and c + 1 (the nearer to t first, ties to the other side of t from the last missed press, then to the
        character m) - never one already pressed from or refused by the platform-end bound. With the game's grab window
        of about +-10 world px (+-0.6 minimap px; v016_vine_rules, source-based) the three cover a position error up to
        about 1.6 minimap px. t, m: map coordinates. None when none is left."""
        last, c = (self._tried[-1][0] if self._tried else t), math.floor(t) + 0.5
        cells = [k for k in (c - 1, c, c + 1)
                 if all(abs(k - p) >= 0.25 for p in [p for p, _ in self._tried] + self._refused)]
        return min(cells, key=lambda k: (abs(k - c), abs(k - t), (k - t) * (last - t) >= 0, abs(k - m)), default=None)

    def _nearer_structure(self, obs, loc, leg, rx, side, fine):
        """DECOY COVER (M1b completion): the screen offset of another structure that rope_identity accepts for this leg,
        lying 1-4 minimap px from the held hit toward the character's side of the move (`side`), or None. The frozen
        detector is asked once more with its own half window, centred beside the held hit; nothing is learned."""
        scale = self.farm_cfg.screen_px_per_minimap_px
        s = 1.0 if side == "right" else -1.0
        sep = CAL_WINDOW_MINIMAP_PX * scale                          # one structure = within one minimap px
        c2 = rx - s * (sep + DETECT_HALF_PX)                         # screen x of the second window's centre
        px = screen_x(obs.player)
        h = fine(replace(leg, x=(c2 - px) / scale + obs.marker[0] - loc.offset[0],
                         window=DETECT_HALF_PX / scale))
        if h is None or s * (rx - h) < sep:
            return None
        ok, _, _ = rope_identity(self.loc.g["ropes"], leg, h, px, obs.marker, loc.offset, loc.height, scale)
        return (h + self.cfg.fine_offset_px - px) if ok else None

    @staticmethod
    def _entry(leg, side, jump):
        """concurrent action of an up entry: keep walking `side` with up held (+ the jump of a jump-up rope)."""
        return f"{side}+up" + ("+jump" if jump and leg.entry == "jump_up" else "")

    def climb_offset(self):
        """this session's coarse x offset learned from its own climbs (median), or None before the first climb."""
        return statistics.median(self.climb_offsets) if self.climb_offsets else None

    def _learn_anchor(self, obs, loc, leg, rx):
        ok, b, _ = rope_identity(self.loc.g["ropes"], leg, rx, screen_x(obs.player), obs.marker, loc.offset, loc.height,
                                 self.farm_cfg.screen_px_per_minimap_px)
        if not ok:
            return
        self._anchor_bs.append(b)
        last = self._anchor_bs[-self.cfg.confirm_frames:]
        if len(last) >= self.cfg.confirm_frames and max(last) - min(last) <= 1.0:      # one marker pixel
            self.anchor = statistics.median(last)

    def _climb(self, obs, loc, now):
        leg = self.leg
        if loc.status != "UNCERTAIN":
            self.end_t = None
        if loc.status == "ROPE" and loc.rope == leg.rope and loc.verified_link:
            if self._jg_air(leg, now):
                # J2: a standing jump under the rope reads ROPE in the air whether or not it grabbed (review S1): not
                # progress, not climbing evidence, not a calibration sample - up held; the climb counts after the airtime
                return Intent("CLIMB", "up", f"jump-grab: in the air at rope {leg.rope}, up held", self.platform, leg)
            if self.progress is None or abs(loc.y - self.progress[0]) >= 0.5:
                if self.progress is not None and (loc.y > self.progress[0]) == (leg.direction == "down"):
                    self.climb_advanced = True
                if self.progress is not None and obs.marker is not None and loc.offset is not None and leg.via is None:
                    # climbing on the leg's own rope: the game holds the character at the rope's x (calibration sample;
                    # never on an equivalent rope (M4.2): which of a 3 px pair holds the character is not established)
                    self.climb_offsets = (self.climb_offsets + [obs.marker[0] - (leg.x + loc.offset[0])])[-60:]
                self.progress = (loc.y, now)
            elif now - self.progress[1] > self.cfg.climb_no_move_s:
                return self._climb_failed(f"stuck on rope {leg.rope}: no progress while climbing", now)
            return Intent("CLIMB", leg.direction, f"climbing {leg.direction} rope {leg.rope}", self.platform, leg)
        if loc.status == "ROPE":                                                                # S3 / S4
            # STACKED ropes (real O1 climbs of Ant Tunnel I rope 5: the last frames before platform 4 read rope 3,
            # which starts on platform 4 right above): a rope that meets the leg's rope at the leg's end platform,
            # within ROPE_X, is AMBIGUOUS - not progress, not arrival, not a wrong rope. Keep the climb key (bounded by
            # the climb timeout); the arrival is accepted only by the platform rules below. Any other rope latches.
            # The same holds at the leg's START platform (real M2-V run 1 and all 4 O1 rope-5 descents: the first frames
            # going down read ladder 3, stacked above rope 5 at platform 4) - the same ambiguity rule, both junctions.
            other = next((r for r in self.loc.g["ropes"] if r["i"] == loc.rope), None)
            mine = self.world.links[leg.rope]
            up = leg.direction == "up"
            if (other is not None and abs(other["x"] - mine["x"]) <= ROPE_X
                    and ((other["bottom_platform"] if up else other["top_platform"]) == leg.to
                         or (other["top_platform"] if up else other["bottom_platform"]) == leg.start)):
                return Intent("CLIMB", leg.direction, f"junction of rope {leg.rope} and stacked rope {loc.rope} "
                              f"(ambiguous: not progress, not arrival)", self.platform, leg)
            alt = self.world.links.get(loc.rope)
            if (not self.cfg.validate_transitions and loc.verified_link and alt is not None
                    and abs(alt["x"] - mine["x"]) <= 2 * ROPE_X
                    and (alt["bottom_platform"], alt["top_platform"]) == (mine["bottom_platform"], mine["top_platform"])):
                # M4.2 (product): another VERIFIED rope linking the SAME two platforms, so close that the two ropes'
                # reading zones (ROPE_X each) touch, is the same transition (FSoE ladder 2 / rope 3, 3.1 px apart: 11 live
                # 'on rope 3 instead of rope 2' abandons, 6 grabs of rope 3 seen on video). The leg continues on that rope:
                # start, destination and arrival rules unchanged; the progress baseline is kept (a ROPE reading's y is the
                # marker's, whichever rope is named); `via` = the planned rope for the rest of the leg (no calibration
                # sample). Strict validation, far twins and every other rope: unchanged below.
                self.leg = replace(leg, rope=loc.rope, x=alt["x"], via=leg.rope if leg.via is None else leg.via)
                return Intent("CLIMB", leg.direction, f"on rope {loc.rope}, equivalent to rope {leg.rope} (platforms "
                              f"{leg.start} -> {leg.to}): the leg continues", self.platform, self.leg)
            return self._climb_failed(f"on rope {loc.rope} instead of rope {leg.rope}", now)
        if loc.status == "PLATFORM" and loc.platform == leg.start:
            started = self.progress[1] if self.progress else self.mode_t
            window = self.cfg.grab_window_s if leg.entry == "jump_up" else self.cfg.climb_no_move_s
            if now - started > window:
                return self._failed(f"did not get onto rope {leg.rope}" + (" (jump-grab)" if leg.entry == "jump_up" else ""), now)
            if leg.entry == "jump_up" and self.cfg.stand_jump_grab and self._jg_t is not None:   # J2: hold up only
                return Intent("CLIMB", "up", f"jump-grab: holding up for rope {leg.rope}", self.platform, leg)
            if leg.direction == "up":                    # natural entry: keep walking through with up (+ jump)
                side = "right" if self._nd is not None and self._nd[1] > 0 else "left"
                return Intent("CLIMB", self._entry(leg, side, jump=True), f"grabbing rope {leg.rope} walking",
                              self.platform, leg)
            return Intent("CLIMB", leg.entry or leg.direction, f"grabbing rope {leg.rope}", self.platform, leg)
        if loc.status == "PLATFORM" and loc.platform == leg.to:
            if self.cfg.validate_transitions and (not self.climb_advanced or abs(loc.x - leg.x) > ROPE_X):
                return self._pause(f"confirming unexpected arrival on platform {leg.to}")
            return Intent("CLIMB", leg.direction, f"arriving on platform {leg.to} (confirming, key held)", self.platform, leg)
        r = self.world.links[leg.rope]
        if (loc.status == "UNCERTAIN" and loc.x is not None and loc.y is not None and abs(loc.x - leg.x) <= ROPE_X
                and (r["bottom"] < loc.y <= r["bottom"] + END_MARKER_PX or r["top"] - 6 - END_MARKER_PX <= loc.y < r["top"] - 6)):
            # The marker is drawn in whole minimap pixels. Hanging at this leg's own rope end can read up to half a
            # pixel beyond it (rope bottom 103.0, marker 103.5): the localizer rightly refuses to call that ROPE or
            # use it for height. Keep the leg's climb key for a bounded time so the climb leaves the ambiguous
            # pixel. Releasing it froze the character there until the climb timed out.
            # Never counts as rope progress or arrival; after climb_no_move_s it falls back to pausing.
            if self.end_t is None:
                self.end_t = now
            if now - self.end_t <= self.cfg.climb_no_move_s:
                return Intent("CLIMB", leg.direction, f"at the end of rope {leg.rope} (marker half a pixel beyond it)",
                              self.platform, leg)
        if (self._jg_air(leg, now) and loc.status == "UNCERTAIN" and loc.x is not None
                and abs(loc.x - leg.x) <= ROPE_X):                            # (review B1: never on an unknown x)
            # J2: in the air under the rope after the standing jump-grab - up stays held for the airtime only
            return Intent("CLIMB", "up", f"jump-grab: in the air under rope {leg.rope}, up held", self.platform, leg)
        return self._pause(f"climbing: position {loc.status.lower()} {loc.reason}")

    def _failed(self, why, now):
        """a grab did not work (failed LOCAL operation): an up leg walks through once more, a down leg presses again
        from another spot (v016 N-a; strict validation: 0.1.5's one retry); otherwise the leg is abandoned (recovery)
        or latched (strict)."""
        self.progress = None; self.flips, self.last_tap = 0, None
        if self.leg is not None and self.leg.direction == "up" and self.attempts == 0:
            # natural entry missed the rope while walking through: turn and walk through once more (recoverable)
            self.attempts = 1; self.mode, self.mode_t, self._nd = "TRAVEL", now, None
            return Intent("TRAVEL", None, f"{why} - walking through once more", self.platform, self.leg)
        n = 2 if self.cfg.validate_transitions else DOWN_PRESSES
        if self.leg is not None and self.leg.direction == "down" and self.attempts + 1 < n:
            # v016 N-a: a missed down press - line up again from ANOTHER spot (_line_up's feedback rule; O3 / O4 / O5:
            # down grabs only within a few px of the object; recovery over perfection)
            self.attempts += 1; self.mode = "TRAVEL"
            tail = ("lining up again, nearer the centre" if self.cfg.validate_transitions     # (0.1.5's wording)
                    else f"press {self.attempts + 1} of {n} from another spot")
            return Intent("TRAVEL", None, f"{why} - {tail}", self.platform, self.leg)
        return self._abandon(why, now)        # (the base's 'pushed away' retry needed attempts == 0: unreachable)

    def _climb_failed(self, why, now):
        """an ordinary failed climb (timeout, no progress on the rope, wrong rope; D68/D70): strict validation latches,
        product mode gives up the leg through the existing abandon mechanism (rope avoided, re-plan from here)."""
        if self.cfg.validate_transitions:
            return self._latch(why)
        return self._abandon(why, now)

    def _abandon(self, why, now):
        """failed local operation: in recovery mode give up THIS leg, avoid the rope for a while, keep patrolling.
        Product mode (M1b completion, F-A, 2026-12-04; replaces 240dfb3's 'a rope abandoned a second time is avoided for
        the rest of the session'): each abandon of a rope since its last VERIFIED traversal doubles its cooldown (60,
        120, 240, at most 480 s). No endless retry cycle - retries get rarer - but a reachable rope never becomes
        unusable for the session: the mock showed a rope climbed both ways (101040001 seed 2, 145.7 / 181.9 s) avoided
        for the rest of the session after two non-consecutive misses, and a one-exit platform stranded the bot for
        220 s. Strict validation keeps the plain cooldown, and so does a rope that is the only link out of its platform
        group (v016 N-c, _hold: INV-77). An abandon is never a traversal (D66/D70)."""
        if not self.cfg.recovery:
            return self._latch(why)
        rope = self.leg.rope if self.leg else None
        tail = ""
        if rope is not None:
            n = self.abandon_count[rope] = self.abandon_count.get(rope, 0) + 1
            hold = self._hold(n, ("rope", rope)); self.nav.block(rope, now + hold)
            via = self.leg.via if self.leg.via != rope else None   # M4.2: the planned rope leads onto this one -
            if via is not None:                                     # held back with it
                self.nav.block(via, now + hold)
            self.abandoned = self.leg if self.mode == "CLIMB" else None
            self.abandoned_t = now
            tail = (f", rope {rope}" + (f" (and rope {via})" if via is not None else "")
                    + f" avoided for {hold:.0f} s" + (f" ({n} abandons since its last verified climb)" if n > 1 else ""))
        self.mode, self.leg, self.attempts, self.walk = "FARM", None, 0, None
        self.flips, self.last_tap = 0, None; self.nav.reached = set()
        return Intent("WAIT", None, f"{why} - leg abandoned{tail}", self.platform, recovered="abandoned")

    def _displaced(self, new, why):
        """unexpected but KNOWN position (knock-back, fall onto a known platform, manual move): re-plan from there."""
        if self.cfg.validate_transitions or not self.cfg.recovery:
            return self._latch(why)
        self.platform, self.mode, self.leg, self.attempts, self.walk = new, "FARM", None, 0, None
        self.abandoned = None; self.jump_chain = False
        self.planner.reset(); self.nav.arrive(new)
        return Intent("WAIT", None, f"{why} - displaced, re-planning from platform {new}", new, recovered="displaced")


def load_controller(map_json_path, farm_cfg, cfg=SmartPatrolConfig()):
    return Controller(GG.load(map_json_path), farm_cfg, cfg)
