"""A frozen build's key-release guard dispatch, its bundled native binary and the F-09 unsigned-DLL fallback (R3,
2026-12-06) - OFFLINE: a simulated frozen build (sys.frozen, sys._MEIPASS) over a bundle staged from the manifest.

- GUARD: the frozen host starts the guard as its own EXE with FROZEN_FLAG; through the frozen entry script the guard
  child becomes READY on its pipes, disarms on CLEAN, and releases when its host is gone. These children run the REAL
  guard code in RECORD-ONLY mode (--record): it writes what it would release to a file and never sends a key, even if
  this test process dies. The dispatch imports no interface or recognition library.
- NATIVE IN THE BUNDLE: the bundled DLL is the pinned binary and loads; the R-B8 catalog is read from the bundle.
- F-09: when the bundled DLL is missing, is not the tested file, or a software policy blocks loading it (unsigned),
  the matcher is 'unavailable' and the ORIGINAL OpenCV match runs alone. Never both paths for one template."""
import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path, PureWindowsPath
from unittest import mock

from msbot import install_layout as L
from msbot import release
from msbot.farm import release_guard as RG
from msbot.perception import native_match as NM
from release_build import bundle_manifest as BM
from tests.test_native_match import HAVE, Calls, make_catalog
from tests.test_release_bundle import fake_web_build

ENTRY = release.SOURCE_ROOT / "release_build" / "msbot_entry.py"
HEAVY = ("PySide6", "cv2", "numpy", "qfluentwidgets", "msbot.modern_app", "msbot.ui", "msbot.farm.input", "rb8")
POLICY_BLOCK = OSError(22, "An Application Control policy has blocked this file", None, 4551)   # WinError 4551


@contextlib.contextmanager
def frozen_build(bundle, executable=None):
    with contextlib.ExitStack() as st:
        st.enter_context(mock.patch.object(sys, "frozen", True, create=True))
        st.enter_context(mock.patch.object(sys, "_MEIPASS", str(bundle), create=True))
        if executable is not None:
            st.enter_context(mock.patch.object(sys, "executable", str(executable)))
        yield


def records(path):
    p = Path(path)
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


class _Tmp(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.t, True)


# ------------------------------------------------------------------------------------------ the guard's dispatch
class TestFrozenGuardDispatch(_Tmp):
    EXE = Path(r"C:\Users\someone\AppData\Local\Programs") / release.APP_DIR_NAME / "versions" / "1.0.0" / L.APP_EXE

    def frozen_command(self, keys, log, record, pid=None):
        """The real command a frozen host builds, with its EXE replaced by 'this Python + the frozen entry script'."""
        with mock.patch.object(sys, "frozen", True, create=True), mock.patch.object(sys, "executable", str(self.EXE)):
            cmd = RG.command(os.getpid() if pid is None else pid, keys, log, record)
        self.assertEqual(cmd[:2], [str(self.EXE), RG.FROZEN_FLAG])               # the same EXE, with the flag
        return [sys.executable, str(ENTRY)] + cmd[1:]

    def test_the_frozen_host_starts_its_own_exe_with_the_flag(self):
        with frozen_build(self.t / "bundle", executable=self.EXE):
            self.assertEqual(RG.command(4242, ["left", "right"]),
                             [str(self.EXE), RG.FROZEN_FLAG, "--pid", "4242", "--keys", "left,right"])
            self.assertEqual(L.running_install(), (self.EXE.parents[2], "1.0.0"))
        # The guard's working folder is its package's root: in a one-folder bundle, _internal (= resource_root()).
        bundled = PureWindowsPath(self.EXE.parent / L.BUNDLE_DIR / "msbot" / "farm" / "release_guard.pyc")
        self.assertEqual(bundled.parents[2], PureWindowsPath(self.EXE.parent / L.BUNDLE_DIR))
        self.assertEqual(Path(RG.__file__).resolve().parents[2], RG.ROOT)

    def test_through_the_frozen_entry_the_guard_arms_and_disarms_on_its_pipes(self):
        log, rec = self.t / "guard.log", self.t / "record.jsonl"
        cmd = self.frozen_command(["left", "right"], log, rec)
        g = RG.ReleaseGuard(["left", "right"], log=log, record=rec)
        with mock.patch.object(RG, "command", return_value=cmd), \
                mock.patch.dict(os.environ, {"PYTHONPATH": str(release.SOURCE_ROOT)}):
            self.assertTrue(g.start(timeout=30), g.status())
        self.addCleanup(lambda: g.proc.poll() is None and g.proc.kill())
        self.assertTrue(g.alive())
        self.assertTrue(g.disarm(timeout=30)); self.assertEqual(g.status()["state"], "disarmed")
        self.assertEqual([e["event"] for e in records(log)], ["armed", "disarmed"])
        self.assertEqual(records(log)[0]["keys"], ["left", "right"])
        self.assertEqual(records(rec), [])                                        # nothing would have been released

    def test_through_the_frozen_entry_the_guard_releases_when_its_host_is_gone(self):
        host = subprocess.Popen([sys.executable, "-c", "pass"]); host.wait(30)       # an ended host process
        log, rec = self.t / "guard.log", self.t / "record.jsonl"
        cmd = self.frozen_command(["ctrl", "left"], log, rec, pid=host.pid)
        g = RG.ReleaseGuard(["ctrl", "left"], log=log, record=rec, pid=host.pid)
        with mock.patch.object(RG, "command", return_value=cmd), \
                mock.patch.dict(os.environ, {"PYTHONPATH": str(release.SOURCE_ROOT)}):
            started = g.start(timeout=30)
        self.addCleanup(lambda: g.proc is not None and g.proc.poll() is None and g.proc.kill())
        if started:                                       # READY, then the guard finds the host gone at once
            self.assertEqual(g.proc.wait(30), RG.EXIT_RELEASED)
            g._close(g.proc.stdin)
        self.assertEqual([r["released"] for r in records(rec)], [["ctrl", "left"]])
        self.assertEqual(records(log)[-1]["event"], "released")

    def test_the_dispatch_imports_no_interface_or_recognition_library(self):
        rec = self.t / "record.jsonl"
        p = subprocess.run([sys.executable, "-X", "importtime", str(ENTRY), RG.FROZEN_FLAG, "--pid", str(os.getpid()),
                            "--keys", "left", "--record", str(rec)], input="CLEAN\n", capture_output=True, text=True,
                           timeout=60, cwd=str(release.SOURCE_ROOT),
                           env=dict(os.environ, PYTHONPATH=str(release.SOURCE_ROOT)))
        self.assertEqual(p.returncode, RG.EXIT_CLEAN, p.stderr[-800:])
        self.assertEqual(p.stdout.strip(), RG.READY)
        imported = {line.rsplit("|", 1)[-1].strip() for line in p.stderr.splitlines() if line.startswith("import time:")}
        self.assertIn("msbot.farm.release_guard", imported)
        for heavy in HEAVY:
            self.assertFalse([m for m in imported if m == heavy or m.startswith(heavy + ".")], heavy)
        self.assertEqual(records(rec), [])


# ------------------------------------------------------------------------------------------ native DLL in the bundle
@unittest.skipUnless(HAVE, "Windows x64 with the native binary only")
class TestNativeInTheBundle(_Tmp):
    MAP = "999000001"

    def setUp(self):
        super().setUp()
        from rb8.diagnostics import Diagnostics
        self.D = Diagnostics
        self.scene = make_catalog(self.t / "rb8src")
        self.bundle = self.t / "_internal"
        self.ext = {release.RB8_CATALOG: self.t / "rb8src", release.WEB_UI: fake_web_build(self.t / "websrc")}
        BM.stage(self.bundle, external=self.ext)

    def detect(self, matcher):
        """One R-B8 detection from the BUNDLED catalog with the given process matcher; (result, Calls, status)."""
        import rb8.diagnostics as RD
        with frozen_build(self.bundle), mock.patch.object(NM, "_instance", matcher), Calls() as c:
            cat = RD.default_catalog()
            self.assertEqual(cat, self.bundle / release.RB8_CATALOG)
            d = self.D(cat, self.t / "cache", native=True)
            r = d.detect(self.scene, 1, self.MAP)
        return r, c, d.native_status()

    def baseline(self):
        import rb8.diagnostics as RD
        with frozen_build(self.bundle), Calls() as c:
            r = self.D(RD.default_catalog(), self.t / "cache0").detect(self.scene, 1, self.MAP)
        return [(o.name, o.box, o.confidence) for o in r.monsters], c

    def test_the_bundled_binary_is_the_pinned_one_and_loads(self):
        self.assertEqual(BM.verify_bundle(self.bundle, external=self.ext), [])
        with frozen_build(self.bundle):
            dll = release.resource_path(BM.NATIVE_DLL)
        self.assertEqual(dll, self.bundle / "msbot" / "native" / "rb8_norm2.dll")
        # native_match finds it beside its package: <bundle>/msbot/perception/native_match.pyc -> <bundle>/msbot/native
        self.assertEqual(Path(self.bundle / "msbot/perception/native_match.pyc").parent.parent / "native" / "rb8_norm2.dll",
                         dll)
        nn = NM.NativeNorm(dll=dll)
        self.assertEqual((nn.state, nn.binary), (NM.ACTIVE, NM.TESTED_SHA256))
        want, base = self.baseline()
        r, c, st = self.detect(nn)
        self.assertEqual([(o.name, o.box, o.confidence) for o in r.monsters], want); self.assertEqual(len(want), 4)
        self.assertEqual(c.gray_normalised, 0); self.assertGreater(c.gray_raw, 0)       # the native path alone
        self.assertEqual(st["state"], "active")

    def fallback(self, nn, reason):
        self.assertEqual((nn.state, nn.lib), (NM.UNAVAILABLE, None)); self.assertIn(reason, nn.reason)
        want, base = self.baseline()
        r, c, st = self.detect(nn)
        self.assertEqual([(o.name, o.box, o.confidence) for o in r.monsters], want)     # same detections
        self.assertEqual((c.gray_raw, c.gray_normalised), (0, base.gray_normalised))     # the original path alone
        self.assertGreater(c.gray_normalised, 0)
        self.assertEqual((st["state"], st["fatal"]), ("unavailable", None))

    def test_f09_a_missing_bundled_binary_falls_back_to_the_original_match(self):
        (self.bundle / BM.NATIVE_DLL).unlink()
        with frozen_build(self.bundle):
            dll = release.resource_path(BM.NATIVE_DLL)
        with self.assertLogs("msbot.native", "WARNING"):
            nn = NM.NativeNorm(dll=dll)
        self.fallback(nn, "not readable")

    def test_f09_a_different_binary_is_never_loaded_and_the_original_match_runs(self):
        dll = self.bundle / BM.NATIVE_DLL
        dll.write_bytes(dll.read_bytes() + b"\0")
        with mock.patch.object(NM.ctypes, "CDLL", side_effect=AssertionError("a different binary was loaded")), \
                self.assertLogs("msbot.native", "WARNING"):
            nn = NM.NativeNorm(dll=dll)
        self.fallback(nn, "not the tested one")

    def test_f09_a_policy_that_blocks_the_unsigned_binary_falls_back_to_the_original_match(self):
        dll = self.bundle / BM.NATIVE_DLL
        self.assertEqual(BM.sha256(dll), NM.TESTED_SHA256)                       # the right file, but blocked
        with mock.patch.object(NM.ctypes, "CDLL", side_effect=POLICY_BLOCK) as load, \
                self.assertLogs("msbot.native", "WARNING"):
            nn = NM.NativeNorm(dll=dll)
        load.assert_called_once_with(str(dll))
        self.fallback(nn, "cannot be loaded")


class TestNoLabModeInACustomerBuild(unittest.TestCase):
    """User decision (2026-12-06, R3 review MAJOR-1): an installed (customer) build never enables lab mode or game
    input through the lab variable. One rule, msbot.release.lab_mode; a development checkout is unchanged."""
    LAB = {release.LAB_ENV: "1"}

    def test_the_rule(self):
        self.assertEqual(release.LAB_ENV, "MSBOT_LAB")
        self.assertTrue(release.lab_mode(env=self.LAB, frozen=False))                       # the lab launcher
        self.assertFalse(release.lab_mode(env=self.LAB, frozen=True))                       # installed build
        self.assertFalse(release.lab_mode(env=dict(self.LAB, MSBOT_RELEASE="1"), frozen=False))   # release config
        self.assertFalse(release.lab_mode(env=dict(self.LAB, MSBOT_RELEASE="0"), frozen=True))    # cannot be undone
        self.assertFalse(release.lab_mode(env={}, frozen=False))

    def test_a_development_checkout_is_unchanged(self):
        for value in ("1", "0", "", "true", " 1", None):
            env = {} if value is None else {release.LAB_ENV: value}
            self.assertEqual(release.lab_mode(env=env, frozen=False), env.get(release.LAB_ENV) == "1", value)

    def test_every_reader_follows_the_rule_in_a_frozen_build(self):
        from msbot import maplib
        with mock.patch.dict(os.environ, self.LAB), mock.patch.object(sys, "frozen", True, create=True):
            self.assertFalse(maplib.lab_mode())
            self.assertFalse(release.lab_mode())
        with mock.patch.dict(os.environ, self.LAB):
            os.environ.pop(release.RELEASE_ENV, None)
            self.assertTrue(maplib.lab_mode())                                              # the lab, unchanged

    @unittest.skipUnless(sys.platform == "win32", "the S1 gate refuses everything off Windows anyway")
    def test_the_input_gate_refuses_a_customer_build_even_with_the_lab_variable(self):
        from msbot.farm import input as INP
        with mock.patch.dict(os.environ, self.LAB), mock.patch.object(sys, "frozen", True, create=True):
            why = INP.environment_blocked_reason()
        self.assertIsNotNone(why)
        self.assertIn("not available in this build", why)
        self.assertNotIn(release.LAB_ENV, why)                                              # m2: no lab detail
        self.assertNotRegex(why.lower(), r"\blab\b")
        with mock.patch.dict(os.environ, self.LAB), mock.patch.object(sys, "frozen", False, create=True):
            os.environ[release.RELEASE_ENV] = "1"                                           # release from source
            why = INP.environment_blocked_reason()
        self.assertIn("not available in this build", why)
        self.assertNotIn("customer", why.lower())                                           # m2: true for both
        with mock.patch.dict(os.environ, self.LAB):
            os.environ.pop(release.RELEASE_ENV, None)
            self.assertIsNone(INP.environment_blocked_reason())                             # the lab, unchanged

    def test_no_runtime_module_reads_the_lab_variable_itself(self):
        """m1: any QUOTED use of the variable's name outside msbot/release.py counts (environ.get, environ[...],
        getenv, `in os.environ`, a local constant...), not only two read forms."""
        import re
        quoted = re.compile(r"['\"]" + release.LAB_ENV + r"['\"]")
        own = release.SOURCE_ROOT / "msbot" / "release.py"
        hits = [str(p.relative_to(release.SOURCE_ROOT)) for d in ("msbot", "rb8", "release_build")
                for p in (release.SOURCE_ROOT / d).rglob("*.py")
                if p != own and quoted.search(p.read_text(encoding="utf-8"))]
        self.assertEqual(hits, [])                       # every reader goes through release.lab_mode

    def test_the_entry_points_choose_the_customer_data_folder_with_the_lab_variable_set(self):
        """m4: both customer entry points pick data_maps (never data_lab) in an installed build, even with the lab
        variable set; a development checkout with it still picks data_lab. Each entry is stopped right after it
        chooses the folder (the next import fails), so no window, capture or guard is started."""
        from msbot import maps_app, modern_app
        from msbot.farm import release_guard

        class _Stop(Exception):
            pass

        class _NoCapture(types.ModuleType):
            def __getattr__(self, name):
                raise _Stop(name)

        for entry in (modern_app, maps_app):
            for frozen, want in ((True, "data_maps"), (False, "data_lab")):
                with self.subTest(entry=entry.__name__, frozen=frozen), \
                        mock.patch.dict(os.environ, self.LAB), \
                        mock.patch.object(sys, "frozen", frozen, create=True), \
                        mock.patch.object(release_guard, "dispatch", lambda: None), \
                        mock.patch.dict(sys.modules, {"msbot.capture": _NoCapture("msbot.capture")}):
                    os.environ.pop(release.RELEASE_ENV, None)
                    os.environ.pop("MSBOT_DATA_DIR", None)
                    with self.assertRaises((_Stop, ImportError)):
                        entry.main([])
                    self.assertEqual(Path(os.environ["MSBOT_DATA_DIR"]).name, want)


if __name__ == "__main__":
    unittest.main()
