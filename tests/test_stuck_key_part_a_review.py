"""Stuck-key P0, Part A: the fixes of the independent safety review (READY WITH FIXES, 2026-12-08:
C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/poc_out/perf1/REVIEW_SAFETY.md, MAJOR-1 and MINOR-1..5) and the user's audit
addendum: no user-facing text says the keys were released while one may still be down; the phone push names it first.

OFFLINE ONLY: fake keyboards and windows, injected registries (the process-wide REGISTRY is never written - checked
after every test), simulated React status inputs (status_view.build, AppFacade + StatusService JSON) and, for the
panel's pushes, the F-13 panel harness (fake game window, fake run, mocked push). Nothing reaches the OS.

Part A does NOT resolve the P0: nothing here clears a key after a run; these tests check reporting, wording and bounds.
"""
import json
import logging
import os
import sys
import time
import types
import unittest
from unittest import mock

from msbot.farm import input as INP
from msbot.farm.input import (AWAY, CHANGED, RAISED, RESEND_CAP, RESEND_LOG_S, UNREADABLE, InputEngine, KeyRegistry,
                              PinnedGame, claim_free, pending_conflict, pending_report, push_text, release_note,
                              remedy, stop_text)
from msbot.smart_patrol.app_run import NATIVE_FAULT_STOP
from msbot.ui import status_service as SS
from msbot.ui.shell import status_view as SV
from msbot.ui.shell.facade import AppFacade
from tests.test_react_shell_status import classic, farming, obs
from tests.test_stuck_key_part_a import (ELEVATED, ELEVATION, GAME, NORMAL, WINDOWS, Base, Clock, FakeKeyboard, FakeOS,
                                         FastEStop, G, away_release, downs, rig, ups)

OTHER = 99                                               # another game window's process id (MINOR-4)
RIGHT = ("The release of Right may not have reached the game because another window was in front.", "Right")
REMEDY = "Click the game, then press and release Right once."
HEAD = "KEY MAY STILL BE DOWN: Right. Click the game, then press and release Right once."
RESUMES = "The bot resumes by itself when MapleStory is in front again."
AWAY_DET = "All keys are released. " + RESUMES                        # the focus pause with nothing pending (before)
LD_MSG = "LIE DETECTOR on screen - bot STOPPED. Pass it yourself in the game, then start again."   # farm_panel.LD_MSG
# every stop reason that reaches the user (the run's own, the farm loop's latches, the panel's own stops)
STOPS = ("stopped by user (STOP FARM)",
         "session time limit 300 s",
         "LIE DETECTOR on screen - stopped; pass it by hand in the game",
         LD_MSG,
         "emergency stop: hotkey (vk 0x7B) pressed",
         "game window closed - bot STOPPED, all keys released. Open the game, then press Start to continue.",
         "KEY-RELEASE GUARD LOST - bot STOPPED, all keys released. Press Start to continue.",
         "LAB VERIFICATION LOST (the game client is connected to another server) - bot STOPPED, all keys released. "
         "Press Start to continue.",
         f"{NATIVE_FAULT_STOP} (NativeFault: access violation) - bot STOPPED, all keys released. Restart the "
         "application.",
         "HP 20% below 30%",
         "HP 20% is below 30% - stopped (potions come later)",
         "HP unreadable",
         "SAFETY CHECKS DELAYED - the Lie Detector / map checks have not run yet - stopped (latched), all keys "
         "released. Press Start to continue.",
         "character lost",
         "WRONG MAP - the game shows Henesys Hunting Ground I, but Smart Patrol runs on The Forest South of Ellinia. "
         "Bot STOPPED. Use Change map (or go back to The Forest South of Ellinia).",
         "error: ValueError: boom")
CLAIMS = ("keys released", "all keys are released", "key released", "every key released")


def pending_registry(*entries):
    reg = KeyRegistry(Clock())
    with reg.lock:
        for key, pid, why in entries or (("right", G, AWAY),):
            reg.pending[(key, pid)] = INP._Pending(0.0, why)
    return reg


def no_claim(test, text):
    low = str(text).lower()
    for c in CLAIMS:
        test.assertNotIn(c, low, text)


# --------------------------------------------------------------------------------------------------- MINOR-1
class TestMinor1UnreadableToken(Base):
    """The evidence keeps a token that cannot be opened apart from one that reads elevated; the S1 / UIPI gate's
    decision (_elevated_pid) is unchanged."""

    def test_the_categories(self):
        os_ = FakeOS("B")
        for state, want in (("elevated", "other ELEVATED"), (True, "other ELEVATED"), ("unreadable", UNREADABLE),
                            ("normal", "other normal"), (False, "other normal"), (None, "unknown")):
            g = PinnedGame(100, os_.hwnd, os_.pid_of, elevated=lambda pid, s=state: s)
            self.assertEqual(g.category(WINDOWS[NORMAL][0]), want, state)
        self.assertEqual(UNREADABLE, "other ELEVATED or token not readable")
        self.assertIs(PinnedGame(100, os_.hwnd, os_.pid_of)._elevated, INP._token_state)

    def test_the_gate_decision_is_unchanged(self):
        for state, want in (("elevated", True), ("normal", False), ("unreadable", True), (None, None)):
            with self.subTest(state), mock.patch.object(INP, "_token_state", return_value=state):
                self.assertIs(INP._elevated_pid(1234), want)

    @unittest.skipUnless(sys.platform == "win32", "Windows token read")
    def test_this_process_reads_its_own_token(self):
        """read only (no input): the real inspection of this process gives a readable state, the same decision."""
        st = INP._token_state(os.getpid())
        self.assertIn(st, ("normal", "elevated"))
        self.assertIs(INP._elevated_pid(os.getpid()), st == "elevated")

    def test_the_evidence_line_names_the_category(self):
        os_, clock, estop = FakeOS("A"), Clock(), FastEStop()
        game = PinnedGame(WINDOWS[GAME][0], foreground=os_.hwnd, window_pid=os_.pid_of,
                          authorized=lambda: os_.fg == GAME,
                          elevated=lambda pid: "unreadable" if pid == WINDOWS[ELEVATED][1] else ELEVATION.get(pid))
        eng = InputEngine(FakeKeyboard(os_), lambda: os_.fg == GAME, estop, clock=clock, game=game,
                          registry=KeyRegistry(clock))
        eng.accept(); eng.hold("right", 0.4); os_.fg = ELEVATED
        with self.assertLogs("msbot.input", logging.WARNING) as cm:
            eng.release_all()
        self.assertIn(f"before the send: {UNREADABLE}, after: {UNREADABLE}", " ".join(cm.output))


# --------------------------------------------------------------------------------------------------- MINOR-4
class TestMinor4GameProcess(Base):
    """Pending entries are bound to the game window's process id: a re-send or a key-down clears only its own game's
    entry; the report lists the others."""

    def test_another_games_entry_is_never_re_sent_or_cleared_and_is_reported(self):
        os_, clock, estop, reg, eng = away_release("C")                     # ("right", G) pending
        with reg.lock:
            reg.pending[("right", OTHER)] = INP._Pending(0.0, AWAY)
            reg.pending[("up", OTHER)] = INP._Pending(0.0, RAISED)
        os_.fg = GAME
        n = len(os_.events)
        for _ in range(10):
            eng.check_leases()
        self.assertEqual(ups(os_, n), ["right"])                            # its own entry only, once
        self.assertEqual(sorted(reg.pending), [("right", OTHER), ("up", OTHER)])
        rep = pending_report(eng)
        self.assertEqual([(r["key"], r["pid"], r["this_game"]) for r in rep], [("right", OTHER, False),
                                                                                ("up", OTHER, False)])
        self.assertIn("press and release Right and Up once.", stop_text("session time limit 300 s", eng))

    def test_only_another_games_entries_make_no_win32_call(self):
        os_, clock, estop, reg, eng = rig("C"); eng.accept()
        with reg.lock:
            reg.pending[("right", OTHER)] = INP._Pending(0.0, AWAY)
        os_.fg_calls = os_.pid_calls = 0
        for _ in range(20):
            eng.check_leases()
        self.assertEqual((os_.fg_calls, os_.pid_calls), (0, 0))

    def test_a_key_down_supersedes_only_its_own_games_entry(self):
        os_, clock, estop, reg, eng = rig("C"); eng.accept()
        with reg.lock:
            reg.pending[("right", OTHER)] = INP._Pending(0.0, AWAY)
            reg.pending[("right", G)] = INP._Pending(0.0, AWAY)
        self.assertTrue(eng.hold("right", 0.4).sent)
        self.assertEqual(sorted(reg.pending), [("right", OTHER)])

    def test_a_conflict_counts_only_this_games_entries(self):
        os_, clock, estop, reg, eng = rig("C"); eng.accept()
        with reg.lock:
            reg.pending[("right", OTHER)] = INP._Pending(0.0, AWAY)
        self.assertTrue(eng.hold("left", 0.4).sent)                         # another game's "right": no conflict
        eng.release_all()
        with reg.lock:
            reg.pending[("right", G)] = INP._Pending(0.0, RAISED)
        eng.kb.up = mock.Mock(side_effect=OSError("SendInput failed"))     # its re-send is refused: still pending
        n = len(os_.events)
        self.assertFalse(eng.hold("left", 0.4).sent)                        # rule 4, this game: fails closed
        self.assertEqual(downs(os_, n), [])
        self.assertEqual(pending_conflict({"left"}, reg.keys(G)), frozenset({"left", "right"}))
        self.assertEqual(reg.keys(OTHER), {"right"})

    def test_a_key_is_named_once_for_two_game_windows(self):
        reg = pending_registry(("right", G, AWAY), ("right", OTHER, RAISED), ("alt", G, RAISED))
        self.assertEqual(reg.note(), "Stopped. The release of Right may not have reached the game because another "
                                     "window was in front. Windows refused the release of Alt. Click the game, then "
                                     "press and release Right and Alt once.")


# --------------------------------------------------------------------------------------------------- MINOR-2
class TestMinor2BoundedReSend(Base):
    """At most RESEND_CAP key-ups per key per game-in-front episode, key-ups only; at most one evidence line per key per
    RESEND_LOG_S (the others counted); never after a stop began."""

    def refused(self):
        os_, clock, estop, reg, eng = away_release("C")                     # ("right", G) pending
        os_.fg = GAME
        eng.kb.up = mock.Mock(side_effect=OSError("SendInput failed"))     # Windows refuses every re-send (RAISED)
        return os_, clock, estop, reg, eng

    def test_the_cap_per_episode_and_a_new_episode_after_the_game_returns(self):
        os_, clock, estop, reg, eng = self.refused()
        n = len(os_.events)
        for _ in range(50):
            eng.check_leases(); eng.reconfirm()
        self.assertEqual(eng.kb.up.call_count, RESEND_CAP)
        self.assertEqual(reg.keys(), {"right"}); self.assertEqual(reg.pending[("right", G)].reason, RAISED)
        os_.fg = ELEVATED; eng.check_leases()                               # the game leaves the front ...
        os_.fg = GAME
        for _ in range(50):                                                 # ... and returns: a new episode
            eng.check_leases()
        self.assertEqual(eng.kb.up.call_count, 2 * RESEND_CAP)
        self.assertEqual(downs(os_, n), []); self.assertEqual(os_.events[n:], [])   # never a key-down
        self.assertEqual(reg.keys(), {"right"})                             # still pending, reported at the stop

    def test_a_changed_re_send_ends_the_episode(self):
        os_, clock, estop, reg, eng = away_release("C")
        os_.fg = GAME
        for i in range(RESEND_CAP + 2):
            os_.fg_script = [GAME, GAME, ELEVATED]                          # authorized, before, after: away
            eng.check_leases()
            self.assertEqual(reg.pending[("right", G)].reason, CHANGED, i)
        self.assertEqual(ups(os_).count("right"), 1 + RESEND_CAP + 2)       # never capped: each pass a new episode

    def test_the_evidence_lines_are_rate_limited(self):
        os_, clock, estop, reg, eng = self.refused()
        with self.assertLogs("msbot.input", logging.INFO) as cm:
            for _ in range(50):
                eng.check_leases()
        lines = [x for x in cm.output if "re-sent" in x]
        self.assertEqual(sum("key-up of right re-sent, raised" in x for x in lines), 1)
        self.assertEqual(sum(f"re-sent {RESEND_CAP} times" in x for x in lines), 1)
        clock.t += RESEND_LOG_S
        os_.fg = ELEVATED; eng.check_leases(); os_.fg = GAME
        with self.assertLogs("msbot.input", logging.INFO) as cm:
            for _ in range(50):
                eng.check_leases()
        first = next(x for x in cm.output if "key-up of right re-sent, raised" in x)
        self.assertIn(f"({RESEND_CAP - 1} earlier re-send(s) of this key not logged.)", first)

    def test_a_key_down_restarts_the_count_and_nothing_after_the_stop(self):
        os_, clock, estop, reg, eng = self.refused()
        for _ in range(10):
            eng.check_leases()
        self.assertEqual(eng.kb.up.call_count, RESEND_CAP)
        eng.kb.up = mock.Mock(side_effect=lambda k: os_.inject(k, True))   # Windows accepts again
        self.assertTrue(eng.hold("right", 0.4).sent)                        # a key-down supersedes: count restarts
        self.assertNotIn("right", eng._resent)
        eng.stop_watchdog()                                                 # the stop: away key-up of "right" ...
        with reg.lock:
            reg.pending[("right", G)] = INP._Pending(0.0, AWAY)             # ... (as if it had been away)
        n = len(os_.events)
        for _ in range(10):
            eng.check_leases(); eng.reconfirm()
        self.assertEqual(os_.events[n:], [])                                # after the stop began: nothing


# ------------------------------------------------------------------------------------------- texts and pushes
class TestTexts(Base):
    def test_claim_free_is_conditional(self):
        for t in ("game window not in front: paused, keys released", "latched: keys released",
                  "nothing sent: HP not readable (keys released)", "HP not readable on this frame - all keys released",
                  "no minimap position: cannot verify movement - key released, nothing sent",
                  "conflicting keys ['left', 'right'] refused - all keys released", "searching", ""):
            with self.subTest(t):
                self.assertIs(claim_free(t, None), t)                       # nothing pending: the same object
                out = claim_free(t, RIGHT)
                no_claim(self, out)
                if t and t != "searching":
                    self.assertTrue(out.endswith(f"{RIGHT[0]} {REMEDY}"), out)
                else:
                    self.assertEqual(out, t)

    def test_the_remedy_is_one_sentence_everywhere(self):
        reg = pending_registry()
        self.assertEqual(remedy("Right"), REMEDY)
        self.assertTrue(reg.note().endswith(REMEDY))
        self.assertTrue(push_text(stop_text("x", None) + " " + reg.note()).startswith(HEAD))

    def test_push_text_order_and_length(self):
        os_, clock, estop, reg, eng = away_release("A")
        for reason in STOPS:
            with self.subTest(reason):
                text = stop_text(reason, eng)
                p = push_text(text)
                self.assertTrue(p.startswith(HEAD), p)                       # the key and the remedy FIRST
                self.assertLessEqual(len(p), 140); no_claim(self, p)
                self.assertIsNone(push_text(reason))                         # no note: None (the push as before)
                whole = push_text(text, limit=None)
                self.assertTrue(whole.startswith(HEAD + " - ")); self.assertNotIn("...", whole)   # limit None
        many = pending_registry(*((k, G, AWAY) for k in ("left", "right", "up", "down", "alt", "ctrl", "pagedown")))
        p = push_text("session time limit 300 s - " + many.note())
        self.assertTrue(p.startswith("KEY MAY STILL BE DOWN: Alt, Ctrl, Down, Left, Page Down, Right and Up."), p)
        self.assertTrue(p.endswith("press and release Alt, Ctrl, Down, Left, Page Down, Right and Up once."), p)
        self.assertGreater(len(p), 140)                                     # the note is never cut by the limit


# ------------------------------------------------------------------------------------- React status (MAJOR-1)
def view(snap, reg, ob=None, estop="", labels=None, refocus=False):
    return SV.build(True, obs() if ob is None else ob, snap, None, None, estop, labels, refocus=refocus, registry=reg)


def json_view(snap, reg, ob=None, estop="", labels=None):
    """the React shell's status JSON (AppFacade.view -> StatusService) with the process-wide registry replaced."""
    c = classic(obs() if ob is None else ob)
    c.farm.loop = None if snap is None else mock.Mock(snapshot=lambda: snap)
    c.farm.labels = {k: mock.Mock(text=lambda v=v: v) for k, v in (labels or {}).items()}
    c.farm.estop = mock.Mock(latched=bool(estop), reason=estop)
    c.farm.focus_check_pending = lambda: False
    f = AppFacade(c, later=lambda ms, fn: None)
    with mock.patch.object(INP, "REGISTRY", reg):
        svc = SS.StatusService(f.view, use_timer=False)
        return json.loads(svc.tick().json)["view"]


class TestReactStatus(Base):
    """MAJOR-1 and the audit, through status_view.build and the React shell's status JSON: with a key pending no text
    says the keys are released; it names the key and the remedy. With nothing pending every text is as before."""

    def test_focus_pause(self):
        for mode in ("smart_patrol", "smart_patrol_dry", "movement_only", "dry_run"):
            for how in ("frame", "reason"):
                with self.subTest(mode=mode, how=how):
                    snap = farming(mode=mode, state="PAUSED", reason="game window not in front: paused, keys released")
                    ob = obs(foreground=False) if how == "frame" else obs()
                    v = view(snap, KeyRegistry(), ob)
                    self.assertEqual((v.headline, v.tone, v.detail), (SV.FOCUS_PAUSED, SV.WARN, AWAY_DET))
                    v = view(snap, pending_registry(), ob)
                    self.assertEqual((v.headline, v.tone, v.detail),   # N-3: mid-run the bot re-sends, no manual step
                                     (SV.FOCUS_PAUSED, SV.WARN, f"{RIGHT[0]} {SV.RESENDS}"))
                    self.assertNotIn(REMEDY, v.detail)
                    j = json_view(snap, pending_registry(), ob)
                    self.assertEqual((j["headline"], j["detail"]), (SV.FOCUS_PAUSED, v.detail)); no_claim(self, j)
                    self.assertEqual(json_view(snap, KeyRegistry(), ob)["detail"], AWAY_DET)

    def test_focus_check_and_running(self):
        v = view(farming(mode="smart_patrol"), pending_registry(), refocus=True)
        self.assertEqual(v.detail, f"No key is sent until the game is checked. {RIGHT[0]} {SV.RESENDS}")
        self.assertEqual(view(farming(mode="smart_patrol"), KeyRegistry(), refocus=True).detail,
                         "No key is sent until the game is checked.")
        for mode, suffix in (("smart_patrol", ""), ("smart_patrol_dry", "  (no-key run - no keys are pressed)"),
                             ("dry_run", "  (Practice - no keys are pressed)")):
            for snap in (farming(mode=mode), farming(mode=mode, state="PAUSED",
                                                     reason="character missing: paused, keys released")):
                with self.subTest(mode=mode, state=snap.state):
                    before = view(snap, KeyRegistry())
                    v = view(snap, pending_registry())
                    self.assertEqual(v.headline, before.headline); self.assertEqual(v.tone, SV.WARN)
                    self.assertEqual(v.detail, f"{RIGHT[0]} {REMEDY}{suffix}"); no_claim(self, v.detail)
        self.assertEqual(view(farming(), KeyRegistry()).detail, "searching")              # unchanged without

    def test_every_stop_with_and_without_a_pending_key(self):
        os_, clock, estop, reg, eng = away_release("A")                     # the run's engine: "right" pending
        clean = rig("B")[4]
        for reason in STOPS:
            with self.subTest(reason):
                self.assertEqual(stop_text(reason, clean), reason)           # nothing pending: byte for byte
                plain = farming(mode="smart_patrol", running=False, stopped_reason=reason)
                was = SV.build(True, obs(), plain, None, None, registry=KeyRegistry())
                self.assertEqual(json_view(plain, KeyRegistry())["detail"], was.detail)
                snap = farming(mode="smart_patrol", running=False, stopped_reason=stop_text(reason, eng))
                for v in (view(snap, reg), json_view(snap, reg)):
                    get = (lambda k, v=v: v[k]) if isinstance(v, dict) else (lambda k, v=v: getattr(v, k))
                    self.assertEqual((get("headline"), get("tone")), ("Stopped", SV.BAD))
                    self.assertTrue(get("detail").endswith(f"Stopped. {RIGHT[0]} {REMEDY} {SV.STILL_MOVES}"),
                                    get("detail"))                  # the procedure's step 3 after steps 1 and 2
                    no_claim(self, json.dumps(v if isinstance(v, dict) else v.__dict__, default=str))
                self.assertNotIn(SV.STILL_MOVES, was.detail)                # nothing pending: no recovery text

    def test_the_emergency_stop(self):
        os_, clock, estop, reg, eng = away_release("A")
        snap = farming(mode="smart_patrol", running=False,
                       stopped_reason=stop_text("emergency stop: hotkey (vk 0x7B) pressed", eng))
        j = json_view(snap, reg, estop="hotkey (vk 0x7B) pressed")
        self.assertEqual((j["headline"], j["tone"]), ("Emergency stop", SV.BAD))
        self.assertTrue(j["detail"].endswith(f"Stopped. {RIGHT[0]} {REMEDY} {SV.STILL_MOVES}")); no_claim(self, j)
        plain = farming(mode="smart_patrol", running=False, stopped_reason="emergency stop: hotkey (vk 0x7B) pressed")
        self.assertEqual(json_view(plain, KeyRegistry(), estop="hotkey (vk 0x7B) pressed")["detail"],
                         "hotkey (vk 0x7B) pressed - reset it on the Farming page to continue")

    def test_the_note_survives_a_later_no_key_run(self):
        os_, clock, estop, reg, eng = away_release("A")
        steps = (farming(mode="smart_patrol", running=False, stopped_reason=stop_text("session time limit 300 s", eng)),
                 farming(mode="smart_patrol_dry"),                                       # a no-key run, running
                 farming(mode="smart_patrol_dry", running=False, stopped_reason="stopped by user (STOP FARM)"),
                 farming(mode="dry_run", running=False, stopped_reason="capture stopped"),
                 None)                                                                   # no loop at all
        for i, snap in enumerate(steps):
            with self.subTest(i):
                j = json_view(snap, reg)
                self.assertIn(f"{RIGHT[0]} {REMEDY}", j["detail"]); no_claim(self, j)
                self.assertEqual(j["tone"], SV.WARN if snap is not None and snap.running else SV.BAD)
        with reg.lock:
            reg.pending.clear()                                             # a later input run re-sent it in front
        self.assertEqual(json_view(steps[2], reg)["headline"], "Ready")
        self.assertEqual(json_view(steps[1], reg)["detail"], "searching  (no-key run - no keys are pressed)")

    def test_the_advanced_diagnostics(self):
        labels = {"Reason / pause": "game window not in front: paused, keys released",
                  "Attempted input": "game window not in front: paused, keys released | held: none",
                  "Stopped": "KEY-RELEASE GUARD LOST - bot STOPPED, all keys released. Press Start to continue."}
        snap = farming(mode="smart_patrol", state="PAUSED", reason=labels["Reason / pause"])
        adv = dict(json_view(snap, KeyRegistry(), labels=labels)["advanced"])
        self.assertEqual(adv, labels)                                       # nothing pending: as before
        adv = dict(json_view(snap, pending_registry(), labels=labels)["advanced"])
        self.assertEqual(adv.keys(), labels.keys())
        for k, v in adv.items():
            no_claim(self, v); self.assertTrue(v.endswith(f"{RIGHT[0]} {REMEDY}"), (k, v))


# ------------------------------------------------------------------------- safety re-check m-2: an exited game
class TestRecheckExitedGame(Base):
    """Entries of a game process that has EXITED are no longer pending (its view of the keyboard ended with it); a
    process that runs, cannot be told, or errs keeps its entries. Read-only: no key is sent."""

    def registry(self, gone):
        reg = KeyRegistry(Clock(), gone=gone)
        with reg.lock:
            reg.pending[("right", G)] = INP._Pending(0.0, AWAY)
            reg.pending[("left", OTHER)] = INP._Pending(0.0, AWAY)
        return reg

    def test_only_an_exited_games_entries_are_dropped(self):
        asked = []
        reg = self.registry(lambda pid: (asked.append(pid), pid == OTHER)[1])
        with self.assertLogs("msbot.input", "INFO") as cm:
            live = reg.texts()
        self.assertEqual(live, RIGHT)
        self.assertEqual(set(reg.pending), {("right", G)})
        self.assertTrue(any(f"({OTHER}) has exited" in r for r in cm.output), cm.output)
        self.assertEqual(sorted(set(asked)), sorted({G, OTHER}))
        self.assertEqual([(r["key"], r["pid"]) for r in reg.report(G)], [("right", G)])

    def test_running_unknown_or_failing_checks_keep_every_entry(self):
        for name, gone in (("running", lambda pid: False), ("cannot be told", lambda pid: None),
                           ("raises", mock.Mock(side_effect=OSError("denied"))), ("no check (tests)", None)):
            with self.subTest(name):
                reg = self.registry(gone)
                self.assertEqual(reg.texts()[1], "Left and Right")
                self.assertEqual(len(reg.report(G)), 2)
                self.assertEqual(set(reg.pending), {("right", G), ("left", OTHER)})

    def test_the_process_wide_registry_checks_exits(self):
        self.assertIsNotNone(INP.REGISTRY.gone)

    @unittest.skipUnless(sys.platform == "win32", "Windows process query")
    def test_process_gone_reads_windows(self):
        import subprocess
        self.assertFalse(INP._process_gone(0))
        self.assertFalse(INP._process_gone(os.getpid()))                  # this process runs
        live = subprocess.Popen([sys.executable, "-I", "-c", "import time; time.sleep(30)"])
        self.addCleanup(lambda: (live.kill(), live.wait()))
        self.assertFalse(INP._process_gone(live.pid))                     # runs: kept
        done = subprocess.Popen([sys.executable, "-I", "-c", "pass"]); done.wait()
        self.assertTrue(INP._process_gone(done.pid))                      # exited (its handle still held): dropped

    @unittest.skipUnless(sys.platform == "win32", "Windows process query")
    def test_process_gone_only_on_a_certain_exit(self):
        def K(h, code=259, ok=1):                                         # kernel32 functions (restype settable)
            def get(_h, ref):
                ref._obj.value = code
                return ok
            return types.SimpleNamespace(OpenProcess=lambda *a: h, GetExitCodeProcess=get, CloseHandle=lambda _h: 1)
        for name, k, err, want in (("no such process", K(0), 87, True), ("access denied", K(0), 5, False),
                                   ("still active", K(7, 259), 0, False), ("exited", K(7, 0), 0, True),
                                   ("exit code unreadable", K(7, 0, ok=0), 0, False)):
            with self.subTest(name):
                with mock.patch.object(INP.ctypes, "WinDLL", return_value=k), \
                        mock.patch.object(INP.ctypes, "get_last_error", return_value=err):
                    self.assertIs(INP._process_gone(1234), want)
        with mock.patch.object(INP.ctypes, "WinDLL", side_effect=OSError("no kernel32")):
            self.assertFalse(INP._process_gone(1234))


# ------------------------------------------------------------------------------------------- the panel's pushes
try:
    from tests.test_f13_app_wiring import FSOE, HHG1, HHG2, FakeRun, _Panel, pump
    HAVE_PANEL = True
except Exception:                                                   # pragma: no cover - PySide6 missing
    HAVE_PANEL = False
    _Panel = unittest.TestCase


if HAVE_PANEL:
    class PendingRun(FakeRun):
        """FakeRun whose stop reason is worded as the real run's (app_run._end: input.stop_text) with "right" PENDING
        in a test registry (test.note_eng); its own stops notify that text, as the real run does."""

        def stop(self, reason="stopped by user"):
            eng = getattr(self.test, "note_eng", None)
            super().stop(reason if eng is None else stop_text(reason, eng))

        def own_stop(self, why):
            self.stop(why); self.notify(self.status.stopped_reason)


@unittest.skipUnless(HAVE_PANEL, "PySide6 not installed")
class TestPanelPushes(_Panel):
    """MINOR-3 and the audit: a stop that names a pending key is pushed ONCE, the key and the remedy first and never
    cut - also the stops that push nothing otherwise (the user's Stop, the time limit, the emergency stop, a farm
    loop's own stop); the Lie Detector and the map guard put it first in their own alert. Without a pending key every
    push is as before."""

    def panel(self, pending):
        w = self.make(); f = w.farm
        f.settings_model.set("alert_topic", "chan")
        self.note_eng = away_release("A")[4] if pending else None
        f.sp_run_factory = lambda *a, **kw: (self.calls.append("run.new"), PendingRun(self, *a, **kw))[1]
        return w, f

    def one_push(self, f, title, tail=None):
        pump(lambda: False, 0.3)                                            # more refreshes: still one push
        self.assertEqual(f.push.call_count, 1, f.push.call_args_list)
        _, got_title, text = f.push.call_args[0]
        self.assertEqual(got_title, title)
        self.assertTrue(text.startswith(HEAD), text); no_claim(self, text)
        if tail is not None:
            self.assertEqual(text, f"{HEAD} - {tail}")
        elif title == "MapleStory: Smart Patrol stopped":
            self.assertLessEqual(len(text), 140)

    def test_with_a_pending_key_every_stop_pushes_the_note_first_once(self):
        w, f = self.panel(True)
        sp = "MapleStory: Smart Patrol stopped"
        live0 = w.live_map

        def user_stop():
            f.stop_farm("stopped by user (STOP FARM)")

        def guard_lost():
            self.guards[-1].running = False

        def lab_lost():
            f.lab.on_lost("the game client is connected to a server that is not the private lab server on this PC")

        def map_guard():
            w.live_map = lambda: ("VERIFIED", HHG1, frozenset({FSOE, HHG1, HHG2})); f._map_checked = -1e9
        for name, trigger, title, tail in (
                ("the user's Stop", user_stop, sp, "stopped by user (STOP FARM)"),
                ("the time limit", lambda: self.runs[-1].own_stop("session time limit 300 s"), sp,
                 "session time limit 300 s"),
                ("the run's own abnormal stop", lambda: self.runs[-1].own_stop("character lost"), sp, "character lost"),
                ("guard lost", guard_lost, sp, None),
                ("lab verification lost", lab_lost, sp, None),
                ("the map guard", map_guard, "MapleStory: wrong map", None)):
            with self.subTest(name):
                run = self.started(); f.push.reset_mock()
                try:
                    trigger()
                    self.assertTrue(pump(lambda: f._sp is None, 5), self.calls)
                    self.assertIn(REMEDY, run.snapshot().stopped_reason)
                    self.one_push(f, title, tail)
                    if title == "MapleStory: wrong map":
                        self.assertIn("Wrong map: game shows", f.push.call_args[0][2])
                finally:
                    w.live_map = live0
        with self.subTest("the Lie Detector"):
            run = self.started(); f.push.reset_mock()
            with mock.patch("msbot.ui.farm_panel.find_lie_detector", return_value=(0.99, (1, 2))):
                self.assertTrue(pump(lambda: f._sp is None, 5), self.calls)
                self.one_push(f, "MapleStory: Lie Detector!",
                              "Lie Detector on screen - bot stopped. Pass it by hand now.")
        with self.subTest("the emergency stop"):                            # last: it stays latched
            run = self.started(); f.push.reset_mock()
            f.estop.trigger("hotkey (vk 0x7B) pressed")
            self.assertTrue(pump(lambda: f._sp is None, 5), self.calls)
            self.one_push(f, sp, "emergency stop: hotkey (vk 0x7B) pressed")

    def test_without_a_pending_key_the_pushes_are_as_before(self):
        w, f = self.panel(False)
        for name, trigger, pushed in (("the user's Stop", lambda: f.stop_farm("stopped by user (STOP FARM)"), False),
                                      ("the time limit", lambda: self.runs[-1].own_stop("session time limit 300 s"),
                                       False),
                                      ("character lost", lambda: self.runs[-1].own_stop("character lost"), True),
                                      ("the emergency stop", lambda: f.estop.trigger("F12"), False)):
            with self.subTest(name):
                run = self.started(); f.push.reset_mock()
                trigger()
                self.assertTrue(pump(lambda: f._sp is None, 5), self.calls); pump(lambda: False, 0.3)
                self.assertEqual(f.push.call_count, int(pushed), f.push.call_args_list)
                if pushed:
                    self.assertEqual(f.push.call_args[0][1:], ("MapleStory: Smart Patrol stopped", "character lost"))
                f.estop.reset()

    def test_the_close_waits_for_the_stop_push_in_flight(self):
        """notify.push sends on a daemon thread that ends with the process: at the window's close the stop's push (here
        a pending-key note) is waited for, bounded; with nothing in flight the close does not wait."""
        import threading
        w, f = self.panel(True)
        self.assertTrue(f.wait_push(0.01))                                  # nothing pushed yet: returns at once
        gate = threading.Event(); self.addCleanup(gate.set)
        th = threading.Thread(target=gate.wait, args=(5,), daemon=True)
        f.push = mock.Mock(side_effect=lambda *a, **k: (th.start(), th)[1])
        self.started()
        f.stop_farm("stopped by user (STOP FARM)")
        self.assertEqual(f.push.call_count, 1)
        self.assertTrue(f.push.call_args[0][2].startswith(HEAD))           # the note's push is the one waited for
        t0 = time.monotonic()
        self.assertFalse(f.wait_push(0.2))                                  # still sending: bounded, then logged
        self.assertGreaterEqual(time.monotonic() - t0, 0.15)
        gate.set()
        self.assertTrue(f.wait_push(2.0)); self.assertFalse(th.is_alive())
        waited = mock.Mock(wraps=f.wait_push)
        f.wait_push = waited
        w.close()                                                           # MainWindow.closeEvent: after its stop
        waited.assert_called_once_with()

    def test_the_close_waits_for_the_alert_pushes_too(self):
        """Safety re-check m-3: the map guard's and the Lie Detector's alert pushes (each names a pending key first) are
        tracked as the stops' are, and the close waits for all of them within ONE bound; sent ones are dropped."""
        import threading
        w, f = self.panel(True)
        gate = threading.Event(); self.addCleanup(gate.set)
        threads = []

        def push(*a, **k):
            th = threading.Thread(target=gate.wait, args=(5,), daemon=True); th.start(); threads.append(th)
            return th
        f.push = mock.Mock(side_effect=push)
        live0 = w.live_map
        self.started()
        try:
            w.live_map = lambda: ("VERIFIED", HHG1, frozenset({FSOE, HHG1, HHG2})); f._map_checked = -1e9
            self.assertTrue(pump(lambda: f._sp is None, 5), self.calls)
        finally:
            w.live_map = live0
        self.started()
        with mock.patch("msbot.ui.farm_panel.find_lie_detector", return_value=(0.99, (1, 2))):
            self.assertTrue(pump(lambda: f._sp is None, 5), self.calls)
        pump(lambda: False, 0.3)
        titles = [c[0][1] for c in f.push.call_args_list]
        self.assertEqual(titles, ["MapleStory: wrong map", "MapleStory: Lie Detector!"])
        for c in f.push.call_args_list:
            self.assertTrue(c[0][2].startswith(HEAD), c)
        self.assertEqual(f._stop_pushes, threads)                         # both alerts' pushes are tracked
        t0 = time.monotonic()
        self.assertFalse(f.wait_push(0.3))                                  # both still sending: one shared bound
        self.assertLess(time.monotonic() - t0, 0.55)
        gate.set()
        self.assertTrue(f.wait_push(2.0))
        later = threading.Thread(target=lambda: None, daemon=True); later.start(); later.join()
        f._track_push(later); f._track_push(None); f._track_push(mock.Mock())
        self.assertEqual(f._stop_pushes, [later])                           # sent ones dropped; non-threads ignored

    def test_a_failing_shutdown_never_skips_the_close_stop(self):
        """Safety re-check N-1: the window's close stops (every key released) even if the R-B8 shutdown raises."""
        w, f = self.panel(False)
        self.started()
        stopped = []; orig = w.stop
        w.stop = lambda: (stopped.append(1), orig())
        f.shutdown = mock.Mock(side_effect=RuntimeError("boom"))
        with self.assertLogs("msbot.ui", "ERROR") as cm:
            w.close()
        self.assertTrue(stopped); self.assertIsNone(f._sp)
        self.assertTrue(any("not shut down (the stop goes on)" in r for r in cm.output), cm.output)

    def test_a_farm_loops_own_stop(self):
        """Walk only / Walk + attack (FarmLoop): its own latched stop pushes nothing today; with a pending key it pushes
        the note once (the panel's notify, the loop thread), and a later Stop does not push again."""
        from msbot.farm.config import FarmConfig
        from msbot.farm.loop import FarmLoop
        w, f = self.panel(False)
        for pending in (False, True):
            with self.subTest(pending=pending):
                eng = away_release("A")[4] if pending else rig("B")[4]
                loop = FarmLoop(lambda: None, FarmConfig(), engine=eng, estop=FastEStop(), notify=f._notify,
                                clock=Clock())
                loop.status.running = True; loop.status.mode = "movement_only"
                f.loop = loop; f.push.reset_mock()
                loop._latch("HP 20% is below 30% - stopped (potions come later)")
                f.stop_farm("stopped by user (STOP FARM)"); pump(lambda: False, 0.3)
                if pending:
                    self.assertEqual(f.push.call_count, 1)
                    self.assertEqual(f.push.call_args[0][1:], ("MapleStory: bot stopped",
                                                               f"{HEAD} - HP 20% is below 30% - stopped (potions come "
                                                               f"later)"))
                else:
                    f.push.assert_not_called()
                f.loop = None


if __name__ == "__main__":
    unittest.main()
