"""Live validation recorder (READ-ONLY: captures the screen, never sends input).

Runs the real capture + perception loop on the game window for N seconds and writes, into live_runs/<timestamp>/:
  observations.jsonl   one line per frame (statuses, values, timings)
  frames/*.png         lossless frames every --save-every seconds (for offline review / regression fixtures)
  summary.json         FPS, latency percentiles, status counts, minimap rectangle changes, marker/character jumps,
                       HP/MP ranges, cached-monster ages
Usage:  .venv\\Scripts\\python.exe tools\\live_check.py --seconds 120 [--profile NAME] [--save-every 2]"""
import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from msbot.capture import WindowSource, enable_dpi_awareness  # noqa: E402
from msbot.config import ConfigStore  # noqa: E402
from msbot.engine import PerceptionEngine  # noqa: E402
from msbot.observation import CaptureStatus  # noqa: E402

JUMP_MARKER_PX, JUMP_PLAYER_PX = 6.0, 120.0      # per-frame jumps worth flagging (minimap px / screen px)


def pct(v, q):
    return round(float(np.percentile(v, q)), 1) if v else None


def run_session(profile, seconds, out_dir, save_every=2.0, title="MapleStory", max_fps=30.0, source=None):
    out = Path(out_dir); (out / "frames").mkdir(parents=True, exist_ok=True)
    src = source or WindowSource(title)
    eng = PerceptionEngine(profile)
    status = {k: Counter() for k in ("capture", "player", "monsters", "minimap", "marker", "hp", "mp")}
    grab_ms, proc_ms, loop_t = [], [], []
    comp = {}
    rects, rect_changes, marker_jumps, player_jumps = [], [], [], []
    hp, mp, cached_age, fresh = [], [], [], 0
    prev_marker = prev_player = prev_rect = None
    last_save, period = -1e9, 1.0 / max_fps
    t_end = time.monotonic() + seconds
    with open(out / "observations.jsonl", "w", encoding="utf-8") as fh:
        while time.monotonic() < t_end:
            t0 = time.perf_counter()
            f = src.grab(); t1 = time.perf_counter()
            o = eng.process(f); t2 = time.perf_counter()
            grab_ms.append((t1 - t0) * 1000); proc_ms.append((t2 - t1) * 1000); loop_t.append(time.monotonic())
            for k, v in o.timings_ms.items():
                comp.setdefault(k, []).append(v)
            status["capture"][o.capture.value] += 1
            for k in ("player", "monsters", "minimap", "marker", "hp", "mp"):
                status[k][getattr(o, f"{k}_status").value] += 1
            if o.minimap is not None:
                r = (tuple(o.minimap.rect), o.minimap.source)
                if prev_rect is not None and r[0] != prev_rect[0]:
                    rect_changes.append(dict(frame=o.frame_id, old=prev_rect[0], new=r[0]))
                rects.append(r); prev_rect = r
            if o.marker is not None:
                if prev_marker is not None:
                    d = float(np.hypot(o.marker[0] - prev_marker[0], o.marker[1] - prev_marker[1]))
                    if d > JUMP_MARKER_PX:
                        marker_jumps.append(dict(frame=o.frame_id, px=round(d, 1)))
                prev_marker = o.marker
            if o.player is not None:
                if prev_player is not None:
                    d = float(np.hypot(o.player.x - prev_player[0], o.player.feet_y - prev_player[1]))
                    if d > JUMP_PLAYER_PX:
                        player_jumps.append(dict(frame=o.frame_id, px=round(d, 1)))
                prev_player = (o.player.x, o.player.feet_y)
            if o.hp is not None:
                hp.append(o.hp.percent)
            if o.mp is not None:
                mp.append(o.mp.percent)
            if o.monsters_status.value != "SKIPPED":
                if o.monsters_fresh:
                    fresh += 1
                else:
                    cached_age.append(o.monsters_age_s)
            d = o.to_dict(); d.pop("timings_ms", None)
            d["grab_ms"], d["perception_ms"] = round(grab_ms[-1], 1), round(proc_ms[-1], 1)
            fh.write(json.dumps(d, default=str) + "\n")
            if f.image is not None and time.monotonic() - last_save >= save_every:
                last_save = time.monotonic()
                cv2.imwrite(str(out / "frames" / f"{o.frame_id:06d}.png"), f.image)
            wait = period - (time.perf_counter() - t0)
            if wait > 0 and f.status == CaptureStatus.OK:
                time.sleep(wait)
            elif f.status != CaptureStatus.OK:
                time.sleep(0.2)
    n = len(loop_t); dur = loop_t[-1] - loop_t[0] if n > 1 else 0.0
    summary = dict(
        frames=n, seconds=round(dur, 1), loop_fps=round((n - 1) / dur, 1) if dur else 0.0, fps_cap=max_fps,
        grab_ms=dict(p50=pct(grab_ms, 50), p90=pct(grab_ms, 90), max=pct(grab_ms, 100)),
        perception_ms=dict(p50=pct(proc_ms, 50), p90=pct(proc_ms, 90), max=pct(proc_ms, 100)),
        component_ms={k: dict(p50=pct(v, 50), p90=pct(v, 90), max=pct(v, 100)) for k, v in comp.items()},
        statuses={k: dict(v) for k, v in status.items()},
        minimap=dict(distinct_rects=sorted({str(r[0]) for r in rects}), sources=dict(Counter(r[1] for r in rects)),
                     rect_changes=rect_changes[:20]),
        marker_jumps_over_px=dict(threshold=JUMP_MARKER_PX, count=len(marker_jumps), first=marker_jumps[:10]),
        player_jumps_over_px=dict(threshold=JUMP_PLAYER_PX, count=len(player_jumps), first=player_jumps[:10]),
        hp=dict(min=min(hp) if hp else None, max=max(hp) if hp else None, distinct=sorted(set(hp))[:30]),
        mp=dict(min=min(mp) if mp else None, max=max(mp) if mp else None, distinct=sorted(set(mp))[:30]),
        monsters=dict(fresh_frames=fresh, cached_frames=len(cached_age), cached_age_max_s=max(cached_age) if cached_age else None,
                      fast_search=eng.coarse_ok),
    )
    (out / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seconds", type=float, default=120)
    ap.add_argument("--profile", help="profile name (default: the active profile in data/config.json)")
    ap.add_argument("--save-every", type=float, default=2.0)
    ap.add_argument("--title", default=None)
    a = ap.parse_args()
    enable_dpi_awareness()
    store = ConfigStore(); app = store.load_app()
    profile, err = store.load_profile(a.profile or app["active_profile"])
    if err:
        print("WARNING:", err)
    out = Path(__file__).resolve().parent.parent / "live_runs" / time.strftime("%Y%m%d-%H%M%S")
    print(f"Recording {a.seconds:.0f}s with profile '{profile.name}' -> {out}  (read-only, no input is sent)")
    s = run_session(profile, a.seconds, out, a.save_every, a.title or app["window_title"])
    print(json.dumps(s, indent=2))


if __name__ == "__main__":
    main()
