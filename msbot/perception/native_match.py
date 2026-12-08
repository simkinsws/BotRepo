"""Native normalisation for the grayscale template pre-pass (TM_CCOEFF_NORMED, one-channel 8-bit).

What it replaces: inside cv2.matchTemplate(..., TM_CCOEFF_NORMED) OpenCV rebuilds the frame's integral images and runs
its normalisation loop once PER TEMPLATE. Here the integral images are built once per frame (`Frame`), the window
statistics once per template size, and the native routine (msbot/native/rb8_norm2.dll) turns OpenCV's own raw
correlation (cv2.matchTemplate TM_CCORR, unchanged) into the normalised score map - with the same arithmetic in the
same order, so the map has the same bits as OpenCV's.

ONE PATH PER TEMPLATE. `score_map` either returns the native map, or returns None and the caller runs the original
OpenCV match. It never computes both: no shadow run, no periodic comparison. The only comparison with OpenCV is the
one-time self-test when the matcher is created.

States (one-way; nothing re-enables the native path inside a process):
  active       the tested binary loaded and the self-test found it bit-identical to the installed OpenCV
  unavailable  the binary is missing, is not the tested one (SHA-256), is a wrong version or cannot be loaded
  disabled     a RECOVERABLE problem: the self-test differed, the native routine refused a call, or OpenCV handed
               back an unexpected intermediate. The caller keeps working with the original OpenCV match.
  fault        an UNRECOVERABLE problem: a fault inside native code (ctypes reports an access violation as OSError).
               Memory can no longer be trusted, so this is NOT treated as safe to continue: `NativeFault` is raised,
               and raised again by every later call. Hosts must stop instead of falling back.
Not covered by any state: a native error that corrupts memory without faulting, or that ends the process. See
msbot/native/README.md.

A template the native path does not handle (flat, larger than the frame, too large for exact window sums, not 2-D
uint8) is simply declined (None) before any native work; that is not a failure and changes no state.

REUSED BUFFERS (0.1.3-perf1 A2: L2 + L8; the values are unchanged, only where they are written):
  - score_map writes OpenCV's raw correlation, and then the normalised map, into ONE float32 buffer of the CALLING
    thread (before: a fresh ~1.7 MB array per template, ~23k page faults per HHG II detection). The returned map IS
    that buffer: it is valid only until the same thread's next score_map. Its one consumer (matching.find: the peaks of
    the pre-pass) and the self-test finish with it before that; nothing keeps it.
  - frame() writes the integral images into two float64 buffers of the CALLING thread. A Frame built by frame() is
    valid until the same thread's next frame(): detect_monsters prepares one per detection and every search with it
    ends before it returns. A Frame whose buffers were reused since is never scored: score_map declines it (None,
    counted as "frame reused"), so the caller's original OpenCV match runs on its own picture instead.
  Buffers of one thread are never handed to another thread for writing; a Frame's buffers are only READ by the search
  threads of its detection."""
import collections
import ctypes
import hashlib
import logging
import math
import sys
import threading
import time
from pathlib import Path

import cv2
import numpy as np

log = logging.getLogger("msbot.native")

DLL = Path(__file__).resolve().parent.parent / "native" / "rb8_norm2.dll"
TESTED_SHA256 = "105c3bb2b1aa03da05b1d915a231e9b3d34b3e994d320d30fcdd5924e6b2d103"   # the binary that was tested
VERSION = 2
METHOD = cv2.TM_CCOEFF_NORMED
ACTIVE, UNAVAILABLE, DISABLED, FAULT = "active", "unavailable", "disabled", "fault"
MAX_SIDE = 32768
EXACT_SUM = 1 << 24                       # a float holds every integer below this exactly (window sums of 8-bit pixels)
DBL_EPS = sys.float_info.epsilon
_reused_lock = threading.Lock()
_reused_warned = False                    # perf1 review m4: "frame reused" is logged once per process, then only counted


def _warn_frame_reused():
    """The first declined stale Frame of this process is logged (a warning); later ones are only counted."""
    global _reused_warned
    with _reused_lock:
        if _reused_warned:
            return
        _reused_warned = True
    log.warning("native pre-pass: a Frame whose buffers were reused since was declined - the original OpenCV match ran "
                "for it (not a fault). Counted as 'frame reused'; this warning is shown once per process")
STATUS = {1: "null pointer", 2: "bad dimensions", 3: "buffer too small", 4: "bad scalar", 5: "template too large"}
_V, _LL, _I, _D = ctypes.c_void_p, ctypes.c_longlong, ctypes.c_int, ctypes.c_double


class NativeFault(RuntimeError):
    """A fault inside native code. Memory integrity can no longer be assumed: stop, do not fall back."""


def same_bits(a, b):
    """True only if both float32 maps have the same shape and every value has the same bit pattern."""
    return (a is not None and b is not None and a.dtype == np.float32 and b.dtype == np.float32 and a.shape == b.shape
            and np.array_equal(np.ascontiguousarray(a).view(np.uint32), np.ascontiguousarray(b).view(np.uint32)))


class _Sums:
    """One thread's reused integral-image buffers (0.1.3-perf1 L8) and a count of the Frames written into them."""
    __slots__ = ("S", "Q", "gen")

    def __init__(self, shape):
        self.S, self.Q, self.gen = np.empty(shape, np.float64), np.empty(shape, np.float64), 0


class Frame:
    """One image prepared for many templates: a private, read-only copy of the image and its integral images.
    Immutable after construction, so it can be shared by the search threads of one detection. It belongs to that
    detection only - nothing is cached by the identity of the caller's array.
    sums (NativeNorm.frame only): the calling thread's reused integral-image buffers (_Sums). Such a Frame is valid
    until the next Frame written into the same buffers (`valid`); without sums the integral images are its own."""
    __slots__ = ("gray", "S", "Q", "H", "W", "_sums", "_gen")

    def __init__(self, gray, sums=None):
        g = np.array(gray, dtype=np.uint8, order="C", copy=True)
        g.flags.writeable = False
        self.gray, (self.H, self.W) = g, g.shape
        self._sums, self._gen = sums, None
        if sums is None:
            self.S, self.Q = cv2.integral2(g, sdepth=cv2.CV_64F, sqdepth=cv2.CV_64F)
        else:
            sums.gen += 1; self._gen = sums.gen                         # every earlier Frame of these buffers: invalid
            self.S, self.Q = cv2.integral2(g, sum=sums.S, sqsum=sums.Q, sdepth=cv2.CV_64F, sqdepth=cv2.CV_64F)

    @property
    def valid(self):
        """False once the buffers this Frame was written into hold a later Frame's integral images."""
        return self._sums is None or self._sums.gen == self._gen


class NativeNorm:
    def __init__(self, dll=DLL, sha256=TESTED_SHA256, self_test=True):
        self.lib, self.state, self.reason = None, UNAVAILABLE, "not loaded"
        self.binary, self.self_test_ms = None, None
        self._counts = collections.Counter()
        self._lock = threading.Lock()
        self._tls = threading.local()
        self._load(Path(dll), sha256)
        if self.state == ACTIVE and self_test:
            self.self_test()
        if self.state == ACTIVE:
            log.info("native normalisation ACTIVE: binary %s, %s", self.binary[:16], self.reason)
        elif self.state == UNAVAILABLE:                                 # disabled / fault have logged themselves
            log.warning("native normalisation UNAVAILABLE: %s - the original OpenCV match is used", self.reason)

    # ------------------------------------------------------------------ loading
    def _load(self, dll, sha256):
        try:
            raw = dll.read_bytes()
        except OSError as e:
            self.reason = f"binary not readable ({type(e).__name__}): {dll.name}"; return
        self.binary = hashlib.sha256(raw).hexdigest()
        if sha256 is not None and self.binary != sha256:
            self.reason = f"binary is not the tested one (SHA-256 {self.binary[:16]}..., expected {sha256[:16]}...)"; return
        try:
            lib = ctypes.CDLL(str(dll))
            lib.rb8n2_version.argtypes, lib.rb8n2_version.restype = [], _I
            lib.rb8n2_prepare.argtypes, lib.rb8n2_prepare.restype = [_V, _V, _LL, _I, _I, _I, _I, _V, _V, _LL], _I
            lib.rb8n2_apply.argtypes, lib.rb8n2_apply.restype = [_V, _LL, _V, _V, _LL, _LL, _D, _D], _I
            got = lib.rb8n2_version()
        except (OSError, AttributeError) as e:
            self.reason = f"binary cannot be loaded ({type(e).__name__})"; return
        if got != VERSION:
            self.reason = f"binary version {got}, expected {VERSION}"; return
        self.lib, self.state, self.reason = lib, ACTIVE, "loaded"

    # ------------------------------------------------------------------ state
    @property
    def active(self):
        return self.state == ACTIVE

    def _count(self, key):
        with self._lock:
            self._counts[key] += 1

    def _disable(self, why):
        """A recoverable problem: no native path for the rest of this process."""
        with self._lock:
            first = self.state == ACTIVE
            if first:
                self.state, self.reason = DISABLED, why
            self._counts["disabled"] += first
        if first:
            log.warning("native normalisation DISABLED for this process: %s - the original OpenCV match is used", why)

    def _fault(self, exc):
        """An unrecoverable problem: never treated as safe to continue."""
        with self._lock:
            first = self.state != FAULT
            self.state, self.reason = FAULT, f"fault inside native code: {exc}"
            self._counts["faults"] += 1
        if first:
            log.critical("NATIVE FAULT - memory can no longer be trusted, recognition must stop: %s", exc)
        raise NativeFault(self.reason) from exc

    def status(self):
        """Diagnostic snapshot: which path is in use and why."""
        with self._lock:
            c = dict(self._counts)
        return dict(state=self.state, reason=self.reason, binary=self.binary, tested_binary=TESTED_SHA256, version=VERSION,
                    self_test_ms=self.self_test_ms, opencv=cv2.__version__, native_maps=c.pop("native", 0),
                    declined={k[9:]: v for k, v in c.items() if k.startswith("declined:")}, faults=c.get("faults", 0))

    # ------------------------------------------------------------------ the two steps
    def frame(self, gray):
        """A Frame for one detection, or None when the native path is not in use (the caller then runs OpenCV only;
        nothing is prepared in that case)."""
        if self.state == FAULT:
            raise NativeFault(self.reason)
        if self.state != ACTIVE:
            return None
        if not (isinstance(gray, np.ndarray) and gray.dtype == np.uint8 and gray.ndim == 2 and gray.size > 0
                and gray.shape[0] <= MAX_SIDE and gray.shape[1] <= MAX_SIDE):
            self._count("declined:image not 2-D uint8"); return None
        t, shape = self._tls, (gray.shape[0] + 1, gray.shape[1] + 1)
        sums = getattr(t, "sums", None)
        if sums is None or sums.S.shape != shape:                       # this thread's buffers (L8), sized per picture
            sums = t.sums = _Sums(shape)
        fr = Frame(gray, sums)
        if not (fr.S.dtype == np.float64 and fr.Q.dtype == np.float64 and fr.S.shape == (fr.H + 1, fr.W + 1) == fr.Q.shape
                and fr.S.flags.c_contiguous and fr.Q.flags.c_contiguous):
            self._disable("unexpected integral images from OpenCV"); return None
        return fr

    def _window_stats(self, fr, th, tw):
        t = self._tls
        key = getattr(t, "key", None)
        if key is not None and key[0] is fr and key[1] == th and key[2] == tw:
            return t.w, t.r, 0
        cap = fr.H * fr.W
        if getattr(t, "w", None) is None or t.w.size < cap:
            t.w, t.r = np.empty(cap, np.float32), np.empty(cap, np.float64)
        t.key = None                                                    # not valid while it is being rewritten
        rc = self.lib.rb8n2_prepare(fr.S.ctypes.data, fr.Q.ctypes.data, fr.S.size, fr.H, fr.W, th, tw,
                                    t.w.ctypes.data, t.r.ctypes.data, min(t.w.size, t.r.size))
        if rc == 0:
            t.key = (fr, th, tw)
        return t.w, t.r, rc

    def score_map(self, fr, template):
        """The normalised score map (float32) with the same bits as cv2.matchTemplate(fr.gray, template,
        TM_CCOEFF_NORMED) - or None: the caller runs the original OpenCV match for this template. Raises NativeFault
        after a fault inside native code. The map is this thread's reused buffer: valid until this thread's next
        score_map (module docstring)."""
        if self.state == FAULT:
            raise NativeFault(self.reason)
        if self.state != ACTIVE or fr is None:
            return None
        if not fr.valid:                                                # its buffers hold a later picture (L8)
            self._count("declined:frame reused"); _warn_frame_reused(); return None
        if not (isinstance(template, np.ndarray) and template.dtype == np.uint8 and template.ndim == 2 and template.size > 0):
            self._count("declined:template not 2-D uint8"); return None
        th, tw = template.shape
        if th > fr.H or tw > fr.W:
            self._count("declined:template does not fit"); return None
        if th * tw * 255 >= EXACT_SUM:
            self._count("declined:template too large"); return None
        mean, sdv = cv2.meanStdDev(template)
        norm = float(sdv[0, 0]) * float(sdv[0, 0])
        if not norm >= DBL_EPS:                                         # flat template (or NaN): OpenCV's own rule
            self._count("declined:flat template"); return None
        inv = 1.0 / (float(th) * tw)
        norm = math.sqrt(norm); norm /= math.sqrt(inv)                  # the same two steps as OpenCV
        rows, cols = fr.H - th + 1, fr.W - tw + 1
        try:
            w, r, rc = self._window_stats(fr, th, tw)
        except OSError as e:
            self._tls.key = None; self._fault(e)
        if rc != 0:
            self._disable("native routine refused a call (prepare: %s)" % STATUS.get(rc, rc)); return None
        t = self._tls                                                   # L2: one result buffer per thread, reused
        buf = getattr(t, "res", None)
        if buf is None or buf.size < rows * cols:
            buf = t.res = np.empty(fr.H * fr.W, np.float32)
        s = cv2.matchTemplate(fr.gray, template, cv2.TM_CCORR,           # OpenCV's own raw correlation, unchanged
                              result=buf[:rows * cols].reshape(rows, cols))
        if not (isinstance(s, np.ndarray) and s.dtype == np.float32 and s.shape == (rows, cols) and s.flags.c_contiguous
                and s.flags.writeable):
            self._disable("unexpected correlation map from OpenCV"); return None
        try:
            rc = self.lib.rb8n2_apply(s.ctypes.data, s.size, w.ctypes.data, r.ctypes.data, min(w.size, r.size), s.size,
                                      float(mean[0, 0]), norm)
        except OSError as e:
            self._tls.key = None; self._fault(e)
        if rc != 0:
            self._disable("native routine refused a call (apply: %s)" % STATUS.get(rc, rc)); return None
        if not cv2.checkRange(s, quiet=True, minVal=-2.0, maxVal=2.0)[0]:   # the same guard as matching.score_map
            s = np.nan_to_num(s, nan=0.0, posinf=0.0, neginf=0.0)
        self._count("native")
        return s

    # ------------------------------------------------------------------ one-time start-up gate
    def self_test(self):
        """Once, when the matcher is created: bit-identity against the INSTALLED OpenCV on fixed cases. A difference
        (another OpenCV build that computes differently, a damaged binary) disables the native path."""
        t0 = time.perf_counter()
        rng = np.random.default_rng(20261202)
        base = rng.integers(0, 256, (600, 800), dtype=np.uint8)
        smooth = cv2.GaussianBlur(base, (0, 0), 6)
        cases = []
        for th, tw in ((33, 33), (49, 42), (69, 156), (26, 47), (2, 2), (1, 2), (600, 3), (3, 800)):
            for img in (base, smooth):
                y, x = int(rng.integers(0, 600 - th + 1)), int(rng.integers(0, 800 - tw + 1))
                cases.append((img, np.ascontiguousarray(smooth[y:y + th, x:x + tw] if th * tw > 4 else base[y:y + th, x:x + tw])))
        for H, W, th, tw in ((5, 7, 2, 3), (16, 16, 16, 15), (40, 64, 8, 8), (64, 40, 9, 5), (120, 160, 33, 31), (3, 300, 2, 40)):
            cases.append((rng.integers(0, 256, (H, W), dtype=np.uint8), rng.integers(0, 256, (th, tw), dtype=np.uint8)))
        two = (rng.integers(0, 2, (90, 120)) + 100).astype(np.uint8)                       # near-flat windows
        cases.append((two, np.ascontiguousarray(two[10:30, 20:50])))
        bw = (rng.integers(0, 2, (90, 120)) * 255).astype(np.uint8)
        cases.append((bw, np.ascontiguousarray(bw[40:60, 60:99])))
        blocks = np.repeat(np.repeat(rng.integers(0, 256, (12, 16), dtype=np.uint8), 8, 0), 8, 1).copy()   # exactly flat windows
        cases.append((blocks, np.ascontiguousarray(blocks[6:11, 5:11])))
        cases.append((blocks, np.ascontiguousarray(blocks[20:27, 30:50])))
        sat = base.copy(); sat[100:300, 200:500] = 255; sat[350:500, 100:400] = 0          # saturated regions
        cases.append((sat, np.ascontiguousarray(sat[280:313, 480:513])))
        used, ok = 0, True
        try:
            for img, tpl in cases:
                got = self.score_map(self.frame(img), tpl)
                if got is None:
                    if self.state == ACTIVE and float(cv2.meanStdDev(tpl)[1][0, 0]) ** 2 < DBL_EPS:
                        continue                                        # a flat test template is legitimately declined
                    ok = False; break
                used += 1
                if not same_bits(got, cv2.matchTemplate(img, tpl, METHOD)):
                    ok = False; break
        except NativeFault:
            ok = False                                                  # state is already FAULT; nothing to fall back to
        self.self_test_ms = round((time.perf_counter() - t0) * 1000)
        with self._lock:
            self._counts.clear()                                        # the self-test is not normal operation
        if self.state == ACTIVE:
            if ok and used >= 20:
                self.reason = f"self-test passed ({used} cases, OpenCV {cv2.__version__})"
            else:
                self._disable(f"self-test failed: not bit-identical to the installed OpenCV {cv2.__version__}")
        return self.state == ACTIVE


_instance, _instance_lock = None, threading.Lock()


def get():
    """The process-wide matcher (created and self-tested once). It holds no frame data: only the loaded binary, the
    one-way state and per-thread scratch buffers."""
    global _instance
    with _instance_lock:
        if _instance is None:
            _instance = NativeNorm()
        return _instance
