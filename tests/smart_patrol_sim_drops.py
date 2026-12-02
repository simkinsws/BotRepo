"""T2 (2026-12-02): a PHYSICAL mock for drops, test-side only - SIMULATOR ASSUMPTIONS, labelled; none is measured except
the jump (Step 0: rise 79 world px, apex 0.28 s). Extends tests/smart_patrol_sim.SimGame (frozen geometry, verified rope
links, World walking rules) with an AIR state:
  gravity      2 x rise / apex^2 (the measured jump's own gravity); a fall starts at rest
  jump         'jump' (standing) / 'left+jump' / 'right+jump' (side, walking speed kept): rises the measured jump
  drop-through 'down' held + a jump pulse on a platform with a floor below: falls THROUGH it (drop_through=False: the
               game ignores the down-jump - a negative case)
  walk-off     walking past an open platform end falls (walls={(platform, side): x} stop the walk as before)
  landing      on the first floor crossed while DESCENDING (one-way platforms), never on the floor just dropped through
  air control  a held direction keeps the walking speed; released: momentum keeps `carry` of it (0 = stops at once)
  rope entry   ADJUSTED: a walk-through grab ('left/right+up' passing the rope) starts 1 px up the rope, as if 'up'
               already climbed on the grab frame. The base mock puts the marker at the rope's own y at its very
               bottom (4.5 px below the standing marker), which the localizer reads as 'between surfaces' for that
               frame; the session then pauses with no key and the mock never moves again - a mock convention, not the
               game (natural entries verified live: O2 3/3, FSoE run 6 ladder ups 4/4).
Marker: geometry x/y of the feet minus the marker height, like SimGame (quantize=True: whole pixels)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import smart_patrol_sim as S  # noqa: E402

from msbot.smart_patrol import jumps as JM  # noqa: E402
from msbot.smart_patrol import world as WM  # noqa: E402
from msbot.smart_patrol.world import State  # noqa: E402


class PhysGame(S.SimGame):
    def __init__(self, mid, seed, scale=16.0, apex=JM.APEX_S, drop_through=True, carry=0.0, speed=None, **kw):
        super().__init__(mid, seed, scale=scale, **kw)
        self.J = JM.JUMP_WORLD_PX / scale; self.apex = apex; self.g = 2 * self.J / apex ** 2
        self.drop_through, self.carry = drop_through, carry
        self.v = (speed if speed is not None else WM.WALK / S.TICK)      # px/s
        self.air = None                                                 # dict while airborne
        self.landings = []                                              # (t, kind, from, to, x)

    # ---------------------------------------------------------------- geometry
    def _floors(self, x):
        out = []
        for q, segs in self.w.segs.items():
            for a, ya, b, yb in segs:
                if a <= x <= b:
                    out.append((ya + (yb - ya) * ((x - a) / (b - a) if b > a else 0), q))
        return out

    def geo_pos(self):
        if self.air is not None:
            return self.air["x"], self.air["y"]
        return S.SimGame.geo_pos(self)

    def observe(self):
        o, off, mv = S.SimGame.observe(self)
        return o, off, mv

    # ---------------------------------------------------------------- dynamics
    def _compound(self, act):
        was = self.s.rope
        r = S.SimGame._compound(self, act)
        if was is None and self.s.rope is not None:                       # grabbed in passing (see 'rope entry')
            link = self.w.links[self.s.rope]
            self.s = State(rope=self.s.rope, y=max(link["top"], self.s.y - 1.0))
        return r

    def _start(self, kind, vx, vy, through=None):
        x, y = S.SimGame.geo_pos(self)
        self.air = dict(kind=kind, x=x, y=y, y0=y, t=0.0, vx=vx, vy0=vy, through=through, frm=self.s.platform)

    def apply(self, act):
        toks = set((act or "").split("+")) if act else set()
        side = "right" if "right" in toks else "left" if "left" in toks else None
        if self.air is None and self.s.platform is not None:
            if "jump" in toks and "down" in toks:                         # down-jump (drop-through)
                x, y = S.SimGame.geo_pos(self)
                if self.drop_through and any(fy > y + 0.05 for fy, q in self._floors(x) if q != self.s.platform):
                    self._start("drop", 0.0, 0.0, through=self.s.platform)
                act = None
            elif "jump" in toks or act == "jump":                         # standing / side jump
                self.jumps += 1
                self._start("jump", (self.v if side == "right" else -self.v if side == "left" else 0.0),
                            -self.g * self.apex)
                act = None
            elif act in ("left", "right"):                                # walk-off at an open end
                a, b = self.w.span_at(self.s.platform, self.s.x)
                wall = self.walls.get((self.s.platform, act))
                at_end = (act == "right" and self.s.x >= b - 1e-6) or (act == "left" and self.s.x <= a + 1e-6)
                x, y = S.SimGame.geo_pos(self)
                beyond = x + (0.3 if act == "right" else -0.3)
                if at_end and wall is None and any(fy > y + 0.05 for fy, q in self._floors(beyond)):
                    self._start("off", self.v if act == "right" else -self.v, 0.0)
                    self.air["x"] = beyond
                    act = None
        if self.air is None:
            S.SimGame.apply(self, act)
            return
        A = self.air
        if side is not None:
            A["vx"] = self.v if side == "right" else -self.v
        elif A["kind"] != "jump":
            A["vx"] *= self.carry
        y0 = A["y"]                                                       # analytic parabola (no integration
        A["t"] += S.TICK; A["x"] += A["vx"] * S.TICK                      # error: the measured rise is reached)
        A["y"] = A["y0"] + A["vy0"] * A["t"] + 0.5 * self.g * A["t"] ** 2
        landed = None
        if A["y"] > y0:                                                   # descending: the first floor crossed
            cand = [(fy, q) for fy, q in self._floors(A["x"]) if y0 - 1e-6 <= fy <= A["y"] + 1e-6
                    and not (q == A["through"] and fy <= y0 + 0.05)]
            if cand:
                landed = min(cand)
        S.SimGame.apply(self, None)                                       # time, monsters, history (state unchanged)
        if landed is not None:
            fy, q = landed
            a, b = self.w.span_at(q, A["x"]) or (A["x"], A["x"])
            x = min(b, max(a, A["x"]))
            self.landings.append((self.t, A["kind"], A["frm"], q, round(x, 2)))
            self.s = State(platform=q, x=x); self.air = None
        elif A["y"] > self.w.bounds[3] + 20:                               # fell out of the map (never planned)
            self.landings.append((self.t, A["kind"], A["frm"], None, None)); self.air = None


def run_phys(game, seconds, cfg, exec_cfg=None, limits=None, hook=None, until=None):
    """closed loop: PhysGame -> controller -> REAL session + executor -> REAL InputEngine (FakeKeyboard) -> keys -> game.
    Key mapping as tests/test_smart_patrol_stage2.run_keys, plus a lone jump pulse ('jump') and 'down+jump'.
    Returns (ctl, ses, kb, recs)."""
    import shutil
    import tempfile
    from test_smart_patrol_stage2 import rig
    from msbot.farm.config import FarmConfig
    from msbot.smart_patrol.controller import Controller
    from msbot.smart_patrol.executor import ExecConfig, SessionLimits, SmartPatrolSession
    exec_cfg = exec_cfg or ExecConfig()
    limits = limits or SessionLimits(max_seconds=1e9, max_climb_attempts=None)
    g = game
    kb, es, clk, eng = rig(True)
    ctl = Controller(g.j, FarmConfig(), cfg)
    tmp = Path(tempfile.mkdtemp())
    ses = SmartPatrolSession(ctl, eng, es, tmp, exec_cfg, limits, clock=clk)
    recs, n_ev = [], 0
    for k in range(int(seconds / S.TICK)):
        clk.t = g.t
        if hook:
            hook(k, g)
        o, off, mv = g.observe()
        rec = ses.tick(o, off, mv, image=g.screen())
        eng.check_leases()
        new = kb.events[n_ev:]; n_ev = len(kb.events)
        pulsed = {k_ for e, k_ in new if e == "down"}
        held = kb.down_keys
        toks = [a for a in ("left", "right", "up", "down") if a in held] + (["jump"] if exec_cfg.key_jump in pulsed else [])
        if toks == ["up", "jump"]:
            act = "jump_up"
        elif len(toks) > 1 or toks == ["jump"]:
            act = "+".join(toks)
        elif toks:
            act = toks[0]
        else:
            act = next((("tap_" + key) for key in ("left", "right") if key in pulsed), None)
        g.apply(act)
        rec.update(game_platform=g.s.platform if g.air is None else None, game_rope=g.s.rope,
                   game_x=None if g.air is not None or g.s.platform is None else round(g.s.x, 2), act=act)
        recs.append(rec)
        if ses.stopped or (until and until(g, ctl)):
            break
    ses.stop("test end"); shutil.rmtree(tmp, True)
    return ctl, ses, kb, recs
