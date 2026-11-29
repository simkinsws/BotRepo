"""Bounded read-only Mushroom Garden diagnostic. Run from the application repository.

The operator stands on the upper platform, then walks to the left rope. Raw stills
are saved regardless of detector success so the shaft can be labeled independently.
"""
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = Path(r"C:\GIT\MAPLE_BOT_CONTEXT\poc_readiness\poc_out")
sys.path.insert(0, str(ROOT))

import cv2
from msbot import geometry_catalog as GC
from msbot.capture import Frame, Win32Api, check_image, enable_dpi_awareness
from msbot.config import ConfigStore
from msbot.engine import PerceptionEngine
from msbot.farm.config import FarmConfig
from msbot.smart_patrol import geograph
from msbot.smart_patrol.controller import SmartPatrolConfig
from msbot.smart_patrol.localize import Localizer, RegistrationOffset
from msbot.smart_patrol.navigator import Leg
from msbot.smart_patrol.rope_screen import entry_hit
from msbot.smart_patrol.world import World

LAB_EXE = "heavenms-localhost-window.exe"


class Measurement:
    def __init__(self):
        store = ConfigStore(ROOT / "data_lab")
        self.engine = PerceptionEngine(store.load_profile(store.load_app()["active_profile"])[0])
        self.engine.monster_search = False
        entry = GC.Catalog(GC.ROOT).maps["104030001"]
        path = GC.ROOT / entry["json"]
        geo = geograph.load(path)
        self.reg = RegistrationOffset(path, GC.ROOT / entry["png"])
        self.loc = Localizer(geo)
        rope = World(geo).links[0]
        self.leg = Leg(0, rope["x"], "down", rope["top_platform"], rope["bottom_platform"], "down")
        self.scale = FarmConfig().screen_px_per_minimap_px
        self.confirm = SmartPatrolConfig().confirm_frames
        self.streak = 0

    def measure(self, frame):
        o = self.engine.process(frame)
        offset = None
        if o.minimap is not None:
            x1, y1, x2, y2 = map(int, o.minimap.rect)
            offset = self.reg(frame.image[y1:y2, x1:x2])
        loc = self.loc.locate(o.marker, offset, prefer=self.leg.start if self.streak else None)
        on_top = loc.status == "PLATFORM" and loc.platform == self.leg.start and o.player is not None
        self.streak = self.streak + 1 if on_top else 0
        dx = self.leg.x + offset[0] - o.marker[0] if offset and o.marker else None
        eligible = self.streak >= self.confirm and dx is not None and abs(dx) <= 1.0
        hit = entry_hit(frame.image, o, offset, self.leg, self.scale) if eligible else None
        return dict(frame=frame.frame_id, status=loc.status, platform=loc.platform, reason=loc.reason,
                    marker=o.marker, registration=offset, height=loc.height, coarse_dx=dx,
                    player_x=o.player.x if o.player else None, feet_y=o.player.feet_y if o.player else None,
                    eligible=eligible, hit_x=hit.x if hit else None)


def main():
    os.environ.update(MSBOT_LAB="1", MSBOT_TEST_800X600="1", MSBOT_OS_INPUT_TEST="0")
    enable_dpi_awareness()
    api = Win32Api()
    candidates = [h for h, _ in api.find("MapleStory") if api.process_name(h) == LAB_EXE]
    if len(candidates) != 1:
        raise SystemExit("Expected exactly one visible private Cosmic client window.")
    hwnd, = candidates
    probe = Measurement()
    root = EVIDENCE / ("top_entry_" + datetime.now().strftime("%Y%m%d_%H%M%S_%f"))
    root.mkdir()
    print(root, flush=True)
    start = time.monotonic()
    last_still = last_status = -10.0
    n = sampled = 0
    with (root / "observations.jsonl").open("x", encoding="utf8") as log:
        while time.monotonic() - start < 60 and sampled < 5:
            time.sleep(0.12)
            if api.process_name(hwnd) != LAB_EXE:
                break
            if not api.is_foreground(hwnd) or api.is_minimized(hwnd):
                probe.streak = 0
                continue
            rect = api.client_rect(hwnd)
            if not rect or rect[2:] != (800, 600):
                break
            x, y, w, h = rect
            image = api.grab((x, y, x + w, y + h))
            now = time.monotonic()
            if not api.is_foreground(hwnd) or api.client_rect(hwnd) != rect:
                probe.streak = 0
                continue
            status, detail = check_image(image)
            n += 1
            row = probe.measure(Frame(image, status, detail, now, n, True, "private client"))
            row["elapsed"] = round(now - start, 3)
            if now - last_still >= (0.5 if row["eligible"] else 2.0):
                filename = f"frame_{n:04d}.png"
                if not cv2.imwrite(str(root / filename), image):
                    raise OSError(filename)
                row["still"] = filename
                last_still = now
                sampled += int(row["eligible"])
            log.write(json.dumps(row) + "\n")
            log.flush()
            if now - last_status >= 2.0:
                print(row["status"], row["platform"], row["height"], row["coarse_dx"], sampled, flush=True)
                last_status = now
    print(f"{n} frames, {sampled} eligible stills", flush=True)


if __name__ == "__main__":
    main()
