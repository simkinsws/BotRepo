"""Bounded READ-ONLY movement observation on any catalog map (private Cosmic client). Run from the repository:

    .venv-ui\\Scripts\\python.exe -m tools.observe_movement <map_id> [seconds]

The operator plays with their own keyboard; this tool sends NOTHING (no input engine, no executor). It records per
frame: marker, registration, localizer status, player box, every rope / ladder within 3 minimap px of the character
(coarse screen x and the existing screen detector above the head and below the feet), and the state of the movement
keys (left / right / up / down / jump) read with GetAsyncKeyState, so each manual grab attempt can later be scored
offline against the rope's screen position. Raw stills: every 0.5 s and on every key change (capped). Sampling pauses
while the client is not in front. Evidence: a new directory per invocation under poc_readiness/poc_out/movement_*."""
import ctypes
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = Path(r"C:\GIT\MAPLE_BOT_CONTEXT\poc_readiness\poc_out")
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402
from msbot import geometry_catalog as GC  # noqa: E402
from msbot.capture import Frame, Win32Api, check_image, enable_dpi_awareness  # noqa: E402
from msbot.config import ConfigStore  # noqa: E402
from msbot.engine import PerceptionEngine  # noqa: E402
from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.smart_patrol import geograph  # noqa: E402
from msbot.smart_patrol import rope_screen as RS  # noqa: E402
from msbot.smart_patrol.localize import Localizer, RegistrationOffset  # noqa: E402

LAB_EXE = "heavenms-localhost-window.exe"
KEYS = {"left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "jump": 0x12}     # VK_MENU = alt (ExecConfig.key_jump)
MAX_STILLS = 600


def keys_down():
    g = ctypes.windll.user32.GetAsyncKeyState
    return sorted(k for k, vk in KEYS.items() if g(vk) & 0x8000)


class Measurement:
    def __init__(self, mid):
        store = ConfigStore(ROOT / "data_lab")
        self.engine = PerceptionEngine(store.load_profile(store.load_app()["active_profile"])[0])
        self.engine.monster_search = False
        entry = GC.Catalog(GC.ROOT).maps[mid]
        path = GC.ROOT / entry["json"]
        self.geo = geograph.load(path)
        self.reg = RegistrationOffset(path, GC.ROOT / entry["png"])
        self.loc = Localizer(self.geo)
        self.scale = FarmConfig().screen_px_per_minimap_px
        self.prev = None

    def measure(self, frame):
        o = self.engine.process(frame)
        offset = None
        if o.minimap is not None:
            x1, y1, x2, y2 = map(int, o.minimap.rect)
            offset = self.reg(frame.image[y1:y2, x1:x2])
        loc = self.loc.locate(o.marker, offset, prefer=self.prev)
        self.prev = loc.platform if loc.status == "PLATFORM" else self.prev
        ropes = []
        if offset and o.marker and o.player is not None:
            gx = o.marker[0] - offset[0]
            for r in self.loc.g["ropes"]:
                if abs(r["x"] - gx) <= 3.0:
                    cx = o.player.x + (r["x"] + offset[0] - o.marker[0]) * self.scale
                    b = o.player.box
                    above = RS.detect(frame.image, cx, [(b[1] - 150, b[1] - 4)], half_window=40)
                    below = RS.detect(frame.image, cx, [(o.player.feet_y + 32, o.player.feet_y + 130)], half_window=40)
                    ropes.append(dict(i=r["i"], x=r["x"], top=r["top"], bottom=r["bottom"], coarse_screen_x=round(cx, 1),
                                      above_x=above.x if above else None, below_x=below.x if below else None))
        return dict(frame=frame.frame_id, status=loc.status, platform=loc.platform, rope=loc.rope, loc_x=loc.x, loc_y=loc.y,
                    reason=loc.reason, marker=o.marker, registration=offset, height=loc.height,
                    player_x=o.player.x if o.player else None, feet_y=o.player.feet_y if o.player else None,
                    player_box=list(o.player.box) if o.player else None, ropes=ropes)


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in GC.Catalog(GC.ROOT).maps:
        raise SystemExit("usage: python -m tools.observe_movement <catalog map id> [seconds]")
    mid, seconds = sys.argv[1], float(sys.argv[2]) if len(sys.argv) > 2 else 120.0
    os.environ.update(MSBOT_LAB="1", MSBOT_TEST_800X600="1", MSBOT_OS_INPUT_TEST="0")
    enable_dpi_awareness()
    api = Win32Api()
    candidates = [h for h, _ in api.find("MapleStory") if api.process_name(h) == LAB_EXE]
    if len(candidates) != 1:
        raise SystemExit("Expected exactly one visible private Cosmic client window.")
    hwnd, = candidates
    probe = Measurement(mid)
    root = EVIDENCE / (f"movement_{mid}_" + datetime.now().strftime("%Y%m%d_%H%M%S"))
    root.mkdir()
    print(root, flush=True)
    start = time.monotonic(); last_still = last_status = -10.0; n = stills = 0; prev_keys = None
    with (root / "observations.jsonl").open("x", encoding="utf8") as log:
        while time.monotonic() - start < seconds:
            time.sleep(0.08)
            if api.process_name(hwnd) != LAB_EXE:
                break
            if not api.is_foreground(hwnd) or api.is_minimized(hwnd):
                continue
            rect = api.client_rect(hwnd)
            if not rect or rect[2:] != (800, 600):
                break
            x, y, w, h = rect
            image = api.grab((x, y, x + w, y + h)); k = keys_down()
            now = time.monotonic()
            if not api.is_foreground(hwnd) or api.client_rect(hwnd) != rect:
                continue
            status, detail = check_image(image)
            n += 1
            try:
                row = probe.measure(Frame(image, status, detail, now, n, True, "private client"))
            except Exception as e:                                     # keep observing; the raw still is kept
                row = dict(frame=n, error=f"{type(e).__name__}: {e}")
            row.update(elapsed=round(now - start, 3), keys=k, map=mid)
            if stills < MAX_STILLS and (k != prev_keys or now - last_still >= 0.5):
                name = f"frame_{n:04d}.png"
                if not cv2.imwrite(str(root / name), image):
                    raise OSError(name)
                row["still"] = name; last_still = now; stills += 1
            prev_keys = k
            log.write(json.dumps(row) + "\n"); log.flush()
            if now - last_status >= 2.0:
                print(row["status"], row["platform"], row["rope"], row["marker"], k, flush=True); last_status = now
    print(f"{n} frames, {stills} stills", flush=True)


if __name__ == "__main__":
    main()
