"""Stage 2: Smart Patrol Intents -> the EXISTING input engine (msbot.farm.input.InputEngine), plus session guards.

The executor adds NO new way of sending keys: it only calls InputEngine.hold / pulse / release_all, so every existing
guarantee stays in force - foreground check before each key-down, S1 Cosmic-lab gate (Win32Keyboard), 0.5 s leases
released by the watchdog, latched F12 emergency stop that interrupts pulses, release_all on exit.

Intent -> keys:  left / right / up / down -> hold(key, lease)   tap_left / tap_right -> pulse(key, tap_s)
                 jump_up -> hold(up) + one jump pulse at most every jump_every_s     attack -> pulse(attack key)
                 jump -> release_all + one jump pulse (rate-limited; a standing jump)
                 only if allow_attack (stage 3); otherwise released and logged   PAUSED / LATCHED / WAIT / None -> release_all
                 jump_attack (0.1.6 C3) -> only the session's gated attack (jump_attack.Sequence); refused -> nothing
Session guards (SmartPatrolSession, mirroring the farm loop's latched stops): E-stop, character lost >= lost_stop_s,
HP < min_hp_pct, HP unreadable > 1 s, stale observation -> pause, session time / climb-attempt limits, any exception
-> release_all + latched stop. The controller's own rules S1-S8 apply first. A frame taken with the game not in front
-> paused, keys released, no verdict (the farm loop's B2 rule; V1 foreground safety F6); the capture-stall, monster-
picture and no-progress stops count foreground time only (suspended, never reset, by background frames)."""
import json
import time
from dataclasses import dataclass, replace
from pathlib import Path

from ..farm.input import stop_accepting
from . import jump_attack as JA
from .occlusion import OcclusionManager
from .policy import LOCATED, MISSING, asked, filtered, snapshot
from .rope_screen import entry_hit


@dataclass(frozen=True)
class ExecConfig:
    key_left: str = "left"
    key_right: str = "right"
    key_up: str = "up"
    key_down: str = "down"
    key_jump: str = "alt"
    key_attack: str = "ctrl"
    lease_s: float = 0.5
    tap_s: float = 0.06
    jump_pulse_s: float = 0.08
    jump_every_s: float = 0.8
    attack_burst_s: float = 0.10
    attack_interval_s: float = 0.6
    allow_attack: bool = False         # stage 2: never; stage 3 only with explicit authorisation
    skill: object = None               # 0.1.6 C2 (M6.2): the resolved combat skill (skill.SkillSpec) or None - set only
                                       # by assembly.combat_extras (SKILL_ATTACK_LIVE_APPROVED) and offline tests; used
                                       # only with allow_attack, through the gated attack below
    session_keys: tuple = ()           # 0.1.6 C2 (m6): the keys this session may press (the guard's list); the skill
                                       # is used only when its key is in it (defence in depth)
    jump_attack: tuple = ()            # 0.1.6 C3 (M6.4 / M6.5): the jump attack kinds requested (jump_attack.KINDS) -
                                       # set only by offline tests today (phase B wires it); used only with
                                       # allow_attack, JUMP_ATTACK_LIVE_APPROVED and `authorize` naming "jump_attack"
    authorize: object = None           # 0.1.6 C3: the run's authorization BY NAME, (capability) -> (ok, why); None
                                       # refuses (assembly._authorized); asked at the build and before every jump attack


class Executor:
    def __init__(self, engine, cfg=ExecConfig(), clock=time.monotonic):
        self.e, self.cfg, self.clock = engine, cfg, clock
        self.last_jump = -1e9; self.last_attack = -1e9

    def apply(self, intent):
        """execute one Intent; returns a short text of what was sent (for the log)."""
        c, a = self.cfg, intent.action
        if intent.state in ("PAUSED", "LATCHED") or a is None:
            if self.e.held:
                self.e.release_all(); return "released"
            return "-"
        now = self.clock()
        keys = {"left": c.key_left, "right": c.key_right, "up": c.key_up, "down": c.key_down}
        if "+" in a:
            return self._compound(a, keys, now)
        if a in keys:
            r = self.e.hold(keys[a], c.lease_s); return f"hold {keys[a]}: {r.reason}"
        if a in ("tap_left", "tap_right"):
            self.e.release_all()
            r = self.e.pulse(keys[a[4:]], c.tap_s); return f"tap {keys[a[4:]]}: {r.reason}"
        if a == "jump_up":
            r = self.e.hold(c.key_up, c.lease_s)
            if not r.sent:
                return f"hold {c.key_up}: {r.reason}"
            if now - self.last_jump >= c.jump_every_s:
                self.last_jump = now
                j = self.e.pulse(c.key_jump, c.jump_pulse_s)       # the up key stays held (pulse is another key)
                return f"hold {c.key_up} + jump: {j.reason}"
            return f"hold {c.key_up} (jump rate-limited)"
        if a == "jump":                                             # a STANDING jump: nothing else held, one pulse
            self.e.release_all()
            if now - self.last_jump < c.jump_every_s:
                return "jump rate-limited"
            self.last_jump = now
            return f"jump: {self.e.pulse(c.key_jump, c.jump_pulse_s).reason}"
        if a == "attack":
            self.e.release_all()
            if not c.allow_attack:
                return "attack suppressed (not authorised in this stage)"
            if now - self.last_attack < c.attack_interval_s:
                return "attack: interval"
            self.last_attack = now
            r = self.e.pulse(c.key_attack, c.attack_burst_s); return f"attack: {r.reason}"
        self.e.release_all()
        return f"unknown action {a!r}: released"

    def _compound(self, a, keys, now):
        """CONCURRENT actions (D65): tokens joined by '+', e.g. 'right+up' or 'right+up+jump'. Held tokens (left, right,
        up, down) form ONE desired key set (InputEngine.hold_set: conflicting keys are refused fail-closed); 'jump' is a
        rate-limited pulse as in 'jump_up'; 'attack' stays suppressed unless authorised. Unknown tokens release all."""
        c = self.cfg; tokens = a.split("+")
        unknown = [t for t in tokens if t not in keys and t not in ("jump", "attack")]
        if unknown:
            self.e.release_all(); return f"unknown action {a!r}: released"
        held = {keys[t] for t in tokens if t in keys}
        r = self.e.hold_set(held, c.lease_s)
        if not r.sent:
            return f"hold {'+'.join(sorted(held))}: {r.reason}"
        out = [f"hold {'+'.join(sorted(held))}"]
        if "jump" in tokens:
            if now - self.last_jump >= c.jump_every_s:
                self.last_jump = now; out.append(f"jump: {self.e.pulse(c.key_jump, c.jump_pulse_s).reason}")
            else:
                out.append("jump rate-limited")
        if "attack" in tokens:
            if not c.allow_attack:
                out.append("attack suppressed (not authorised in this stage)")
            elif now - self.last_attack >= c.attack_interval_s:
                self.last_attack = now; out.append(f"attack: {self.e.pulse(c.key_attack, c.attack_burst_s).reason}")
        return "; ".join(out)


@dataclass(frozen=True)
class SessionLimits:
    max_seconds: float = 300.0
    max_climb_attempts: int = 10       # SUPERVISED TEST sessions only (bounded Stage 2 validation); None = product
                                       # behaviour (D64/D65): no session-wide cap - a failed leg is abandoned (per-rope
                                       # cooldown) and re-planned; climb timeouts, no-movement / no-progress watchdogs,
                                       # HP, lost-character, stale-data guards and the E-stop stay in force
    lost_stop_s: float = 3.0
    min_hp_pct: float = 30.0
    hp_unreadable_s: float = 1.0
    stale_s: float = 0.8
    no_move_s: float = 3.0             # backstop: a walk key held this long without marker movement -> stop
    no_progress_s: float = 120.0       # GENUINE failure: no marker movement, no level change and no attack this long
    perception_stall_s: float = 30.0   # C1: a REQUIRED perception component delivers nothing usable this long (fresh
                                       # observations; in combat sessions also monster pictures) -> latched stop + one
                                       # blocker notice, never an endless pause (ASSUMPTION: the I1 recommendation)


LD_CHECK_S = 0.5            # I1a: Lie Detector check period (as the farm panel's check, msbot/ui/farm_panel.py)
MAP_UNCONFIRMED_STOP_S = 6.0  # I1a: map not confirmed this long -> stop (= the farm panel's MAP_UNSEEN_STOP_S)


class SmartPatrolSession:
    """controller + executor + guards for ONE supervised run. tick() per new observation; stop() always cleans up.
    I1a guard parity with the farm loop / panel (2026-12-01), all latched stops with every key released:
      - Lie Detector on screen (msbot.perception.verification, checked every LD_CHECK_S on the frame given as `image`);
      - map guard: no registration of THIS map's geometry, or a score below the localizer's CARRY_MIN_FE, for
        MAP_UNCONFIRMED_STOP_S (a hidden minimap gives none; a wrong map scores <= ~0.3 - art margin <= 0.057 vs
        ART_MARGIN_OK 0.15). Dips the localizer carries (>= CARRY_MIN_FE at an unchanged offset, seen live) never stop.
        The session's own map evidence, instead of the panel's map-pack titles (HHG II / Ant Tunnel I have no lab title);
      - attacks only through the farm loop's own attack rules (facing turn first, interval, max turn taps, max bursts
        per target -> latched stop): `attack_gate`, by default a FarmLoop used ONLY for its _attack step;
      - input owned by another controller (msbot.farm.input.InputOwner) -> stop.
    H1 HP/MP recovery (2026-12-01): when farm.json chooses a potion key, the farm loop's own potion step
    (FarmLoop._potions: one tap below the level, judged on later frames, 3 ineffective HP potions -> latched stop,
    MP -> MP potions off) runs through the same never-started FarmLoop helper and the same InputEngine (one sender).
    PLATFORM ONLY: a potion is sent only in FARM / TRAVEL with the position read on a platform, and (P-12,
    2026-12-04) in a jump leg's approach to its take-off on its start platform (never from the press on, never in a
    side jump's timed run-up) - the policy's potion row (policy.permit on Controller.activity, M3.2); elsewhere the
    step still judges a pending potion but sends nothing. Off by default (no key = nothing changes).
    C1 combat-path integration (2026-12-02):
      - perception failures end in a CONTROLLED stop with a blocker record (`blocker`, the log's end row) and ONE call of
        the optional `notify(text)`: character lost, HP unreadable, map not confirmed (texts unchanged), observations
        stale for perception_stall_s, and - combat sessions only - no usable monster picture (monster_source.usable)
        for perception_stall_s. Never an endless pause, never continuing without the component;
      - a controller WAIT with keep_walking keeps exactly that held walk key on its lease (farm loop parity);
      - S7 counts from a SENT burst: the controller's ATTACK mark is withdrawn when the gate sent none;
      - the gate's target tracking also resets on a displacement or an accepted level change.
    P-10 (OFF by default, SmartPatrolConfig.located_walk): the Occlusion Recovery Manager (occlusion.py, 2026-12-04;
    option (b) of 2026-12-03 is its patrol rung) owns the per-tick character state. A tick without a recognized
    character on which the game's marker still locates it (located.py) is LOCATED, never RECOGNIZED: the navigation
    intent is suspended and only the policy's LOCATED row may send a key - the located walk in patrol, else its
    bounded marker-verified ladder (walk, the other way, 'down' only if no walk moved; never up, a jump, an attack or a
    potion). After a rung acted, the first RECOGNIZED tick reassesses (Controller.after_occlusion: an interrupted leg is
    given up, nothing reached while hidden is verified). lost_stop_s is UNCHANGED: it counts the time since the last
    RECOGNIZED tick, so 'character lost' fires at the same moment with the switch on or off. Every other tick without a
    character (MISSING) pauses with every key released, as before."""

    def __init__(self, controller, engine, estop, log_dir=None, exec_cfg=ExecConfig(), limits=SessionLimits(),
                 clock=time.monotonic, attack_gate=None, notify=None):
        self.ctl, self.engine, self.estop, self.lim, self.clock = controller, engine, estop, limits, clock
        self.notify, self.blocker = notify, None                 # C1: perception-failure stop record + one notice
        self._stale_since = None; self._mv_ok_t = clock()        # C1: perception-stall timers
        self._bg_since = None                                    # F6: start of a background run (timers suspended)
        self.ex = Executor(engine, exec_cfg, clock); self.t0 = clock(); self.stopped = None
        fc = controller.farm_cfg
        potions = bool(fc.hp_potion_key or fc.mp_potion_key)                  # H1: off unless a key is chosen
        self.potion_notes = []
        helper = attack_gate
        if helper is None and (exec_cfg.allow_attack or potions):
            from ..farm.loop import FarmLoop                 # the farm loop's own rules, never started (no thread)
            helper = FarmLoop(lambda: None, fc, engine=engine, estop=estop, clock=clock,
                              notify=self.potion_notes.append)
        self.attack_gate = helper if (exec_cfg.allow_attack or attack_gate is not None) else None
        self.potion_gate = helper if potions else None
        self.skill = None                # 0.1.6 C2 (M6.2): the skill-or-basic choice per tick (skill.SkillAttack)
        self.skill_refused = None        # m6: why a given skill was not used (the end record), else None
        if exec_cfg.allow_attack and exec_cfg.skill is not None and self.attack_gate is not None:
            from . import skill as SKILL
            gate_cfg = getattr(self.attack_gate, "cfg", fc)
            # m6 defence in depth: the live constant at build time, the key in this session's key list, usable
            if not SKILL.skill_live():
                self.skill_refused = "SKILL_ATTACK_LIVE_APPROVED is False"
            elif exec_cfg.skill.key not in tuple(exec_cfg.session_keys or ()):
                self.skill_refused = f"its key {exec_cfg.skill.key!r} is not one of this session's keys"
            else:
                self.skill_refused = SKILL.unusable(exec_cfg.skill, gate_cfg.attack_burst_s)
            if self.skill_refused is None:
                self.skill = SKILL.SkillAttack(exec_cfg.skill, fc.attack_range_px, fc.attack_interval_s,
                                               limits.stale_s, band_px=fc.attack_dy_px)
        self.jump_refused = None         # 0.1.6 C3: why requested jump attacks are not set up (the end record)
        if exec_cfg.jump_attack:
            self.jump_refused = JA.refusal(exec_cfg, self.attack_gate)
            if self.jump_refused is None:
                controller.jattack = JA.JumpAttacks(exec_cfg.jump_attack, fc.screen_px_per_minimap_px, self.ex)
        self._ld_t = None; self.map_unconfirmed_since = None
        self.lost_since = None; self.hp_bad_since = None; self.attempts = 0; self._leg = None
        self.move_ref = None                                     # (marker x, since) while a walk key is held
        self.progress_ref = None; self.last_progress = clock()   # watchdog: last marker / level change / attack
        self.events = {"abandoned": 0, "displaced": 0, "late grab": 0, "edge": 0, "step back": 0, "startup step": 0,
                       "probe": 0}
        self.orm = OcclusionManager(limits.stale_s)              # P-10: the Occlusion Recovery Manager (occlusion.py)
        self.located = self.orm.track                            # its LOCATED evidence chain (option (b), unchanged)
        self.snap = None; self._located_note = None              # M3.1: this tick's policy.Snapshot (None: not built)
        if controller.cfg.located_walk:
            self.events["located"] = 0                           # LOCATED ticks (only with the switch on)
            self.events["occlusion rung"] = 0                    # ORM ladder rungs started (walks, 'down')
        self.log = open(Path(log_dir) / "session.jsonl", "w", encoding="utf-8") if log_dir else None
        self.counts = {}
        self.profiler = None          # lab sessions: a msbot.stage_profile.StageProfiler (measurement only)

    @property
    def stopped(self):
        return self._stopped

    @stopped.setter
    def stopped(self, why):
        """The ONE place where `stopped` becomes non-None (stuck-key Part A, check F1: _stop, the LATCHED intent and the
        exception handler all assign it here). Its first step clears the engine's `accepting` flag, so no pending
        key-up is re-sent once the stop has begun. Never raises: the release that follows is never skipped."""
        if why:
            try:
                stop_accepting(self.engine)
            except Exception:                                    # pragma: no cover - a flag write under a lock
                pass
        self._stopped = why

    def _stop(self, why, component=None):
        """latched stop, every key released. component: the REQUIRED perception component that failed (C1) - recorded
        once as the session's blocker and announced once through notify (its failure never stops the stop)."""
        if self.stopped is None:
            self.stopped = why
            if component is not None and self.blocker is None:
                self.blocker = {"component": component, "reason": why, "t": round(self.clock() - self.t0, 3)}
                if self.notify is not None:
                    try:
                        self.notify(f"Smart Patrol stopped: {component} failed - {why}")
                    except Exception:
                        pass
        self.engine.release_all()
        if not self.ctl.latched:
            self.ctl._latch(why)
        return why

    def tick(self, obs, offset, monsters, fine=None, *, image=None):
        self.snap = self._located_note = None; self.refused = []   # refused: this tick's policy refusals (MINOR-4)
        rec = self._tick(obs, offset, monsters, fine, image=image)
        if getattr(obs, "player", None) is None and (self.snap is None or self.snap.identity != LOCATED):
            self.located.reset()          # P-10 (b): LOCATED is an UNBROKEN run of ticks that began at a recognition
        return rec

    def _end_background(self, now):
        """F6: a background run ends - the capture-stall, monster-picture and no-progress timers skip its time."""
        if self._bg_since is not None:
            skip = now - self._bg_since; self._bg_since = None
            self.last_progress += skip; self._mv_ok_t += skip
            if self._stale_since is not None:
                self._stale_since += skip

    def _stale(self, now):
        """A stale observation (foreground or background): paused, keys released; perception_stall_s of them stop."""
        if self._stale_since is None:
            self._stale_since = now
        if now - self._stale_since >= self.lim.perception_stall_s:            # C1: never an endless pause
            return self._w(now, None, self._stop(f"no fresh observation for {self.lim.perception_stall_s:.0f} s "
                                                 f"(capture stalled) - stopped", "capture"))
        self.ctl.interrupt_observation()
        self.engine.release_all(); return self._w(now, None, "stale observation: paused, keys released")

    def _tick(self, obs, offset, monsters, fine=None, *, image=None):
        self._reg_score = None if offset is None else offset[2]    # logged on every row of this tick (I1a map guard)
        now = self.clock()
        self.obs = obs
        self.screen_measurement = None
        self.ctl.last_loc = None  # a guard can return before localization runs for this frame

        def screen_x(leg):
            hit = entry_hit(image, obs, offset, leg, self.ctl.farm_cfg.screen_px_per_minimap_px)
            if self.screen_measurement is None:       # the leg's own probe (the tick's first ask); a second ask - the
                #                                       M1b decoy cover beside the held hit - is not the measurement
                self.screen_measurement = {"rope": leg.rope, "x": hit.x if hit else None}
            return hit.x if hit else None

        try:
            if self.stopped:
                self.engine.release_all(); return self._w(now, None, "stopped: " + self.stopped)
            if self.estop.latched:
                return self._w(now, None, self._stop(f"emergency stop: {self.estop.reason}"))
            if now - self.t0 > self.lim.max_seconds:
                return self._w(now, None, self._stop(f"session time limit {self.lim.max_seconds:.0f} s"))
            if image is not None and (self._ld_t is None or now - self._ld_t >= LD_CHECK_S):
                self._ld_t = now
                from ..perception.verification import lie_detector_on_screen
                prof = self.profiler; tok = prof.start() if prof is not None else None
                seen = lie_detector_on_screen(image)
                if tok is not None:
                    prof.stop("safety: Lie Detector check", tok)
                if seen:
                    return self._w(now, None, self._stop("LIE DETECTOR on screen - stopped; pass it by hand in the game"))
            if obs.foreground is False:
                # V1 foreground safety F6 = the farm loop's B2 rule (msbot/farm/loop.py): a frame taken with the game
                # NOT in front is UNAVAILABLE information - no key, every key released, paused. It gives no verdict:
                # the character / HP / map timers restart on the next foreground frame. The capture-stall, monster-
                # picture and no-progress timers are SUSPENDED, not reset: the background time is skipped, so their
                # foreground time adds up across background frames. The E-stop, the Lie Detector and the session time
                # limit above still apply. A background frame older than stale_s is a STALLED CAPTURE, not a focus
                # pause: it counts toward the capture-stall stop exactly as a stale foreground frame (review MINOR 1).
                self.lost_since = self.hp_bad_since = self.map_unconfirmed_since = None
                self.move_ref = None
                self.located.reset()
                if now - obs.t > self.lim.stale_s:
                    self._end_background(now)         # the fresh background time before it stays skipped
                    return self._stale(now)
                if self._bg_since is None:
                    self._bg_since = now
                self.ctl.interrupt_observation()
                self.engine.release_all(); return self._w(now, None, "game window not in front: paused, keys released")
            self._end_background(now)                     # F6: the first foreground frame after a background run
            if obs.player is None:
                if self.lost_since is None:
                    self.lost_since = now
                if now - self.lost_since >= self.lim.lost_stop_s:
                    return self._w(now, None, self._stop("character lost", "character detection"))
            else:
                self.lost_since = None
                if self.ctl.cfg.located_walk:     # P-10: where a LOCATED run may begin; after a ladder rung acted, the
                    it0 = self.orm.recognized(self.ctl, obs, offset, now)     # suspended intent is reassessed, not resumed
                    if it0 is not None:
                        if it0.recovered:
                            self.events[it0.recovered] += 1
                        self._located_note = "reacquired after an occlusion recovery: " + it0.reason
            if obs.foreground is not False:
                if obs.hp is not None and obs.hp.percent < self.lim.min_hp_pct:
                    return self._w(now, None, self._stop(f"HP {obs.hp.percent:.0f}% below {self.lim.min_hp_pct:.0f}%"))
                if obs.hp is None:
                    if self.hp_bad_since is None:
                        self.hp_bad_since = now
                    if now - self.hp_bad_since > self.lim.hp_unreadable_s:
                        return self._w(now, None, self._stop("HP unreadable", "HP bar reading"))
                else:
                    self.hp_bad_since = None
            if now - obs.t > self.lim.stale_s:
                return self._stale(now)
            self._stale_since = None
            from .localize import CARRY_MIN_FE
            if offset is not None and offset[2] >= CARRY_MIN_FE:      # confirmed, or a dip the localizer carries
                self.map_unconfirmed_since = None
            else:
                if self.map_unconfirmed_since is None:
                    self.map_unconfirmed_since = now
                if now - self.map_unconfirmed_since >= MAP_UNCONFIRMED_STOP_S:
                    return self._w(now, None, self._stop(f"map not confirmed for {MAP_UNCONFIRMED_STOP_S:.0f} s (minimap "
                                                         f"hidden or covered, or another map) - stopped",
                                                         "map registration"))
            if not self.ctl.cfg.movement_only:            # C1: combat needs the monster source (S6 freshness, one rule)
                from .monster_source import usable
                if usable(monsters, now, self.ctl.cfg.max_monster_age_s):
                    self._mv_ok_t = now
                elif now - self._mv_ok_t >= self.lim.perception_stall_s:
                    return self._w(now, None, self._stop(f"no usable monster picture for {self.lim.perception_stall_s:.0f}"
                                                         f" s (recognition stalled, failed or too slow) - stopped",
                                                         "monster recognition"))
            located = False
            if obs.player is None and self.ctl.cfg.located_walk:   # P-10, OFF by default: LOCATED (never RECOGNIZED)
                located = self.orm.unrecognized(self.ctl, obs, offset)   # or MISSING - the ORM's evidence (located.py)
                self._located_note = self.orm.note
            snap = self.snap = snapshot(obs, located)        # M3.1: the tick's ONE record (policy.py), built once here
            if snap.identity == MISSING:    # a short miss keeps observed-climb evidence (bounded by stale_s); keys released
                self.ctl.interrupt_observation(keep_s=self.lim.stale_s)
                self.engine.release_all(); return self._w(now, None, "character missing: paused, keys released")
            if not self.ctl.cfg.movement_only and obs.foreground is not False and obs.hp is None:
                # Combat sessions: the farm loop's rule (D47, msbot/farm/loop.py) - a foreground frame without an HP
                # reading releases every key at once and pauses; no attack, potion or walk on it. The stop after
                # hp_unreadable_s above is unchanged. Movement-only sessions keep their validated behaviour (they act
                # until that stop). Found 2026-12-03: recorded HHG II frames without an HP reading got attack bursts.
                self.ctl.interrupt_observation(keep_s=self.lim.stale_s)
                self.engine.release_all(); return self._w(now, None, "HP not readable: paused, keys released")
            walking = bool(self.engine.held & {self.ex.cfg.key_left, self.ex.cfg.key_right})
            if walking and obs.marker is not None:                       # backstop (existing farm-loop guarantee)
                if self.move_ref is None or abs(obs.marker[0] - self.move_ref[0]) >= 0.3:
                    self.move_ref = (obs.marker[0], now)
                elif now - self.move_ref[1] >= self.lim.no_move_s:
                    return self._w(now, None, self._stop(f"no movement for {self.lim.no_move_s:.0f} s while walking"))
            elif not walking:
                self.move_ref = None
            if obs.marker is not None and (self.progress_ref is None or
                                           abs(obs.marker[0] - self.progress_ref[0]) + abs(obs.marker[1] - self.progress_ref[1]) >= 0.5):
                self.progress_ref = obs.marker; self.last_progress = now
            if now - self.last_progress > self.lim.no_progress_s:
                return self._w(now, None, self._stop(f"no progress for {self.lim.no_progress_s:.0f} s"))
            o_ctl = obs
            if self.skill is not None:      # 0.1.6 C2 (M6.2): this tick's attack (skill or basic) BEFORE the planner
                self.skill.choose(obs, now)                      # decides: it decides with that attack's range (the
                rng = self.skill.range_px()                      # skill's data range or the basic 70 px); the
                if self.ctl.farm_cfg.attack_range_px != rng:     # vertical band and every other value are unchanged
                    self.ctl.farm_cfg = replace(self.ctl.farm_cfg, attack_range_px=rng)
            if self.attack_gate is not None and obs.player is not None:   # the farm loop's swing-corrected facing
                o_ctl = replace(obs, player=replace(obs.player, facing=self.attack_gate._facing(obs)))   # (loop.py _facing)
            if snap.identity == LOCATED:    # no character, no monsters, no screen measurement: the marker only. ONE call
                it = self.ctl.tick(obs, offset, None, now, None, located=self.orm, keep_s=self.lim.stale_s, snap=snap)
            else:                           # path (M2.2): the intent is suspended
                it = self.ctl.tick(o_ctl, offset, monsters, now, screen_x if image is not None else fine, snap=snap)
            if snap.identity == LOCATED:    # ONE record: the controller finalized this object in place (MINOR-1)
                it = filtered(it, snap, self.ctl.activity(it, combat=self.ex.cfg.allow_attack))   # LOCATED row
                self.events["located"] += 1; self.events["occlusion rung"] = self.orm.rungs
            act = self.ctl.activity(it, combat=self.ex.cfg.allow_attack)   # M3.2: the FINAL intent's facts (MINOR-2)
            if it.recovered:
                self.events[it.recovered] += 1
            if it.state == "ATTACK" or it.accepted_level_change:
                self.last_progress = now
            if self.ctl.mode != "CLIMB":
                self._leg = None  # a new approach to the same rope is another attempt
            if it.leg is not None and it.leg != self._leg and it.state == "CLIMB":
                if self._leg is None or it.leg.via is None:    # M4.2: going on along an equivalent rope = the same attempt
                    self.attempts += 1
                self._leg = it.leg
                if self.lim.max_climb_attempts is not None and self.attempts > self.lim.max_climb_attempts:
                    return self._w(now, it, self._stop(f"climb attempt limit {self.lim.max_climb_attempts}"))
            if it.state == "LATCHED":                   # the stop's first step: the setter (no re-send), then release
                self.stopped = self.stopped or it.reason; self.engine.release_all()
                return self._w(now, it, "latched: keys released")
            if self.potion_gate is not None:                             # H1: before the intent (as the farm loop)
                ok = asked(snap, "potion", act, self.refused)   # the policy's potion row (P-12 approach; never LOCATED)
                mode = ("attack" if self.ex.cfg.allow_attack else "movement_only") if ok else "dry_run"
                mp0 = self.potion_gate.status.mp_potions        # (refused: judge, send nothing)
                if ok and self.potion_gate.cfg.mp_potion_key and not asked(snap, "mp_potion", act, self.refused):
                    # 0.1.6 C2 (M6.3): the policy's MP potion row (never in a recovery episode): MP judged, none sent
                    self.potion_gate._potions(obs, mode, now, mp_mode="dry_run")
                else:
                    self.potion_gate._potions(obs, mode, now)
                if self.skill is not None and self.potion_gate.status.mp_potions > mp0:
                    self.skill.mp_potion(now)                    # the MP check never judges across an MP potion
                if self.potion_gate.status.stopped_reason:
                    return self._w(now, it, self._stop(self.potion_gate.status.stopped_reason))
            jat = it.action == JA.ACTION                 # 0.1.6 C3: a jump attack - the attack row AND its own row,
            attack = (("attack" in (it.action or "").split("+") or jat) and asked(snap, "attack", act, self.refused)
                      and (not jat or asked(snap, JA.ACTION, act, self.refused)))   # attack row
            why = JA.refused(self, it) if jat and attack else None   # C3 defence in depth: live, named, decided
            if ((it.action == "attack" or jat) and attack and why is None and self.attack_gate is not None
                    and getattr(it, "decision", None) is not None):
                seq = JA.Sequence(self, it)                      # C3: a no-op unless this tick's jump attack
                seq.prepare()                                    # release_all: no walking key during a turn tap / burst
                bursts = self.attack_gate.status.attacks
                if self._ld_t is None or now - self._ld_t > 2 * LD_CHECK_S:
                    sent = "attack refused: no recent Lie Detector check (no frame) - fail closed (D53)"
                elif self.skill is None:
                    with seq:
                        sent = self.attack_gate._attack(obs, it.decision, "attack")
                else:                                                  # 0.1.6 C2: the same gate, this tick's key
                    key, iv = self.skill.key()
                    with seq:
                        sent = self.attack_gate._attack(obs, it.decision, "attack", key=key, interval_s=iv)
                sent += seq.note
                if self.attack_gate.status.attacks == bursts:          # C1: S7 counts from a SENT burst only
                    self.ctl.no_burst()
                elif self.skill is not None:                       # the decision and the planner's own monster
                    seen = getattr(self.ctl, "planner_obs", None)      # list of THIS tick (the close strike's evidence)
                    self.skill.sent(obs, now, it.decision, seen[1] if seen is not None and seen[0] == now else None)
                if self.attack_gate.status.stopped_reason:
                    return self._w(now, it, self._stop(self.attack_gate.status.stopped_reason))
            elif jat:                                    # C3: a refused jump attack sends NOTHING (never the jump or
                self.engine.release_all(); self.ctl.no_burst()   # the attack alone; K6 fail closed)
                why = f"jump attack refused: {why}" if why else (self.refused[-1] if self.refused else
                                                                 "jump attack refused: no farm-loop decision")
                sent = f"{why} - nothing sent (fail closed)"
            else:
                before = self.engine.held
                toks = (it.action or "").split("+")
                kw = {"left": self.ex.cfg.key_left, "right": self.ex.cfg.key_right}.get(it.keep_walking)
                if kw is not None and it.action is None and before == {kw}:  # C1: exactly that walk runs on its lease
                    sent = "still walking (no new information: the lease runs on, not renewed)"
                elif self.ex.cfg.allow_attack and "attack" in toks:        # attacks ONLY through the gate above
                    #  (K6: fail closed whatever the policy said - a refused row never reaches ex.apply's attack):
                    rest = "+".join(t for t in toks if t != "attack")       # no decision / no gate -> refused
                    if rest:
                        sent = self.ex.apply(replace(it, action=rest)) + "; attack refused: no farm-loop decision"
                    else:
                        self.engine.release_all(); sent = "attack refused: no farm-loop decision - fail closed"
                else:
                    sent = self.ex.apply(it)
                g = self.attack_gate
                walk = {"left": self.ex.cfg.key_left, "right": self.ex.cfg.key_right}.get(it.action)
                if g is not None and ((walk is not None and walk in self.engine.held - before)  # a NEW walk key-down
                                      or it.state in ("TRAVEL", "CLIMB", "JUMP", "RECOVER")   # (loop.py:248-249) or
                                      or it.recovered or it.accepted_level_change):          # (C1) another position
                    g._atk_x = None; g._atk_bursts = g._atk_turns = 0; g._burst_dir = None      # left the target
            if getattr(self.engine, "owner_refused", None):             # another controller owns input (I1a)
                return self._w(now, it, self._stop(self.engine.owner_refused))
            return self._w(now, it, sent)
        except Exception as e:                                    # fail closed
            try:                                                  # the setter first (no re-send), then the release -
                self.stopped = self.stopped or f"error: {type(e).__name__}: {e}"
            finally:                                              # which runs even if the text itself raises
                self.engine.release_all()
            return self._w(now, None, "error: keys released")

    def _w(self, now, it, sent):
        L = self.ctl.last_loc; o = getattr(self, "obs", None)
        rec = {"t": round(now - self.t0, 3), "state": None if it is None else it.state,
               "marker": None if o is None or o.marker is None else [round(o.marker[0], 1), round(o.marker[1], 1)],
               "loc": None if L is None else [L.status, L.platform, None if L.x is None else round(L.x, 1), L.rope,
                                             L.height, L.reason],
               "action": None if it is None else it.action, "reason": None if it is None else it.reason,
               "sent": sent, "held": sorted(self.engine.held), "platform": None if it is None else it.platform,
               "level_change": None if it is None else it.accepted_level_change,
               "verified": None if it is None else it.verified,     # accepted climb: strict evidence present?
               "screen_rope": self.screen_measurement, "recovered": None if it is None else it.recovered,
               "player_x": None if o is None or o.player is None else round(o.player.x, 1),
               "player_y": None if o is None or o.player is None else round(o.player.feet_y, 1),   # screen feet y
               # INV-78 (measurement only): the physical x rope entries use ("mirror" / "name"), or None (head x used)
               "body_x": None if o is None or o.player is None or getattr(o.player, "body_x", None) is None
               else [round(o.player.body_x, 1), getattr(o, "body_source", "")],
               "offset": None if L is None or L.offset is None else list(L.offset),
               "leg": None if it is None or it.leg is None else [it.leg.rope, it.leg.direction, it.leg.entry, round(it.leg.x, 1)],
               "anchor": None if it is None or it.leg is None or getattr(self.ctl, "anchor", None) is None
               else round(self.ctl.anchor, 3),                                   # screen anchor of the active leg
               "climb_offset": None if getattr(self.ctl, "climb_offset", None) is None or self.ctl.climb_offset() is None
               else round(self.ctl.climb_offset(), 2),                            # this session's learned x offset
               "walk_speed": round(getattr(self.ctl, "walk_speed", 0.0), 2),     # measured walking speed (px/s)
               "reg_score": None if getattr(self, "_reg_score", None) is None else round(self._reg_score, 3)}   # I1a map guard
        ep, st = getattr(self.ctl, "episode", None), getattr(self.ctl, "stance", None)   # M2.3: the recovery episode
        rec.update(episode=None if ep is None else [ep.id, ep.cycles], stance=None if st is None else list(st))
        rec.update({"refused": list(self.refused)} if getattr(self, "refused", None) else {})   # MINOR-4; M3.3 evidence:
        rec.update({} if (wt := getattr(self.ctl, "_walked_t", None)) is None else {"walked": round(wt - self.t0, 3)})
        if self.ctl.cfg.located_walk:                                     # P-10 (b): only with the switch on
            rec["located"] = getattr(self, "_located_note", None)
        f = getattr(self.ctl, "funnel", None)                             # F0: this tick's FARM funnel (measurement)
        rec["funnel"] = f[1] if it is not None and f is not None and f[0] == now else None
        rec["goal"] = (getattr(self.ctl, "goal", None) or (None,))[0]    # F1: the monster goal of a route in progress
        gn = getattr(self.ctl, "goal_note", None)                         # INV-80 D-INV80-1 (measurement only): a goal
        rec.update({"goal_note": gn[1]} if it is not None and gn is not None and gn[0] == now else {})   # decision
        if getattr(self, "skill", None) is not None:                      # 0.1.6 C2: only with a resolved skill
            rec["skill"] = self.skill.note()
        if getattr(self.ctl, "jattack", None) is not None:                # 0.1.6 C3: only with jump attacks set up
            rec["jump_attack"] = self.ctl.jattack.take_note()
        if getattr(self, "potion_gate", None) is not None:                # H1: only when potions are configured
            g = self.potion_gate.status
            rec.update(potion=g.potion, hp_potions=g.hp_potions, mp_potions=g.mp_potions,
                       hp=None if o is None or o.hp is None else round(o.hp.percent, 1),
                       mp=None if o is None or o.mp is None else round(o.mp.percent, 1))
        self.counts[rec["state"]] = self.counts.get(rec["state"], 0) + 1
        if self.log is not None and not self.log.closed:    # stop() closed it: a later tick still reports "stopped"
            prof = getattr(self, "profiler", None); tok = prof.start() if prof is not None else None
            self.log.write(json.dumps(rec, default=str) + "\n"); self.log.flush()
            if tok is not None:
                prof.stop("recording: session log", tok)
        return rec

    def stop(self, why="stopped by the operator"):
        self._stop(why) if self.stopped is None else self.engine.release_all()
        if self.log is not None and not self.log.closed:
            end = {"end": self.stopped, "counts": self.counts, "events": self.events, "blocker": self.blocker}
            if getattr(self, "skill", None) is not None:                  # 0.1.6 C2: only with a resolved skill
                end["skill"] = self.skill.summary()
            elif getattr(self, "skill_refused", None):                   # m6: a given skill that was not used
                end["skill_refused"] = self.skill_refused
            if getattr(self.ctl, "jattack", None) is not None:            # 0.1.6 C3
                end["jump_attack"] = self.ctl.jattack.summary()
            elif getattr(self, "jump_refused", None):
                end["jump_attack_refused"] = self.jump_refused
            self.log.write(json.dumps(end) + "\n")
            self.log.close()
        return self.stopped
