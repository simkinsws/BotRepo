"""Deterministic single-platform planner: Observation -> Decision. Pure logic, no pixels, no input.

States:
  PAUSED    something needed for a safe decision is missing (stale/invalid capture, game not in front, character
            not found - including frames where its full-frame re-search is throttled -, no minimap position while
            boundaries are set, no monster templates, emergency stop). No input may be sent.
  WAIT      everything is fine but there is nothing to do now (no monster on this platform, monster list is a
            cached result, at a boundary). No input.
  APPROACH  nearest same-platform monster is out of attack range: walk toward it.
  ATTACK    nearest same-platform monster is within attack range (Gate C executes it; earlier gates never do).
  SEARCH    no monster on this platform, BOTH boundaries set: walk toward one boundary, turn around at it (without
            boundaries the planner WAITs: walking blindly could leave the platform).
Same platform (live: sloped ground): |dy| <= platform_tol_px + slope_per_px * |dx|, capped at max_platform_dy_px.
The allowance shrinks as the character gets closer, so a monster that is really on a higher platform drops out
instead of being chased; ATTACK additionally needs |dy| <= attack_dy_px.
Engagement: after an ATTACK the target is "engaged". Monsters in their hit animation are often not recognised (seen
live; even the HP bar is hidden for ~0.7 s, by the damage numbers), so for engage_hold_s after the last ATTACK the
planner WAITs instead of walking to another, farther monster - but a monster within attack reach + follow_px ON THE
SIDE OF THE FIGHT is followed at once (the knocked-back target, or the next one right beside it).
Rules: only FRESH monster lists (matched on this very frame) can cause an action; monsters whose feet are not on the
character's platform line (|dy| > platform_tol_px) are never targets; movement never crosses a configured boundary."""
from dataclasses import dataclass
from enum import Enum

from ..observation import CaptureStatus, Status


class State(str, Enum):
    APPROACH = "APPROACH"
    ATTACK = "ATTACK"
    WAIT = "WAIT"
    PAUSED = "PAUSED"
    SEARCH = "SEARCH"


@dataclass(frozen=True)
class Decision:
    state: State
    reason: str
    action: str = None          # None | "left" | "right" | "attack"
    direction: str = None       # "left" | "right" (target side)
    target: object = None       # MonsterObs
    dx: float = None            # target x - character x (screen px)
    frame_id: int = -1
    obs_t: float = 0.0
    keep_walking: bool = False  # no new information (cached scan, slightly old frame): a running walk may continue on
                                # its existing lease, but is NOT renewed


class Planner:
    """decide() plus the one piece of memory the loop needs: when the last ATTACK was chosen."""

    def __init__(self, cfg):
        self.cfg, self.last_attack_t, self.search_dir, self.no_monster_since = cfg, None, "right", None
        self.searching = False; self.engaged = None; self.committed = None; self.engaged_dir = None

    def reset(self):
        self.last_attack_t = None; self.search_dir = "right"; self.no_monster_since = None; self.searching = False
        self.engaged = None; self.committed = None; self.engaged_dir = None

    def decide(self, obs, now, estop=False, facing=None):
        c = self.committed
        prefer = c[0] if c is not None and now - c[1] <= self.cfg.side_commit_s else None
        d = decide(obs, self.cfg, now, estop, facing=facing, prefer_dir=prefer)
        if d.direction in ("left", "right") and d.state in (State.APPROACH, State.ATTACK):
            self.committed = (d.direction, now)
        elif d.state == State.PAUSED:
            self.committed = None
        if d.state == State.ATTACK:
            self.last_attack_t = now; self.engaged_dir = d.direction
        elif d.state == State.PAUSED:
            self.last_attack_t = None                       # never resume an old engagement after a pause
        elif (self.last_attack_t is not None and now - self.last_attack_t <= self.cfg.engage_hold_s
              and (d.state == State.APPROACH or d.reason.startswith(("no monster", "outside the farming area")))
              and not self._follow(d)):
            # live 10:19:49: a knockback 2 px past the edge made the bot walk away mid-fight
            if d.reason.startswith("no monster") and self.no_monster_since is None:
                self.no_monster_since = now     # live 10:27:14: hold + search delay ran one AFTER the other (2-3 s)
            return Decision(State.WAIT, f"holding: engaged target not visible for {now - self.last_attack_t:.1f}s "
                                     f"(hit animation?); not switching to a farther monster",
                         frame_id=d.frame_id, obs_t=d.obs_t)
        elif d.state == State.WAIT and d.reason.startswith("no monster"):
            if self.no_monster_since is None:
                self.no_monster_since = now
            waited = now - self.no_monster_since
            if waited < self.cfg.search_delay_s:                # one frame without a monster is often a hit
                return Decision(State.WAIT, f"{d.reason} for {waited:.1f}s - not searching yet", frame_id=d.frame_id,
                                obs_t=d.obs_t, keep_walking=True)
            d = self._search(obs, d)
        if not (d.state in (State.WAIT, State.SEARCH) and d.reason.startswith("no monster")):
            if not d.keep_walking:
                self.no_monster_since = None
                if d.state != State.SEARCH:
                    self.searching = False                  # a target was found: the next search decides anew
        return d

    def _follow(self, d):
        """During the engagement hold: walk on to a monster just beyond the reach ON THE SIDE OF THE FIGHT (the
        knocked-back target, or the next one there) instead of standing still. 24 Nov recordings: ~20 holds stood
        0.7-0.9 s next to such a monster. Never the other side and never farther: that is what the hold prevents."""
        return (d.state == State.APPROACH and d.direction == self.engaged_dir
                and abs(d.dx) <= self.cfg.attack_range_px + self.cfg.follow_px)

    def _search(self, obs, d):
        c = self.cfg
        if c.left_bound is None or c.right_bound is None:
            return Decision(State.WAIT, d.reason + " - set LEFT and RIGHT boundaries to let the bot search",
                            frame_id=d.frame_id, obs_t=d.obs_t)
        mx = obs.marker[0]
        if not self.searching:                              # a new search heads for the FARTHER edge (more to scan)
            self.search_dir = "left" if mx - c.left_bound > c.right_bound - mx else "right"
            self.searching = True
        la = c.edge_lookahead_px                            # turn early: momentum after key-up (live 08:58)
        if self.search_dir == "right" and mx >= c.right_bound - la:
            self.search_dir = "left"
        elif self.search_dir == "left" and mx <= c.left_bound + la:
            self.search_dir = "right"
        return Decision(State.SEARCH, f"{d.reason}: searching {self.search_dir} (minimap x {mx:.1f}, bounds "
                                      f"{c.left_bound}..{c.right_bound})", action=self.search_dir,
                        direction=self.search_dir, frame_id=d.frame_id, obs_t=d.obs_t)


OVERLAP_PX = 15            # a monster overlapping the character this closely is hit whichever way it faces
BAR_DEDUP_PX = 25          # a bar this close to a template-matched monster is that monster (measured <= 11 px)


def inside(cfg, map_x, margin=1.0):
    return ((cfg.left_bound is None or map_x >= cfg.left_bound - margin) and
            (cfg.right_bound is None or map_x <= cfg.right_bound + margin))


def allowed_dy(cfg, dx):
    return min(cfg.platform_tol_px + cfg.slope_per_px * abs(dx), cfg.max_platform_dy_px)


def decide(obs, cfg, now, estop=False, facing=None, prefer_dir=None):
    fid, t = (obs.frame_id, obs.t) if obs is not None else (-1, 0.0)

    def mk(state, reason, **kw):
        return Decision(state, reason, frame_id=fid, obs_t=t, **kw)

    if estop:
        return mk(State.PAUSED, "emergency stop latched")
    if obs is None:
        return mk(State.PAUSED, "no observation yet")
    if obs.capture != CaptureStatus.OK:
        return mk(State.PAUSED, f"capture {obs.capture.value}: {obs.capture_detail}")
    age = now - obs.t
    if age > cfg.stale_pause_s:
        return mk(State.PAUSED, f"observation is stale ({age * 1000:.0f} ms old)")
    if age > cfg.max_obs_age_s:
        return mk(State.WAIT, f"observation is {age * 1000:.0f} ms old - not renewing the walk", keep_walking=True)
    if obs.foreground is False:
        return mk(State.PAUSED, "game window is not in front")
    p = obs.player
    if p is None:
        return mk(State.PAUSED, f"character not found ({obs.player_status.value}: {obs.player_detail})")
    bounded = cfg.left_bound is not None or cfg.right_bound is not None
    if bounded and obs.marker is None:
        return mk(State.PAUSED, f"no minimap position for the boundaries ({obs.marker_status.value})")
    if obs.monsters_status not in (Status.OK, Status.TOO_MANY):
        return mk(State.PAUSED, f"monsters {obs.monsters_status.value}: {obs.monsters_detail}")
    # monster HP bars are found in EVERY frame (fresh): they add the monster being fought, which the template often
    # misses (attack swing over it, hit pose). On a cached-scan frame only a bar already within attack reach counts.
    bars = [b for b in obs.monster_bars if abs(b.feet_y - p.feet_y) <= allowed_dy(cfg, b.x - p.x)]
    if not obs.monsters_fresh:
        bars = [b for b in bars if abs(b.x - p.x) <= cfg.attack_range_px and abs(b.feet_y - p.feet_y) <= cfg.attack_dy_px]
        if not bars:
            return mk(State.WAIT, f"monster list is cached ({obs.monsters_age_s * 1000:.0f} ms old) - waiting for a "
                                  f"fresh scan", keep_walking=True)
        pool = bars
    else:
        pool = list(obs.monsters) + [b for b in bars if all(abs(b.x - m.x) > BAR_DEDUP_PX for m in obs.monsters)]
    same = [m for m in pool if abs(m.feet_y - p.feet_y) <= allowed_dy(cfg, m.x - p.x)]
    mx = obs.marker[0] if obs.marker is not None else None
    if mx is not None and (cfg.left_bound is not None or cfg.right_bound is not None):
        # live (23:23-23:25): a stump BEYOND the right boundary kept pulling the bot right, then the boundary stopped
        # it, search went left one step, the stump became a target again... Judge where the MONSTER is on the map
        # (minimap x + screen distance / scale): monsters outside the farming area are never targets, wherever the
        # character stands. Monsters already within attack range always count.
        same = [m for m in same if abs(m.x - p.x) <= cfg.attack_range_px or
                inside(cfg, mx + (m.x - p.x) / cfg.screen_px_per_minimap_px)]
    # live (23:23): at the right boundary the nearest stump was BEYOND it -> walk/stop bouncing. Monsters that would
    # need crossing a boundary you are standing at (or outside of) are not targets; outside the area, walk back in.
    if cfg.right_bound is not None and mx >= cfg.right_bound:
        same = [m for m in same if m.x - p.x <= cfg.attack_range_px]
        if mx > cfg.right_bound + 1 and not same:
            return mk(State.SEARCH, f"outside the farming area (minimap x {mx:.1f} > {cfg.right_bound}) - walking back "
                                    f"left", action="left", direction="left")
    if cfg.left_bound is not None and mx <= cfg.left_bound:
        same = [m for m in same if p.x - m.x <= cfg.attack_range_px]
        if mx < cfg.left_bound - 1 and not same:
            return mk(State.SEARCH, f"outside the farming area (minimap x {mx:.1f} < {cfg.left_bound}) - walking back "
                                    f"right", action="right", direction="right")
    if not same:
        n = len(pool)
        return mk(State.WAIT, f"no monster on this platform ({n} elsewhere)" if n else "no monster visible")
    target = min(same, key=lambda m: (abs(m.x - p.x), m.x))       # nearest; ties -> leftmost (deterministic)
    near = lambda ms: min(ms, key=lambda m: (abs(m.x - p.x), m.x)) if ms else None
    on_side = lambda m, d: abs(m.x - p.x) <= OVERLAP_PX or ((m.x > p.x) == (d == "right"))
    side_best = None
    if prefer_dir is not None:
        # live forest 13:11:40: walk right/left/right/left within 1 s - the nearest slime switched sides as they
        # hopped. The committed side is kept unless the other side is nearer by more than switch_margin_px.
        side_best = near([m for m in same if on_side(m, prefer_dir)])
        other = near([m for m in same if not on_side(m, prefer_dir)])
        if side_best is not None and (other is None or abs(other.x - p.x) + cfg.switch_margin_px >= abs(side_best.x - p.x)):
            target = side_best
        else:
            side_best = None
    # live 10:19-10:20 (3 stumps around the character): the 'nearest' flipped side every few frames -> turn taps
    # instead of attacks. Like a player: anything in reach IN FRONT is attacked; turn only if nothing is.
    face = facing or p.facing
    reach = [m for m in same if abs(m.x - p.x) <= cfg.attack_range_px and abs(m.feet_y - p.feet_y) <= cfg.attack_dy_px]
    front = [m for m in reach if abs(m.x - p.x) <= OVERLAP_PX or ((m.x > p.x) == (face == "right"))]
    if front:
        target = min(front, key=lambda m: (abs(m.x - p.x), m.x))
    elif reach:
        behind = near(reach)
        # committed to the way we face and a monster is coming up in front: do not turn for one only slightly nearer
        if not (side_best is not None and prefer_dir == face
                and abs(side_best.x - p.x) <= abs(behind.x - p.x) + cfg.switch_margin_px):
            target = behind
    dx = target.x - p.x
    direction = ("right" if dx > 0 else "left") if abs(dx) > OVERLAP_PX or face is None else face
    dy = target.feet_y - p.feet_y
    if abs(dx) <= cfg.attack_range_px and abs(dy) > cfg.attack_dy_px:
        return mk(State.WAIT, f"{target.name} is in reach horizontally but {abs(dy):.0f} px higher/lower",
                  direction=direction, target=target, dx=dx)
    if abs(dx) <= cfg.attack_range_px:
        return mk(State.ATTACK, f"{target.name} in range ({abs(dx):.0f} <= {cfg.attack_range_px} px)",
                  action="attack", direction=direction, target=target, dx=dx)
    la = cfg.edge_lookahead_px
    if direction == "left" and cfg.left_bound is not None and mx <= cfg.left_bound + la:
        return mk(State.WAIT, f"at the left boundary (minimap x {mx:.1f} <= {cfg.left_bound} + {la})",
                  direction=direction, target=target, dx=dx)
    if direction == "right" and cfg.right_bound is not None and mx >= cfg.right_bound - la:
        return mk(State.WAIT, f"at the right boundary (minimap x {mx:.1f} >= {cfg.right_bound} - {la})",
                  direction=direction, target=target, dx=dx)
    return mk(State.APPROACH, f"{target.name} {abs(dx):.0f} px to the {direction}", action=direction,
              direction=direction, target=target, dx=dx)
