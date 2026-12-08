"""0.1.3-perf1 A2 (L2 + L8): the R-B8 native search writes into REUSED per-thread buffers - OFFLINE.

Buffer lifetime and aliasing (msbot.perception.native_match, module docstring "REUSED BUFFERS"):
- a score map is its thread's buffer and is valid only until the SAME thread's next score_map; other threads never
  write it; its one consumer in the search (the pre-pass peaks in matching.find) finishes with it first;
- a Frame from NativeNorm.frame is valid until the SAME thread's next frame(); a stale Frame is never scored (declined,
  the caller's own OpenCV match runs on its own picture); other threads' Frames never share its buffers;
- the reused integral images and score maps have the same values (bits) as freshly allocated ones;
- no detection result aliases a buffer that is later overwritten: results of an earlier picture never change;
- the size grouping (one job per template size, native path only) gives the same detections; without the native path
  the jobs are exactly one per monster, as before.
Synthetic pictures and templates only; no game window, no input."""
import os
import sys
import threading
import unittest
from unittest import mock

import cv2
import numpy as np

from msbot.config import MonsterConfig, Profile, monster_key
from msbot.perception import matching as MAT
from msbot.perception import monsters as M
from msbot.perception import native_match as NM

HAVE = sys.platform == "win32" and NM.DLL.is_file()
NN = None
SIZES = [(30, 33), (31, 39), (30, 33), (41, 32), (28, 32), (31, 39), (30, 33), (43, 43)]   # repeated sizes on purpose


def setUpModule():
    global NN
    if HAVE:
        NN = NM.NativeNorm()                                    # one self-test for the whole module


def ref(img, tpl):
    return cv2.matchTemplate(img, tpl, cv2.TM_CCOEFF_NORMED)


def sprite(h, w, seed):
    rng = np.random.default_rng(seed)
    small = rng.integers(30, 230, (max(2, h // 6), max(2, w // 6), 3), dtype=np.uint8)
    t = cv2.resize(small, (w, h), interpolation=cv2.INTER_NEAREST)
    return np.ascontiguousarray(t + rng.integers(0, 6, t.shape, dtype=np.uint8))


def profile():
    """An R-B8-like profile (rb8.catalog.build_profile's shape): left + mirrored right, groups, threshold 0.85."""
    mons, tpl, raw = [], {}, []
    for i, (h, w) in enumerate(SIZES):
        t = sprite(h, w, 40 + i)
        n = f"r_{i:012d}"
        mons.append(MonsterConfig(name=n, threshold=0.85, max_matches=10_000, group=f"m_{i % 3}", min_distance=25))
        tpl[monster_key(n, "left")], tpl[monster_key(n, "right")] = t, cv2.flip(t, 1)
        raw.append(t)
    return Profile(name="rbcatalog", monsters=tuple(mons), templates=tpl), raw


def picture(raw, seed, hw=(600, 800), n=8):
    rng = np.random.default_rng(seed)
    h, w = hw
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    img = np.stack([60 + 40 * np.sin(xx / 97 + c) + 30 * np.cos(yy / 61 - c) for c in range(3)], -1)
    img = np.clip(img + rng.normal(0, 20, (h, w, 3)), 0, 255).astype(np.uint8)
    for _ in range(n):
        t = raw[int(rng.integers(0, len(raw)))]
        t = cv2.flip(t, 1) if rng.integers(0, 2) else t
        th, tw = t.shape[:2]
        y, x = int(rng.integers(0, h - th)), int(rng.integers(0, w - tw))
        img[y:y + th, x:x + tw] = t
    return np.ascontiguousarray(img)


def on_thread(fn):
    out = {}
    th = threading.Thread(target=lambda: out.setdefault("v", fn())); th.start(); th.join(60)
    return out["v"]


@unittest.skipUnless(HAVE, "Windows x64 with the native binary only")
class TestScoreBuffer(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(11)
        self.img = rng.integers(0, 256, (120, 160), dtype=np.uint8)
        self.t1 = np.ascontiguousarray(self.img[10:40, 20:50]); self.t2 = np.ascontiguousarray(self.img[60:85, 90:131])

    def test_valid_until_the_same_threads_next_score_map(self):
        fr = NN.frame(self.img)
        s1 = NN.score_map(fr, self.t1)
        self.assertTrue(NM.same_bits(s1, ref(self.img, self.t1)))           # reused buffer: the same bits
        keep = s1.copy()
        other = on_thread(lambda: NN.score_map(NN.frame(self.img), self.t2))  # another thread's call ...
        self.assertFalse(np.shares_memory(other, s1))                        # ... has its own buffer
        self.assertTrue(NM.same_bits(s1, keep))                              # ... and never writes this one
        s2 = NN.score_map(fr, self.t2)                                       # this thread's NEXT score map:
        self.assertTrue(np.shares_memory(s1, s2))                            # the same buffer, so s1 is no longer valid
        self.assertTrue(NM.same_bits(s2, ref(self.img, self.t2)))
        self.assertFalse(NM.same_bits(s1, keep))                             # (this is the documented lifetime)

    def test_a_larger_picture_gets_a_larger_buffer(self):
        small = self.img[:60, :80].copy(); big = np.tile(self.img, (2, 2))
        for img in (small, big, small):
            tpl = np.ascontiguousarray(img[5:35, 7:40])
            self.assertTrue(NM.same_bits(NN.score_map(NN.frame(img), tpl), ref(img, tpl)), img.shape)


@unittest.skipUnless(HAVE, "Windows x64 with the native binary only")
class TestFrameBuffers(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(12)
        self.a, self.b, self.c = (rng.integers(0, 256, (120, 160), dtype=np.uint8) for _ in range(3))
        self.tpl = np.ascontiguousarray(self.a[30:60, 40:75])

    @staticmethod
    def fresh(img):
        return cv2.integral2(img, sdepth=cv2.CV_64F, sqdepth=cv2.CV_64F)

    def test_valid_until_the_same_threads_next_frame(self):
        fa = NN.frame(self.a)
        self.assertTrue(fa.valid)
        for got, want in zip((fa.S, fa.Q), self.fresh(self.a)):              # L8: the same values as fresh arrays
            self.assertTrue(np.array_equal(got, want))
        fc = on_thread(lambda: NN.frame(self.c))                             # another thread: its own buffers
        self.assertTrue(fa.valid); self.assertFalse(np.shares_memory(fa.S, fc.S))
        fb = NN.frame(self.b)                                                # this thread's next Frame
        self.assertTrue(np.shares_memory(fa.S, fb.S) and np.shares_memory(fa.Q, fb.Q))
        self.assertFalse(fa.valid); self.assertTrue(fb.valid)
        for got, want in zip((fb.S, fb.Q), self.fresh(self.b)):
            self.assertTrue(np.array_equal(got, want))

    def test_a_stale_frame_is_never_scored(self):
        fa = NN.frame(self.a); NN.frame(self.b)                              # fa's buffers now hold picture b
        before = NN.status()["declined"].get("frame reused", 0)
        real = cv2.matchTemplate
        with mock.patch.object(cv2, "matchTemplate", side_effect=AssertionError("no match for a stale Frame")):
            self.assertIsNone(NN.score_map(fa, self.tpl))                    # declined before any work
        self.assertEqual(NN.status()["declined"]["frame reused"], before + 1)
        self.assertEqual(NN.state, NM.ACTIVE)                                # not a failure: no state change
        bgr, tbgr = cv2.cvtColor(self.a, cv2.COLOR_GRAY2BGR), cv2.cvtColor(self.tpl, cv2.COLOR_GRAY2BGR)
        self.assertIs(cv2.matchTemplate, real)
        want = MAT.find(bgr, tbgr, cv2.TM_CCOEFF_NORMED, 0.85, gray=self.a)
        self.assertTrue(want)                                                # the template's own spot is found
        self.assertEqual(MAT.find(bgr, tbgr, cv2.TM_CCOEFF_NORMED, 0.85, gray=self.a, native=NN, prepared=fa), want)

    def test_the_first_stale_frame_is_logged_once_per_process(self):
        with mock.patch.object(NM, "_reused_warned", False):              # (as in a fresh process)
            fa = NN.frame(self.a); NN.frame(self.b)
            with self.assertLogs("msbot.native", "WARNING") as logs:
                self.assertIsNone(NN.score_map(fa, self.tpl))
            self.assertEqual(len(logs.output), 1); self.assertIn("frame reused", logs.output[0])
            before = NN.status()["declined"]["frame reused"]
            with self.assertNoLogs("msbot.native", "WARNING"):
                self.assertIsNone(NN.score_map(fa, self.tpl))             # later ones: counted only
            self.assertEqual(NN.status()["declined"]["frame reused"], before + 1)
        self.assertEqual(NN.state, NM.ACTIVE)

    def test_a_new_size_does_not_touch_an_older_frame(self):
        fa = NN.frame(self.a); keep = fa.S.copy()
        NN.frame(self.a[:50, :70].copy())                                    # another size: new buffers
        self.assertTrue(fa.valid); self.assertTrue(np.array_equal(fa.S, keep))
        NN.frame(self.b)                                                     # back to a's size: new buffers again
        self.assertTrue(fa.valid); self.assertTrue(np.array_equal(fa.S, keep))
        self.assertTrue(NM.same_bits(NN.score_map(fa, self.tpl), ref(self.a, self.tpl)))

    def test_frames_built_directly_own_their_arrays(self):
        f1 = NM.Frame(self.a); f2 = NM.Frame(self.b)
        self.assertTrue(f1.valid and f2.valid); self.assertFalse(np.shares_memory(f1.S, f2.S))


class Recording(NM.NativeNorm):
    """Records every native score map it returns, per thread, and checks that the previous one of the same thread was
    consumed (by the pre-pass peaks) with the bits it had when it was returned."""

    def __init__(self):
        super().__init__(self_test=False)
        self.pending, self.lock, self.maps, self.errors = {}, threading.Lock(), 0, []

    def score_map(self, fr, template):
        s = super().score_map(fr, template)
        if s is not None:
            me = threading.get_ident()
            with self.lock:
                prev = self.pending.get(me)
                if prev is not None:
                    self.errors.append("a score map was replaced before its consumer finished with it")
                self.pending[me] = (s, s.copy()); self.maps += 1
        return s

    def consumed(self, scores):
        me = threading.get_ident()
        with self.lock:
            p = self.pending.get(me)
            if p is not None and scores is p[0]:
                if not NM.same_bits(scores, p[1]):
                    self.errors.append("a score map changed before its consumer read it")
                del self.pending[me]


@unittest.skipUnless(HAVE, "Windows x64 with the native binary only")
class TestTheSearch(unittest.TestCase):
    def setUp(self):
        self.prof, raw = profile()
        self.pics = [picture(raw, s) for s in range(3)]

    @staticmethod
    def key(r):
        return r[1], r[2], tuple((o.name, o.box, o.x, o.feet_y, o.confidence, o.facing) for o in r[0])

    def test_every_consumer_finishes_before_the_threads_next_score_map(self):
        rec = Recording(); peaks = MAT.peaks

        def watched(scores, *a, **k):
            rec.consumed(scores); return peaks(scores, *a, **k)
        templates = 2 * len(SIZES)
        for threads in ("1", "2", "3"):
            with self.subTest(threads=threads), mock.patch.dict(os.environ, {"MSBOT_MONSTER_THREADS": threads}), \
                    mock.patch.object(MAT, "peaks", watched):
                n0 = rec.maps
                for im in self.pics:
                    M.detect_monsters(im, self.prof, coarse=True, native=rec)
                self.assertEqual(rec.maps - n0, templates * len(self.pics))     # every pre-pass map was native
                self.assertEqual(rec.pending, {})                                # ... and every one was consumed
        self.assertEqual(rec.errors, [])

    def test_no_result_aliases_a_reused_buffer(self):
        want = [self.key(M.detect_monsters(im, self.prof, coarse=True)) for im in self.pics]   # original OpenCV path
        self.assertTrue(all(w[2] for w in want))                             # every picture has detections
        for threads in ("1", "2"):
            with self.subTest(threads=threads), mock.patch.dict(os.environ, {"MSBOT_MONSTER_THREADS": threads}):
                first = M.detect_monsters(self.pics[0], self.prof, coarse=True, native=NN)
                kept = self.key(first)
                for o in first[0]:                                           # plain values only, no array views
                    self.assertFalse(any(isinstance(v, np.ndarray) for v in vars(o).values()), o)
                got = [self.key(M.detect_monsters(im, self.prof, coarse=True, native=NN)) for im in self.pics * 2]
                self.assertEqual(got, want * 2)                              # same as fresh allocation, every time
                self.assertEqual(self.key(first), kept)                      # the earlier result never changed

    def test_jobs_one_per_size_with_native_one_per_monster_without(self):
        submitted, real_pool = [], M._pool

        class Pool:
            def __init__(self, n):
                self.p = real_pool(n)

            def submit(self, fn, *a):
                submitted.append(fn); return self.p.submit(fn, *a)
        with mock.patch.dict(os.environ, {"MSBOT_MONSTER_THREADS": "2"}), mock.patch.object(M, "_pool", Pool):
            a = M.detect_monsters(self.pics[0], self.prof, coarse=True, native=NN)
            self.assertEqual(len(submitted), len(set(SIZES)))                # native: one job per template size
            submitted.clear()
            b = M.detect_monsters(self.pics[0], self.prof, coarse=True)
            self.assertEqual(len(submitted), len(SIZES))                     # no native: one job per monster
            self.assertEqual(self.key(a), self.key(b))


if __name__ == "__main__":
    unittest.main()
