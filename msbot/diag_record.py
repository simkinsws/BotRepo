"""Diagnostic session recorder (OFF by default; for supervised validation runs only; DEVELOPMENT / LAB only).

Enabled only when the environment variable MSBOT_DIAG_RECORD names a folder - and never in the customer / release
configuration, which writes no screen image to disk (msbot.release.may_write_screen_images: the recorder can neither
be created nor write a frame there). The vision worker then saves,
for EVERY processed frame, the clean source frame (JPEG, no markers - exactly what the engine saw) and one JSON line with what the
app shows for that frame: monster boxes (name, box, score), fresh/cached + age, character box, monster HP bars. With it a
reviewer can rebuild the on-game overlay offline and check every box against the frame it came from (genuine false
match vs stale display, D37). Recording never changes perception or decisions; a write error disables it."""
import json
import logging
import os
import time
from pathlib import Path

import cv2

from . import release

log = logging.getLogger("msbot.diag")
ENV = "MSBOT_DIAG_RECORD"
MAX_ENV = "MSBOT_DIAG_RECORD_MAX"    # optional frame limit of one recording


class DiagRecorder:
    def __init__(self, folder, jpeg_quality=85, max_frames=None):
        """max_frames: the recording stops there. None = unlimited, as lab recordings always were.
        Release configuration: PermissionError, before anything is created."""
        if not release.may_write_screen_images():
            raise PermissionError(f"no diagnostic recording: {release.NO_SCREEN_IMAGES}")
        self.max_frames = None if max_frames is None else max(1, int(max_frames))
        self.dir = Path(folder); (self.dir / "frames").mkdir(parents=True, exist_ok=True)
        self.log = open(self.dir / "session.jsonl", "a", encoding="utf-8")
        self.q, self.n, self.t0, self.ok = int(jpeg_quality), 0, time.monotonic(), True
        # every recording session gets its own frame-name prefix: a second Start in the same folder never overwrites
        # the frames of the first (the JSON rows of all sessions are appended to the same session.jsonl)
        stamp = time.strftime("%Y%m%d-%H%M%S"); self.session = stamp; k = 1
        while any((self.dir / "frames").glob(f"s{self.session}_*.jpg")):
            k += 1; self.session = f"{stamp}-{k}"
        self.log.write(json.dumps({"session_start": self.session}) + "\n"); self.log.flush()
        log.info("diagnostic session recording ON -> %s (session %s)", self.dir, self.session)

    @classmethod
    def from_env(cls):
        d = os.environ.get(ENV)
        if not d:
            return None
        if not release.env_recorders_allowed():       # release: nothing is recorded because a variable says so
            log.warning("%s is ignored in the release configuration: nothing is recorded", ENV)
            return None
        try:
            n = int(os.environ[MAX_ENV]) if os.environ.get(MAX_ENV) else None
        except ValueError:
            n = None
        return cls(d, max_frames=n)

    def write(self, frame, obs):
        if not self.ok or frame.image is None:
            return
        if not release.may_write_screen_images():
            log.warning("diagnostic recording stopped: %s", release.NO_SCREEN_IMAGES)
            self.ok = False; self.close(); return
        if self.max_frames is not None and self.n >= self.max_frames:   # a forgotten recording cannot fill the disk
            log.warning("diagnostic recording stopped at its limit of %d frames (%s)", self.max_frames, self.dir)
            self.ok = False; self.close(); return
        try:
            name = f"s{self.session}_{self.n:06d}.jpg"; self.n += 1
            cv2.imwrite(str(self.dir / "frames" / name), frame.image, [cv2.IMWRITE_JPEG_QUALITY, self.q])
            p = obs.player
            row = {"session": self.session, "i": self.n - 1, "t": round(frame.t - self.t0, 3), "frame": name,
                   "fresh": bool(obs.monsters_fresh), "age_s": obs.monsters_age_s, "mon_status": obs.monsters_status.value,
                   "player": None if p is None else [round(p.x, 1), round(p.feet_y, 1), [int(v) for v in p.box]],
                   "monsters": [[m.name, [int(v) for v in m.box], round(m.confidence, 3)] for m in obs.monsters],
                   "bars": [[int(v) for v in b.box] for b in obs.monster_bars]}
            self.log.write(json.dumps(row) + "\n")
            if self.n % 50 == 0:
                self.log.flush()
        except Exception:                                  # diagnostics must never break the vision worker
            log.exception("diagnostic recording failed - disabled"); self.ok = False

    def close(self):
        try:
            self.log.close()
        except Exception:
            pass
