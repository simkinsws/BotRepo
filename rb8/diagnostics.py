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
import logging
import threading
import time
from dataclasses import dataclass, replace
from pathlib import Path

import cv2
import numpy as np

from . import catalog as RC

log = logging.getLogger("msbot.rb8")
DEFAULT_CATALOG = Path(r"C:\GIT\MAPLE_BOT_CONTEXT\MONSTER_INDEX_TEST\Monster_test")
THRESHOLD = 0.85                                   # the validated R-B8 threshold (not changed)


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


class Diagnostics:
    def __init__(self, catalog_dir, cache_dir, threshold=THRESHOLD):
        self.catalog_dir, self.cache_dir, self.threshold = Path(catalog_dir), Path(cache_dir), threshold
        self.cat = None; self.error = None
        self._maps = {}                             # map id -> (status, refs, profile, names, heights)
        self._lock = threading.Lock(); self._latest = None
        self._thread = None; self._stop = threading.Event()

    # ------------------------------------------------------------------ catalog / profiles
    def load(self):
        if self.cat is None and self.error is None:
            try:
                self.cat = RC.Catalog(self.catalog_dir, self.cache_dir).load()
                log.info("R-B8 catalog %s (%s, %.0f ms): %d monsters, %d references, %d maps, %d problems",
                         self.catalog_dir, self.cat.info.get("status"), self.cat.info.get("ms", 0), len(self.cat.monsters),
                         len(self.cat.refs), len(self.cat.by_map), len(self.cat.problems))
            except Exception as e:                  # missing / unreadable catalog: diagnostics simply show nothing
                self.error = f"catalog unavailable: {e}"; log.warning("R-B8 %s", self.error)
        return self.cat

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
    def detect(self, image, frame_id, map_id):
        from msbot.perception.monsters import detect_monsters
        if self.load() is None:
            return Result(frame_id, time.monotonic(), map_id, self.error or "catalog unavailable", 0, (), {}, 0.0)
        status, nrefs, prof, names, heights = self.map_profile(map_id)
        if prof is None:
            return Result(frame_id, time.monotonic(), map_id, status, nrefs, (), {}, 0.0)
        s = time.perf_counter()
        found = detect_monsters(image, prof, coarse=True)[0]
        ms = (time.perf_counter() - s) * 1000
        mons = tuple(replace(o, name=names.get(o.name, o.name)) for o in found)
        return Result(frame_id, time.monotonic(), map_id, status, nrefs, mons, heights, ms)

    # ------------------------------------------------------------------ background thread
    def start(self, get_frame, get_map_id, interval_s=0.2):
        """get_frame() -> (image, frame_id) or None (no new frame); get_map_id() -> map id or None."""
        if self._thread is not None:
            return
        self._stop.clear()

        def loop():
            last_id = None
            while not self._stop.is_set():
                t0 = time.monotonic()
                try:
                    got = get_frame()
                    if got is not None and got[1] != last_id:
                        last_id = got[1]
                        r = self.detect(got[0], got[1], get_map_id())
                        with self._lock:
                            self._latest = r
                except Exception:                    # diagnostics never take the bot down
                    log.exception("R-B8 diagnostics failed on a frame")
                self._stop.wait(max(0.02, interval_s - (time.monotonic() - t0)))
        self._thread = threading.Thread(target=loop, name="rb8-diagnostics", daemon=True); self._thread.start()
        log.info("R-B8 diagnostics started (every >= %.2f s, threshold %.2f)", interval_s, self.threshold)

    def stop(self):
        if self._thread is not None:
            self._stop.set(); self._thread.join(timeout=3); self._thread = None
            with self._lock:
                self._latest = None
            log.info("R-B8 diagnostics stopped")

    @property
    def running(self):
        return self._thread is not None

    def latest(self):
        with self._lock:
            return self._latest
