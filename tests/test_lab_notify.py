"""Phone notifications for the agent lab workflow (tools/lab_notify.py): send only, the existing ntfy channel, no spam.
Every test uses a fake push and temporary files: nothing is ever sent to the real channel."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools import lab_notify as N

TOPIC = "test-channel-0123456789"


class Fake:
    def __init__(self, ok=True):
        self.calls, self.ok = [], ok

    def __call__(self, topic, title, message, priority="urgent", wait=False, **kw):
        self.calls.append((topic, title, message, priority))
        return (self.ok, "HTTP 200" if self.ok else "URLError")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); d = Path(self.tmp.name)
        (d / "cfg_empty.json").write_text(json.dumps({"ntfy_topic": ""}))
        (d / "cfg.json").write_text(json.dumps({"ntfy_topic": TOPIC}))
        self.p = [mock.patch.object(N, "CONFIGS", [d / "cfg_empty.json", d / "missing.json", d / "cfg.json"]),
                  mock.patch.object(N, "STATE", d / "state.json"), mock.patch.object(N, "LOG", d / "notify.log")]
        for p in self.p:
            p.start()
        self.log = d / "notify.log"

    def tearDown(self):
        for p in self.p:
            p.stop()
        self.tmp.cleanup()


class TestNotify(Base):
    def test_sends_to_the_first_valid_configured_channel_and_never_logs_it(self):
        f = Fake()
        self.assertEqual(N.notify("milestone", "Fix cycle 2 done - report ready", now=1000, push=f), (True, "HTTP 200"))
        self.assertEqual(f.calls, [(TOPIC, N.KINDS["milestone"][0], "Fix cycle 2 done - report ready", "default")])
        self.assertNotIn(TOPIC, self.log.read_text())
        self.assertEqual(f.calls[0][3], "default")
        N.notify("blocker", "x", now=1001, push=f); N.notify("approval", "y", now=1002, push=f)
        self.assertEqual([c[3] for c in f.calls], ["default", "urgent", "high"])

    def test_the_same_message_is_not_repeated_within_30_minutes(self):
        f = Fake()
        N.notify("approval", "grant renewal", now=1000, push=f)
        self.assertEqual(N.notify("approval", "grant renewal", now=1000 + 600, push=f), (False, "repeat suppressed"))
        self.assertTrue(N.notify("approval", "grant renewal", now=1000 + N.REPEAT_S + 1, push=f)[0])
        self.assertEqual(len(f.calls), 2)

    def test_at_most_twelve_per_hour(self):
        self.assertEqual(N.MAX_PER_HOUR, 12)                                       # user, 2026-12-01 (was 6)
        f = Fake()
        res = [N.notify("milestone", f"m{k}", now=1000 + k, push=f)[0] for k in range(14)]
        self.assertEqual(res, [True] * 12 + [False] * 2)
        self.assertEqual(N.notify("approval", "needs you", now=1000 + 20, push=f), (False, "hourly cap"))  # all kinds
        self.assertTrue(N.notify("milestone", "later", now=1000 + 3601, push=f)[0])

    def test_failed_sends_do_not_count_and_nothing_raises(self):
        self.assertEqual(N.notify("blocker", "x", now=1, push=Fake(ok=False))[0], False)
        self.assertTrue(N.notify("blocker", "x", now=2, push=Fake())[0])           # not suppressed as a repeat
        boom = mock.Mock(side_effect=RuntimeError("network"))
        self.assertEqual(N.notify("blocker", "y", now=3, push=boom), (False, "notify error: RuntimeError"))
        self.assertEqual(N.notify("nonsense", "z", push=Fake())[0], False)

    def test_no_channel_configured_sends_nothing(self):
        with mock.patch.object(N, "CONFIGS", [Path(self.tmp.name) / "cfg_empty.json"]):
            f = Fake()
            self.assertEqual(N.notify("milestone", "x", push=f), (False, "no channel configured"))
            self.assertEqual(f.calls, [])

    def test_text_is_one_short_line(self):
        f = Fake()
        N.notify("milestone", "a\nb   c" + "x" * 500, now=1, push=f)
        self.assertEqual(f.calls[0][2][:5], "a b c"); self.assertLessEqual(len(f.calls[0][2]), N.MAX_LEN)


class TestBatchMessage(unittest.TestCase):
    def test_only_abnormal_ends_notify_and_the_text_has_no_paths(self):
        for why in (None, "operator STOP file", "total time cap"):
            self.assertIsNone(N.batch_message(why))
        m = N.batch_message("session 2: safety / unexpected stop: emergency stop (F12)")
        self.assertIn("safety / unexpected stop", m)
        m = N.batch_message(r"runner stopped: OSError('C:\\Users\\someone\\x'); key release failed: OSError()")
        self.assertIn("KEY RELEASE FAILED", m); self.assertNotIn("Users", m)
        self.assertIn("unexpected end", N.batch_message("something new"))


if __name__ == "__main__":
    unittest.main()
