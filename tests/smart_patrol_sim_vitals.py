"""H1 (2026-12-01): MOCK HP / MP for the Smart Patrol simulator - SIMULATOR ASSUMPTIONS, labelled; none is measured.

VitalsGame(SimGame) adds, test-side only:
  contact damage    a monster within touch_px on the same platform costs contact_dmg % HP and knocks the character
                    1.2 px away inside its span (as the I0 harness); invulnerable inv_s afterwards
  extra damage      scheduled (t, % HP) hits, e.g. heavy damage right while a potion takes effect
  regeneration      regen_hp_per_s / regen_mp_per_s (natural recovery)
  MP use            mp_per_attack per burst and mp_per_s over time (no skills exist: a stand-in drain)
  potions           the potion key pulsed -> if stock: +potion_hp / +potion_mp % after potion_delay_s, the BAR then
                    rises linearly over potion_anim_s (the true value at once); empty stock -> nothing
  bars              observed HP / MP = the displayed bar; unreadable with probability unreadable_p per frame or inside
                    unreadable windows [(t0, t1)] -> None (HP status NOT_FOUND); obs_age_s: every frame delivered late
run_vitals() = tests/test_smart_patrol_stage2.run_keys (same key -> action mapping, copied) plus: a FarmConfig of the
caller's choice (potion keys), potion pulses delivered to the mock, per-tick truth (HP / MP / platform / drinks)."""
import random
import shutil
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import smart_patrol_sim as S  # noqa: E402
from test_smart_patrol_stage2 import rig  # noqa: E402

from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.observation import Status, VitalObs  # noqa: E402
from msbot.smart_patrol.controller import Controller, SmartPatrolConfig  # noqa: E402
from msbot.smart_patrol.executor import ExecConfig, SessionLimits, SmartPatrolSession  # noqa: E402
from msbot.smart_patrol.world import State  # noqa: E402


class VitalsGame(S.SimGame):
    def __init__(self, mid, seed, hp=100.0, mp=100.0, contact_dmg=4.0, touch_px=0.7, inv_s=1.2, extra_damage=(),
                 regen_hp_per_s=0.0, regen_mp_per_s=0.0, mp_per_attack=0.0, mp_per_s=0.0, potion_hp=30.0,
                 potion_mp=30.0, hp_stock=100, mp_stock=100, potion_delay_s=0.3, potion_anim_s=0.7, unreadable_p=0.0,
                 unreadable=(), obs_age_s=0.0, **kw):
        super().__init__(mid, seed, **kw)
        self.v = {"hp": float(hp), "mp": float(mp)}; self.bar = dict(self.v)   # true value / displayed bar
        self.anim = {"hp": None, "mp": None}                                   # (t0, from, to) while the bar rises
        self.contact_dmg, self.touch, self.inv_s, self.inv_until = contact_dmg, touch_px, inv_s, -1.0
        self.extra = sorted(extra_damage); self.regen = {"hp": regen_hp_per_s, "mp": regen_mp_per_s}
        self.mp_per_attack, self.mp_per_s = mp_per_attack, mp_per_s
        self.amount = {"hp": potion_hp, "mp": potion_mp}; self.stock = {"hp": hp_stock, "mp": mp_stock}
        self.pot_delay, self.anim_s = potion_delay_s, potion_anim_s
        self.unread_p, self.unread_w = unreadable_p, list(unreadable)
        self.vr = random.Random(seed * 31337 + 7); self.obs_age_s = obs_age_s
        self.pending = []                                                      # (t effect, kind)
        self.drinks = []                                                       # (t, kind, had stock, on platform)
        self.contacts = 0; self.min_hp = float(hp)

    def _set(self, kind, value):
        self.v[kind] = max(0.0, min(100.0, value))
        if self.anim[kind] is None:
            self.bar[kind] = self.v[kind]

    def drink(self, kind):
        had = self.stock[kind] > 0
        self.drinks.append((self.t, kind, had, self.s.platform is not None))
        if had:
            self.stock[kind] -= 1; self.pending.append((self.t + self.pot_delay, kind))

    def observe(self):
        o, off, mv = S.SimGame.observe(self)
        unread = (self.vr.random() < self.unread_p) or any(a <= self.t < b for a, b in self.unread_w)
        hp = None if unread else VitalObs(round(self.bar["hp"], 1))
        mp = None if unread else VitalObs(round(self.bar["mp"], 1))
        o = replace(o, hp=hp, hp_status=Status.NOT_FOUND if unread else Status.OK, mp=mp)
        if self.obs_age_s:                                                     # delivered late (still < stale_s)
            o = replace(o, t=o.t - self.obs_age_s)
        return o, off, mv

    def apply(self, act):
        S.SimGame.apply(self, act)
        dt = S.TICK
        for (te, kind) in [p for p in self.pending if p[0] <= self.t]:        # a potion takes effect
            self.pending.remove((te, kind))
            frm = self.bar[kind]; self.v[kind] = min(100.0, self.v[kind] + self.amount[kind])
            self.anim[kind] = (self.t, frm, self.v[kind])
        for kind in ("hp", "mp"):                                              # the bar rises over anim_s
            a = self.anim[kind]
            if a is not None:
                f = min(1.0, (self.t - a[0]) / self.anim_s) if self.anim_s > 0 else 1.0
                self.bar[kind] = min(self.v[kind], a[1] + (a[2] - a[1]) * f)
                if f >= 1.0:
                    self.anim[kind] = None; self.bar[kind] = self.v[kind]
            if self.regen[kind]:
                self._set(kind, self.v[kind] + self.regen[kind] * dt)
        if self.mp_per_s:
            self._set("mp", self.v["mp"] - self.mp_per_s * dt)
        if act == "attack" and self.mp_per_attack:
            self._set("mp", self.v["mp"] - self.mp_per_attack)
        while self.extra and self.extra[0][0] <= self.t:
            self._set("hp", self.v["hp"] - self.extra.pop(0)[1])
        if self.contact_dmg and self.s.platform is not None and self.t >= self.inv_until:
            for m in self.mons:
                if m[1] == self.s.platform and abs(m[2] - self.s.x) <= self.touch:
                    a, b = self.w.span_at(self.s.platform, self.s.x)
                    self.s = State(platform=self.s.platform, x=min(b, max(a, self.s.x + (1.2 if self.s.x >= m[2] else -1.2))))
                    self._set("hp", self.v["hp"] - self.contact_dmg); self.contacts += 1
                    self.inv_until = self.t + self.inv_s
                    break
        for kind in ("hp", "mp"):                                              # damage shows at once on the bar
            self.bar[kind] = min(self.bar[kind], self.v[kind])
        self.min_hp = min(self.min_hp, self.v["hp"])


def run_vitals(mid, seed, seconds, farm_cfg=FarmConfig(), cfg=None, exec_cfg=ExecConfig(), game=None,
               limits=SessionLimits(max_seconds=1e9, max_climb_attempts=None), hook=None):
    """closed loop with mock HP / MP: mock game -> controller -> session (potion step included) -> real InputEngine
    (FakeKeyboard) -> keys -> mock game. Returns (game, ctl, ses, kb, recs, truth)."""
    g = game or VitalsGame(mid, seed)
    kb, es, clk, eng = rig(True)
    ctl = Controller(g.j, farm_cfg, cfg or SmartPatrolConfig(enabled=True))
    tmp = Path(tempfile.mkdtemp())
    ses = SmartPatrolSession(ctl, eng, es, tmp, exec_cfg, limits, clock=clk)
    recs, truth, n_ev, after_stop = [], [], 0, 0
    pkeys = {farm_cfg.hp_potion_key: "hp", farm_cfg.mp_potion_key: "mp"}; pkeys.pop("", None)
    for k in range(int(seconds / S.TICK)):
        clk.t = g.t
        if hook:
            hook(k, g, es)
        o, off, mv = g.observe()
        was = ses.stopped
        rec = ses.tick(o, off, mv, image=g.screen())
        eng.check_leases()
        new = kb.events[n_ev:]; n_ev = len(kb.events)
        pulsed = {k_ for e, k_ in new if e == "down"}
        if was:
            after_stop += len(pulsed)
        for key, kind in pkeys.items():
            if key in pulsed:
                g.drink(kind)
        held = kb.down_keys
        toks = [a for a in ("left", "right", "up", "down") if a in held] + (["jump"] if exec_cfg.key_jump in pulsed else [])
        act = ("+".join(toks) if len(toks) > 1 and toks != ["up", "jump"] else
               "jump_up" if toks == ["up", "jump"] else
               next((a for a, key in (("left", "left"), ("right", "right"), ("up", "up"), ("down", "down")) if key in held), None)
               or next((("tap_" + key) for key in ("left", "right") if key in pulsed), None)
               or ("attack" if exec_cfg.key_attack in pulsed else None))
        g.apply(act)
        rec.update(game_platform=g.s.platform, game_rope=g.s.rope)
        recs.append(rec); truth.append((g.t, g.v["hp"], g.v["mp"], g.s.platform is not None))
    ses.early = ses.stopped
    ses.stop(); shutil.rmtree(tmp, True)
    ses.keydowns_after_stop = after_stop; ses.keys_held_after_stop = sorted(kb.down_keys)
    return g, ctl, ses, kb, recs, truth
