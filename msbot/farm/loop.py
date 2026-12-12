"""Farm loop thread: newest Observation -> Planner -> (mode-dependent) input. See planner.py and input.py. Modes:
  off            nothing runs
  dry_run        decisions only; "attempted input" shows what WOULD be sent; nothing is sent
  movement_only  APPROACH / SEARCH walk by HOLDING the direction key with a short lease that every new decision renews
                 (smooth, human-like walking; live feedback: separate pulses looked stop-and-go). Any other decision
                 releases at once; the input watchdog releases when the lease expires, focus is lost or the E-stop
                 latches. ATTACK sends nothing.
  attack         (Gate C) movement as above + basic attacks. On ATTACK: walking keys are released; if the character
                 faces away from the target, one short direction tap turns it; otherwise one attack burst (key held
                 attack_burst_s) at most every attack_interval_s. After EVERY tap/burst nothing more is sent until an
                 observation captured AFTER it arrives (reassessment: the target may be gone, moved or out of range).
                 A target that never disappears after max_bursts_per_target bursts, or a character that does not turn
                 after max_turn_attempts taps, latches a stop (the game may not accept the key: never assumed) -
                 unless that run of taps itself shows the game took them although the facing READING stayed
                 (F-1, TURN_*: marker moved the tapped way in tap-sized steps, same floor, HP steady, no HP potion;
                 once per target until a burst is sent).
Movement is verified while walking (never assumed): the minimap marker or the character's screen x must move in the
walking direction; knockback (moving the other way) is not counted; `unconfirmed_limit` periods of no_move_s without
movement latch a stop. A character missing for `lost_stop_s` also latches a stop (death, map change or a
verification window: the bot never interacts with those); HP below min_hp_pct latches a stop (no potions yet).
Unreadable HP (D39/D47, input modes): a foreground frame without an HP reading releases every key at once and pauses;
more than HP_UNREADABLE_MAX_S of continuously unreadable foreground HP latches a stop."""
import logging
import threading
import time
from collections import deque
from dataclasses import dataclass, field

from .ground import GroundTracker
from .input import stop_accepting, stop_text
from .planner import Decision, Planner, State

log = logging.getLogger("msbot.farm")
MIN_SCREEN_PX = 4.0             # character screen-x change that also proves movement (camera not following)
TARGET_TRACK_PX = 40.0          # attacked monster within this screen distance of the last one = same target
KNOCKBACK_SCREEN_PX = 12.0      # screen move the other way that counts as knockback (live: camera drift ~5-7 px)
HP_UNREADABLE_MAX_S = 1.0       # D39 (validated in the e2e HpGuard): unreadable foreground HP longer than this latches
SAFETY_STALE_S = 0.75    # UI-side safety checks older than this in an input mode -> latched stop (0.5 s cadence + margin)
# F-1 (owner-approved 2026-12-12; S6 Henesys Hunting Ground II: a FALSE 'character does not turn' stop - the head
# template kept reading one facing at one spot while the taps reached the game). When max_turn_attempts taps did not
# change the facing READING, the stop is skipped only on evidence that the game TOOK the taps: the raw minimap marker
# moved the tapped way, by a tap-sized amount in tap-sized steps, on the same floor, with HP readable and steady and no
# HP potion sent or pending during the run (a knock-back also moves the character, and it comes with damage; a potion
# or regeneration could hide that damage). Judged on EVERY observation the gate saw during the run, not only on its two
# ends (a single push, a hop). At most one acceptance per target until an attack burst is sent. A position change
# alone is never proof, and the recognized character's screen position is never evidence (it is the reading in doubt).
# A rejection is always the pre-F-1 behaviour (the stop). PROVISIONAL values; units: local minimap px of the raw
# marker, HP percentage points, seconds.
TURN_MOVE_MIN_PX = 1.0          # net marker movement the tapped way since the run's first tap: at least this
TURN_MOVE_MAX_PER_TAP_PX = 3.0  # ... at most this per tap, and per step between two observations (more = pushed or
#                                 sliding, not a tap; a walk's tail of more than this after the first tap = the stop)
TURN_DY_MAX_PX = 0.5            # vertical marker change from the first tap, at every observation (same floor)
TURN_HP_TOL = 0.5               # HP never this much below the run's highest reading so far (no damage)
TURN_RUN_MAX_S = 3.0            # capture time, first tap's observation -> the judged one, at most (fresh, compact)


@dataclass
class _TurnRun:
    """F-1: passive record of one run of turn taps, taken from the observation its FIRST tap was decided on; every
    later gate call of the run adds its observation as a sample (FarmLoop._track_turn_run)."""
    direction: str              # the run's tap direction
    t: float                    # that observation's capture time
    marker: tuple               # its local minimap marker (x, y), or None
    rect: tuple                 # its minimap rect, or None
    hp: float                   # its HP percent, or None
    potions: int                # FarmStatus.hp_potions at that tap
    hp_max: float = None        # highest HP read since (from the first tap's)
    last: tuple = None          # the previous sample's marker (from the first tap's)
    why: str = ""               # set: this run is no evidence (the first rule a sample broke, or taps both ways)


def _rect(o):
    m = getattr(o, "minimap", None)
    return m.rect if m is not None else None


@dataclass
class FarmStatus:
    mode: str = "off"
    running: bool = False
    state: str = "-"
    reason: str = ""
    target: str = "-"
    attempted: str = "-"
    stopped_reason: str = ""
    pulses: int = 0
    confirmed: int = 0
    unconfirmed_streak: int = 0
    latency_ms: deque = field(default_factory=lambda: deque(maxlen=200))     # observation capture -> key-down
    attacks: int = 0                # attack bursts sent (Gate C)
    turns: int = 0                  # turn taps sent
    target_bursts: int = 0          # bursts on the current target
    potion: str = "-"               # H1: last potion decision (status text)
    hp_potions: int = 0             # potion taps sent
    mp_potions: int = 0
    facing_assumed: int = 0         # F-1: tap runs accepted as taken by the game although the facing reading stayed


class FarmLoop:
    def __init__(self, get_obs, cfg, engine=None, estop=None, notify=None, clock=time.monotonic, safety_age=None):
        """get_obs() -> newest Observation (or None); engine: InputEngine (required for movement_only).
        safety_age() -> seconds since the UI-side safety checks (Lie Detector, map guard) last ran, or None if never
        (see SAFETY_STALE_S)."""
        self.get_obs, self.cfg, self.engine, self.estop = get_obs, cfg, engine, estop
        self.safety_age = safety_age
        self.notify = notify or (lambda msg: None)
        self.clock = clock
        self.planner = Planner(cfg)
        self.status = FarmStatus()
        self._lock = threading.Lock(); self._stop = threading.Event(); self._thread = None
        self._move_run = None           # (direction, marker_x, screen_x, t) since the walk / last confirmation
        self._last_seen = None          # last time the character was seen while running
        self._background = False        # B2: last frame had the game NOT in front (unavailable information)
        self._hp_unread_since = None    # D47: start of the current run of unreadable-HP foreground frames
        self.ground = GroundTracker(cfg.slope_max, cfg.fall_tol_px, cfg.slope_step_px)
        self._reset_attack(); self._reset_potions()

    def _reset_potions(self):
        self._pot = {"hp": None, "mp": None}          # pending potion: [sent clock time, bar % before, peak since]
        self._pot_fails = {"hp": 0, "mp": 0}          # potions in a row that did not raise the bar
        self._pot_off = set()                         # kinds switched off for this run (MP out of potions)

    def _reset_attack(self):
        self._atk_x = None              # screen x of the target being attacked (same target = within TARGET_TRACK_PX)
        self._atk_bursts = 0; self._atk_turns = 0
        self._last_burst_t = None       # clock time of the last attack burst (cooldown)
        self._burst_dir = None          # direction the last burst was aimed (= facing while the swing pose lasts)
        self._turn_t = None             # clock time of the last turn tap (facing judged only after turn_settle_s)
        self._turn_dir = None           # direction of that tap (no turning straight back within turn_commit_s)
        self._tap_from = None           # observed facing when it was sent (a changed facing = the tap worked)
        self._last_key_t = None         # clock time of the last tap/burst: act again only on a LATER observation
        self._turn_run = None           # F-1: the open tap run's evidence record (_TurnRun), from its first tap
        self._assumed = None            # F-1: (direction, until clock time) after an accepted tap run (_facing)
        self._accept_used = False       # F-1: a tap run was accepted on this target and no burst was sent since

    # ---- control (UI thread)
    def start(self, mode):
        if mode not in ("dry_run", "movement_only", "attack"):
            raise ValueError(f"mode {mode!r} is not available in this build")
        if mode in ("movement_only", "attack") and self.engine is None:
            raise ValueError(f"{mode} needs an input engine")
        self.stop("restart")
        self.planner.reset(); self._move_run = None; self._last_seen = self.clock(); self._reset_attack()
        self._reset_potions()
        self._background = False; self._hp_unread_since = None
        self.ground.reset()
        with self._lock:
            self.status = FarmStatus(mode=mode, running=True)
        self._stop.clear()
        if mode in ("movement_only", "attack"):
            self.engine.start_watchdog()                         # releases held keys when their lease runs out
        self._thread = threading.Thread(target=self._run, name="farm-loop", daemon=True); self._thread.start()
        c = self.cfg
        log.info("farm loop started in %s mode | edges LEFT %s (y %s) .. RIGHT %s (y %s), turn %.1f px early", mode,
                 c.left_bound, c.left_bound_y, c.right_bound, c.right_bound_y, c.edge_lookahead_px)

    def stop(self, reason="stopped by user"):
        """Stuck-key Part A: the first step is the engine's `accepting` flag (no pending key-up is re-sent from here
        on, also not while the thread is joined); the stop reason names a key whose release may not have reached the
        game (input.stop_text) instead of claiming every key was released."""
        stop_accepting(self.engine)
        self._stop.set()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(2.0)
        self._thread = None
        if self.engine is not None:
            self.engine.stop_watchdog()                          # also releases every held key
        reason = stop_text(reason, self.engine)
        with self._lock:
            if self.status.running:
                self.status.running = False; self.status.stopped_reason = reason
                log.info("farm loop stopped: %s", reason)

    def snapshot(self):
        with self._lock:
            s = self.status
            return FarmStatus(s.mode, s.running, s.state, s.reason, s.target, s.attempted, s.stopped_reason, s.pulses,
                              s.confirmed, s.unconfirmed_streak, deque(s.latency_ms), s.attacks, s.turns,
                              s.target_bursts, s.potion, s.hp_potions, s.mp_potions, s.facing_assumed)

    # ---- loop (farm thread)
    def _latch(self, why):
        """Latched stop. Stuck-key Part A: the engine's `accepting` flag first (the latch does not stop the watchdog,
        as before: it keeps releasing held keys but never re-sends); the reason names any pending key (stop_text)."""
        stop_accepting(self.engine)
        log.warning("farm loop latched stop: %s", why)
        if self.engine is not None:
            self.engine.release_all()
        why = stop_text(why, self.engine)
        with self._lock:
            self.status.running = False; self.status.stopped_reason = why
        self._stop.set()
        self.notify(why)

    def _run(self):
        last_id = None
        try:
            while not self._stop.is_set():
                o = self.get_obs()
                if o is None or o.frame_id == last_id:
                    self._stop.wait(0.01); continue
                last_id = o.frame_id
                self.tick(o)
        except Exception as e:                                   # never leave a key held on an error
            log.exception("farm loop error")
            self._latch(f"error: {type(e).__name__}: {e}")

    def tick(self, o):
        """One decision on observation `o` (also called directly by tests)."""
        now = self.clock()
        estop = self.estop is not None and self.estop.latched
        d = self.planner.decide(o, now, estop, facing=self._facing(o))
        mode = self.status.mode
        if estop:
            self._latch(f"emergency stop: {self.estop.reason}")
            return d
        # Safety isolation (Option A, 2026-11-28): the Lie Detector and map-guard checks run on the UI thread. If they
        # have not run for SAFETY_STALE_S (UI not responding) - or never ran - input modes LATCH a stop (keys
        # released, fail closed). Only a new Start (all gates + the movement confirmation) resumes. Dry run sends
        # nothing and is unchanged.
        if self.engine is not None and self.safety_age is not None:
            try:
                age = self.safety_age()
            except Exception:
                age = None
            if age is None or age > SAFETY_STALE_S:
                self._latch("SAFETY CHECKS DELAYED - the Lie Detector / map checks " +
                            ("have not run yet" if age is None else f"have not run for {age:.1f}s (window not responding)") +
                            " - stopped (latched), all keys released. Press Start to continue.")
                return d
        # B2 (live 2026-11-27): while the game is NOT the foreground window the capture may show another program
        # (an obscured HP bar read as "0 %"). Such frames are UNAVAILABLE information: no HP or character-lost
        # verdict is taken from them and the planner keeps the loop PAUSED (no input). The checks resume on the first
        # fresh frame taken with the game in front; the lost-character timer restarts there. Latched stops stay.
        # The PAUSED decision itself (key release) is executed below as for any other pause.
        available = o.foreground is not False
        if not available:
            self._background = True
        elif self._background:
            self._background = False
            self._last_seen = now
        # character-lost watchdog (death, map change, verification challenge, ...): stop, never improvise
        if not available:
            pass                                                  # unavailable frame: no verdict (keys: see below)
        elif o.player is not None:
            self._last_seen = now
        elif self._last_seen is not None and now - self._last_seen > self.cfg.lost_stop_s:
            self._latch(f"character not seen for {now - self._last_seen:.1f}s - stopped (check the game: death, "
                        f"map change or a verification window?)")
            return d
        # D47 (D39 fail-safe, the rule of the validated e2e HpGuard): in the input modes a FOREGROUND frame without an
        # HP reading releases every key at once and pauses; more than HP_UNREADABLE_MAX_S of continuously unreadable
        # foreground HP latches a stop (never cleared automatically). Unavailable (background) frames are not
        # "unreadable" (B2): they break the run, and the loop is PAUSED by the planner meanwhile. Resuming needs a
        # foreground frame with a valid HP reading (the planner's own freshness checks still apply).
        # Dry run sends nothing and is unchanged.
        if not available or mode == "dry_run" or o.hp is not None:
            self._hp_unread_since = None
        else:
            if self.engine is not None:
                self.engine.release_all()
            self._move_run = None
            if self._hp_unread_since is None:
                self._hp_unread_since = now
            if now - self._hp_unread_since > HP_UNREADABLE_MAX_S:
                st = getattr(o, "hp_status", None)
                self._latch(f"HP unreadable for > {HP_UNREADABLE_MAX_S:.1f}s ({getattr(st, 'value', st)}) - stopped "
                            f"(check the game: HP bar covered, loading screen or map change?)")
                return d
            self.planner.committed = None; self.planner.last_attack_t = None    # as for any pause
            d = Decision(State.PAUSED, "HP not readable on this frame - all keys released", frame_id=o.frame_id,
                         obs_t=o.t)
            with self._lock:
                s = self.status
                s.state, s.reason, s.target = d.state.value, d.reason, "-"
                s.attempted = "nothing sent: HP not readable (keys released)"
            return d
        if available and o.hp is not None and o.hp.percent < self.cfg.min_hp_pct:
            self._latch(f"HP {o.hp.percent:.0f}% is below {self.cfg.min_hp_pct:.0f}% - stopped (potions come later)")
            return d
        if available:                                            # H1: background frames carry no valid bar (B2)
            self._potions(o, mode, now)
            if not self.status.running:                          # a potion check may have latched a stop
                return d
        if available and mode != "dry_run" and o.marker is not None:
            # live 08:58 / 09:xx: a FIXED platform height stopped on normal downhill slopes; the ground reference now
            # follows slopes and only a drop steeper than any measured slope stops (no climbing yet: never continue
            # on another level, never guess)
            walking = self.engine is not None and bool(self.engine.held & {self.cfg.key_left, self.cfg.key_right})
            fall = self.ground.update(o.marker[0], o.marker[1], walking=walking, t=o.t)
            if fall:
                self._latch(f"character dropped off the ground it was walking on: {fall} - fell? stopped; bring "
                            f"it back and start again")
                return d
        self._verify_hold(o, now)
        if not self.status.running:                              # the verification may have latched a stop:
            return d                                             # nothing may be sent after that (regression)
        attempted = "-"
        held = self.engine.held if self.engine is not None else set()
        if d.action in ("left", "right"):
            key = self.cfg.key_left if d.action == "left" else self.cfg.key_right
            if mode == "dry_run":
                attempted = f"(dry run) would walk {d.action} (hold {key})"
            elif o.marker is None:
                self.engine.release_all(); self._move_run = None
                attempted = "no minimap position: cannot verify movement - key released, nothing sent"
            else:
                r = self.engine.hold(key, self.cfg.hold_lease_s)
                if r.sent and r.t_down is not None:              # a new walk started (key-down sent now)
                    with self._lock:
                        self.status.pulses += 1
                        self.status.latency_ms.append((r.t_down - o.t) * 1000)
                    self._move_run = (d.action, o.marker[0], o.player.x, now)
                    self._atk_x = None; self._atk_bursts = self._atk_turns = 0      # walking: next target is new
                    self._burst_dir = None                                         # walking turns the character
                    self._turn_run = self._assumed = None                          # (F-1: neither carries over)
                    log.info("walk %s started (%s, dx %+.0f px) | marker x %.1f y %.1f, screen x %.0f | obs->key-down "
                             "%.0f ms", d.action, d.target.name if d.target else d.state.value.lower(), d.dx or 0,
                             o.marker[0], o.marker[1], o.player.x, (r.t_down - o.t) * 1000)
                attempted = f"walking {d.action}: {r.reason}" if r.sent else f"not sent: {r.reason}"
        elif d.keep_walking and held and not self._near_edge(o, held):
            attempted = "still walking (no new information: the lease runs on, not renewed)"
        else:
            if held and self.engine is not None:
                self.engine.release_all()
                log.info("walk stopped: %s - %s", d.state.value, d.reason)
            self._move_run = None
            if d.action == "attack":
                attempted = self._attack(o, d, mode)
        with self._lock:
            s = self.status
            s.state, s.reason, s.attempted = d.state.value, d.reason, attempted
            s.target = (f"{d.target.name} dx {d.dx:+.0f} px ({d.direction})" if d.target is not None else "-")
        return d

    def _potions(self, o, mode, now, mp_mode=None):
        """H1 (2026-12-01; reused from the `potions` branch 7ff7ece/aa560ed, logic unchanged): at most one potion tap
        per frame (HP first); each is judged on LATER frames. Off until a key is chosen (FarmConfig.hp_potion_key /
        mp_potion_key in farm.json). HP below hp_potion_pct / MP below mp_potion_pct -> ONE tap of that key on a
        usable frame (character visible, capture OK, observation <= max_obs_age_s old); then nothing more for that bar
        until it is judged: it counts as soon as a frame captured AFTER the tap reads the bar >= potion_rise_pct above
        its value at the tap (the peak since the tap); no such frame within potion_check_s = no effect. An unreadable
        bar keeps it waiting (never counted). potion_max_tries in a row without effect -> HP: latched stop (out of
        potions? wrong key?), MP: MP potions off for this run + one notice. The HP safety stop (min_hp_pct) is checked
        before and is unchanged. ASSUMPTIONS (not validated on live gameplay): the 2 % / 1.5 s confirmation.
        mp_mode (0.1.6 C2, Smart Patrol only; None = `mode`, the farm loop's own call): the MP bar's mode for this
        frame - "dry_run" judges a pending MP potion but sends none (the session's stricter MP potion row)."""
        from ..observation import CaptureStatus
        c, notes, sent_now = self.cfg, [], False
        usable = (o.player is not None and getattr(o, "capture", CaptureStatus.OK) == CaptureStatus.OK
                  and now - o.t <= c.max_obs_age_s)
        for kind, key, level in (("hp", c.hp_potion_key, c.hp_potion_pct), ("mp", c.mp_potion_key, c.mp_potion_pct)):
            if not key or kind in self._pot_off:
                continue
            m = mp_mode if kind == "mp" and mp_mode is not None else mode
            v = o.hp if kind == "hp" else o.mp
            pct = v.percent if v is not None else None
            name, pend = kind.upper(), self._pot[kind]
            if pend is not None:
                sent_t, before, peak = pend
                if pct is not None and o.t > sent_t:              # only frames captured AFTER the tap count
                    peak = pend[2] = max(peak, pct)
                if peak >= before + c.potion_rise_pct:
                    self._pot[kind] = None; self._pot_fails[kind] = 0
                    log.info("%s potion worked: %.0f%% -> %.0f%%", name, before, peak)
                elif o.t < sent_t + c.potion_check_s or pct is None:
                    notes.append(f"{name} potion sent - waiting for the bar"); continue
                else:
                    self._pot[kind] = None; self._pot_fails[kind] += 1
                    n = self._pot_fails[kind]
                    log.warning("%s potion had no visible effect within %.1fs (%.0f%% -> %.0f%%), %d in a row", name,
                                c.potion_check_s, before, peak, n)
                    if n >= c.potion_max_tries:
                        why = (f"{n} {name} potions in a row did not raise {name} ({pct:.0f}%) - out of potions or "
                               f"wrong key '{key}'?")
                        if kind == "hp":
                            self._latch(why + " - stopped"); return
                        self._pot_off.add(kind); self.notify(why + " - MP potions off until the next start")
                        notes.append("MP potions off (no effect)"); continue
            if pct is None or pct >= level or not usable:
                continue
            if sent_now:
                notes.append(f"{name} potion next (one key per frame)"); continue
            if m == "dry_run":
                notes.append(f"(dry run) would drink {name} potion ({key}) at {pct:.0f}%"); sent_now = True; continue
            r = self.engine.pulse(key, c.potion_tap_s)
            if r.sent:
                sent_now = True
                self._pot[kind] = [self.clock(), pct, pct]
                with self._lock:
                    if kind == "hp":
                        self.status.hp_potions += 1
                    else:
                        self.status.mp_potions += 1
                log.info("%s potion: key %s sent at %.0f%% (below %.0f%%)", name, key, pct, level)
                notes.append(f"{name} potion ({key}) at {pct:.0f}%")
            else:
                notes.append(f"{name} potion not sent: {r.reason}")
        with self._lock:
            self.status.potion = "; ".join(notes) if notes else "-"

    def _facing(self, o):
        """Facing used for targeting: the last burst's direction while the swing pose lasts (it misreads), else
        the direction of a tap run accepted as taken by the game (F-1: attack_pose_s from the acceptance, while the
        target is kept; ended by a tap, a walk, a target change or _reset_attack), else the observed one."""
        if o is None or o.player is None:
            return None
        if (self._last_burst_t is not None and self._burst_dir is not None
                and self.clock() - self._last_burst_t <= self.cfg.attack_pose_s):
            return self._burst_dir
        a = self._assumed
        if a is not None and self._atk_x is not None and self.clock() <= a[1]:
            return a[0]
        return o.player.facing

    def _near_edge(self, o, held):
        """No walking on old/cached data close to an edge: the 3 px early turn assumes fresh decisions there."""
        c = self.cfg
        if o.marker is None:
            return True
        mx, la = o.marker[0], 2 * c.edge_lookahead_px
        return (("right" in held and c.right_bound is not None and mx >= c.right_bound - la) or
                ("left" in held and c.left_bound is not None and mx <= c.left_bound + la))

    def _attack(self, o, d, mode, key=None, interval_s=None):
        """Gate C: one ATTACK decision -> at most ONE key action (turn tap or attack burst), then reassess.
        key / interval_s (0.1.6 C2, Smart Patrol only; None = c.key_attack / c.attack_interval_s, the farm loop's own
        call): the attack key this decision presses (the basic attack key or the resolved combat skill key, chosen by
        the session) and the least time since the last burst (the cycle of the key the LAST burst pressed). Every other
        rule of the gate is unchanged."""
        c, p = self.cfg, o.player
        atk = c.key_attack if key is None else key
        interval = c.attack_interval_s if interval_s is None else interval_s
        facing = self._facing(o)            # mid-swing the hair template reads the wrong way (recorded frames 289/294)
        turn_first = facing != d.direction
        if mode == "dry_run":
            return (f"(dry run) would tap {d.direction} to turn, then attack ({atk})" if turn_first
                    else f"(dry run) would attack {d.direction} ({atk})")
        if mode != "attack":
            return "(movement only: attacks need the 'Movement + attacks (Gate C)' mode)"
        if self._atk_x is None or abs(d.target.x - self._atk_x) > TARGET_TRACK_PX:
            self._atk_bursts = self._atk_turns = 0               # a different target
            self._turn_run = None; self._accept_used = False     # (F-1: no tap evidence carries over,
            if self._assumed is not None:                        #  nor an assumed facing: judged anew without it)
                self._assumed = None; facing = self._facing(o); turn_first = facing != d.direction
        if self._tap_from is not None and p.facing != self._tap_from:
            self._atk_turns = 0; self._tap_from = None          # the last tap DID turn (live 13:12:49: false stop)
            self._turn_run = None
        self._atk_x = d.target.x
        self._track_turn_run(o)                                  # F-1: passive (every gate call of an open run)
        with self._lock:
            self.status.target_bursts = self._atk_bursts
        if self._last_key_t is not None and o.t <= self._last_key_t:
            return "waiting for an observation captured after the last key (reassessing)"
        if self._turn_t is not None and o.t < self._turn_t + c.turn_settle_s:
            return "waiting for the turn to show on screen"
        if turn_first and self._last_burst_t is not None and self.clock() - self._last_burst_t < c.turn_after_burst_s:
            return "attack swing still playing - turning after it (the game ignores direction keys meanwhile)"
        if (turn_first and self._turn_dir is not None and d.direction != self._turn_dir and self._turn_t is not None
                and self.clock() - self._turn_t < c.turn_commit_s):
            return f"just turned {self._turn_dir} - not turning straight back (monster in front may be mid-hop)"
        note = ""                   # F-1: the acceptance's note, APPENDED to this call's burst / interval text (the
        #                             session checks and lab scripts find bursts by the 'attack burst' prefix)
        if turn_first and self._atk_turns >= c.max_turn_attempts:
            moved, why = self._turn_evidence(o, d.direction)
            if moved is None:
                log.info("turn check: no evidence that the game took the %d %s taps (%s)", self._atk_turns,
                         d.direction, why)
                self._latch(f"{self._atk_turns} turn taps did not turn the character {d.direction} (still facing "
                            f"{facing}) - the game may not accept the input; stopped")
                return "stopped: character does not turn"
            note = "; " + self._assume_facing(d.direction, facing, moved)
            facing, turn_first = d.direction, False
        if turn_first:
            key = c.key_left if d.direction == "left" else c.key_right
            r = self.engine.pulse(key, c.turn_tap_s)
            if r.sent:
                if self._atk_turns == 0:                         # F-1: the run's first tap - its evidence record
                    with self._lock:
                        pots = self.status.hp_potions
                    hp = o.hp.percent if o.hp is not None else None
                    why = ("HP unreadable at the first tap" if hp is None else
                           "an HP potion was pending at the first tap" if self._pot["hp"] is not None else
                           "no minimap marker at the first tap" if o.marker is None else "")
                    self._turn_run = _TurnRun(d.direction, o.t, o.marker, _rect(o), hp, pots, hp_max=hp,
                                              last=o.marker, why=why)
                elif self._turn_run is not None and self._turn_run.direction != d.direction:
                    self._turn_run.why = "taps were sent both ways"
                self._last_key_t = self._turn_t = self.clock(); self._atk_turns += 1
                self._turn_dir, self._tap_from = d.direction, p.facing
                self._burst_dir = None      # live 10:08:00: the old burst direction kept 'facing right' after a left tap
                self._assumed = None        # (F-1: the same for an assumed facing)
                with self._lock:
                    self.status.turns += 1
                log.info("turn %s: tap sent (facing %s, %s dx %+.0f px)", d.direction, facing, d.target.name, d.dx)
            return f"turning {d.direction} (facing {facing}): {r.reason}"
        self._atk_turns = 0; self._turn_run = None
        if self._last_burst_t is not None and self.clock() - self._last_burst_t < interval:
            return f"attack interval ({interval:.2f}s) - next burst soon" + note
        if self._atk_bursts >= c.max_bursts_per_target:
            self._latch(f"{self._atk_bursts} attack bursts and {d.target.name} is still there (dx {d.dx:+.0f} px) - "
                        f"attacks seem to have no effect (wrong attack key? not accepted by the game?); stopped")
            return "stopped: attacks have no visible effect"
        r = self.engine.pulse(atk, c.attack_burst_s)
        if r.sent:
            self._accept_used = False   # F-1: a burst went out - the next tap run on this target may be accepted again
        if r.sent and r.t_down is not None:
            # rhythm counted from key-DOWN (live: from key-up + waiting gave ~1 s instead of attack_interval_s)
            self._last_burst_t = r.t_down; self._last_key_t = self.clock(); self._atk_bursts += 1
            self._burst_dir = d.direction
            with self._lock:
                self.status.attacks += 1; self.status.target_bursts = self._atk_bursts
                self.status.latency_ms.append((r.t_down - o.t) * 1000)
            log.info("attack burst %d on %s (dx %+.0f px, facing %s, key %s) | obs->key-down %.0f ms", self._atk_bursts,
                     d.target.name, d.dx, facing, atk, (r.t_down - o.t) * 1000)
        return f"attack burst {self._atk_bursts} on {d.target.name}: {r.reason}" + note

    def _track_turn_run(self, o):
        """F-1 passive bookkeeping on every gate call while a tap run is open: its observation is a sample of the run
        (_turn_sample). The first rule a sample breaks makes the run no evidence. A run reset elsewhere (_atk_turns 0,
        e.g. by Smart Patrol's executor) has no record any more."""
        r = self._turn_run
        if r is None:
            return
        if self._atk_turns == 0:
            self._turn_run = None
        elif not r.why:
            r.why = self._turn_sample(r, o)

    def _turn_sample(self, r, o):
        """F-1: why this sample of the open run r (no fault yet: the first tap had HP and a marker) shows the run is no
        evidence, else "" (the run's highest HP and previous marker then move on). HP unreadable is reached only by a
        direct gate call: both production callers (the farm loop's tick, Smart Patrol's executor) pause on an
        unreadable HP BEFORE the gate (D47)."""
        if o.hp is None:
            return "HP unreadable during the run"
        hp = o.hp.percent
        if hp < r.hp_max - TURN_HP_TOL:
            return f"HP fell from {r.hp_max:.1f}% to {hp:.1f}% during the run (knock-back?)"
        if self._pot["hp"] is not None:                          # sent and not yet judged by _potions (pending)
            return "an HP potion was pending during the run"
        if o.marker is None:
            return "no minimap marker during the run"
        if _rect(o) != r.rect:
            return "the minimap rectangle changed during the run"
        step, dy = o.marker[0] - r.last[0], o.marker[1] - r.marker[1]
        if abs(step) > TURN_MOVE_MAX_PER_TAP_PX:
            return f"the marker moved {step:+.1f} px between two observations (pushed?)"
        if abs(dy) > TURN_DY_MAX_PX:
            return f"the marker moved {dy:+.1f} px vertically during the run"
        r.hp_max, r.last = max(r.hp_max, hp), o.marker
        return ""

    def _turn_evidence(self, o, direction):
        """F-1: (net marker movement the tapped way, "") when the open run of max_turn_attempts taps shows that the game
        took them (see TURN_*), else (None, why). The judged observation is the run's last sample (_track_turn_run ran
        on it first); its own checks below repeat those that apply to it. Never uses the recognized character's screen
        position. At most one acceptance per target until an attack burst is sent."""
        r, n = self._turn_run, self._atk_turns
        if self._accept_used:
            return None, "a tap run was already accepted on this target and no attack burst was sent since"
        if r is None:
            return None, "no record of the run's first tap"
        if r.why:
            return None, r.why
        if r.direction != direction:
            return None, f"the taps were sent {r.direction}"
        if r.marker is None or o.marker is None:
            return None, "no minimap marker at the first tap or now"
        if _rect(o) != r.rect:
            return None, "the minimap rectangle changed"
        sign = 1 if direction == "right" else -1
        dx, dy = (o.marker[0] - r.marker[0]) * sign, o.marker[1] - r.marker[1]
        if not TURN_MOVE_MIN_PX <= dx <= TURN_MOVE_MAX_PER_TAP_PX * n:
            return None, (f"marker moved {dx:+.1f} px {direction} (needs {TURN_MOVE_MIN_PX:.1f} to "
                          f"{TURN_MOVE_MAX_PER_TAP_PX * n:.1f})")
        if abs(dy) > TURN_DY_MAX_PX:
            return None, f"marker moved {dy:+.1f} px vertically"
        if r.hp is None or o.hp is None:
            return None, "HP unreadable"
        if o.hp.percent < r.hp_max - TURN_HP_TOL:
            return None, f"HP fell from {r.hp_max:.1f}% to {o.hp.percent:.1f}% (knock-back?)"
        if self._pot["hp"] is not None:
            return None, "an HP potion is pending"
        with self._lock:
            pots = self.status.hp_potions
        if pots != r.potions:
            return None, "an HP potion was sent during the run"
        if o.t - r.t > TURN_RUN_MAX_S:
            return None, f"the run took {o.t - r.t:.1f}s"
        return dx, ""

    def _assume_facing(self, direction, facing, moved):
        """F-1 acceptance: no latch and no further tap. The tapped direction is the facing for attack_pose_s
        (_facing); the next run of taps needs its own fresh evidence, and on this target a burst sent first
        (_accept_used). Returns the note appended to this call's text."""
        n = self._atk_turns
        self._assumed = (direction, self.clock() + self.cfg.attack_pose_s)
        self._atk_turns = 0; self._tap_from = None; self._turn_run = None; self._accept_used = True
        with self._lock:
            self.status.facing_assumed += 1
        log.warning("turn check: %d taps moved the minimap marker %+.1f px %s with HP steady - the facing reading (%s) "
                    "is unreliable here; attacking %s without another tap", n, moved, direction, facing, direction)
        return f"facing reading unreliable (taps moved the marker {moved:+.1f} px {direction}, HP steady)"

    def _verify_hold(self, o, now):
        """While a movement key is held, the character must visibly move in that direction: minimap marker >=
        min_move_px or screen x >= MIN_SCREEN_PX since the walk (or last confirmation) started. Moving the OTHER way
        is knockback (live 22:47): restart, not counted. No movement for no_move_s counts once; unconfirmed_limit in a
        row latch a stop (blocked, or the game does not accept the input). Never assumes a key worked."""
        run = self._move_run
        if run is None or self.engine is None:
            return
        if not self.engine.held:                                 # released by the watchdog / a pause
            self._move_run = None; return
        if o.marker is None or o.player is None:
            return
        direction, mx0, px0, t0 = run
        sign = 1 if direction == "right" else -1
        moved_map, moved_screen = (o.marker[0] - mx0) * sign, (o.player.x - px0) * sign
        if moved_map >= self.cfg.min_move_px or moved_screen >= MIN_SCREEN_PX:
            with self._lock:
                self.status.confirmed += 1; self.status.unconfirmed_streak = 0
            self._move_run = (direction, o.marker[0], o.player.x, now)
            return
        if moved_map <= -self.cfg.min_move_px or moved_screen <= -KNOCKBACK_SCREEN_PX:
            self._move_run = (direction, o.marker[0], o.player.x, now)
            log.info("walk %s: pushed back %+.1f minimap px / %+.0f screen px (knockback?) - not counted as blocked",
                     direction, moved_map, moved_screen)
            return
        if now - t0 < self.cfg.no_move_s:
            return
        with self._lock:
            self.status.unconfirmed_streak += 1
            streak = self.status.unconfirmed_streak
        self._move_run = (direction, o.marker[0], o.player.x, now)
        log.info("walk %s: no visible movement for %.1fs (%d in a row)", direction, now - t0, streak)
        if streak >= self.cfg.unconfirmed_limit:
            self._latch(f"{streak} x {self.cfg.no_move_s}s of walking had no visible effect (minimap {moved_map:+.1f} px, "
                        f"screen {moved_screen:+.0f} px) - the character is blocked or the game does not accept the input")
