"""R-B8 read-only diagnostics for the EXISTING game-window overlay (lab only).

Adapter around the frozen `rb8.catalog` (unchanged) and the production `detect_monsters` (unchanged):
- per map: `references_for_map` + `build_profile` (as validated), then each profile entry gets the feet / centre
  offsets of its reference inside the original sprite (the rule of tools/sprite_to_template.py), so the detector
  itself reports `MonsterObs.x` / `feet_y` on the monster - which is what the overlay draws from;
- names = the monsters' names from the catalog metadata; heights = the sprites' visible height (for the overlay's
  existing `heights` argument);
- one background thread takes the bot's latest captured frame (no second capture), at most every `interval_s`.
Results stay in this object. They are never written into the engine Observation and are never read by the farm loop,
targeting, map guard, HP / emergency stop or any other engine decision."""
import collections
import ctypes
import json
import logging
import statistics
import threading
import time
from dataclasses import dataclass, replace
from pathlib import Path

import cv2
import numpy as np

from . import catalog as RC

log = logging.getLogger("msbot.rb8")
DEV_CATALOG = Path(r"C:\GIT\MAPLE_BOT_CONTEXT\MONSTER_INDEX_TEST\Monster_test")     # development / lab (unchanged)
THRESHOLD = 0.85                                   # the validated R-B8 threshold (not changed)


def default_catalog(frozen=None):
    """The R-B8 catalog folder: from source the lab's folder, exactly as before; in a frozen build its bundled copy
    (msbot.release.RB8_CATALOG, resolved by msbot.release.resource_path). Callers that read RB8_CATALOG from the
    environment still let it override this."""
    from msbot import release
    return release.resource_path(release.RB8_CATALOG, frozen) if release.is_frozen(frozen) else DEV_CATALOG


DEFAULT_CATALOG = default_catalog()


def _may_record():
    """msbot.release.may_write_screen_images(): False in the release configuration, where R-B8 runs in RAM only and
    writes nothing (no session folder, metrics, summary or evidence frame) - unless the host asks for the TEXT-ONLY
    measurements (Recorder text_only / Diagnostics.start record_text_only: metrics.jsonl and summary.json, never an
    image). Development / lab: True, as before."""
    from msbot import release
    return release.may_write_screen_images()


@dataclass(frozen=True)
class Result:
    frame_id: int
    t: float                    # time.monotonic() of the detection
    map_id: str
    status: str                 # catalog map status, or a diagnostic reason
    refs: int
    monsters: tuple             # MonsterObs with x / feet_y on the monster and display names
    heights: dict               # display name -> visible sprite height (px)
    ms: float
    frame_t: float = None       # time.monotonic() when the analysed frame was captured (measurement)


def _offsets(rgba, kind, rules):
    """(feet_offset, x_offset, visible height, patch) of the reference rectangle inside its sprite, or None."""
    a = rgba[..., 3]
    mask = a == 255 if kind == "opaque" else a >= rules["alpha_cut"]
    x, y, w, h = RC.largest_rect(mask)
    if min(w, h) < rules["min_side"]:
        return None
    ys, xs = np.nonzero(a > 0)                    # visible sprite (incl. semi-transparent parts)
    bottom, cx = int(ys.max()), (int(xs.min()) + int(xs.max())) / 2.0
    return int(bottom + 1 - y), int(round(cx - (x + w / 2.0))), int(ys.max() - ys.min() + 1), rgba[y:y + h, x:x + w, :3]


def _process_ram_mb():
    """Working set of this process in MB (Windows; None elsewhere). Measurement only."""
    try:
        from ctypes import wintypes

        class PMC(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + \
                       [(n, ctypes.c_size_t) for n in ("Peak", "WS", "a", "b", "c", "d", "e", "f")]
        k = ctypes.WinDLL("kernel32"); k.GetCurrentProcess.restype = wintypes.HANDLE
        k.K32GetProcessMemoryInfo.argtypes = (wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD)
        c = PMC(); c.cb = ctypes.sizeof(PMC); k.K32GetProcessMemoryInfo(k.GetCurrentProcess(), ctypes.byref(c), c.cb)
        return c.WS / 2**20
    except Exception:
        return None


class Recorder:
    """Session measurements while R-B8 diagnostics run (read-only; no effect on recognition or the overlay):
    metrics.jsonl lines - "det" (capture ms, detection ms, map, status, refs, boxes, evidence frame), "show" (age of
    the analysed picture and of the result when the overlay presents it), "res" (process CPU cores, RAM MB, 1 s);
    optional evidence: every `evidence_every_s` one JPEG of the analysed frame (boxes are in the "det" line);
    summary.json on stop (median / p95 per measure, CPU / RAM over time, per-map counts).
    text_only (F-13 completion A4, 2026-12-07; the app's Smart Patrol run): the TEXT measurements only - metrics.jsonl
    and summary.json - in EVERY configuration, the release one included; never an evidence frame or its folder
    (evidence_every_s is ignored), and the evidence write point still asks the release rule (_may_record)."""

    def __init__(self, root, evidence_every_s=None, limits=None, text_only=False):
        """limits (optional): {"series": samples kept in RAM per measure, "lines": lines of metrics.jsonl, "bytes":
        bytes of metrics.jsonl, "evidence": evidence frames} - the bounds of this ONE recording; None = unlimited, as
        lab recordings always were. Release configuration without text_only: PermissionError, before anything is
        created (_may_record)."""
        if not text_only and not _may_record():
            from msbot import release
            raise PermissionError(f"no R-B8 session recording: {release.NO_SCREEN_IMAGES}")
        lim = limits or {}
        self.series_max, self.lines_max, self.evidence_max = lim.get("series"), lim.get("lines"), lim.get("evidence")
        self.bytes_max, self.text_only, self.truncated, self.nbytes = lim.get("bytes"), bool(text_only), None, 0
        if self.text_only:
            evidence_every_s = None                                            # never an image, in any configuration
        self.dir = Path(root) / time.strftime("%Y%m%d-%H%M%S"); self.dir.mkdir(parents=True, exist_ok=True)
        self.f = open(self.dir / "metrics.jsonl", "a", encoding="utf-8"); self.lock = threading.Lock()
        self.ev_every, self.ev_last, self.ev_n = evidence_every_s, -1e9, 0
        if evidence_every_s:
            (self.dir / "evidence").mkdir(exist_ok=True)
        self.t0, self.cpu0 = time.monotonic(), time.process_time(); self.last_res = (self.t0, self.cpu0)
        self.cap, self.det, self.age_pic, self.age_res, self.cpu, self.ram = (
            collections.deque(maxlen=self.series_max) for _ in range(6))      # maxlen None: every sample, as before
        self.maps, self.n_det, self.lines = {}, 0, 0

    def _w(self, d):
        with self.lock:
            if self.f.closed or (self.lines_max is not None and self.lines > self.lines_max) or \
                    (self.truncated is not None and self.bytes_max is not None):
                return
            self.lines += 1
            if self.lines_max is not None and self.lines > self.lines_max:    # once: say that it stopped growing
                d = {"k": "truncated", "reason": f"line limit {self.lines_max} reached"}
                self.truncated = d["reason"]
            line = json.dumps(d) + "\n"
            if self.bytes_max is not None and self.nbytes + len(line) > self.bytes_max:   # once, the same way
                self.truncated = f"byte limit {self.bytes_max} reached"
                line = json.dumps({"k": "truncated", "reason": self.truncated}) + "\n"
            self.nbytes += len(line)
            self.f.write(line)

    def detection(self, r, capture_ms, image):
        ev = None
        if (self.ev_every and r.t - self.ev_last >= self.ev_every and image is not None
                and (self.evidence_max is None or self.ev_n < self.evidence_max) and _may_record()):
            ev = f"ev_{self.ev_n:05d}.jpg"
            cv2.imwrite(str(self.dir / "evidence" / ev), image, [cv2.IMWRITE_JPEG_QUALITY, 90])
            self.ev_last, self.ev_n = r.t, self.ev_n + 1
        with self.lock:
            if capture_ms is not None:
                self.cap.append(capture_ms)
            if r.ms:
                self.det.append(r.ms); self.n_det += 1
            m = self.maps.setdefault(r.map_id or "-", {"detections": 0, "with_box": 0, "boxes": 0, "status": r.status,
                                                       "refs": r.refs})
            m["detections"] += 1; m["boxes"] += len(r.monsters); m["with_box"] += bool(r.monsters)
        self._w({"k": "det", "t": round(r.t - self.t0, 3), "frame": r.frame_id, "map": r.map_id, "status": r.status,
                 "refs": r.refs, "capture_ms": None if capture_ms is None else round(capture_ms, 1),
                 "det_ms": round(r.ms, 1), "evidence": ev,
                 "boxes": [[o.name, *o.box, round(o.x), round(o.feet_y), round(o.confidence, 3)] for o in r.monsters]})

    def presented(self, age_picture_s, age_result_s):
        with self.lock:
            self.age_pic.append(age_picture_s * 1000); self.age_res.append(age_result_s * 1000)
        self._w({"k": "show", "t": round(time.monotonic() - self.t0, 3), "picture_age_ms": round(age_picture_s * 1000, 1),
                 "result_age_ms": round(age_result_s * 1000, 1)})

    def sample(self):
        now, cpu = time.monotonic(), time.process_time()
        if now - self.last_res[0] < 1.0:
            return
        cores = (cpu - self.last_res[1]) / (now - self.last_res[0]); self.last_res = (now, cpu)
        ram = _process_ram_mb()
        with self.lock:
            self.cpu.append(cores)
            if ram is not None:
                self.ram.append(ram)
        self._w({"k": "res", "t": round(now - self.t0, 1), "cpu_cores": round(cores, 2),
                 "ram_mb": None if ram is None else round(ram, 1)})

    def note(self, kind, data):
        """One extra metrics line (e.g. which recognition path is in use)."""
        self._w({"k": kind, "t": round(time.monotonic() - self.t0, 3), **data})

    def close(self, native=None):
        def q(xs, p):
            xs = sorted(xs)
            return round(xs[min(len(xs) - 1, int(p * len(xs)))], 1) if xs else None
        with self.lock:
            out = {"seconds": round(time.monotonic() - self.t0, 1), "detections": self.n_det,
                   "capture_ms": {"median": q(self.cap, .5), "p95": q(self.cap, .95)},
                   "detection_ms": {"median": q(self.det, .5), "p95": q(self.det, .95)},
                   "picture_age_at_presentation_ms": {"median": q(self.age_pic, .5), "p95": q(self.age_pic, .95),
                                                      "n": len(self.age_pic)},
                   "result_age_at_presentation_ms": {"median": q(self.age_res, .5), "p95": q(self.age_res, .95)},
                   "cpu_cores": {"mean": round(statistics.mean(self.cpu), 2) if self.cpu else None,
                                 "p95": q(self.cpu, .95)},
                   "ram_mb": {"median": q(self.ram, .5), "max": round(max(self.ram), 1) if self.ram else None,
                              "first": round(self.ram[0], 1) if self.ram else None,
                              "last": round(self.ram[-1], 1) if self.ram else None},
                   "maps": self.maps, "evidence_frames": self.ev_n}
            if native is not None:
                out["native"] = native                          # which pre-pass path ran, and why
            if self.truncated is not None:
                out["truncated"] = self.truncated               # metrics.jsonl stopped growing at a limit
            self.f.close()
        (self.dir / "summary.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
        log.info("R-B8 session saved: %s %s", self.dir, json.dumps(out)[:400])
        return out


# 0.1.3-perf1 review m2 (2026-12-08): ONE catalog load at a time in this process. rb8/catalog.py (frozen, hash-checked)
# writes its cache through fixed temporary names; the S1 preparation thread, the display R-B8's thread and a Start's
# inline load can each load. Serialized here, a second load waits and then reads the cache the first one wrote. Held
# only around the catalog load - never around the native self-test or a detection. A load that raises releases it.
_CATALOG_LOAD_LOCK = threading.Lock()


class Diagnostics:
    def __init__(self, catalog_dir, cache_dir, threshold=THRESHOLD, native=False):
        """native=True (opt-in; hosts leave it off until it is approved for them): the grayscale pre-pass uses the
        native normalisation (msbot.perception.native_match) when it is available and compatible, and the original
        OpenCV match otherwise - one path per template, never both."""
        self.catalog_dir, self.cache_dir, self.threshold = Path(catalog_dir), Path(cache_dir), threshold
        self.cat = None; self.error = None
        self._maps = {}                             # map id -> (status, refs, profile, names, heights)
        self._lock = threading.Lock(); self._latest = None
        self._thread = None; self._stop = threading.Event(); self.recorder = None
        self._native_wanted, self.native, self._native_noted = bool(native), None, None
        self.fatal = None                           # reason, once a native fault made continuing unsafe
        self.on_fatal = None                        # optional host callback(reason): the host's own stop
        self.profiler = None                        # lab sessions: a msbot.stage_profile.StageProfiler (measurement)

    # ------------------------------------------------------------------ catalog / profiles
    def load(self):
        if self.cat is None and self.error is None:
            with _CATALOG_LOAD_LOCK:                # m2: one catalog load per process at a time (see above)
                if self.cat is None and self.error is None:     # (this instance, loaded by another thread meanwhile)
                    try:
                        self.cat = RC.Catalog(self.catalog_dir, self.cache_dir).load()
                        log.info("R-B8 catalog %s (%s, %.0f ms): %d monsters, %d references, %d maps, %d problems",
                                 self.catalog_dir, self.cat.info.get("status"), self.cat.info.get("ms", 0),
                                 len(self.cat.monsters), len(self.cat.refs), len(self.cat.by_map), len(self.cat.problems))
                    except Exception as e:      # missing / unreadable catalog: diagnostics simply show nothing
                        self.error = f"catalog unavailable: {e}"; log.warning("R-B8 %s", self.error)
        if self._native_wanted and self.native is None:
            from msbot.perception import native_match
            self.native = native_match.get()        # created and self-tested once per process
            log.info("R-B8 pre-pass path: %s (%s)", "NATIVE" if self.native.active else "original OpenCV match",
                     self.native.reason)
            if self.native.state == native_match.FAULT:
                self._fatal(self.native.reason)
        return self.cat

    # ------------------------------------------------------------------ native path: reporting and fail-stop
    def native_status(self):
        """Which pre-pass path is in use and why (diagnostic)."""
        if not self._native_wanted:
            return {"state": "not requested", "reason": "the host did not ask for the native path"}
        if self.native is None:
            return {"state": "not loaded yet", "reason": "the first detection loads it"}
        return dict(self.native.status(), fatal=self.fatal)

    def _fatal(self, reason):
        """A native fault: results stop, the reason is kept, the host is told. Never a silent fallback."""
        first = self.fatal is None
        self.fatal = self.fatal or str(reason)
        with self._lock:
            self._latest = None
        if first:
            log.critical("R-B8 stopped: %s", self.fatal)
            if self.on_fatal is not None:
                try:
                    self.on_fatal(self.fatal)
                except Exception:
                    log.exception("R-B8 on_fatal callback failed")

    def map_profile(self, map_id):
        """(status, refs, profile or None, {group: display name}, {display name: height})."""
        k = RC.map_key(map_id) if map_id else None
        if k is None:
            return "no map identity", 0, None, {}, {}
        if k not in self._maps:
            status, refs = self.cat.references_for_map(k)
            prof = RC.build_profile(refs, self.threshold) if refs else None
            names, heights = {}, {}
            if prof is not None:
                src = {r["key"]: r for r in refs}
                fixed = []
                for m in prof.monsters:
                    ref = src[next(key for key in src if m.name == "r_" + key[:12])]
                    off = self._ref_offsets(ref)
                    label = " / ".join(self.cat.monsters[i]["name"] or i for i in sorted(ref["monsters"]))
                    names[m.group] = label
                    if off is not None:
                        feet, dx, hgt = off
                        heights[label] = max(heights.get(label, 0), hgt)
                        m = replace(m, feet_offset=feet, x_offset=dx)
                    fixed.append(m)
                prof = replace(prof, monsters=tuple(fixed))
            self._maps[k] = (status, len(refs), prof, names, heights)
        return self._maps[k]

    def _ref_offsets(self, ref):
        """Offsets from the first sprite that uses this reference; verified against the cached patch."""
        for name, s in self.cat.sprites.items():
            if s["ref"] != ref["key"]:
                continue
            mid, frame = name.split("/", 1)
            img = cv2.imread(str(self.catalog_dir / mid / f"{frame}.png"), cv2.IMREAD_UNCHANGED)
            if img is None or img.ndim != 3 or img.shape[2] != 4:
                continue
            got = _offsets(img, ref["kind"], self.cat.rules)
            if got is not None and np.array_equal(got[3], ref["bgr"]):
                return got[:3]
        return None

    # ------------------------------------------------------------------ one detection
    def detect(self, image, frame_id, map_id, frame_t=None):
        from msbot.perception.monsters import detect_monsters
        from msbot.perception.native_match import NativeFault
        if self.fatal is not None:                  # after a native fault nothing is recognised any more
            raise NativeFault(self.fatal)
        if self.load() is None:
            return Result(frame_id, time.monotonic(), map_id, self.error or "catalog unavailable", 0, (), {}, 0.0)
        if self.fatal is not None:
            raise NativeFault(self.fatal)
        status, nrefs, prof, names, heights = self.map_profile(map_id)
        if prof is None:
            return Result(frame_id, time.monotonic(), map_id, status, nrefs, (), {}, 0.0)
        s = time.perf_counter()
        try:                                        # native=None (the default) is exactly the original search
            found = detect_monsters(image, prof, coarse=True, native=self.native)[0]
        except NativeFault as e:
            self._fatal(e); raise
        ms = (time.perf_counter() - s) * 1000
        mons = tuple(replace(o, name=names.get(o.name, o.name)) for o in found)
        return Result(frame_id, time.monotonic(), map_id, status, nrefs, mons, heights, ms, frame_t)

    # ------------------------------------------------------------------ background thread
    def start(self, get_frame, get_map_id, interval_s=0.2, record_dir=None, evidence_every_s=None, record_limits=None,
              record_text_only=False):
        """get_frame() -> (image, frame_id, capture time, capture ms) or None (no new frame); get_map_id() -> map id
        or None. record_dir: session measurements (Recorder) go there - None: nothing is written; evidence_every_s:
        also save frames; record_limits: bounds of this recording (None = unlimited, see Recorder);
        record_text_only: the Recorder's text measurements only, in every configuration - never an image (the app's
        Smart Patrol run, F-13 completion A4)."""
        if self._thread is not None:
            return
        from msbot.perception.native_match import NativeFault
        self._stop.clear()
        if record_dir and not record_text_only and not _may_record():   # release: R-B8 works in RAM, nothing written
            log.info("R-B8 session not recorded: the release configuration writes no screen images")
            record_dir = None
        self.recorder = (Recorder(record_dir, None if record_text_only else evidence_every_s, record_limits,
                                  text_only=record_text_only) if record_dir else None)

        def loop():
            last_id = None
            while not self._stop.is_set():
                t0 = time.monotonic()
                try:
                    got = get_frame()
                    prof = self.profiler
                    if got is not None and got[1] != last_id:
                        last_id = got[1]
                        tok = prof.start() if prof is not None else None
                        r = self.detect(got[0], got[1], get_map_id(), got[2] if len(got) > 2 else None)
                        if tok is not None:
                            prof.stop("R-B8: detection", tok); prof.value("R-B8: detection ms (own)", r.ms)
                        with self._lock:
                            self._latest = r
                        if self.recorder is not None:
                            tok = prof.start() if prof is not None else None
                            self.recorder.detection(r, got[3] if len(got) > 3 else None, got[0])
                            self._note_native()
                            if tok is not None:
                                prof.stop("recording: R-B8 metrics", tok)
                    if self.recorder is not None:
                        tok = prof.start() if prof is not None else None
                        self.recorder.sample()
                        if tok is not None:
                            prof.stop("recording: R-B8 metrics", tok)
                except NativeFault:                  # unrecoverable: stop recognising, never fall back silently
                    self._note_native()              # (self.fatal is set, the host was told through on_fatal)
                    return
                except Exception:                    # diagnostics never take the bot down
                    log.exception("R-B8 diagnostics failed on a frame")
                self._stop.wait(max(0.02, interval_s - (time.monotonic() - t0)))
        self._thread = threading.Thread(target=loop, name="rb8-diagnostics", daemon=True); self._thread.start()
        log.info("R-B8 diagnostics started (every >= %.2f s, threshold %.2f)", interval_s, self.threshold)

    def _note_native(self):
        """Record the pre-pass path in the session's metrics whenever it changes (state and reason only)."""
        st = self.native_status()
        key = (st.get("state"), st.get("reason"), st.get("fatal"))
        if self.recorder is not None and key != self._native_noted:
            self._native_noted = key
            self.recorder.note("native", {"state": key[0], "reason": key[1], "fatal": key[2], "binary": st.get("binary")})

    def stop(self):
        if self._thread is not None:
            self._stop.set(); self._thread.join(timeout=3); self._thread = None
            with self._lock:
                self._latest = None
            if self.recorder is not None:
                self.recorder.close(native=self.native_status()); self.recorder = None
            log.info("R-B8 diagnostics stopped")

    @property
    def running(self):
        return self._thread is not None

    def presented(self, result, now=None):
        """The overlay showed `result` (measurement only)."""
        rec = self.recorder
        if rec is not None and result.frame_t is not None:
            now = time.monotonic() if now is None else now
            rec.presented(now - result.frame_t, now - result.t)

    def latest(self):
        with self._lock:
            return self._latest
