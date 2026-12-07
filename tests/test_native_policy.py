"""F-09 (V1 packaging): Windows refuses the unsigned native DLL - OFFLINE.

A software policy (AppLocker, WDAC / Device Guard, code integrity, an antivirus) can refuse msbot/native/rb8_norm2.dll
when it is read or when it is loaded. Every such refusal must leave the matcher 'unavailable': a recoverable
degradation with a named reason and one warning, the ORIGINAL OpenCV match alone for every template, no start-up
self-test, never NativeFault and never both paths. Nothing re-enables or reloads the native path afterwards.

The refusals are injected by mocking the read (Path.read_bytes) or the load (ctypes.CDLL) with the exception Python
itself raises for that Windows error (ctypes.WinError builds the same OSError as ctypes' own LoadLibrary failure).
A failed export lookup uses ctypes' real lookup on a loaded module that lacks the export. No policy is changed, no
game window, no input."""
import ctypes
import logging
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

from msbot.perception import monsters as M
from msbot.perception import native_match as NM
from tests import synthetic as S
from tests.test_native_match import HAVE, Calls, make_catalog

REAL_CDLL = ctypes.CDLL
# Windows error codes a policy-style refusal can give: at the load (LoadLibrary) or at the read (CreateFile).
POLICY = {1260: "ERROR_ACCESS_DISABLED_BY_POLICY", 225: "ERROR_VIRUS_INFECTED", 1275: "ERROR_DRIVER_BLOCKED",
          577: "ERROR_INVALID_IMAGE_HASH", 5: "ERROR_ACCESS_DENIED", 193: "ERROR_BAD_EXE_FORMAT",
          4551: "ERROR_SYSTEM_INTEGRITY_POLICY_VIOLATION (WDAC)", 126: "ERROR_MOD_NOT_FOUND (ctypes' own message)"}


def refusal(code):
    """The exception Python raises when Windows refuses the DLL with this error code."""
    if code == 126:                                     # ctypes turns this one into its own FileNotFoundError
        return FileNotFoundError(f"Could not find module '{NM.DLL}' (or one of its dependencies).")
    return ctypes.WinError(code)


def refuse_read(code, refused):
    """Patch Path.read_bytes so that reading the native DLL is refused with this error code (each refused read is
    appended to `refused`); every other file reads normally."""
    real = type(NM.DLL).read_bytes

    def read_bytes(self):
        if Path(self) == NM.DLL:
            refused.append(Path(self)); raise refusal(code)
        return real(self)
    return mock.patch.object(type(NM.DLL), "read_bytes", read_bytes)


class Without:
    """A loaded library whose named export cannot be found (raises as ctypes does)."""

    def __init__(self, lib, name):
        self._lib, self._name = lib, name

    def __getattr__(self, k):
        if k == self._name:
            raise AttributeError(f"function '{k}' not found")
        return getattr(self._lib, k)


@unittest.skipUnless(HAVE, "Windows x64 with the native binary only")
class TestPolicyRefusal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.im, cls.prof = S.scene(monsters=(("snail", 900, 430, "left"), ("snail", 300, 430, "right"))), S.profile()
        cls.gray = cv2.cvtColor(cls.im, cv2.COLOR_BGR2GRAY)
        cls.tpl = np.ascontiguousarray(cls.gray[400:440, 280:330])
        with Calls() as c:
            cls.want = M.detect_monsters(cls.im, cls.prof, coarse=True)       # the original search, no matcher
        cls.templates = c.gray_normalised

    def made(self, logs, nn):
        """One WARNING that names the degradation; nothing CRITICAL (that is the fault path)."""
        self.assertEqual([r.levelno for r in logs.records], [logging.WARNING])
        self.assertIn("UNAVAILABLE", logs.output[0]); self.assertIn("original OpenCV match", logs.output[0])
        self.assertIn(nn.reason, logs.output[0])

    def check_unavailable(self, nn, reason, binary):
        """'unavailable' with the reason; the original match alone, nothing prepared, no reload, no state change."""
        self.assertEqual((nn.state, nn.lib, nn.active, nn.binary), (NM.UNAVAILABLE, None, False, binary))
        self.assertIn(reason, nn.reason)
        st = nn.status()
        self.assertEqual((st["state"], st["faults"], st["native_maps"], st["self_test_ms"]), ("unavailable", 0, 0, None))
        with Calls() as c, mock.patch.object(NM, "Frame", side_effect=AssertionError("no Frame may be prepared")), \
                mock.patch.object(NM.ctypes, "CDLL", side_effect=AssertionError("nothing may be loaded again")):
            self.assertIsNone(nn.frame(self.gray)); self.assertIsNone(nn.score_map(None, self.tpl))
            for _ in range(2):
                self.assertEqual(M.detect_monsters(self.im, self.prof, coarse=True, native=nn), self.want)
        self.assertEqual((c.gray_raw, c.gray_normalised), (0, 2 * self.templates))     # the original path alone
        self.assertEqual(nn.status(), st)

    def test_a_load_refused_after_the_hash_check_passed(self):
        """The shipped, pinned file is read and its SHA-256 matches; LoadLibrary then refuses it."""
        self.assertGreater(self.templates, 0)
        for code, name in POLICY.items():
            with self.subTest(code=code, name=name):
                with mock.patch.object(NM.ctypes, "CDLL", side_effect=refusal(code)) as load, \
                        mock.patch.object(NM.NativeNorm, "self_test", side_effect=AssertionError("no self-test")), \
                        self.assertLogs("msbot.native", "DEBUG") as logs:
                    nn = NM.NativeNorm()
                load.assert_called_once_with(str(NM.DLL))
                self.made(logs, nn)
                self.check_unavailable(nn, "binary cannot be loaded", NM.TESTED_SHA256)    # the right file, refused

    def test_a_read_refused_by_policy(self):
        """An antivirus or an access rule refuses the file itself: nothing is hashed or loaded."""
        for code in (225, 5, 1260, 4551):
            with self.subTest(code=code, name=POLICY[code]):
                refused = []
                with refuse_read(code, refused), \
                        mock.patch.object(NM.ctypes, "CDLL", side_effect=AssertionError("a refused file was loaded")), \
                        self.assertLogs("msbot.native", "DEBUG") as logs:
                    nn = NM.NativeNorm()
                self.assertEqual(refused, [NM.DLL])
                self.made(logs, nn)
                self.check_unavailable(nn, "binary not readable", None)

    def test_an_export_that_cannot_be_found(self):
        """The load succeeds but an exported function is missing (ctypes raises AttributeError)."""
        cases = [("a module without the exports", lambda name, *a, **k: REAL_CDLL("kernel32"))]     # real ctypes lookup
        for fn in ("rb8n2_version", "rb8n2_prepare", "rb8n2_apply"):
            cases.append((f"{fn} missing", lambda name, *a, _fn=fn, **k: Without(REAL_CDLL(name), _fn)))
        for label, loader in cases:
            with self.subTest(label):
                with mock.patch.object(NM.ctypes, "CDLL", side_effect=loader) as load, \
                        mock.patch.object(NM.NativeNorm, "self_test", side_effect=AssertionError("no self-test")), \
                        self.assertLogs("msbot.native", "DEBUG") as logs:
                    nn = NM.NativeNorm()
                load.assert_called_once_with(str(NM.DLL))
                self.made(logs, nn)
                self.check_unavailable(nn, "binary cannot be loaded (AttributeError)", NM.TESTED_SHA256)

    def test_the_start_up_self_test_under_a_refused_load(self):
        """The process-wide matcher (NM.get) under a refused load: created once, no self-test, no comparison with
        OpenCV, one warning, and the same 'unavailable' matcher on every later call (no second load)."""
        made = []

        class Spy(NM.NativeNorm):
            def self_test(self):
                made.append(1); return super().self_test()

        with mock.patch.object(NM, "_instance", None), mock.patch.object(NM, "NativeNorm", Spy), \
                mock.patch.object(NM.ctypes, "CDLL", side_effect=refusal(1260)) as load, Calls() as c, \
                self.assertLogs("msbot.native", "DEBUG") as logs:
            a = NM.get(); b = NM.get()
        self.assertIs(a, b); self.assertEqual((made, load.call_count, sum(c.n.values())), ([], 1, 0))
        self.made(logs, a)
        self.check_unavailable(a, "binary cannot be loaded", NM.TESTED_SHA256)
        with Calls() as c, mock.patch.object(NM, "Frame", side_effect=AssertionError("no Frame may be prepared")):
            self.assertFalse(a.self_test())                     # even asked directly: nothing runs, nothing raises
        self.assertEqual((sum(c.n.values()), a.state, a.lib), (0, NM.UNAVAILABLE, None))


@unittest.skipUnless(HAVE, "Windows x64 with the native binary only")
class TestRb8UnderPolicy(unittest.TestCase):
    """R-B8 asks for the native path; the process-wide matcher is created under a refusal. The host sees the
    degradation, detections are the original ones, through the original match alone, and nothing is fatal."""
    MAP = "999000001"

    def setUp(self):
        from rb8.diagnostics import Diagnostics
        self.D = Diagnostics
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp, True)
        self.scene = make_catalog(self.tmp / "catalog")

    @staticmethod
    def boxes(r):
        return [(o.name, o.box, o.confidence, o.facing, o.x, o.feet_y) for o in r.monsters]

    def test_the_host_reports_the_degradation_and_the_original_match_runs(self):
        want = self.boxes(self.D(self.tmp / "catalog", self.tmp / "cache").detect(self.scene, 1, self.MAP))
        self.assertEqual(len(want), 4)
        refused = []
        for stage, refuse in (("load 1260", mock.patch.object(NM.ctypes, "CDLL", side_effect=refusal(1260))),
                              ("read 225", refuse_read(225, refused))):
            with self.subTest(stage):
                with mock.patch.object(NM, "_instance", None), refuse, Calls() as c, \
                        self.assertLogs("msbot.native", "WARNING"), self.assertLogs("msbot.rb8", "INFO") as rlogs:
                    d = self.D(self.tmp / "catalog", self.tmp / "cache", native=True)
                    got = [self.boxes(d.detect(self.scene, n, self.MAP)) for n in (1, 2)]
                    st = d.native_status()
                self.assertEqual(got, [want, want])
                self.assertEqual((c.gray_raw, c.gray_normalised), (0, 16))             # 8 templates x 2, original only
                self.assertEqual((st["state"], st["fatal"], st["faults"], st["native_maps"]), ("unavailable", None, 0, 0))
                self.assertIn("cannot be loaded" if stage.startswith("load") else "not readable", st["reason"])
                self.assertTrue(any("original OpenCV match" in ln for ln in rlogs.output))
                self.assertIsNone(d.fatal)
        self.assertEqual(refused, [NM.DLL])


if __name__ == "__main__":
    unittest.main()
