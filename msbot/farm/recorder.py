"""Farm-run recorder (evidence for live tests): while a farm loop runs, every `period_s` it saves a JPEG crop around
the character plus one JSON line with what the bot saw (character, monsters, HP bars) and decided (state, reason,
attempted input). Gaps in the log can then be checked against real frames instead of guessed.
Folder: data/farm_runs/farm_YYYYMMDD-HHMMSS/ (frames/NNNNNN.jpg + trace.jsonl). Display/diagnostics only.
Release configuration: never starts and writes nothing (msbot.release.may_write_screen_images)."""
import json
import logging
import time
from pathlib import Path

import cv2

from .. import release

log = logging.getLogger("msbot.farm")
CROP_X, CROP_UP, CROP_DOWN = 420, 220, 70          # around the character's feet


class FarmRecorder:
    def __init__(self, root, period_s=0.2, max_frames=1500, clock=time.monotonic):
        self.root, self.period_s, self.max_frames, self.clock = Path(root), period_s, max_frames, clock
        self.dir = None; self._last = -1e9; self._n = 0; self._f = None

    @property
    def active(self):
        return self.dir is not None

    def start(self):
        self.stop()
        if not release.may_write_screen_images():
            log.info("farm run not recorded: %s", release.NO_SCREEN_IMAGES)
            return
        self.dir = self.root / time.strftime("farm_%Y%m%d-%H%M%S")
        (self.dir / "frames").mkdir(parents=True, exist_ok=True)
        self._f = open(self.dir / "trace.jsonl", "a", encoding="utf-8")
        self._n = 0; self._last = -1e9
        log.info("recording farm run to %s", self.dir)

    def stop(self):
        if self._f is not None:
            self._f.close()
        if self.dir is not None:
            log.info("farm run recorded: %d frames in %s", self._n, self.dir)
        self._f = None; self.dir = None

    def feed(self, image, obs, status):
        """Called from the UI thread with the newest frame/observation and the farm status snapshot."""
        if self.dir is None or image is None or obs is None:
            return False
        if not release.may_write_screen_images():
            self.stop(); return False
        now = self.clock()
        if now - self._last < self.period_s or self._n >= self.max_frames:
            return False
        self._last = now; self._n += 1
        p = obs.player
        crop, origin = image, (0, 0)
        if p is not None:
            h, w = image.shape[:2]
            x1, y1 = max(0, int(p.x - CROP_X)), max(0, int(p.feet_y - CROP_UP))
            x2, y2 = min(w, int(p.x + CROP_X)), min(h, int(p.feet_y + CROP_DOWN))
            crop, origin = image[y1:y2, x1:x2], (x1, y1)
        name = f"{self._n:06d}.jpg"
        cv2.imwrite(str(self.dir / "frames" / name), crop, [cv2.IMWRITE_JPEG_QUALITY, 85])
        px = p.x if p is not None else None
        rel = (lambda m: round(m.x - px)) if px is not None else (lambda m: round(m.x))
        rec = dict(frame=name, origin=origin, t=round(obs.t, 3), frame_id=obs.frame_id,
                   player=None if p is None else dict(x=round(p.x), feet_y=round(p.feet_y), facing=p.facing,
                                                      conf=p.confidence),
                   player_detail=obs.player_detail, monsters_fresh=obs.monsters_fresh,
                   monsters=[(m.name, rel(m), round(m.feet_y)) for m in obs.monsters],
                   bars=[(rel(b), round(b.feet_y)) for b in getattr(obs, "monster_bars", ())],
                   marker=obs.marker, hp=None if obs.hp is None else obs.hp.percent,
                   timings_ms=dict(obs.timings_ms), obs_age_ms=round((now - obs.t) * 1000) if obs.t else None,
                   state=status.state, reason=status.reason, attempted=status.attempted, target=status.target)
        self._f.write(json.dumps(rec) + "\n"); self._f.flush()
        return True
