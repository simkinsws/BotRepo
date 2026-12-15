"""F-13 completion, B21 (user, 2026-12-07): the lab verification (msbot.farm.lab_verification) and the ONE approved S1
change - in the release configuration the environment gate opens only while the verification is active and fresh.

OFFLINE only: every Windows value (process name, client size, process id, TCP table, account) is injected. The real
TCP table is never read (the reader is exercised with a fake GetExtendedTcpTable); no key is ever sent (SendInput is
mocked where a keyboard is built)."""
import ctypes
import ipaddress
import os
import sys
import threading
import time
import unittest
import uuid
from unittest import mock

from msbot import config  # noqa: F401  (imported before any test patches sys.frozen: its paths are set at import)
from msbot import release
from msbot.account.entitlement import FRESH_S as ACCOUNT_FRESH_S
from msbot.account.entitlement import GRACE_S, TRIAL_S, Facts
from msbot.farm import input as inp
from msbot.farm import lab_verification as LV

HWND, PID = 0x1234, 4321
OLD = "automated input is not available in this build. No input is sent."
LAB = inp.LAB_GAME_EXE
ROOT = release.SOURCE_ROOT


def ip(s):
    return ipaddress.ip_address(s)


def admin(**kw):
    d = dict(signed_in=True, verified=True, role="admin", trial_started=None, server_now=1.0e9, check_age=10.0,
             check_failed=False, running=False)
    d.update(kw)
    return Facts(**d)


def trial(**kw):
    """An ordinary (non-administrator) account with an ACTIVE trial: entitled (owner decision 2026-12-14)."""
    return admin(**dict(dict(role=None, trial_started=1.0e9 - 100), **kw))


def expired(**kw):
    """An ordinary account whose one-time trial has ended (server time = start + TRIAL_S): not entitled."""
    return trial(**dict(dict(trial_started=1.0e9 - TRIAL_S), **kw))


# the measured lab client connection (2026-12-07): 127.0.0.1:49757 -> 127.0.0.2:7577; other processes may use anything
LAB_ROWS = [(PID, LV.TCP_ESTABLISHED, ip("127.0.0.2")), (999, LV.TCP_ESTABLISHED, ip("8.8.8.8")),
            (999, LV.TCP_LISTEN, ip("0.0.0.0"))]


def good(**over):
    inj = dict(env={}, platform="win32", account=lambda: admin(), process_name=lambda h: LAB,
               client_size=lambda h: (800, 600), window_pid=lambda h: PID, tcp_rows=lambda: list(LAB_ROWS),
               minimized=lambda h: False)
    inj.update(over)
    return inj


def verifier_threads():
    return [t for t in threading.enumerate() if t.name == "lab-verification" and t.is_alive()]


class _Clean(unittest.TestCase):
    def setUp(self):
        LV.end(); LV.set_account(None)
        self.addCleanup(LV.set_account, None)
        self.addCleanup(LV.end)


# ------------------------------------------------------------------ V0-V4, each failing alone
SINGLE_FAILURES = {
    "V0 not Windows": dict(platform="linux"),
    "V1 agent session": dict(env={LV.AGENT_ENV: "1"}),
    "V2 no account": dict(account=None),
    "V2 expired trial": dict(account=lambda: expired()),
    "V2 no trial": dict(account=lambda: trial(trial_started=None)),
    "V2 email not verified": dict(account=lambda: trial(verified=False)),
    "V3 Classic": dict(process_name=lambda h: inp.CLASSIC_GAME_EXE),
    "V3 unknown process": dict(process_name=lambda h: None),
    "V3 other process": dict(process_name=lambda h: "notepad.exe"),
    "V3 wrong size": dict(client_size=lambda h: (1366, 768)),
    "V3 minimized (new access)": dict(minimized=lambda h: True),
    "V3 0x0 client area (new access)": dict(client_size=lambda h: (0, 0)),
    "V4 no connection": dict(tcp_rows=lambda: []),
    "V4 non-loopback": dict(tcp_rows=lambda: LAB_ROWS + [(PID, LV.TCP_ESTABLISHED, ip("203.0.113.5"))]),
}


class TestEachCheckAlone(_Clean):
    def test_all_pass(self):
        self.assertIsNone(LV.verify(HWND, **good()))
        self.assertIsNone(LV.verify(HWND, running=True, **good()))

    def test_each_failing_alone_refuses_and_begin_does_not_activate(self):
        for name, over in SINGLE_FAILURES.items():
            with self.subTest(name):
                why = LV.verify(HWND, **good(**over))
                self.assertIsInstance(why, str); self.assertTrue(why)
                self.assertEqual(LV.begin(HWND, **good(**over)), why)
                self.assertFalse(LV.active()); self.assertEqual(LV.blocked_reason(), LV.NOT_ACTIVE)
                self.assertEqual(verifier_threads(), [])

    def test_no_window(self):
        for h in (0, None):
            self.assertIsNotNone(LV.verify(h, **good()))

    def test_any_exception_refuses(self):
        def boom(*a):
            raise OSError("access denied")
        for key in ("process_name", "client_size", "window_pid", "tcp_rows", "account", "minimized"):
            with self.subTest(key):
                why = LV.verify(HWND, **good(**{key: boom}))
                self.assertIn("failed", why)
                self.assertIsNotNone(LV.begin(HWND, **good(**{key: boom}))); self.assertFalse(LV.active())


class TestAgentSession(_Clean):
    def test_the_agent_variable_refuses_from_the_real_environment(self):
        with mock.patch.dict(os.environ, {LV.AGENT_ENV: "1"}):
            self.assertIn("agent", LV.verify(HWND, **good(env=None)))
        for v in ("0", "", "true"):
            self.assertIsNone(LV.verify(HWND, **good(env={LV.AGENT_ENV: v})), v)

    def test_it_mirrors_the_lab_session_tools_rule(self):
        tool = (ROOT / "tools" / "smart_patrol_session.py").read_text(encoding="utf-8")
        self.assertIn(f'env.get("{LV.AGENT_ENV}") == "1"', tool)


class TestAccount(_Clean):
    def v(self, facts, running=False):
        return LV.verify(HWND, running=running, **good(account=lambda: facts))

    def test_administrator_fresh(self):
        self.assertIsNone(self.v(admin()))

    def test_an_active_trial_is_allowed_without_the_administrator_role(self):
        """Owner decision 2026-12-14: ordinary use needs the existing entitlement, never the administrator role."""
        self.assertIsNone(self.v(trial()))                                            # new access
        self.assertIsNone(self.v(trial(running=True), running=True))                  # a running session
        self.assertIsNone(self.v(trial(role="user")))                                 # any non-admin role document
        self.assertIsNone(self.v(expired(trial_started=1.0e9 - TRIAL_S + 1)))         # the last second of the trial

    def test_an_account_without_an_active_entitlement_is_refused(self):
        for facts, why in ((expired(), "trial expired"),
                           (expired(running=True), "trial expired"),
                           (expired(trial_started=1.0e9 - TRIAL_S - 3600), "trial expired"),
                           (trial(trial_started=None), "no trial started"),
                           (admin(role="user", trial_started=None), "no trial started"),
                           (trial(verified=False), "email not verified"),
                           (trial(server_now=None), "account state unknown")):
            with self.subTest(facts=facts):
                running = facts.running
                self.assertEqual(self.v(facts, running=running), f"the account is not entitled to game input ({why})")

    def test_only_v2s_refusals_read_as_account_refusals(self):
        """V2-E display rule (readiness.GAME_INPUT_ACCOUNT): every V2 refusal, and no other check's, is recognised."""
        for name, over in SINGLE_FAILURES.items():
            with self.subTest(name):
                why = LV.verify(HWND, **good(**over))
                self.assertEqual(LV.is_account_refusal(why), name.startswith("V2"), why)
        for facts in (admin(signed_in=False), {"role": "admin"}, admin(check_age=ACCOUNT_FRESH_S + 1)):
            with self.subTest(facts=facts):
                self.assertTrue(LV.is_account_refusal(self.v(facts)))
        self.assertFalse(LV.is_account_refusal(None)); self.assertFalse(LV.is_account_refusal(LV.NOT_ACTIVE))

    def test_the_expired_trial_stays_refused_in_a_running_session(self):
        self.assertIsNotNone(self.v(expired(check_age=1.0), running=True))

    def test_signed_out_and_unknown(self):
        self.assertIn("not signed in", self.v(admin(signed_in=False)))
        self.assertIsNotNone(self.v({"role": "admin"}))                               # not Facts
        self.assertIsNotNone(self.v(None))
        self.assertIsNotNone(self.v(admin(check_age=None)))                           # never checked with the server
        self.assertIsNotNone(self.v(admin(check_age=float("nan"))))

    def test_new_access_needs_a_fresh_successful_server_check(self):
        for account in (admin, trial):                                                # the same rule for both
            with self.subTest(account=account.__name__):
                self.assertEqual(self.v(account(check_age=ACCOUNT_FRESH_S + 1)),
                                 "the account is not entitled to game input (the account check is too old)")
                self.assertEqual(self.v(account(check_failed=True)),
                                 "the account is not entitled to game input (the account server could not be reached)")

    def test_a_running_session_uses_the_grace_rule(self):
        for account in (admin, trial):
            with self.subTest(account=account.__name__):
                self.assertIsNone(self.v(account(check_age=ACCOUNT_FRESH_S + 1), running=True))
                self.assertIsNone(self.v(account(check_age=GRACE_S - 1, check_failed=True), running=True))
                self.assertIsNotNone(self.v(account(check_age=GRACE_S + 1), running=True))

    def test_the_rule_is_the_callers_never_the_providers(self):
        for account in (admin, trial):
            with self.subTest(account=account.__name__):
                stale = account(check_age=ACCOUNT_FRESH_S + 1, running=True)          # the provider says "running"
                self.assertIsNotNone(self.v(stale, running=False))                    # new access: still refused

    def test_set_account_is_the_default_provider(self):
        inj = good(); del inj["account"]
        self.assertIn("no account", LV.verify(HWND, **inj))
        LV.set_account(lambda: admin())
        self.assertIsNone(LV.verify(HWND, **inj))
        LV.set_account(lambda: trial())
        self.assertIsNone(LV.verify(HWND, **inj))
        LV.set_account(lambda: expired())
        self.assertIsNotNone(LV.verify(HWND, **inj))
        LV.set_account(None)
        self.assertIn("no account", LV.verify(HWND, **inj))


class TestTarget(_Clean):
    def test_cosmic_and_classic_clients_keep_their_client_sizes(self):
        classic = dict(good(), process_name=lambda h: inp.CLASSIC_GAME_EXE,
                       client_size=lambda h: (1366, 768), tcp_rows=lambda: (_ for _ in ()).throw(AssertionError("Classic TCP not needed")))
        self.assertIsNone(LV.verify(HWND, **classic))
        self.assertIsNone(LV.verify(HWND, **dict(classic, process_name=lambda h: "MapleStory.exe")))


class TestServer(_Clean):
    def v(self, rows, pid=PID):
        return LV.verify(HWND, **good(tcp_rows=lambda: rows, window_pid=lambda h: pid))

    def test_needs_an_established_connection(self):
        self.assertIn("no established", self.v([]))
        self.assertIn("no established", self.v([(PID, LV.TCP_LISTEN, ip("0.0.0.0"))]))
        self.assertIn("no established", self.v([(PID, 3, ip("127.0.0.2"))]))              # SYN_SENT only
        self.assertIn("no established", self.v([(999, LV.TCP_ESTABLISHED, ip("127.0.0.2"))]))   # another process

    def test_every_owned_connection_must_be_loopback(self):
        ok = (PID, LV.TCP_ESTABLISHED, ip("127.0.0.2"))
        self.assertIsNone(self.v([ok, (PID, LV.TCP_LISTEN, ip("0.0.0.0")), (PID, LV.TCP_LISTEN, ip("::"))]))
        self.assertIsNone(self.v([ok, (PID, 11, ip("127.0.0.1")), (PID, LV.TCP_ESTABLISHED, ip("127.255.0.9"))]))
        for bad in ("8.8.8.8", "203.0.113.5", "10.0.0.2", "192.168.1.5", "0.0.0.0", "::", "2001:db8::1",
                    "::ffff:8.8.8.8", "fe80::1"):
            for state in (LV.TCP_ESTABLISHED, 3, 8, 11, 1):                            # any state but LISTEN
                with self.subTest(bad=bad, state=state):
                    self.assertIn("not the private lab server", self.v([ok, (PID, state, ip(bad))]))

    def test_ipv6_loopback_and_mapped_loopback(self):
        self.assertIsNone(self.v([(PID, LV.TCP_ESTABLISHED, ip("::1"))]))
        self.assertIsNone(self.v([(PID, LV.TCP_ESTABLISHED, ip("::ffff:127.0.0.2"))]))
        self.assertIsNone(self.v([(PID, LV.TCP_ESTABLISHED, "127.0.0.2")]))             # a string address
        self.assertIsNotNone(self.v([(PID, LV.TCP_ESTABLISHED, 2130706434)]))           # an int is no address

    def test_process_id(self):
        for pid in (None, 0, -1, True, "4321"):
            self.assertIn("process cannot be verified", self.v(list(LAB_ROWS), pid=pid), pid)

    def test_table_error_refuses(self):
        def err():
            raise OSError("GetExtendedTcpTable failed (error 87)")
        self.assertIn("failed", LV.verify(HWND, **good(tcp_rows=err)))


class FakeTable:
    """A fake GetExtendedTcpTable: asks for a bigger buffer first, then fills the table for the requested family."""

    def __init__(self, tables, err=None, grow=False):
        self.tables, self.err, self.grow, self.calls = tables, err, grow, []

    def __call__(self, buf, psize, order, af, cls, reserved):
        self.calls.append((af, cls, psize.contents.value))
        if cls != LV.TCP_TABLE_OWNER_PID_ALL:
            return 87
        if self.err is not None:
            return self.err
        data = self.tables[af]
        need = max(len(data), LV._FIRST_BUFFER + 100)
        if self.grow:
            need = psize.contents.value + 1
        if psize.contents.value < need:
            psize.contents.value = need
            return LV.ERROR_INSUFFICIENT_BUFFER
        ctypes.memmove(buf, data, len(data))
        return LV.NO_ERROR


def table(rows):
    return len(rows).to_bytes(4, "little") + b"".join(bytes(r) for r in rows)


def row4(pid, state, remote):
    r = LV._Row4(); r.pid, r.state = pid, state
    r.remote_addr[:] = list(ip(remote).packed); r.local_addr[:] = [127, 0, 0, 1]
    return r


def row6(pid, state, remote):
    r = LV._Row6(); r.pid, r.state = pid, state
    r.remote_addr[:] = list(ip(remote).packed)
    return r


class TestTableReader(unittest.TestCase):
    """The ctypes reader with a FAKE API only: the real system table is never read by a test."""

    def test_layout(self):
        self.assertEqual(ctypes.sizeof(LV._Row4), 24)                 # MIB_TCPROW_OWNER_PID
        self.assertEqual(ctypes.sizeof(LV._Row6), 56)                 # MIB_TCP6ROW_OWNER_PID

    def test_reads_both_families(self):
        fake = FakeTable({LV.AF_INET: table([row4(PID, 5, "127.0.0.2"), row4(7, 2, "0.0.0.0")]),
                          LV.AF_INET6: table([row6(PID, 5, "::1"), row6(8, 5, "2001:db8::1")])})
        rows = LV.read_tcp_rows(api=fake)
        self.assertEqual(rows, [(PID, 5, ip("127.0.0.2")), (7, 2, ip("0.0.0.0")), (PID, 5, ip("::1")),
                                (8, 5, ip("2001:db8::1"))])
        self.assertEqual({(af, cls) for af, cls, _ in fake.calls},
                         {(LV.AF_INET, LV.TCP_TABLE_OWNER_PID_ALL), (LV.AF_INET6, LV.TCP_TABLE_OWNER_PID_ALL)})
        self.assertEqual(len(fake.calls), 4)                         # each family: too small, then filled
        self.assertIsNone(LV.verify(HWND, **good(tcp_rows=lambda: LV.read_tcp_rows(api=fake))))

    def test_empty_tables(self):
        fake = FakeTable({LV.AF_INET: table([]), LV.AF_INET6: table([])})
        self.assertEqual(LV.read_tcp_rows(api=fake), [])
        self.assertIn("no established", LV.verify(HWND, **good(tcp_rows=lambda: LV.read_tcp_rows(api=fake))))

    def test_api_errors_raise_and_refuse(self):
        for fake in (FakeTable({}, err=87), FakeTable({}, err=5), FakeTable({LV.AF_INET: table([])}, grow=True)):
            with self.assertRaises(OSError):
                LV.read_tcp_rows(api=fake)
            self.assertIsNotNone(LV.verify(HWND, **good(tcp_rows=lambda f=fake: LV.read_tcp_rows(api=f))))

    def test_inconsistent_count_raises(self):
        bad = (5000).to_bytes(4, "little") + bytes(row4(PID, 5, "127.0.0.2"))
        with self.assertRaises(OSError):
            LV.read_tcp_rows(api=FakeTable({LV.AF_INET: bad, LV.AF_INET6: table([])}))


# ------------------------------------------------------------------ begin / re-check / end
class Box:
    def __init__(self, value):
        self.value = value


class TestRunning(_Clean):
    def test_begin_activates_and_end_deactivates(self):
        self.assertIsNone(LV.begin(HWND, **good()))
        self.assertTrue(LV.active()); self.assertIsNone(LV.blocked_reason())
        self.assertEqual(len(verifier_threads()), 1)
        LV.end()
        self.assertFalse(LV.active()); self.assertEqual(LV.blocked_reason(), LV.NOT_ACTIVE)
        self.assertEqual(verifier_threads(), [])
        LV.end()                                                     # idempotent

    def lose(self, change, start=None, **over):
        """begin with fast re-checks, apply `change`, wait for on_lost; returns (reasons, the gate at on_lost).
        start: the account facts at begin (default: the administrator)."""
        rows, pid, facts = Box(list(LAB_ROWS)), Box(PID), Box(start if start is not None else admin())
        lost, seen, gate = [], threading.Event(), []

        def on_lost(why):
            gate.append((LV.active(), LV.blocked_reason())); lost.append(why); seen.set()
        inj = good(tcp_rows=lambda: rows.value, window_pid=lambda h: pid.value, account=lambda: facts.value, **over)
        self.assertIsNone(LV.begin(HWND, on_lost=on_lost, recheck_s=0.01, **inj))
        time.sleep(0.05)
        self.assertTrue(LV.active()); self.assertIsNone(LV.blocked_reason()); self.assertEqual(lost, [])
        change(rows, pid, facts)
        self.assertTrue(seen.wait(5))
        self.assertFalse(LV.active()); self.assertEqual(LV.blocked_reason(), LV.NOT_ACTIVE)
        time.sleep(0.1)
        self.assertEqual(len(lost), 1)                               # exactly once
        self.assertEqual(gate, [(False, LV.NOT_ACTIVE)])             # already inactive when on_lost runs
        self.assertEqual(verifier_threads(), [])
        return lost[0]

    def test_a_trial_that_ends_while_running_is_lost(self):
        """Owner decision 2026-12-14: an active trial may run; the running re-check ends it the moment the server time
        passes the trial's end (entitled() reads the server time, never the local clock)."""
        self.assertEqual(self.lose(lambda rows, pid, facts: setattr(facts, "value", expired()), start=trial()),
                         "the account is not entitled to game input (trial expired)")

    def test_a_non_loopback_connection_while_running_is_lost(self):
        def change(rows, pid, facts):
            rows.value = rows.value + [(PID, LV.TCP_ESTABLISHED, ip("8.8.8.8"))]
        self.assertIn("not the private lab server", self.lose(change))

    def test_losing_the_connection_is_lost(self):
        self.assertIn("no established", self.lose(lambda rows, pid, facts: setattr(rows, "value", [])))

    def test_a_changed_process_id_is_lost(self):
        self.assertIn("another process", self.lose(lambda rows, pid, facts: setattr(pid, "value", PID + 1)))

    def test_signing_out_is_lost(self):
        self.assertIn("not signed in", self.lose(lambda rows, pid, facts: setattr(facts, "value",
                                                                                 admin(signed_in=False))))

    def test_the_grace_ends_a_running_session(self):
        self.assertIsNotNone(self.lose(lambda rows, pid, facts: setattr(facts, "value",
                                                                       admin(check_age=GRACE_S + 1))))

    def test_a_running_session_continues_within_the_grace(self):
        facts, calls, enough = Box(admin()), [], threading.Event()

        def account():
            calls.append(1)
            if len(calls) >= 6:
                enough.set()
            return facts.value
        lost = []
        self.assertIsNone(LV.begin(HWND, on_lost=lost.append, recheck_s=0.01, **good(account=account)))
        facts.value = admin(check_age=ACCOUNT_FRESH_S + 30, check_failed=True)    # new access would be refused
        self.assertTrue(enough.wait(5))
        self.assertTrue(LV.active()); self.assertIsNone(LV.blocked_reason()); self.assertEqual(lost, [])
        self.assertIsNotNone(LV.verify(HWND, **good(account=account)))           # ... as it is for a new Start

    def test_end_never_calls_on_lost(self):
        lost, rows = [], Box(list(LAB_ROWS))
        self.assertIsNone(LV.begin(HWND, on_lost=lost.append, recheck_s=0.01, **good(tcp_rows=lambda: rows.value)))
        LV.end()
        rows.value = []
        time.sleep(0.1)
        self.assertEqual(lost, []); self.assertFalse(LV.active())

    def test_on_lost_may_call_end(self):
        rows, done = Box(list(LAB_ROWS)), threading.Event()

        def on_lost(why):
            LV.end(); done.set()
        self.assertIsNone(LV.begin(HWND, on_lost=on_lost, recheck_s=0.01, **good(tcp_rows=lambda: rows.value)))
        rows.value = []
        self.assertTrue(done.wait(5)); self.assertFalse(LV.active())

    def test_a_new_begin_ends_the_earlier_one(self):
        self.assertIsNone(LV.begin(HWND, **good()))
        first = verifier_threads()
        self.assertIsNone(LV.begin(HWND, **good()))
        self.assertTrue(all(not t.is_alive() for t in first))
        self.assertEqual(len(verifier_threads()), 1)
        self.assertIsNotNone(LV.begin(HWND, **good(platform="linux")))          # a refused begin: nothing active
        self.assertFalse(LV.active()); self.assertEqual(verifier_threads(), [])

    def test_a_stalled_verifier_closes_the_gate(self):
        now = Box(100.0)
        self.assertIsNone(LV.begin(HWND, clock=lambda: now.value, recheck_s=3600, **good()))
        self.assertIsNone(LV.blocked_reason())
        now.value = 100.0 + LV.FRESH_S
        self.assertIsNone(LV.blocked_reason())                                     # at most FRESH_S old
        now.value = 100.0 + LV.FRESH_S + 0.01
        self.assertIn("stale", LV.blocked_reason())
        self.assertTrue(LV.active())                                               # still active, but closed
        now.value = 99.0
        self.assertIsNotNone(LV.blocked_reason())                                  # a clock going back: closed

    def test_a_broken_clock_closes_the_gate(self):
        n = [0]

        def clock():
            n[0] += 1
            if n[0] > 1:
                raise RuntimeError("clock")
            return 0.0
        self.assertIsNone(LV.begin(HWND, clock=clock, recheck_s=3600, **good()))
        self.assertIsNotNone(LV.blocked_reason())


class TestMinimized(_Clean):
    """Lead decision (2026-12-07, the user's V1 foreground rule): a minimized game window PAUSES a running
    verification - the gate goes stale, on_lost is not called - and a window restored at 800x600 resumes it. Every
    other check still runs while minimized; new access never accepts a minimized window."""

    def start(self):
        self.now, self.mini, self.size = Box(100.0), Box(False), Box((800, 600))
        self.rows, self.pid, self.facts, self.name = Box(list(LAB_ROWS)), Box(PID), Box(admin()), Box(LAB)
        self.calls, self.lost, self.seen = [0], [], threading.Event()

        def minimized(h):
            self.calls[0] += 1
            return self.mini.value

        def on_lost(why):
            self.lost.append(why); self.seen.set()
        inj = good(minimized=minimized, client_size=lambda h: self.size.value, tcp_rows=lambda: self.rows.value,
                   window_pid=lambda h: self.pid.value, account=lambda: self.facts.value,
                   process_name=lambda h: self.name.value)
        self.assertIsNone(LV.begin(HWND, on_lost=on_lost, clock=lambda: self.now.value, recheck_s=0.01, **inj))

    def rechecks(self, n=3):
        """Wait until n more re-checks reached the minimized check (so at least n - 1 of them completed)."""
        first, deadline = self.calls[0], time.monotonic() + 5
        while self.calls[0] < first + n and time.monotonic() < deadline:
            time.sleep(0.005)
        self.assertGreaterEqual(self.calls[0], first + n)

    def minimize(self):
        self.mini.value = True
        self.rechecks()

    def check_pause_and_resume(self, pause, resume):
        self.start(); self.rechecks()
        with release_switch(), win():
            self.assertIsNone(LV.blocked_reason()); self.assertIsNone(inp.environment_blocked_reason())
            pause()
            self.rechecks()
            self.assertIsNone(LV.blocked_reason())                    # at most FRESH_S since the last passed check
            self.now.value += LV.FRESH_S + 0.5
            self.rechecks()
            self.assertIn("stale", LV.blocked_reason())               # not refreshed while minimized: gate closed
            self.assertEqual(inp.environment_blocked_reason(), OLD)
            self.assertTrue(LV.active()); self.assertEqual(self.lost, [])
            resume()
            self.rechecks()
            self.assertIsNone(LV.blocked_reason()); self.assertIsNone(inp.environment_blocked_reason())
            self.assertTrue(LV.active()); self.assertEqual(self.lost, [])

    def test_minimized_pauses_and_a_restored_800x600_window_resumes(self):
        self.check_pause_and_resume(lambda: setattr(self.mini, "value", True),
                                    lambda: setattr(self.mini, "value", False))

    def test_a_0x0_client_area_pauses_too(self):
        self.check_pause_and_resume(lambda: setattr(self.size, "value", (0, 0)),
                                    lambda: setattr(self.size, "value", (800, 600)))

    def test_the_pause_is_logged_once_per_episode(self):
        self.start(); self.rechecks()
        with self.assertLogs("msbot.lab_verification", "INFO") as logs:
            self.minimize(); self.rechecks(6)
            self.mini.value = False; self.rechecks(6)
        self.assertEqual(sum("paused" in m for m in logs.output), 1)
        self.assertEqual(sum("resumed" in m for m in logs.output), 1)

    def lost_while_minimized(self, change):
        self.start(); self.rechecks(); self.minimize()
        change()
        self.assertTrue(self.seen.wait(5))
        time.sleep(0.05)
        self.assertEqual(len(self.lost), 1)
        self.assertFalse(LV.active()); self.assertEqual(LV.blocked_reason(), LV.NOT_ACTIVE)
        return self.lost[0]

    def test_minimized_and_v4_failing_is_lost(self):
        self.assertIn("no established", self.lost_while_minimized(lambda: setattr(self.rows, "value", [])))
        LV.end()
        self.assertIn("not the private lab server", self.lost_while_minimized(
            lambda: setattr(self.rows, "value", LAB_ROWS + [(PID, LV.TCP_ESTABLISHED, ip("8.8.8.8"))])))

    def test_minimized_and_another_process_is_lost(self):
        self.assertIn("another process", self.lost_while_minimized(lambda: setattr(self.pid, "value", PID + 1)))

    def test_minimized_and_the_account_lost_is_lost(self):
        self.assertIn("not signed in", self.lost_while_minimized(
            lambda: setattr(self.facts, "value", admin(signed_in=False))))

    def test_a_closed_window_is_lost_minimized_or_not(self):
        def close():
            self.name.value = None; self.pid.value = None                # what the real lookups give for a closed
        self.assertIn("cannot be verified", self.lost_while_minimized(close))          # window
        LV.end()
        self.start(); self.rechecks()
        close()
        self.assertTrue(self.seen.wait(5)); self.assertFalse(LV.active())
        self.assertIn("cannot be verified", self.lost[0])

    def test_restored_at_a_wrong_size_is_lost(self):
        def restore_wrong():
            self.size.value = (1024, 768); self.mini.value = False
        self.assertIn("1024x768", self.lost_while_minimized(restore_wrong))

    def test_new_access_never_accepts_a_minimized_window(self):
        mini = good(minimized=lambda h: True)
        self.assertIn("minimized", LV.verify(HWND, **mini))
        self.assertIn("minimized", LV.begin(HWND, **mini)); self.assertFalse(LV.active())
        self.assertEqual(verifier_threads(), [])
        self.assertIsNone(LV.verify(HWND, running=True, **mini))              # a running session: paused, not lost
        self.assertIsNotNone(LV.verify(HWND, running=True, **good(minimized=lambda h: True,
                                                                  tcp_rows=lambda: [])))  # V4 still checked


# ------------------------------------------------------------------ the S1 gate in the release configuration
def win():
    return mock.patch.object(inp.sys, "platform", "win32")


def release_switch():
    env = {k: v for k, v in os.environ.items() if k not in (release.RELEASE_ENV, release.LAB_ENV)}
    env[release.RELEASE_ENV] = "1"
    return mock.patch.dict(os.environ, env, clear=True)


def frozen_with_lab_variable():
    class Both:
        def __enter__(self):
            self.a = mock.patch.dict(os.environ, {release.LAB_ENV: "1"}); self.a.__enter__()
            os.environ.pop(release.RELEASE_ENV, None)
            self.b = mock.patch.object(sys, "frozen", True, create=True); self.b.__enter__()

        def __exit__(self, *exc):
            self.b.__exit__(*exc); self.a.__exit__(*exc)
    return Both()


def development(lab_on):
    env = {k: v for k, v in os.environ.items() if k not in (release.RELEASE_ENV, release.LAB_ENV)}
    if lab_on:
        env[release.LAB_ENV] = "1"
    return mock.patch.dict(os.environ, env, clear=True)


class TestReleaseGate(_Clean):
    CONFIGS = {"MSBOT_RELEASE switch": release_switch, "frozen build": frozen_with_lab_variable}

    def gates(self, name=LAB):
        return (inp.environment_blocked_reason(),
                inp.authorized_foreground(HWND, foreground=lambda: HWND, process_name=lambda h: name),
                inp.input_blocked_reason(HWND, process_name=lambda h: name))

    def test_release_opens_only_while_active_and_fresh(self):
        for cname, config in self.CONFIGS.items():
            with self.subTest(cname), config(), win(), mock.patch.object(inp, "_elevated_pid", return_value=False):
                self.assertTrue(release.is_release())
                self.assertEqual(self.gates(), (OLD, False, OLD))                  # nothing active
                now = Box(10.0)
                self.assertIsNone(LV.begin(HWND, clock=lambda: now.value, recheck_s=3600, **good()))
                self.assertEqual(self.gates(), (None, True, None))
                # the existing target checks still apply on top of the open environment gate
                env_ok, fg_ok, start = self.gates(inp.CLASSIC_GAME_EXE)
                self.assertIsNone(env_ok); self.assertFalse(fg_ok); self.assertIn("Classic", start)
                self.assertFalse(inp.authorized_foreground(HWND, foreground=lambda: HWND + 1,
                                                           process_name=lambda h: LAB))
                now.value = 10.0 + LV.FRESH_S + 0.5                                # stalled verifier
                self.assertEqual(self.gates(), (OLD, False, OLD))
                now.value = 10.0
                self.assertEqual(self.gates(), (None, True, None))
                LV.end()
                self.assertEqual(self.gates(), (OLD, False, OLD))

    def test_a_lost_verification_closes_the_gate_at_once(self):
        rows, seen = Box(list(LAB_ROWS)), threading.Event()
        with release_switch(), win():
            self.assertIsNone(LV.begin(HWND, on_lost=lambda why: seen.set(), recheck_s=0.01,
                                       **good(tcp_rows=lambda: rows.value)))
            self.assertIsNone(inp.environment_blocked_reason())
            rows.value = [(PID, LV.TCP_ESTABLISHED, ip("8.8.8.8"))]
            self.assertTrue(seen.wait(5))
            self.assertEqual(inp.environment_blocked_reason(), OLD)
            self.assertFalse(inp.authorized_foreground(HWND, foreground=lambda: HWND, process_name=lambda h: LAB))

    @unittest.skipUnless(sys.platform == "win32", "Win32Keyboard needs Windows")
    def test_no_key_down_passes_s1_in_release_without_an_active_verification(self):
        def keyboard():
            k = inp.Win32Keyboard(owner=inp.InputOwner("Local\\MSFarmBot.LabVerificationTest." + uuid.uuid4().hex))
            self.addCleanup(k.release_owner)
            k.user32 = mock.Mock(); k.user32.SendInput.return_value = 1          # never the real SendInput
            return k
        with release_switch(), mock.patch.object(inp, "_foreground_hwnd", return_value=HWND), \
                mock.patch("msbot.capture.window_process_name", return_value=LAB):
            k = keyboard()
            with self.assertRaises(inp.InputRefused) as cm:
                k.down("left")
            self.assertNotIsInstance(cm.exception, inp.InputOwnedElsewhere)
            k.user32.SendInput.assert_not_called()
            self.assertIsNone(LV.begin(HWND, recheck_s=3600, **good()))
            k.down("left"); k.up("left")
            self.assertEqual(k.user32.SendInput.call_count, 2)
            LV.end()
            with self.assertRaises(inp.InputRefused):
                k.down("left")
            self.assertEqual(k.user32.SendInput.call_count, 2)

    def test_the_development_path_is_unchanged(self):
        with development(True), win():
            self.assertFalse(release.is_release())
            self.assertIsNone(inp.environment_blocked_reason())                    # the lab launcher, as before
        self.assertIsNone(LV.begin(HWND, recheck_s=3600, **good()))
        with development(False), win():                                          # target-aware: environment remains lab-only
            self.assertIn("Cosmic lab launcher", inp.environment_blocked_reason())
            self.assertTrue(inp.authorized_foreground(HWND, foreground=lambda: HWND, process_name=lambda h: inp.CLASSIC_GAME_EXE))
        with release_switch(), mock.patch.object(inp.sys, "platform", "linux"):
            self.assertIn("needs Windows", inp.environment_blocked_reason())


if __name__ == "__main__":
    unittest.main()

class TestClassicAuthorization(_Clean):
    def test_explicit_classic_authorization_requires_process_and_resolution(self):
        env = {"MSBOT_CLASSIC_INPUT": "1"}
        classic = dict(good(), env=env,
                       account=lambda: admin(), process_name=lambda h: inp.CLASSIC_GAME_EXE,
                       client_size=lambda h: (1366, 768), tcp_rows=lambda: (_ for _ in ()).throw(AssertionError("Classic TCP not needed")))
        self.assertIsNone(LV.verify(HWND, **classic))
        self.assertIsNone(LV.verify(HWND, running=True, **classic))

        wrong_size = dict(classic, client_size=lambda h: (800, 600))
        self.assertIsNotNone(LV.verify(HWND, **wrong_size))
        wrong_process = dict(classic, process_name=lambda h: LAB)
        self.assertIsNotNone(LV.verify(HWND, **wrong_process))
        no_account = dict(classic, account=None)
        self.assertIn("no account", LV.verify(HWND, **no_account))

    def test_agent_session_remains_refused_and_authorization_is_source_only(self):
        env = {LV.AGENT_ENV: "1", "MSBOT_CLASSIC_INPUT": "1"}
        classic = dict(good(), env=env, process_name=lambda h: inp.CLASSIC_GAME_EXE,
                       client_size=lambda h: (1366, 768))
        self.assertIn("agent session", LV.verify(HWND, **classic))
        with mock.patch("msbot.release.is_release", return_value=True):
            self.assertIsNone(LV.verify(HWND, **dict(good(), env={"MSBOT_CLASSIC_INPUT": "1"},
                                                        process_name=lambda h: inp.CLASSIC_GAME_EXE,
                                                        client_size=lambda h: (1366, 768))))
