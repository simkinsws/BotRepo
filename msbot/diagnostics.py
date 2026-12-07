"""Logging (rotating file + an in-memory queue the UI drains), startup checks and diagnostic snapshots."""
import json
import logging
import logging.handlers
import queue
import time
from pathlib import Path

import cv2

from .observation import CaptureStatus, Status

ui_queue = queue.Queue(maxsize=5000)          # log lines for the UI log panel (UI thread drains it)


class _QueueHandler(logging.Handler):
    def emit(self, record):
        try:
            ui_queue.put_nowait(self.format(record))
        except queue.Full:
            pass


def setup_logging(log_dir, level=logging.INFO):
    log_dir = Path(log_dir); log_dir.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger("msbot")
    if getattr(root, "_msbot_configured", False):
        return root
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%H:%M:%S")
    fh = logging.handlers.RotatingFileHandler(log_dir / "msbot.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(threadName)s %(name)s: %(message)s"))
    qh = _QueueHandler(); qh.setFormatter(fmt)
    root.addHandler(fh); root.addHandler(qh); root.setLevel(level)
    root._msbot_configured = True
    return root


def startup_checks(o):
    """[(name, passed, detail)] for an Observation: what must work before a strategy could ever run."""
    checks = [("Game window captured at a supported size", o.capture == CaptureStatus.OK,
               ("captured %dx%d" % tuple(o.frame_size) if any(o.frame_size) else "no picture")   # F10: actual size
               + (" - " + o.capture_detail if o.capture_detail else " - OK"))]
    checks.append(("Game window in front", o.foreground is True if o.foreground is not None else None,
                   "unknown for screenshot files" if o.foreground is None else ("yes" if o.foreground else "no")))
    checks.append(("Character recognised", o.player_status == Status.OK, f"{o.player_status.value}: {o.player_detail}"))
    checks.append(("Monster templates searched", o.monsters_status in (Status.OK,),
                   f"{o.monsters_status.value}: {len(o.monsters)} found; {o.monsters_detail}"))
    checks.append(("Minimap found", o.minimap_status == Status.OK,
                   f"{o.minimap_status.value} ({o.minimap.source if o.minimap else '-'}) {o.minimap_detail}"))
    checks.append(("Player marker on minimap", o.marker_status == Status.OK, f"{o.marker_status.value}: {o.marker_detail}"))
    for k in ("hp", "mp"):
        v, st, det = getattr(o, k), getattr(o, f"{k}_status"), getattr(o, f"{k}_detail")
        checks.append((f"{k.upper()} bar read", st == Status.OK, f"{st.value}: {v.percent:.1f}%" if v else f"{st.value}: {det}"))
    return checks


def save_snapshot(diag_dir, image, obs, checks):
    """Frame PNG + observation/checks JSON for a bug report. Returns the folder.
    Release configuration: writes nothing (no folder, no frame) and returns None (msbot.release)."""
    from . import release
    if not release.may_write_screen_images():
        logging.getLogger("msbot.diag").info("start-up-check snapshot not saved: %s", release.NO_SCREEN_IMAGES)
        return None
    d = Path(diag_dir) / time.strftime("%Y%m%d-%H%M%S")
    d.mkdir(parents=True, exist_ok=True)
    if image is not None:
        cv2.imwrite(str(d / "frame.png"), image)
    (d / "observation.json").write_text(json.dumps({"observation": obs.to_dict(),
                                                    "checks": [dict(name=n, passed=p, detail=t) for n, p, t in checks]},
                                                   indent=2, default=str), encoding="utf-8")
    return d
