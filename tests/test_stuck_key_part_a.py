"""Stuck-key P0, PART A ONLY (Levels 0 and 1; user-approved 0.1.3-perf1, 2026-12-08). Design:
C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/poc_out/p0_installed/stuck_key_20261208/CORRECTION_PROPOSAL.md revision 2.2,
section 6. OFFLINE ONLY: fake keyboards, a fake foreground and an injected KeyRegistry - nothing reaches the OS, no
Win32Keyboard is built, the process-wide REGISTRY is never used (checked after every test).

Part A REPORTS and HARDENS. It does NOT clear the 2026-12-08 incident class: when the game never comes back to the
front before the run ends, the key stays down in the game's view (asserted below, under models A / A0 / C) - only a
post-run option (Part B, NOT approved) could clear it, and Part A sends nothing after a run's stop has begun.

The harness models (stuck_key_sim.py, all HYPOTHESES) replayed through the REAL InputEngine:
  A   UIPI, silent: an event sent while an ELEVATED window is in front is dropped; SendInput returns 1.
  A0  UIPI, reported: the same drop, SendInput returns 0 (Win32Keyboard raises OSError).
  B   no drop (the code's own assumption).
  C   game-side: every event sent while the GAME is not in front is lost.
"""
import logging
import os
import threading
import time
import types
import unittest
from unittest import mock

from msbot.farm import input as INP
from msbot.farm.input import (AWAY, CHANGED, RAISED, REGISTRY, EmergencyStop, InputEngine, InputOwnedElsewhere,
                              InputRefused, KeyRegistry, PinnedGame, pending_conflict, pending_report, release_note,
                              stop_accepting, stop_text)

GAME, BOT, ELEVATED, NORMAL, NONE = "game", "this app", "admin window (elevated)", "another window", None
WINDOWS = {GAME: (100, 10, False), BOT: (200, os.getpid(), False), ELEVATED: (300, 30, True), NORMAL: (400, 40, False)}
PIDS = {h: pid for h, pid, _ in WINDOWS.values()}
G = WINDOWS[GAME][1]                       # the game window's process id (review MINOR-4: entries are bound to it)
ELEVATION = {pid: e for _, pid, e in WINDOWS.values()}
MODELS = ("A", "A0", "B", "C")


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class FastEStop(EmergencyStop):
    """pulses do not sleep (the E-stop still interrupts); `during` runs once inside the pulse (a focus switch)."""
    during = None

    def wait(self, seconds):
        if self.during is not None:
            f, self.during = self.during, None
            f()
        return self.latched


class FakeOS:
    """The modelled key state and foreground window (the harness's FakeOS, plus window handles and process ids)."""

    def __init__(self, model):
        self.model, self.fg, self.down, self.events = model, GAME, set(), []
        self.fg_calls = self.pid_calls = 0
        self.fg_script = None                        # a list of window names returned by successive foreground reads

    def hwnd(self):
        self.fg_calls += 1
        if self.fg_script:
            self.fg = self.fg_script.pop(0)
        return 0 if self.fg is None else WINDOWS[self.fg][0]

    def pid_of(self, h):
        self.pid_calls += 1
        return PIDS.get(h, 0)

    def blocked(self):
        if self.model == "B":
            return False
        if self.model == "C":
            return self.fg != GAME
        return self.fg == ELEVATED

    def inject(self, key, up):
        """the modelled SendInput count"""
        if self.blocked():
            self.events.append(("up" if up else "down", key, "DROPPED", self.fg))
            return 0 if self.model == "A0" else 1
        (self.down.discard if up else self.down.add)(key)
        self.events.append(("up" if up else "down", key, "applied", self.fg))
        return 1


class FakeKeyboard:
    """Win32Keyboard's contract without Windows: key-down only with the game in front (S1 / authorize), and _send's
    rule 'n != 1 -> OSError'. `owner` (optional): an InputOwner-like object acquired before each key-down."""

    def __init__(self, os_, owner=None):
        self.os, self.owner = os_, owner

    def down(self, key):
        if self.owner is not None and not self.owner.acquire():
            raise InputOwnedElsewhere(f"owned elsewhere: key-down {key!r} refused")
        if self.os.fg != GAME:
            raise InputRefused(f"key-down {key!r} refused: not in front")
        if self.os.inject(key, False) != 1:
            raise OSError("SendInput failed (error 0)")

    def up(self, key):
        if self.os.inject(key, True) != 1:
            raise OSError("SendInput failed (error 0): blocked by UIPI?")


class Owner:
    def __init__(self, ok=True, log=None):
        self.ok, self.held, self.log = ok, False, log

    def acquire(self):
        if self.log is not None:
            self.log.append("acquire")
        if self.ok:
            self.held = True
        return self.ok

    def release(self):
        self.held = False


def pinned(os_, authorized=None):
    return PinnedGame(WINDOWS[GAME][0], foreground=os_.hwnd, window_pid=os_.pid_of,
                      authorized=authorized or (lambda: os_.fg == GAME), elevated=lambda pid: ELEVATION.get(pid))


def rig(model="B", owner=None, reg=None, os_=None):
    os_ = os_ or FakeOS(model)
    clock, estop = Clock(), FastEStop()
    reg = reg if reg is not None else KeyRegistry(clock)
    eng = InputEngine(FakeKeyboard(os_, owner), lambda: os_.fg == GAME, estop, clock=clock, game=pinned(os_),
                      registry=reg)
    return os_, clock, estop, reg, eng


def ups(os_, since=0):
    return [e[1] for e in os_.events[since:] if e[0] == "up"]


def downs(os_, since=0):
    return [e[1] for e in os_.events[since:] if e[0] == "down"]


def away_release(model, key="right", window=ELEVATED):
    """a run (accepting) holds `key`; the focus moves to `window`; the focus pause releases it (executor.py:296 and the
    watchdog): the key-up is sent while away, so the key is PENDING."""
    os_, clock, estop, reg, eng = rig(model)
    eng.accept()
    eng.hold(key, 0.4)
    os_.fg = window
    eng.check_leases(); eng.release_all()
    return os_, clock, estop, reg, eng


class Base(unittest.TestCase):
    def setUp(self):
        self.addCleanup(self.assertFalse, REGISTRY.pending, "the process-wide registry was touched")
        self.addCleanup(self.assertFalse, REGISTRY.holders, "the process-wide registry was touched")


# ---------------------------------------------------------------------------------------------------- the rule
class TestTheRule(Base):
    """Section 1: effective only with the pinned window (hwnd AND recorded PID) in front before AND after the send and
    nothing raised; NULL = away; never 'confirmed'."""

    def test_a_key_up_with_the_game_in_front_is_not_pending(self):
        os_, clock, estop, reg, eng = rig()
        eng.hold("right", 0.4); eng.release_all()
        self.assertEqual(reg.pending, {}); self.assertEqual(reg.holders, {})

    def test_away_null_raised_and_changed_during_the_send_are_pending(self):
        for window, want in ((ELEVATED, AWAY), (BOT, AWAY), (NORMAL, AWAY), (NONE, AWAY)):
            with self.subTest(window=window):
                os_, clock, estop, reg, eng = away_release("B", window=window)
                self.assertEqual(reg.pending[("right", G)].reason, want); self.assertEqual(eng.held, set())
        os_, clock, estop, reg, eng = away_release("A0")
        self.assertEqual(reg.pending[("right", G)].reason, RAISED)
        os_, clock, estop, reg, eng = rig()
        eng.hold("right", 0.4)
        os_.fg_script = [GAME, ELEVATED]                 # time of check: in front before the send, not after
        eng.release_all()
        self.assertEqual(reg.pending[("right", G)].reason, CHANGED)

    def test_the_same_window_handle_in_another_process_is_not_the_game(self):
        os_, clock, estop, reg, eng = rig()
        eng.hold("right", 0.4)
        with mock.patch.dict(PIDS, {WINDOWS[GAME][0]: 999}):        # the handle reused by another process
            eng.release_all()
        self.assertEqual(reg.pending[("right", G)].reason, AWAY)

    def test_a_raising_in_front_check_still_sends_the_key_up_and_records_it(self):
        """Rule 12 / check F3."""
        os_, clock, estop, reg, eng = rig()
        eng.hold("right", 0.4)
        eng.game._fg = mock.Mock(side_effect=RuntimeError("boom"))
        n = len(os_.events); eng.release_all()
        self.assertEqual(ups(os_, n), ["right"]); self.assertNotIn("right", os_.down)
        self.assertEqual(eng.held, set()); self.assertEqual(reg.pending[("right", G)].reason, AWAY)
        self.assertEqual(reg.holders, {})

    def test_the_evidence_is_a_category_only(self):
        """Level 0 item 4: game / this app / other normal / other ELEVATED / unknown, never a name or title; an
        _elevated_pid failure is 'unknown'."""
        os_ = FakeOS("B"); g = pinned(os_)
        h = lambda name: WINDOWS[name][0]                                       # noqa: E731
        self.assertEqual([g.category(h(n)) for n in (GAME, BOT, NORMAL, ELEVATED)],
                         ["game", "this app", "other normal", "other ELEVATED"])
        self.assertEqual(g.category(0), "unknown")
        self.assertEqual(PinnedGame(100, os_.hwnd, os_.pid_of, elevated=lambda pid: None).category(h(NORMAL)),
                         "unknown")
        boom = mock.Mock(side_effect=OSError("access denied"))
        self.assertEqual(PinnedGame(100, os_.hwnd, os_.pid_of, elevated=boom).category(h(NORMAL)), "unknown")
        for model, window, cat in (("A", ELEVATED, "other ELEVATED"), ("B", BOT, "this app"), ("C", NORMAL,
                                                                                               "other normal")):
            with self.subTest(model=model), self.assertLogs("msbot.input", logging.WARNING) as cm:
                away_release(model, window=window)
            line = " ".join(cm.output)
            self.assertIn(f"before the send: {cat}", line); self.assertIn("SendInput returned 1", line)
            self.assertNotIn("confirmed", line.lower())
        with self.assertLogs("msbot.input", logging.WARNING) as cm:
            away_release("A0")
        self.assertIn("raised OSError", " ".join(cm.output))

    def test_an_unknown_window_or_process_is_never_usable(self):
        os_ = FakeOS("B")
        self.assertFalse(PinnedGame(0, os_.hwnd, os_.pid_of).usable)
        self.assertFalse(PinnedGame(555, os_.hwnd, os_.pid_of).usable)            # no process id
        self.assertFalse(PinnedGame(100, os_.hwnd, mock.Mock(side_effect=OSError)).usable)
        g = PinnedGame(555, os_.hwnd, os_.pid_of)
        e = InputEngine(FakeKeyboard(os_), lambda: True, FastEStop(), game=g, registry=KeyRegistry())
        self.assertIsNone(e.registry)


# ------------------------------------------------------------------------------------------- the harness models
class TestHarnessModels(Base):
    """harness/stuck_key_sim.py's incident, control and pulse scenarios, replayed through the real engine with Part A."""

    def run_end(self, eng):
        """the run's stop path at engine level (executor _stop -> release_all, app_run _end -> stop_watchdog)."""
        stop_accepting(eng); eng.release_all(); eng.stop_watchdog()

    def test_incident_is_reported_with_the_remedy_and_nothing_is_sent_after_the_stop(self):
        for model in MODELS:
            with self.subTest(model=model):
                os_, clock, estop, reg, eng = away_release(model)            # 12:27:12.6, elevated window in front
                for _ in range(50):                                          # watchdog passes while away: nothing
                    n = len(os_.events); eng.check_leases(); self.assertEqual(os_.events[n:], [])
                clock.t += 96
                self.run_end(eng)                                            # 12:28:48.9, still away
                stop_n = len(os_.events)
                text = stop_text("session time limit 300 s", eng)
                rep = pending_report(eng)
                self.assertEqual([r["key"] for r in rep], ["right"]); self.assertEqual(rep[0]["pending_s"], 96.0)
                if model == "A0":
                    self.assertIn("Windows refused the release of Right. Click the game, then press and release "
                                  "Right once.", text)
                else:
                    self.assertIn("The release of Right may not have reached the game because another window was "
                                  "in front. Click the game, then press and release Right once.", text)
                self.assertTrue(text.startswith("session time limit 300 s - Stopped. "))
                os_.fg = GAME                                                # the owner back: 30 Stop clicks, F12,
                for _ in range(30):                                          # the window close, atexit, more passes
                    eng.release_all(); eng.check_leases()
                estop.trigger("hotkey (vk 0x7B) pressed"); eng.release_all(); eng.release_all()
                self.assertEqual(os_.events[stop_n:], [], "Part A sent something after the run's stop")
                self.assertEqual(reg.keys(), {"right"})              # still reported, never cleared silently
                # Part A does NOT resolve the incident class: under A / A0 / C the key stays down in the game's view.
                self.assertEqual(sorted(os_.down), [] if model == "B" else ["right"])

    def test_control_episode_the_game_returns_during_the_run_and_the_next_pass_clears_it(self):
        for model in MODELS:
            with self.subTest(model=model):
                os_, clock, estop, reg, eng = away_release(model, window=BOT)   # 12:24:02: a normal window in front
                clock.t += 22.7; os_.fg = GAME
                n = len(os_.events); eng.check_leases()                         # the first pass with the game in front
                self.assertEqual(ups(os_, n), ["right"]); self.assertEqual(downs(os_, n), [])
                self.assertEqual(reg.pending, {}); self.assertEqual(os_.down, set())

    def test_pulse_cut_by_a_focus_switch(self):
        for model in MODELS:
            with self.subTest(model=model):
                os_, clock, estop, reg, eng = rig(model); eng.accept()
                estop.during = lambda: setattr(os_, "fg", ELEVATED)          # the focus moves during the jump
                if model == "A0":
                    with self.assertRaises(OSError):                        # escapes pulse() as today: the run stops
                        eng.pulse("alt", 0.08)
                    self.assertEqual(reg.pending[("alt", G)].reason, RAISED)      # recorded BEFORE it propagated
                    self.assertEqual((eng._pulsing, eng._lease), (set(), {}))   # rule 9: cleaned
                    self.run_end(eng)
                    os_.fg = GAME; n = len(os_.events); eng.check_leases()
                    self.assertEqual(os_.events[n:], [])                     # after the stop: reported only
                    self.assertIn("Windows refused the release of Alt", stop_text("error: OSError", eng))
                    self.assertEqual(os_.down, {"alt"})
                    continue
                self.assertTrue(eng.pulse("alt", 0.08).sent)
                self.assertEqual(reg.pending[("alt", G)].reason, AWAY)
                os_.fg = GAME; n = len(os_.events); eng.check_leases()      # back during the run: cleared
                self.assertEqual(ups(os_, n), ["alt"]); self.assertEqual(reg.pending, {}); self.assertEqual(os_.down,
                                                                                                         set())


# ---------------------------------------------------------------------------------------------- Level 1 rules
class TestLevel1Rules(Base):
    def test_rule1_a_key_down_supersedes_and_a_refused_one_leaves_it_pending(self):
        os_, clock, estop, reg, eng = away_release("C")
        os_.fg = GAME
        n = len(os_.events); eng.hold("right", 0.4)
        self.assertEqual(os_.events[n:][0][:2], ("down", "right"))         # no re-send of a key about to be pressed
        self.assertEqual(ups(os_, n), []); self.assertEqual(reg.pending, {}); self.assertEqual(eng.held, {"right"})
        os_, clock, estop, reg, eng = away_release("C")
        os_.fg = GAME
        eng.kb.down = mock.Mock(side_effect=InputRefused("S1 refused"))
        eng.stop_accepting()                                                # no re-send: only the refusal matters
        self.assertFalse(eng.hold("right", 0.4).sent)
        self.assertEqual(reg.keys(), {"right"})

    def test_rule2_a_re_send_never_cancels_a_hold_of_any_engine(self):
        os_, clock, estop, reg, old = away_release("C", key="up")
        os_.fg = GAME
        new = InputEngine(FakeKeyboard(os_), lambda: os_.fg == GAME, estop, clock=clock, game=pinned(os_),
                          registry=reg)
        new.accept()
        with reg.lock:                                                      # a stale entry next to a live hold
            reg.pending[("right", G)] = INP._Pending(0.0, AWAY)
        n = len(os_.events)
        new.hold("right", 0.4)                                              # re-sends "up" (rule 3), then presses
        self.assertEqual([e[:2] for e in os_.events[n:]], [("up", "up"), ("down", "right")])   # "right": rule 1
        with reg.lock:
            reg.pending[("right", G)] = INP._Pending(0.0, AWAY)                  # (as if left by an old engine)
        n = len(os_.events)
        old.accept(); old.reconfirm(); new.check_leases()                   # neither re-sends a key held anywhere
        self.assertEqual(os_.events[n:], [])
        self.assertEqual(new.held, {"right"}); self.assertIn("right", os_.down)

    def test_rule3_hold_set_and_pulse_re_send_before_their_first_key_down(self):
        for call in (lambda e: e.hold_set({"right"}, 0.4), lambda e: e.pulse("ctrl", 0.05)):
            os_, clock, estop, reg, eng = away_release("C", key="alt")
            os_.fg = GAME; n = len(os_.events)
            call(eng)
            ev = [e[:2] for e in os_.events[n:]]
            self.assertEqual(ev[0], ("up", "alt")); self.assertEqual(ev[1][0], "down")
            self.assertEqual(reg.pending, {})

    def test_rule4_a_conflict_with_a_still_pending_key_fails_closed(self):
        os_, clock, estop, reg, eng = away_release("C")
        os_.fg = GAME
        eng.hold("up", 0.4)                                                 # clears "right" ... make it pending again
        with reg.lock:
            reg.pending[("right", G)] = INP._Pending(0.0, RAISED)
        eng.kb.up = mock.Mock(side_effect=OSError("SendInput failed"))     # the re-send raises: still pending
        n = len(os_.events)
        r = eng.hold_set({"left", "up"}, 0.4)
        self.assertFalse(r.sent); self.assertIn("refused", r.reason)
        self.assertEqual(downs(os_, n), []); self.assertEqual(eng.held, set())   # everything released, none pressed
        r = eng.pulse("left", 0.05)
        self.assertFalse(r.sent); self.assertEqual(downs(os_, n), [])
        self.assertEqual(reg.keys(), {"right", "up"})              # (the up release raised too)
        self.assertIsNone(pending_conflict({"right"}, {"right"}))           # the same key is never a conflict
        self.assertIsNone(pending_conflict({"up"}, {"right"}))

    def test_rule5_the_watchdog_re_sends_only_in_front_and_accepting(self):
        os_, clock, estop, reg, eng = away_release("C")
        for fg in (ELEVATED, BOT, NORMAL, NONE):
            os_.fg = fg; n = len(os_.events); eng.check_leases(); self.assertEqual(os_.events[n:], [])
        os_.fg = GAME; eng.stop_accepting(); n = len(os_.events); eng.check_leases()
        self.assertEqual(os_.events[n:], [])
        eng.accept(); eng.check_leases(); self.assertEqual(ups(os_, n), ["right"])

    def test_rule5_with_keys_held_and_the_game_away_the_watchdog_only_releases(self):
        os_, clock, estop, reg, eng = away_release("C")                    # "right" pending
        os_.fg = GAME; eng.stop_accepting(); eng.hold("up", 0.4); eng.accept()
        os_.fg = ELEVATED; n = len(os_.events); eng.check_leases()
        self.assertEqual(ups(os_, n), ["up"])                               # release_all as today, nothing more

    def test_rule6_release_all_estop_f12_and_atexit_never_re_send(self):
        os_, clock, estop, reg, eng = away_release("C")
        os_.fg = GAME; n = len(os_.events)
        eng.release_all(); estop.trigger("F12"); eng.release_all()          # E-stop callback / F12 / atexit
        self.assertEqual(os_.events[n:], [])
        self.assertEqual(reg.keys(), {"right"})
        self.assertFalse(eng.reconfirm())                                   # refused while the E-stop is latched

    def test_rule6_program_exit_is_a_stop(self):
        """atexit: release_all as before, and the accepting flag cleared first - the watchdog (a daemon thread, alive
        while atexit runs) never re-sends after it."""
        os_, clock, estop, reg, eng = away_release("C")
        os_.fg = GAME; eng.hold("up", 0.4)                                  # (its rule-3 re-send clears "right")
        with reg.lock:
            reg.pending[("right", G)] = INP._Pending(0.0, AWAY)                  # pending again, the game in front
        n = len(os_.events); eng._at_exit()
        self.assertEqual([e[:2] for e in os_.events[n:]], [("up", "up")]); self.assertFalse(eng.accepting)
        n = len(os_.events); eng.check_leases(); eng.reconfirm()
        self.assertEqual(os_.events[n:], []); self.assertEqual(reg.keys(), {"right"})

    def test_rule7_an_empty_registry_makes_no_win32_call_and_an_away_pass_logs_nothing(self):
        os_, clock, estop, reg, eng = rig("C"); eng.accept()
        os_.fg_calls = os_.pid_calls = 0
        for _ in range(100):
            eng.check_leases(); eng.reconfirm()
        self.assertEqual((os_.fg_calls, os_.pid_calls), (0, 0))
        os_, clock, estop, reg, eng = away_release("C")
        with self.assertNoLogs("msbot.input", logging.DEBUG):
            for _ in range(20):
                eng.check_leases()

    def test_rule8_the_re_send_acquires_ownership_itself_or_is_skipped(self):
        """Check F2: a new run whose first request conflicts with a pending key acquires ownership through the re-send,
        re-sends, then presses; refused ownership skips the re-send and the key-down is refused too, as today."""
        calls = []
        os_ = FakeOS("C"); reg = KeyRegistry(Clock())
        with reg.lock:
            reg.pending[("right", G)] = INP._Pending(0.0, AWAY)
        owner = Owner(True, calls)
        _, clock, estop, reg, eng = rig("C", owner=owner, reg=reg, os_=os_); eng.accept()
        r = eng.hold("left", 0.4)
        self.assertTrue(r.sent, r.reason)
        self.assertEqual([e[:2] for e in os_.events], [("up", "right"), ("down", "left")])
        self.assertEqual(calls[0], "acquire")
        os_ = FakeOS("C"); reg = KeyRegistry(Clock())
        with reg.lock:
            reg.pending[("right", G)] = INP._Pending(0.0, AWAY)
        _, clock, estop, reg, eng = rig("C", owner=Owner(False), reg=reg, os_=os_); eng.accept()
        self.assertFalse(eng.hold("up", 0.4).sent)
        self.assertEqual(os_.events, []); self.assertEqual(reg.keys(), {"right"})

    def test_rule9_a_raising_pulse_key_up_is_pending_and_cleaned(self):
        os_, clock, estop, reg, eng = rig("B"); eng.accept()
        eng.kb.up = mock.Mock(side_effect=OSError("SendInput failed"))
        with self.assertRaises(OSError):
            eng.pulse("alt", 0.05)
        self.assertEqual(reg.pending[("alt", G)].reason, RAISED)
        self.assertEqual((eng.held, eng._pulsing, eng._lease), (set(), set(), {}))

    def test_reconfirm_never_presses_and_never_releases_a_key_it_did_not_press(self):
        os_, clock, estop, reg, eng = rig("C"); eng.accept()
        eng.hold("up", 0.4); n = len(os_.events)
        for _ in range(10):
            eng.reconfirm(); eng.check_leases()
        self.assertEqual(downs(os_, n), [])
        self.assertTrue(set(ups(os_, n)) <= {"up"})                         # only its own lease expiry, if any
        os_, clock, estop, reg, eng2 = away_release("C")
        eng2.kb.down = mock.Mock(side_effect=AssertionError("key-down from reconfirm"))
        os_.fg = GAME; n = len(os_.events)
        self.assertEqual(eng2.reconfirm(), ["right"])
        self.assertEqual([e[:2] for e in os_.events[n:]], [("up", "right")]); self.assertEqual(reg.pending, {})


# ---------------------------------------------------------------------------- after the stop began (re-review B1)
class TestNoReSendAfterTheStopBegan(Base):
    """Every stop path clears `accepting` first; a pending key is then never re-sent (only the stop's own releases of
    held keys happen, as today)."""

    def pending_in_front(self):
        os_, clock, estop, reg, eng = away_release("C")
        os_.fg = GAME
        return os_, clock, estop, reg, eng

    def assert_nothing_more(self, os_, eng, reg):
        n = len(os_.events)
        for _ in range(5):
            eng.check_leases(); eng.reconfirm()
        self.assertEqual(os_.events[n:], []); self.assertEqual(reg.keys(), {"right"})
        self.assertFalse(eng.accepting)

    def test_stop_watchdog_and_the_estop_callback(self):
        os_, clock, estop, reg, eng = self.pending_in_front()
        eng.stop_watchdog(); self.assert_nothing_more(os_, eng, reg)
        os_, clock, estop, reg, eng = self.pending_in_front()
        estop.trigger("F12"); estop.reset()                               # latched while it ran: refused; the flag
        n = len(os_.events); eng.release_all()                            # is the run's: the run's stop clears it
        self.assertEqual(os_.events[n:], [])

    def test_a_watchdog_pass_already_in_progress(self):
        os_, clock, estop, reg, eng = self.pending_in_front()
        orig = eng.game.authorized

        def authorized():                                                 # the pass is past its unlocked checks
            ok = orig()
            eng.stop_watchdog()                                           # ... when the stop begins
            return ok
        eng.game.authorized = authorized
        n = len(os_.events); eng.check_leases()
        self.assertEqual(os_.events[n:], []); self.assertEqual(reg.keys(), {"right"})

    def test_farm_loop_latch_and_stop(self):
        from msbot.farm.config import FarmConfig
        from msbot.farm.loop import FarmLoop
        for how in ("latch", "stop"):
            with self.subTest(how=how):
                os_, clock, estop, reg, eng = self.pending_in_front()
                loop = FarmLoop(lambda: None, FarmConfig(), engine=eng, estop=estop, clock=clock)
                loop.status.running = True
                if how == "latch":
                    loop._latch("HP 20% is below 30% - stopped (potions come later)")
                else:
                    loop.stop("stopped by user (STOP FARM)")
                self.assert_nothing_more(os_, eng, reg)
                self.assertIn("The release of Right may not have reached the game", loop.status.stopped_reason)

    def test_the_legacy_latch_keeps_its_watchdog_releasing_but_never_re_sending(self):
        from msbot.farm.config import FarmConfig
        from msbot.farm.loop import FarmLoop
        os_, clock, estop, reg, eng = self.pending_in_front()
        loop = FarmLoop(lambda: None, FarmConfig(), engine=eng, estop=estop, clock=clock)
        loop.status.running = True
        eng._accepting = False; eng.hold("up", 0.4); eng._accepting = True
        loop._latch("x")
        clock.t += 5; n = len(os_.events); eng.check_leases()              # its watchdog still runs (as today)
        self.assertEqual(ups(os_, n), [])                                   # (latch already released "up")
        self.assertEqual(reg.keys(), {"right"})


class TestExecutorStopPaths(Base):
    """Check F1: _stop, the LATCHED intent and the exception handler all clear the flag (the ONE setter), before the
    next watchdog pass."""

    def session(self):
        import sys
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).parent))
        import smart_patrol_sim as SIM
        from msbot.farm.config import FarmConfig
        from msbot.smart_patrol.controller import Controller, SmartPatrolConfig
        from msbot.smart_patrol.executor import ExecConfig, SessionLimits, SmartPatrolSession
        g = SIM.SimGame("100040000", 1)
        os_, clock, estop, reg, eng = away_release("C")
        os_.fg = GAME
        ctl = Controller(g.j, FarmConfig(), SmartPatrolConfig(enabled=True))
        ses = SmartPatrolSession(ctl, eng, estop, None, ExecConfig(), SessionLimits(max_seconds=1e9), clock=clock)
        clock.t = g.t
        return g, ses, os_, reg, eng

    def tick(self, g, ses):
        o, off, mv = g.observe()
        return ses.tick(o, off, mv)

    def check(self, os_, reg, eng):
        self.assertFalse(eng.accepting)
        n = len(os_.events); eng.check_leases(); eng.reconfirm()
        self.assertEqual(os_.events[n:], []); self.assertEqual(reg.keys(), {"right"})

    def test_stop(self):
        g, ses, os_, reg, eng = self.session()
        ses._stop("session time limit 300 s"); self.check(os_, reg, eng)
        g, ses, os_, reg, eng = self.session()
        ses.stop(); self.check(os_, reg, eng)

    def test_latched_intent(self):
        g, ses, os_, reg, eng = self.session()
        ses.ctl._latch("test latch")
        rec = self.tick(g, ses)
        self.assertEqual(rec["sent"], "latched: keys released"); self.assertEqual(ses.stopped, "test latch")
        self.check(os_, reg, eng)

    def test_exception_handler(self):
        g, ses, os_, reg, eng = self.session()
        ses.ctl.tick = mock.Mock(side_effect=ValueError("boom"))
        rec = self.tick(g, ses)
        self.assertEqual(rec["sent"], "error: keys released"); self.assertTrue(ses.stopped.startswith("error"))
        self.check(os_, reg, eng)

    def test_the_setter_is_the_only_writer(self):
        import ast
        from pathlib import Path
        import msbot.smart_patrol.executor as EX
        src = Path(EX.__file__).read_text(encoding="utf-8")
        writes = [n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Attribute) and n.attr == "_stopped"
                  and isinstance(n.ctx, ast.Store)]
        self.assertEqual(len(writes), 1)                                    # inside the setter only


# --------------------------------------------------------------------------------------------- M2, M1, M-a
class TestEnginesAndThreads(Base):
    def test_two_engines_old_callbacks_send_nothing_and_the_new_run_clears_the_old_entry(self):
        os_, clock, estop, reg, old = away_release("C")                     # old run: "right" pending, then stopped
        old.stop_watchdog()
        os_.fg = GAME
        new = InputEngine(FakeKeyboard(os_), lambda: os_.fg == GAME, estop, clock=clock, game=pinned(os_),
                          registry=reg)
        new.accept()
        new.hold("right", 0.4)                                              # the new run presses it: supersedes
        n = len(os_.events)
        estop.trigger("F12 on the old engine's callback"); estop.reset()  # every engine's release_all is registered
        self.assertEqual(ups(os_, n), ["right"])                           # only the NEW engine's own held key
        old.release_all()                                                    # the old engine's atexit callback
        self.assertEqual(ups(os_, n), ["right"])
        os_, clock, estop, reg, old = away_release("C")
        old.stop_watchdog(); os_.fg = GAME
        new = InputEngine(FakeKeyboard(os_), lambda: os_.fg == GAME, estop, clock=clock, game=pinned(os_),
                          registry=reg)
        new.start_watchdog(3600)                                           # a new run: its first pass clears it
        try:
            n = len(os_.events); new.check_leases()
        finally:
            new.stop_watchdog()
        self.assertEqual(ups(os_, n), ["right"]); self.assertEqual(reg.pending, {})

    def test_watchdog_reconfirm_against_hold_set_on_the_run_thread(self):
        """Review M1: no hold is ever cancelled, no key-down lost (repeated, the real watchdog thread)."""
        for i in range(150):
            os_, clock, estop, reg, eng = away_release("C", key="right" if i % 2 else "alt")
            os_.fg = GAME
            eng.start_watchdog(0.0005)
            try:
                want = {"right"} if i % 3 else {"left", "up"}
                if i % 2 and "left" in want:
                    want = {"up"}
                deadline = time.perf_counter() + 0.002 * (i % 4)
                while time.perf_counter() < deadline:
                    pass
                r = eng.hold_set(want, 0.5)
                time.sleep(0.003)                                           # several watchdog passes while holding
                held_now, down_now = eng.held, set(os_.down)
            finally:
                eng.stop_watchdog()
            self.assertTrue(r.sent, (i, r.reason))
            self.assertEqual(held_now, want, i); self.assertTrue(want <= down_now, (i, down_now))
            last = {}
            for k, ev in enumerate(os_.events):
                last.setdefault(ev[1], []).append((k, ev[0]))
            for key in want:                                                # no key-up between its down and the stop
                seq = [e for _, e in last[key]]
                self.assertEqual(seq[-2:], ["down", "up"], (i, key, seq))
            self.assertEqual(reg.pending, {}, i)

    def test_no_key_engines_never_touch_any_registry(self):
        """Re-review M-a: the no-key run's engine (RecordingKeyboard, always 'in front'), a fake keyboard with a game but
        no registry, and an unpinned engine leave the registry alone."""
        from msbot.smart_patrol import assembly
        os_, clock, estop, reg, eng = away_release("C")
        before = dict(reg.pending)
        rec = InputEngine(assembly.RecordingKeyboard(maxlen=50), lambda: True, estop, clock=clock)
        rec.accept(); rec.hold("right", 0.4); rec.release_all(); rec.check_leases(); rec.reconfirm()
        fake = InputEngine(FakeKeyboard(os_), lambda: True, estop, clock=clock, game=pinned(os_))   # no registry
        os_.fg = GAME
        fake.accept(); fake.hold("right", 0.4); os_.fg = NORMAL; fake.release_all(); fake.check_leases()
        for e in (rec, fake):
            self.assertIsNone(e.registry); self.assertIsNone(pending_report(e))
            self.assertEqual(stop_text("stopped - bot STOPPED, all keys released.", e),
                             "stopped - bot STOPPED, all keys released.")
        self.assertEqual(reg.pending, before)


# ----------------------------------------------------------------------------------------------- Level 0 texts
class TestMessages(Base):
    PANEL = ("KEY-RELEASE GUARD LOST - bot STOPPED, all keys released. Press Start to continue.",
             "game window closed - bot STOPPED, all keys released. Open the game, then press Start to continue.",
             "R-B8 native fault: session stopped (x) - bot STOPPED, all keys released. Restart the application.",
             "LAB VERIFICATION LOST (x) - bot STOPPED, all keys released. Press Start to continue.",
             "SAFETY CHECKS DELAYED - the Lie Detector / map checks have not run yet - stopped (latched), all keys "
             "released. Press Start to continue.")

    def test_no_all_keys_released_claim_with_a_pending_key_and_unchanged_without(self):
        os_, clock, estop, reg, eng = rig("B")
        for t in self.PANEL:
            self.assertEqual(stop_text(t, eng), t)                          # nothing pending: byte for byte
        os_, clock, estop, reg, eng = away_release("A")
        for t in self.PANEL:
            out = stop_text(t, eng)
            self.assertNotIn("all keys released", out.lower()); self.assertTrue(out.startswith(t.split(" - ")[0]))
            self.assertEqual(release_note(out), reg.note())
            self.assertEqual(stop_text(out, eng), out)                       # idempotent

    def test_the_note_is_worded_by_the_reason(self):
        reg = KeyRegistry(Clock())
        with reg.lock:
            reg.pending.update({("right", G): INP._Pending(0.0, AWAY), ("alt", G): INP._Pending(0.0, RAISED),
                                ("pagedown", G): INP._Pending(0.0, CHANGED)})
        self.assertEqual(reg.note(), "Stopped. The release of Page Down and Right may not have reached the game because "
                                     "another window was in front. Windows refused the release of Alt. Click the game, "
                                     "then press and release Page Down, Right and Alt once.")

    def test_the_farm_panel_notice_and_push_use_the_conditional_text(self):
        from msbot.ui import farm_panel as FP
        os_, clock, estop, reg, eng = away_release("A")
        pushed, stopped = [], []
        ns = types.SimpleNamespace(_sp={"x": 1}, _note=None, loop=types.SimpleNamespace(engine=eng),
                                   stop_farm=stopped.append, _sp_push=lambda m, sp: pushed.append(m))
        FP.FarmPanel._panel_stop(ns, self.PANEL[0])
        self.assertEqual(stopped, [self.PANEL[0]])
        self.assertNotIn("all keys released", ns._note); self.assertIn("press and release Right once", ns._note)
        self.assertEqual(pushed, [ns._note])

    def test_the_pending_wording_reaches_react(self):
        from msbot.ui.shell import status_view as SV
        os_, clock, estop, reg, eng = away_release("A")
        for reason in ("session time limit 300 s", "stopped by user (STOP FARM)", self.PANEL[0]):
            snap = types.SimpleNamespace(mode="smart_patrol", running=False, state="-", reason="", target="-",
                                         stopped_reason=stop_text(reason, eng), attacks=0, pulses=0, turns=0)
            v = SV.build(True, None, snap, None, None)
            self.assertEqual((v.headline, v.tone), ("Stopped", SV.BAD), reason)
            self.assertIn("The release of Right may not have reached the game because another window was in front. "
                          "Click the game, then press and release Right once.", v.detail)
            v = SV.build(True, None, snap, None, None, "hotkey (vk 0x7B) pressed")
            self.assertEqual(v.headline, "Emergency stop"); self.assertIn("press and release Right once", v.detail)
        snap = types.SimpleNamespace(mode="smart_patrol", running=False, state="-", reason="", target="-",
                                     stopped_reason="stopped by user (STOP FARM)", attacks=0, pulses=0, turns=0)
        self.assertEqual(SV.build(True, None, snap, None, None).headline, "Connecting")   # unchanged when nothing


class TestAppRunStop(Base):
    """app_run: the stop reason (stopped_reason, carried to React) and summary.json's unconfirmed_at_stop."""

    def test_stopped_reason_and_summary(self):
        import json
        import shutil
        import tempfile
        from pathlib import Path
        import tests.test_smart_patrol_app_run_input as T
        from msbot import geometry_catalog as GC
        from msbot.smart_patrol import app_config as AC
        from msbot.smart_patrol import app_run as AR
        for pending in (False, True):
            with self.subTest(pending=pending):
                root = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, root, True)
                os_, clock, estop, reg, eng = away_release("A") if pending else rig("B")
                res = T.resolved(T.FSOE, AC.RunRequest(combat=False, hp_potions=False, native=False))
                run = AR.SmartPatrolRun(lambda: None, GC.Catalog(GC.ROOT), T.FSOE, estop, clock=clock, log_root=root)
                run.prepare(AR.INPUT_MODE, engine=eng, resolved=res)
                eng.accept()
                run.stop("stopped by user (STOP FARM)")
                self.assertFalse(eng.accepting)
                snap = run.snapshot()
                s = json.loads(next(root.rglob("summary.json")).read_text(encoding="utf-8"))
                self.assertEqual(s["end"], snap.stopped_reason)
                if pending:
                    self.assertIn("press and release Right once", snap.stopped_reason)
                    self.assertEqual([r["key"] for r in s["unconfirmed_at_stop"]], ["right"])
                    self.assertEqual(s["unconfirmed_at_stop"][0]["reason"], AWAY)
                else:
                    self.assertEqual(snap.stopped_reason, "stopped by user (STOP FARM)")
                    self.assertEqual(s["unconfirmed_at_stop"], [])


class TestStopReleasesUnchanged(Base):
    """E-stop / F12 / atexit / the run's stop: the same key events with Part A as without it (the engine without a
    registry runs exactly the code from before Part A), under every model, keys held or not, game in front or away."""

    def script(self, model, part, keys, away, stop):
        os_ = FakeOS(model); estop = FastEStop(); clock = Clock()
        if part:
            eng = InputEngine(FakeKeyboard(os_), lambda: True, estop, clock=clock, game=pinned(os_),
                              registry=KeyRegistry(clock))
        else:
            eng = InputEngine(FakeKeyboard(os_), lambda: True, estop, clock=clock)
        eng.accept()
        if keys:
            eng.hold_set(keys, 0.5)
        os_.fg = ELEVATED if away else GAME
        n = len(os_.events)
        {"estop": lambda: estop.trigger("hotkey (vk 0x7B) pressed"), "atexit": eng._at_exit,
         "stop_watchdog": eng.stop_watchdog}[stop]()
        os_.fg = GAME
        eng.release_all(); eng.release_all(); eng.check_leases()          # Stop clicks, atexit, a late pass
        return sorted(e[:2] for e in os_.events[n:]), sorted(os_.down)

    def test_identical(self):
        for model in MODELS:
            for keys in (set(), {"up"}, {"right", "up"}, {"right", "up", "ctrl"}):
                for away in (False, True):
                    for stop in ("estop", "atexit", "stop_watchdog"):
                        with self.subTest(model=model, keys=keys, away=away, stop=stop):
                            self.assertEqual(self.script(model, True, keys, away, stop),
                                             self.script(model, False, keys, away, stop))


class TestReleaseLatency(Base):
    def test_estop_release_with_the_registry_stays_within_the_existing_bound(self):
        """Rule 11: the before / after checks add a few µs per key-up; the existing 10 ms bound still holds."""
        for keys in ({"up"}, {"right", "up"}, {"right", "up", "ctrl"}):
            os_, clock, estop, reg, eng = rig("B"); eng.accept()
            eng.hold_set(keys, 0.5)
            t0 = time.perf_counter(); estop.trigger("test")
            self.assertEqual(os_.down, set()); self.assertLess((time.perf_counter() - t0) * 1000, 10)


if __name__ == "__main__":
    unittest.main()
