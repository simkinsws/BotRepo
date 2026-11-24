"""In-game verification challenge (the Lie Detector). The bot never interacts with it: it only RECOGNISES it, so the
farm loop can stop and the user can be alerted to pass it by hand.

The game first shows a "LIE DETECTOR GUIDE" window with a countdown ("14 sec until the Lie Detector...") - recorded
live 22 Nov 14:49 (farm_20261122-144942, frames 16-28; the bot kept attacking through it). Its header is matched as
a template: 0.993-1.000 on all 13 frames with the window, at most 0.49 on 2,510 other recorded frames and screenshots.
Only this ONE appearance was recorded: other verification windows are still caught only by the character-lost
watchdog (farm loop)."""
from pathlib import Path

import cv2

TEMPLATE = Path(__file__).resolve().parent.parent / "assets" / "lie_detector_header.png"
THRESHOLD = 0.80
_tpl = None


def _template():
    global _tpl
    if _tpl is None:
        _tpl = cv2.imread(str(TEMPLATE), cv2.IMREAD_COLOR)
        if _tpl is None:
            raise FileNotFoundError(f"lie detector template missing: {TEMPLATE}")
    return _tpl


def find_lie_detector(frame):
    """(score, (x, y)) of the best match of the Lie Detector window header in a BGR frame; score >= THRESHOLD means
    the window is on screen."""
    t = _template()
    if frame is None or frame.shape[0] < t.shape[0] or frame.shape[1] < t.shape[1]:
        return 0.0, None
    sc = cv2.matchTemplate(frame[..., :3], t, cv2.TM_CCOEFF_NORMED)
    _, mx, _, loc = cv2.minMaxLoc(sc)
    return float(mx), loc


def lie_detector_on_screen(frame):
    return find_lie_detector(frame)[0] >= THRESHOLD
