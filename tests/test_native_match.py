"""Native normalisation of the grayscale template pre-pass (msbot.perception.native_match) - OFFLINE.

OpenCV's own match is the reference in every test. Covered: identity of the shipped binary, bit-identical score maps,
declined inputs, the native routine's own argument checks, recoverable failures (disable + original match),
unrecoverable faults (NativeFault, never a silent fallback), ONE path per template, the unchanged default (off), and
the opt-in R-B8 integration with its reporting. No game window, no input, no user data outside the repository."""
import collections
import ctypes
import glob
import hashlib
import inspect
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

from msbot import maplib
from msbot.config import Profile, monster_key
from msbot.perception import matching as MAT
from msbot.perception import monsters as M
from msbot.perception import native_match as NM
from tests import synthetic as S

ROOT = Path(__file__).resolve().parents[1]
HAVE = sys.platform == "win32" and NM.DLL.is_file()
FRAMES = sorted(glob.glob(str(ROOT / "tests" / "fixtures" / "real" / "*.png")))
NN = None


def setUpModule():
    global NN
    if HAVE:
        NN = NM.NativeNorm()                                    # one self-test for the whole module


def ref(img, tpl):
    return cv2.matchTemplate(img, tpl, cv2.TM_CCOEFF_NORMED)


class Lib:
    """The real library with some functions replaced (failure injection)."""

    def __init__(self, lib, **over):
        self._lib, self._over = lib, over

    def __getattr__(self, k):
        return self._over[k] if k in self._over else getattr(self._lib, k)


def access_violation(*a):
    raise OSError("exception: access violation reading 0x0000000000001000")    # what ctypes raises on Windows


class Calls:
    """Counts cv2.matchTemplate calls by (method, image channels) while active. Thread-safe."""

    def __init__(self):
        self.n, self._lock, self._real = collections.Counter(), threading.Lock(), cv2.matchTemplate

    def __enter__(self):
        def counting(image, templ, method, *a, **k):
            with self._lock:
                self.n[(method, 1 if image.ndim == 2 else image.shape[2])] += 1
            return self._real(image, templ, method, *a, **k)
        self._p = mock.patch.object(cv2, "matchTemplate", counting); self._p.start(); return self

    def __exit__(self, *a):
        self._p.stop()

    @property
    def gray_normalised(self):                                  # the ORIGINAL pre-pass match
        return self.n[(cv2.TM_CCOEFF_NORMED, 1)]

    @property
    def gray_raw(self):                                         # the raw correlation the NATIVE path builds on
        return self.n[(cv2.TM_CCORR, 1)]


@unittest.skipUnless(HAVE, "Windows x64 with the native binary only")
class TestBinaryIdentity(unittest.TestCase):
    def test_the_shipped_binary_is_the_tested_one(self):
        man = json.loads((NM.DLL.parent / "BINARY.json").read_text(encoding="utf-8"))
        raw = NM.DLL.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), NM.TESTED_SHA256)
        self.assertEqual((man["sha256"], man["bytes"], man["version"]), (NM.TESTED_SHA256, len(raw), NM.VERSION))
        self.assertEqual(hashlib.sha256((NM.DLL.parent / man["source"]["file"]).read_bytes()).hexdigest(), man["source"]["sha256"])
        self.assertEqual((NN.state, NN.binary), (NM.ACTIVE, NM.TESTED_SHA256))
        self.assertIn("self-test passed", NN.reason)

    def test_a_different_binary_is_never_loaded(self):
        tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, tmp, True)
        other = tmp / "rb8_norm2.dll"; other.write_bytes(NM.DLL.read_bytes() + b"\0")
        with self.assertLogs("msbot.native", "WARNING") as logs:
            nn = NM.NativeNorm(dll=other)
        self.assertEqual((nn.state, nn.lib), (NM.UNAVAILABLE, None))
        self.assertIn("not the tested one", nn.reason); self.assertIn("UNAVAILABLE", logs.output[0])
        self.assertIsNone(nn.frame(np.zeros((40, 40), np.uint8)))            # nothing is prepared; the caller runs OpenCV

    def test_a_missing_binary_is_reported_not_fatal(self):
        with self.assertLogs("msbot.native", "WARNING"):
            nn = NM.NativeNorm(dll=ROOT / "no_such_folder" / "rb8_norm2.dll")
        self.assertEqual(nn.state, NM.UNAVAILABLE); self.assertIn("not readable", nn.reason)
        self.assertEqual(nn.status()["state"], "unavailable")


@unittest.skipUnless(HAVE and FRAMES, "native binary / real fixture frames")
class TestEquivalence(unittest.TestCase):
    def test_real_frames_have_the_same_bits_as_opencv(self):
        n = 0
        for f in FRAMES[::3]:
            gray = cv2.cvtColor(cv2.imread(f), cv2.COLOR_BGR2GRAY)
            other = cv2.cvtColor(cv2.imread(FRAMES[0]), cv2.COLOR_BGR2GRAY)
            fr = NN.frame(gray)
            for (y, x, h, w), src in (((300, 400, 33, 33), gray), ((420, 250, 42, 49), gray), ((500, 900, 47, 26), gray),
                                      ((200, 600, 69, 156), gray), ((350, 500, 33, 33), other), ((10, 10, 28, 32), other)):
                tpl = np.ascontiguousarray(src[y:y + h, x:x + w])
                got = NN.score_map(fr, tpl)
                if got is None:                                     # a flat patch of the picture is legitimately declined
                    self.assertLess(float(cv2.meanStdDev(tpl)[1][0, 0]) ** 2, NM.DBL_EPS); continue
                n += 1
                self.assertTrue(NM.same_bits(got, ref(gray, tpl)), (Path(f).name, y, x, h, w))
        self.assertGreater(n, 6)

    def test_random_and_degenerate_images(self):
        rng = np.random.default_rng(5); native = 0
        for i in range(300):
            H, W = int(rng.integers(1, 70)), int(rng.integers(1, 100))
            kind = i % 6
            img = (rng.integers(0, 256, (H, W), dtype=np.uint8) if kind == 0 else np.full((H, W), int(rng.integers(0, 256)), np.uint8)
                   if kind == 1 else (rng.integers(0, 2, (H, W)) * 255).astype(np.uint8) if kind == 2 else
                   (100 + (rng.random((H, W)) < 0.06)).astype(np.uint8) if kind == 3 else np.full((H, W), 255, np.uint8) if kind == 4
                   else np.repeat(np.repeat(rng.integers(0, 256, (H // 8 + 1, W // 8 + 1), dtype=np.uint8), 8, 0), 8, 1)[:H, :W].copy())
            th, tw = int(rng.integers(1, H + 1)), int(rng.integers(1, W + 1))
            y, x = int(rng.integers(0, H - th + 1)), int(rng.integers(0, W - tw + 1))
            tpl = np.ascontiguousarray(img[y:y + th, x:x + tw]) if i % 2 else rng.integers(0, 256, (th, tw), dtype=np.uint8)
            got = NN.score_map(NN.frame(img), tpl)
            if got is None:
                self.assertLess(float(cv2.meanStdDev(tpl)[1][0, 0]) ** 2, NM.DBL_EPS, (i, img.shape, tpl.shape)); continue
            native += 1
            self.assertTrue(NM.same_bits(got, ref(img, tpl)), (i, img.shape, tpl.shape))
        self.assertGreater(native, 200); self.assertEqual(NN.state, NM.ACTIVE)

    def test_the_frame_is_a_private_copy(self):
        """A caller that reuses its buffer for the next picture cannot make a stale or mixed result appear."""
        rng = np.random.default_rng(2)
        a, b = (rng.integers(0, 256, (120, 160), dtype=np.uint8) for _ in range(2))
        tpl = np.ascontiguousarray(b[30:50, 40:70]); buf = a.copy()
        fr = NN.frame(buf); want_a = ref(a, tpl)
        buf[:] = b                                                  # the caller's array now holds another picture
        self.assertTrue(NM.same_bits(NN.score_map(fr, tpl), want_a))             # the old Frame still describes picture A
        self.assertTrue(NM.same_bits(NN.score_map(NN.frame(buf), tpl), ref(b, tpl)))   # a new Frame describes picture B
        self.assertFalse(fr.gray.flags.writeable)


@unittest.skipUnless(HAVE, "Windows x64 with the native binary only")
class TestDeclinedInputs(unittest.TestCase):
    """Inputs the native path does not handle: None BEFORE any native work, no state change, original match runs."""

    def test_declined_templates_and_images(self):
        rng = np.random.default_rng(1); img = rng.integers(0, 256, (600, 800), dtype=np.uint8); fr = NN.frame(img)
        before = NN.status()
        with Calls() as c:
            for tpl in (np.full((20, 20), 90, np.uint8), img[:1, :1].copy(), np.ascontiguousarray(img[100:400, 100:400]),
                        rng.integers(0, 256, (700, 30), dtype=np.uint8), img[:30, :30].astype(np.float32),
                        cv2.cvtColor(img[:30, :30], cv2.COLOR_GRAY2BGR), img[:30, :30].tolist(), None):
                self.assertIsNone(NN.score_map(fr, tpl))
            for bad in (cv2.cvtColor(img, cv2.COLOR_GRAY2BGR), img.astype(np.float32), img[:0, :], None, "x"):
                self.assertIsNone(NN.frame(bad))
        self.assertEqual(sum(c.n.values()), 0)                      # declined before any matching at all
        after = NN.status()
        self.assertEqual((after["state"], after["native_maps"]), (NM.ACTIVE, before["native_maps"]))
        for k in ("flat template", "template too large", "template does not fit", "template not 2-D uint8", "image not 2-D uint8"):
            self.assertGreater(after["declined"].get(k, 0), before["declined"].get(k, 0), k)

    def test_the_native_routine_checks_its_own_arguments(self):
        L = NN.lib; H, W, th, tw = 9, 11, 3, 4
        n, ni = (H - th + 1) * (W - tw + 1), (H + 1) * (W + 1)
        S_, Q = np.zeros(ni), np.zeros(ni)
        w, r, res = np.full(n, 7, np.float32), np.full(n, 3.0), np.arange(n, dtype=np.float32)
        keep = res.copy(); P = lambda a: a.ctypes.data                                            # noqa: E731
        nan, inf = float("nan"), float("inf")
        for got, want in (
                (L.rb8n2_prepare(None, P(Q), ni, H, W, th, tw, P(w), P(r), n), 1), (L.rb8n2_prepare(P(S_), P(Q), ni, H, W, th, tw, None, P(r), n), 1),
                (L.rb8n2_prepare(P(S_), P(Q), ni, 0, W, th, tw, P(w), P(r), n), 2), (L.rb8n2_prepare(P(S_), P(Q), ni, H, W, th, W + 1, P(w), P(r), n), 2),
                (L.rb8n2_prepare(P(S_), P(Q), ni, 2147483647, 2147483647, th, tw, P(w), P(r), n), 2),
                (L.rb8n2_prepare(P(S_), P(Q), ni - 1, H, W, th, tw, P(w), P(r), n), 3), (L.rb8n2_prepare(P(S_), P(Q), ni, H, W, th, tw, P(w), P(r), n - 1), 3),
                (L.rb8n2_prepare(P(S_), P(Q), ni, H, W, th, tw, P(w), P(r), -1), 3),
                (L.rb8n2_apply(None, n, P(w), P(r), n, n, 1.0, 1.0), 1), (L.rb8n2_apply(P(res), n, P(w), P(r), n, 0, 1.0, 1.0), 2),
                (L.rb8n2_apply(P(res), n - 1, P(w), P(r), n, n, 1.0, 1.0), 3), (L.rb8n2_apply(P(res), n, P(w), P(r), n - 1, n, 1.0, 1.0), 3),
                (L.rb8n2_apply(P(res), n, P(w), P(r), n, n, 1.0, 0.0), 4), (L.rb8n2_apply(P(res), n, P(w), P(r), n, n, 1.0, nan), 4),
                (L.rb8n2_apply(P(res), n, P(w), P(r), n, n, 1.0, inf), 4), (L.rb8n2_apply(P(res), n, P(w), P(r), n, n, nan, 1.0), 4)):
            self.assertEqual(got, want)
        self.assertTrue((w == 7).all() and (r == 3.0).all() and np.array_equal(res, keep))       # nothing was written


@unittest.skipUnless(HAVE, "Windows x64 with the native binary only")
class TestRecoverableFailure(unittest.TestCase):
    """Disable for the rest of the process and use the original match - with a clear reason."""

    def setUp(self):
        rng = np.random.default_rng(3)
        self.img = rng.integers(0, 256, (120, 160), dtype=np.uint8); self.tpl = np.ascontiguousarray(self.img[10:40, 20:50])
        self.bgr = cv2.cvtColor(self.img, cv2.COLOR_GRAY2BGR); self.tbgr = cv2.cvtColor(self.tpl, cv2.COLOR_GRAY2BGR)

    def check_disabled(self, nn, word):
        self.assertEqual(nn.state, NM.DISABLED); self.assertIn(word, nn.reason)
        self.assertIsNone(nn.frame(self.img)); self.assertIsNone(nn.score_map(None, self.tpl))   # nothing native any more
        with Calls() as c:                                          # the search still works: original match only
            got = MAT.find(self.bgr, self.tbgr, cv2.TM_CCOEFF_NORMED, 0.85, gray=self.img, native=nn, prepared=nn.frame(self.img))
        self.assertEqual(got, MAT.find(self.bgr, self.tbgr, cv2.TM_CCOEFF_NORMED, 0.85, gray=self.img))
        self.assertEqual((c.gray_raw, c.gray_normalised), (0, 1))

    def test_a_refused_native_call(self):
        nn = NM.NativeNorm(self_test=False); nn.lib = Lib(nn.lib, rb8n2_apply=lambda *a: 3)
        fr = nn.frame(self.img)
        with self.assertLogs("msbot.native", "WARNING") as logs:
            self.assertIsNone(nn.score_map(fr, self.tpl))
        self.assertIn("DISABLED", logs.output[0]); self.check_disabled(nn, "refused a call (apply: buffer too small)")
        self.assertEqual(nn.status()["faults"], 0)

    def test_a_self_test_that_differs_from_opencv(self):
        nn = NM.NativeNorm(self_test=False); real = nn.lib
        nn.lib = Lib(real, rb8n2_apply=lambda res, rc, w, r, sc, n, mean, norm: real.rb8n2_apply(res, rc, w, r, sc, n, mean * (1 + 2.0 ** -20), norm))
        self.assertFalse(NM.same_bits(nn.score_map(nn.frame(self.img), self.tpl), ref(self.img, self.tpl)))   # wrong by 1e-6
        with self.assertLogs("msbot.native", "WARNING"):
            self.assertFalse(nn.self_test())
        self.check_disabled(nn, "self-test failed")

    def test_an_unexpected_intermediate_from_opencv(self):
        nn = NM.NativeNorm(self_test=False); fr = nn.frame(self.img); real = cv2.matchTemplate
        with mock.patch.object(cv2, "matchTemplate", lambda i, t, m, *a, **k: real(i, t, m).astype(np.float64) if m == cv2.TM_CCORR else real(i, t, m)):
            with self.assertLogs("msbot.native", "WARNING"):
                self.assertIsNone(nn.score_map(fr, self.tpl))
        self.check_disabled(nn, "unexpected correlation map")


@unittest.skipUnless(HAVE, "Windows x64 with the native binary only")
class TestUnrecoverableFault(unittest.TestCase):
    """A fault inside native code is never treated as safe to continue: NativeFault, now and on every later call."""

    def faulty(self):
        nn = NM.NativeNorm(self_test=False); nn.lib = Lib(nn.lib, rb8n2_apply=access_violation); return nn

    def test_fault_raises_and_stays_raised(self):
        rng = np.random.default_rng(4); img = rng.integers(0, 256, (90, 120), dtype=np.uint8); tpl = np.ascontiguousarray(img[5:30, 10:45])
        nn = self.faulty(); fr = nn.frame(img)
        with self.assertLogs("msbot.native", "CRITICAL") as logs:
            with self.assertRaises(NM.NativeFault):
                nn.score_map(fr, tpl)
        self.assertIn("NATIVE FAULT", logs.output[0])
        self.assertEqual((nn.state, nn.status()["faults"]), (NM.FAULT, 1)); self.assertIn("access violation", nn.reason)
        for again in (lambda: nn.score_map(fr, tpl), lambda: nn.frame(img)):       # no later call falls back quietly
            with self.assertRaises(NM.NativeFault):
                again()

    def test_the_search_does_not_return_a_result_after_a_fault(self):
        im, prof = S.scene(monsters=(("snail", 900, 430, "left"), ("snail", 300, 430, "right"))), S.profile()
        for threads in ("1", "3"):
            nn = self.faulty()
            with mock.patch.dict(os.environ, {"MSBOT_MONSTER_THREADS": threads}), self.assertLogs("msbot.native", "CRITICAL"):
                with self.assertRaises(NM.NativeFault):
                    M.detect_monsters(im, prof, coarse=True, native=nn)
            with self.assertRaises(NM.NativeFault):                 # and not on the next picture either
                M.detect_monsters(im, prof, coarse=True, native=nn)

    def test_a_real_access_violation_in_a_child_process(self):
        code = r"""
import ctypes, json
import numpy as np
from msbot.perception import native_match as NM
nn = NM.NativeNorm(); real = nn.lib
class Lib:
    def __getattr__(self, k): return getattr(real, k)
    def rb8n2_apply(self, res, rc, w, r, sc, n, mean, norm):          # result pointer into unmapped memory
        return real.rb8n2_apply(ctypes.c_void_p(4096), rc, w, r, sc, n, mean, norm)
nn.lib = Lib()
img = np.random.default_rng(1).integers(0, 256, (60, 80), dtype=np.uint8); tpl = np.ascontiguousarray(img[5:25, 10:40])
out = {"before": nn.state}
try:
    nn.score_map(nn.frame(img), tpl); out["first"] = "returned"
except NM.NativeFault as e:
    out["first"] = "NativeFault"; out["cause"] = type(e.__cause__).__name__; out["text"] = str(e)[:70]
try:
    nn.frame(img); out["later"] = "returned"
except NM.NativeFault:
    out["later"] = "NativeFault"
out["state"] = nn.state
print("RESULT " + json.dumps(out))
"""
        p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120, cwd=str(ROOT))
        line = next((ln for ln in p.stdout.splitlines() if ln.startswith("RESULT ")), None)
        self.assertIsNotNone(line, p.stderr[-400:])
        out = json.loads(line[7:])
        self.assertEqual((out["before"], out["first"], out["cause"], out["later"], out["state"]),
                         ("active", "NativeFault", "OSError", "NativeFault", "fault"))
        self.assertIn("access violation", out["text"])


@unittest.skipUnless(HAVE, "Windows x64 with the native binary only")
class TestOnePathOnly(unittest.TestCase):
    """Normal operation never runs both implementations for one template: no shadow run, no periodic comparison."""

    def setUp(self):
        self.im = S.scene(monsters=(("snail", 900, 430, "left"), ("snail", 300, 430, "right")))
        self.prof = S.profile()
        self.templates = sum(1 for m in self.prof.monsters if m.enabled for f in ("left", "right")
                             if self.prof.template(monster_key(m.name, f)) is not None)
        self.assertGreater(self.templates, 0)
        self.want = M.detect_monsters(self.im, self.prof, coarse=True)

    def test_native_active_means_no_original_prepass(self):
        for threads in ("1", "3"):
            before = NN.status()["native_maps"]
            with mock.patch.dict(os.environ, {"MSBOT_MONSTER_THREADS": threads}), Calls() as c:
                for _ in range(12):                                 # many detections: nothing is compared "every Nth time"
                    self.assertEqual(M.detect_monsters(self.im, self.prof, coarse=True, native=NN), self.want)
            self.assertEqual(c.gray_normalised, 0)                  # the original pre-pass match never ran
            self.assertEqual(c.gray_raw, 12 * self.templates)       # one raw correlation per template, inside the native path
            self.assertEqual(NN.status()["native_maps"] - before, 12 * self.templates)

    def test_without_native_the_native_path_does_nothing(self):
        before = NN.status()["native_maps"]
        with Calls() as c, mock.patch.object(NM, "Frame", side_effect=AssertionError("no Frame may be prepared")):
            for _ in range(3):
                self.assertEqual(M.detect_monsters(self.im, self.prof, coarse=True), self.want)
        self.assertEqual((c.gray_raw, c.gray_normalised), (0, 3 * self.templates))
        self.assertEqual(NN.status()["native_maps"], before)

    def test_disabled_native_means_original_only_and_nothing_prepared(self):
        nn = NM.NativeNorm(self_test=False); nn._disable("test"); calls = []
        nn.lib = Lib(nn.lib, rb8n2_prepare=lambda *a: calls.append("prepare") or 0, rb8n2_apply=lambda *a: calls.append("apply") or 0)
        with Calls() as c, mock.patch.object(NM, "Frame", side_effect=AssertionError("no Frame may be prepared")):
            self.assertEqual(M.detect_monsters(self.im, self.prof, coarse=True, native=nn), self.want)
        self.assertEqual((c.gray_raw, c.gray_normalised, calls), (0, self.templates, []))

    def test_the_self_test_runs_once_per_process(self):
        made = []

        class Once(NM.NativeNorm):
            def self_test(self):
                made.append(1); return super().self_test()

        with mock.patch.object(NM, "_instance", None), mock.patch.object(NM, "NativeNorm", Once):
            a = NM.get(); b = NM.get()
            with Calls() as c:                                      # and normal work afterwards compares nothing
                M.detect_monsters(self.im, self.prof, coarse=True, native=a)
        self.assertIs(a, b); self.assertEqual(made, [1]); self.assertEqual(c.gray_normalised, 0)

    def test_exact_search_and_other_methods_are_untouched(self):
        self.assertEqual(M.detect_monsters(self.im, self.prof, coarse=False, native=NN), M.detect_monsters(self.im, self.prof))
        gray = cv2.cvtColor(self.im, cv2.COLOR_BGR2GRAY); fr = NN.frame(gray); t = self.im[400:440, 280:330].copy()
        with Calls() as c:                                          # another method never takes the native path
            MAT.find(self.im, t, cv2.TM_CCORR_NORMED, 0.9, gray=gray, native=NN, prepared=fr)
        self.assertEqual((c.gray_raw, c.n[(cv2.TM_CCORR_NORMED, 1)]), (0, 1))


@unittest.skipUnless(HAVE and FRAMES, "native binary / real fixture frames")
class TestPipelineEquivalence(unittest.TestCase):
    def test_real_frames_with_three_packs(self):
        packs = [p for p in maplib.load_packs() if p.id in ("perion_street_corner", "henesys_hunting_ground_1", "forest_south_of_ellinia")]
        self.assertTrue(packs); boxes = 0
        for f in FRAMES[::4]:
            im = cv2.imread(f)
            for p in packs:
                prof = Profile(name=p.id, monsters=p.monsters, templates=p.templates)
                for threads in ("1", "3"):
                    with self.subTest(frame=Path(f).name, pack=p.id, threads=threads), mock.patch.dict(os.environ, {"MSBOT_MONSTER_THREADS": threads}):
                        a = M.detect_monsters(im, prof, coarse=True)
                        self.assertEqual(M.detect_monsters(im, prof, coarse=True, native=NN), a); boxes += len(a[0])
        self.assertEqual(NN.state, NM.ACTIVE)


def make_catalog(root):
    """A tiny monster catalog (two species, two frames each) and a scene that contains them."""
    rng = np.random.default_rng(9); sprites = {}
    for mid, name in (("9000001", "Test Blob"), ("9000002", "Test Cube")):
        d = root / mid; d.mkdir(parents=True)
        for fr in ("stand_0", "move_0"):
            rgba = np.zeros((40, 44, 4), np.uint8); rgba[4:36, 6:38, :3] = rng.integers(0, 256, (32, 32, 3), dtype=np.uint8)
            rgba[4:36, 6:38, 3] = 255
            cv2.imwrite(str(d / f"{fr}.png"), rgba); sprites[(mid, fr)] = rgba
        (d / "meta.json").write_text(json.dumps({"name": name, "frames": ["stand_0", "move_0"], "maps": [999000001]}), encoding="utf-8")
    scene = rng.integers(0, 60, (600, 800, 3), dtype=np.uint8)
    for (mid, fr), (y, x, flip) in zip(sprites, ((100, 100, False), (300, 500, True), (420, 200, False), (200, 650, True))):
        patch = sprites[(mid, fr)][4:36, 6:38, :3]
        scene[y:y + 32, x:x + 32] = cv2.flip(patch, 1) if flip else patch
    return scene


@unittest.skipUnless(HAVE, "Windows x64 with the native binary only")
class TestRb8Integration(unittest.TestCase):
    MAP = "999000001"

    def setUp(self):
        from rb8.diagnostics import Diagnostics
        self.D = Diagnostics
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp, True)
        self.scene = make_catalog(self.tmp / "catalog")
        p = mock.patch.object(NM, "_instance", NN); p.start(); self.addCleanup(p.stop)     # the module's one matcher

    def diag(self, **kw):
        return self.D(self.tmp / "catalog", self.tmp / "cache", **kw)

    @staticmethod
    def boxes(r):
        return [(o.name, o.box, o.confidence, o.facing, o.x, o.feet_y) for o in r.monsters]

    def test_off_by_default_and_hosts_are_unchanged(self):
        self.assertIs(inspect.signature(self.D.__init__).parameters["native"].default, False)
        self.assertIsNone(inspect.signature(M.detect_monsters).parameters["native"].default)
        d = self.diag()
        with Calls() as c, mock.patch.object(NM, "get", side_effect=AssertionError("native must not even be loaded")):
            r = d.detect(self.scene, 1, self.MAP)
        self.assertEqual((r.status, r.refs, len(r.monsters)), ("ok", 4, 4))
        self.assertEqual((c.gray_raw, c.gray_normalised), (0, 8)); self.assertIsNone(d.native)
        self.assertEqual(d.native_status()["state"], "not requested")

    def test_opt_in_gives_the_same_detections_through_one_path(self):
        want = self.boxes(self.diag().detect(self.scene, 1, self.MAP))
        d = self.diag(native=True); self.assertEqual(d.native_status()["state"], "not loaded yet")
        with Calls() as c:
            got = d.detect(self.scene, 1, self.MAP)
        self.assertEqual(self.boxes(got), want); self.assertEqual(len(want), 4)
        self.assertEqual((c.gray_raw, c.gray_normalised), (8, 0))
        st = d.native_status()
        self.assertEqual((st["state"], st["binary"], st["fatal"]), ("active", NM.TESTED_SHA256, None))

    def test_unavailable_native_is_reported_and_the_original_runs(self):
        with self.assertLogs("msbot.native", "WARNING"):
            off = NM.NativeNorm(dll=self.tmp / "missing.dll")
        with mock.patch.object(NM, "_instance", off), Calls() as c, self.assertLogs("msbot.rb8", "INFO") as logs:
            d = self.diag(native=True); r = d.detect(self.scene, 1, self.MAP)
        self.assertEqual(len(r.monsters), 4); self.assertEqual((c.gray_raw, c.gray_normalised), (0, 8))
        self.assertEqual(d.native_status()["state"], "unavailable"); self.assertIn("not readable", d.native_status()["reason"])
        self.assertTrue(any("original OpenCV match" in ln for ln in logs.output))

    def test_a_fault_stops_recognition_and_tells_the_host(self):
        bad = NM.NativeNorm(self_test=False); bad.lib = Lib(bad.lib, rb8n2_apply=access_violation); told = []
        with mock.patch.object(NM, "_instance", bad):
            d = self.diag(native=True); d.on_fatal = told.append
            with self.assertLogs("msbot.rb8", "CRITICAL"), self.assertLogs("msbot.native", "CRITICAL"):
                with self.assertRaises(NM.NativeFault):
                    d.detect(self.scene, 1, self.MAP)
            self.assertIn("fault inside native code", d.fatal); self.assertEqual(len(told), 1)
            with Calls() as c:                                      # no later picture is recognised by any path
                with self.assertRaises(NM.NativeFault):
                    d.detect(self.scene, 2, self.MAP)
            self.assertEqual(sum(c.n.values()), 0); self.assertEqual(len(told), 1); self.assertIsNone(d.latest())

    def test_the_background_loop_stops_and_the_session_record_says_why(self):
        bad = NM.NativeNorm(self_test=False); bad.lib = Lib(bad.lib, rb8n2_apply=access_violation); told = []; n = [0]

        def get_frame():
            n[0] += 1; return self.scene, n[0], time.monotonic(), 1.0

        with mock.patch.object(NM, "_instance", bad), self.assertLogs("msbot.rb8", "CRITICAL"), self.assertLogs("msbot.native", "CRITICAL"):
            d = self.diag(native=True); d.on_fatal = told.append
            d.start(get_frame, lambda: self.MAP, interval_s=0.02, record_dir=self.tmp / "rec")
            d._thread.join(timeout=20); alive = d._thread.is_alive(); polls = n[0]
            time.sleep(0.2); d.stop()
        self.assertFalse(alive); self.assertEqual((polls, n[0], len(told)), (1, 1, 1)); self.assertIsNone(d.latest())
        summary = json.loads(next((self.tmp / "rec").glob("*/summary.json")).read_text(encoding="utf-8"))
        self.assertEqual(summary["native"]["state"], "fault"); self.assertIn("fault inside native code", summary["native"]["fatal"])
        lines = [json.loads(x) for x in next((self.tmp / "rec").glob("*/metrics.jsonl")).read_text(encoding="utf-8").splitlines()]
        self.assertEqual([x["state"] for x in lines if x["k"] == "native"], ["fault"])

    def test_the_session_record_names_the_path_in_use(self):
        for kw, state in (({}, "not requested"), ({"native": True}, "active")):
            n = [0]; rec = self.tmp / ("rec_" + state.replace(" ", "_"))

            def get_frame():
                n[0] += 1; return self.scene, n[0], time.monotonic(), 1.0

            d = self.diag(**kw); d.start(get_frame, lambda: self.MAP, interval_s=0.02, record_dir=rec)
            deadline = time.monotonic() + 20
            while d.latest() is None and time.monotonic() < deadline:
                time.sleep(0.02)
            d.stop()
            summary = json.loads(next(rec.glob("*/summary.json")).read_text(encoding="utf-8"))
            self.assertEqual(summary["native"]["state"], state); self.assertGreater(summary["detections"], 0)
            lines = [json.loads(x) for x in next(rec.glob("*/metrics.jsonl")).read_text(encoding="utf-8").splitlines()]
            self.assertEqual([x["state"] for x in lines if x["k"] == "native"], [state])


if __name__ == "__main__":
    unittest.main()
