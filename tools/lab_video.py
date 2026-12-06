"""Lab test videos: one continuous MP4 of the game window per lab batch, and the user's retention policy (2026-12-01).

Recording: the lab client window is captured read-only (the existing capture; no key is ever sent) at 30 FPS, at
its native size (at most 1280x720; the 800x600 test client stays 800x600), H.264 MP4 ('avc1', falling back to
'mp4v'). A frame is kept only while the LAB CLIENT itself is in front (process check, as for input), so a covered
client, Classic or a browser tab with a similar title is never recorded. Xbox Game Bar is not triggered by the bot:
its record shortcut (Win+Alt+R) includes Alt, the game's jump key. Game Bar recordings are never touched here.

Retention (data_lab/lab_videos/; manifest.json lists the agent-generated videos and their milestone status):
  - at most 15 GB (GiB) of test videos (5 GB until 2026-12-03, then 6, 6.8, 7.5, 10; EVERY .mp4 in the folder counts, listed or not) and at least
    15 GB free disk;
  - when needed, the OLDEST videos of APPROVED milestones are deleted, and only those: plain .mp4 file names inside
    the video folder, never anything else;
  - 'unreviewed' (the default), 'failure' (open-failure evidence) and unlisted videos are never deleted; logs, reports
    and session folders are not videos and are never touched; approving a milestone never touches its failure videos;
  - if the limits cannot be met that way, nothing is deleted and no new video is recorded (the batch runs without
    one, and says so). A manifest that cannot be read is set aside (never overwritten); then nothing is deletable.
A milestone's videos become 'approved' only through `python -m tools.lab_video --mark <milestone> approved`, which
the project settings make Claude Code ask the USER to approve.

  python -m tools.lab_video --status | --prune | --mark <milestone> approved|failure|unreviewed"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VIDEO_DIR = ROOT / "data_lab" / "lab_videos"
MAX_TOTAL_BYTES, MIN_FREE_BYTES = 15 * 1024 ** 3, 15 * 1024 ** 3   # 15 GiB: user-approved 2026-12-06 (5 -> 6 -> 6.8 -> 7.5 -> 10 -> 15); free disk unchanged
FPS, MAX_W, MAX_H = 30, 1280, 720
EST_BYTES_PER_MIN = 100 * 1024 ** 2          # budget estimate before recording (measured live 2026-12-01: 7.5 MB / 5 s
#                                               at 800x600 H.264 = ~90 MB/min, so 5 GB ~ 55 minutes of footage)
STATUSES = ("unreviewed", "approved", "failure")
MILESTONE = re.compile(r"^[\w.-]{1,64}$")


def _manifest():
    p = VIDEO_DIR / "manifest.json"
    if not p.exists():
        return {"videos": []}
    try:
        m = json.loads(p.read_text())
        if isinstance(m, dict) and isinstance(m.get("videos"), list):
            return m
        raise ValueError("unexpected manifest structure")
    except Exception as e:                       # set aside, never overwritten; nothing listed -> nothing deletable
        aside = VIDEO_DIR / f"manifest.unreadable.{time.strftime('%Y%m%d-%H%M%S')}.json"
        os.replace(p, aside); _log(f"MANIFEST UNREADABLE ({e!r}): set aside as {aside.name}")
        return {"videos": []}


def _save(m):
    VIDEO_DIR.mkdir(parents=True, exist_ok=True)
    tmp = VIDEO_DIR / "manifest.json.tmp"
    tmp.write_text(json.dumps(m, indent=1)); os.replace(tmp, VIDEO_DIR / "manifest.json")


def _log(line):
    VIDEO_DIR.mkdir(parents=True, exist_ok=True)
    with (VIDEO_DIR / "retention.log").open("a", encoding="utf-8") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + line + "\n")


def _video_file(name):
    """the file a manifest entry may delete: a plain .mp4 name directly inside VIDEO_DIR, else None."""
    if not isinstance(name, str) or Path(name).name != name or not name.lower().endswith(".mp4"):
        return None
    f = (VIDEO_DIR / name).resolve()
    return f if f.parent == VIDEO_DIR.resolve() else None


def usage(disk_free=None):
    VIDEO_DIR.mkdir(parents=True, exist_ok=True)
    total = sum(f.stat().st_size for f in VIDEO_DIR.glob("*.mp4"))    # every video counts, listed or not
    free = (disk_free or (lambda: shutil.disk_usage(VIDEO_DIR).free))()
    return total, free


def prune(expected_bytes=0, disk_free=None):
    """delete the oldest APPROVED agent videos until the total (+ expected) <= 15 GB and free (- expected) >= 15 GB.
    Deletes nothing if even deleting every approved video would not meet the limits. Returns (ok, deleted names)."""
    m = _manifest()
    total, free = usage(disk_free)
    fits = lambda t, f: t + expected_bytes <= MAX_TOTAL_BYTES and f - expected_bytes >= MIN_FREE_BYTES   # noqa: E731
    if fits(total, free):
        return True, []
    approved = [(v, _video_file(v.get("file"))) for v in m["videos"] if v.get("status") == "approved" and v.get("agent")]
    approved = sorted(((v, f) for v, f in approved if f is not None and f.exists()), key=lambda vf: vf[0]["created"])
    deletable = sum(f.stat().st_size for _, f in approved)
    if not fits(total - deletable, free + deletable):
        _log(f"NOT PRUNED: limits unreachable even without the approved videos (total {total} B, free {free} B)")
        return False, []
    deleted = []
    for v, f in approved:
        if fits(total, free):
            break
        size = f.stat().st_size
        f.unlink(); m["videos"].remove(v); deleted.append(v["file"])
        total -= size; free += size
        _log(f"DELETED {v['file']} ({size} B, milestone {v['milestone']}, approved)")
    _save(m)
    return fits(total, free), deleted


def mark(milestone, status):
    """approved: only the milestone's UNREVIEWED videos (failure evidence stays); failure: all of them;
    unreviewed: all of them back to unreviewed."""
    if status not in STATUSES or not MILESTONE.match(milestone or ""):
        raise ValueError((milestone, status))
    m = _manifest(); n = 0
    for v in m["videos"]:
        if v.get("milestone") == milestone and (status != "approved" or v.get("status") == "unreviewed"):
            v["status"] = status; n += 1
    _save(m); _log(f"MARK {milestone} -> {status} ({n} videos)")
    return n


def register(path, milestone):
    m = _manifest()
    m["videos"].append(dict(file=Path(path).name, milestone=milestone, status="unreviewed", agent=True,
                            created=time.time(), bytes=Path(path).stat().st_size if Path(path).exists() else 0))
    _save(m)


def record(source, out, stop, foreground=lambda: True, max_seconds=3600.0, budget=lambda written: True, fps=FPS):
    """write an MP4 from source.grab() frames at `fps` until stop() / max_seconds / budget(bytes) fails. Each frame is
    grabbed first (the capture finds its window on the first grab) and KEPT only if foreground() is True right after.
    Returns (frames written, frames skipped)."""
    import cv2
    w = None; n = skipped = 0; t0 = time.monotonic(); next_t = t0; last_budget = t0
    try:
        while not stop() and time.monotonic() - t0 < max_seconds:
            now = time.monotonic()
            if now < next_t:
                time.sleep(min(0.005, next_t - now)); continue
            next_t += 1.0 / fps
            frame = source.grab()
            img = getattr(frame, "image", None)
            if img is None or not foreground():
                skipped += 1; continue                                  # never written: not the lab client in front
            h, wd = img.shape[:2]
            s = min(1.0, MAX_W / wd, MAX_H / h)
            if s < 1.0:
                img = cv2.resize(img, (int(wd * s) // 2 * 2, int(h * s) // 2 * 2), interpolation=cv2.INTER_AREA)
            if w is None:
                for cc in ("avc1", "mp4v"):
                    w = cv2.VideoWriter(str(out), cv2.VideoWriter_fourcc(*cc), fps, (img.shape[1], img.shape[0]))
                    if w.isOpened():
                        break
                if not w.isOpened():
                    raise RuntimeError("no MP4 encoder available")
            w.write(img); n += 1
            if now - last_budget >= 5.0:                                # keep inside the retention limits
                last_budget = now
                if not budget(Path(out).stat().st_size if Path(out).exists() else 0):
                    break
    finally:
        if w is not None:
            w.release()
    return n, skipped


def start(batch_dir, milestone, total_minutes, parent_pid):
    """start the recorder child for a lab batch; returns a handle, or a str saying why there is no video."""
    if not MILESTONE.match(milestone or ""):
        return f"invalid milestone name {milestone!r}"
    ok, _ = prune(int(EST_BYTES_PER_MIN * total_minutes))
    if not ok:
        return "retention limits (15 GB of videos / 15 GB free) cannot be met without deleting unreviewed or failure videos"
    VIDEO_DIR.mkdir(parents=True, exist_ok=True)
    out = VIDEO_DIR / f"{Path(batch_dir).name}_{milestone}.mp4"
    stopf = Path(batch_dir) / "video_stop"
    log = open(Path(batch_dir) / "video.log", "w", encoding="utf-8")
    p = subprocess.Popen([sys.executable, "-m", "tools.lab_video", "--record", str(out), "--stop-file", str(stopf),
                          "--parent-pid", str(parent_pid), "--max-seconds", str(total_minutes * 60 + 120)],
                         cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
    log.close()
    return dict(proc=p, out=out, stop=stopf, milestone=milestone)


def stop(handle, timeout=10.0):
    handle["stop"].touch()
    try:
        handle["proc"].wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        handle["proc"].kill(); handle["proc"].wait()
    if handle["out"].exists():
        register(handle["out"], handle["milestone"])
        return None
    return "no frames recorded (the lab client was never in front)"


def _record_main(a):
    os.environ.setdefault("MSBOT_LAB", "1"); os.environ.setdefault("MSBOT_TEST_800X600", "1")
    from msbot.capture import WindowSource, enable_dpi_awareness
    from msbot.config import ConfigStore
    from msbot.farm.input import authorized_foreground
    from tools.smart_patrol_session import process_alive
    enable_dpi_awareness()                                               # the same crop as the session's capture
    app = ConfigStore(ROOT / "data_lab").load_app()
    src = WindowSource(app.get("window_title") or "MapleStory")
    fg = lambda: getattr(src, "hwnd", None) is not None and authorized_foreground(src.hwnd)   # noqa: E731 - lab client only
    stopf, t = Path(a.stop_file), [0.0]

    def stopping():
        if stopf.exists():
            return True
        if time.monotonic() - t[0] >= 1.0:
            t[0] = time.monotonic()
            return not process_alive(a.parent_pid)
        return False

    def budget(written):
        total, free = usage()
        return total <= MAX_TOTAL_BYTES and free >= MIN_FREE_BYTES

    t_rec, cpu_rec = time.monotonic(), time.process_time()
    n, skipped = record(src, a.record, stopping, fg, a.max_seconds, budget)
    wall = max(1e-6, time.monotonic() - t_rec)              # the recorder's own cost (a separate process from the session)
    print(json.dumps(dict(frames=n, skipped_not_lab_client_in_front=skipped, out=a.record, seconds=round(wall, 1),
                          cpu_cores=round((time.process_time() - cpu_rec) / wall, 3))))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--status", action="store_true"); ap.add_argument("--prune", action="store_true")
    ap.add_argument("--mark", nargs=2, metavar=("MILESTONE", "STATUS"))
    ap.add_argument("--record"); ap.add_argument("--stop-file"); ap.add_argument("--parent-pid", type=int)
    ap.add_argument("--max-seconds", type=float, default=3600.0)
    a = ap.parse_args(argv)
    if a.record:
        return _record_main(a)
    if a.mark:
        print(f"{mark(*a.mark)} videos of {a.mark[0]} marked {a.mark[1]}")
    if a.prune:
        ok, deleted = prune()
        print(json.dumps(dict(ok=ok, deleted=deleted)))
    total, free = usage()
    print(json.dumps(dict(videos=len(list(VIDEO_DIR.glob('*.mp4'))), total_gb=round(total / 1024 ** 3, 2),
                          free_gb=round(free / 1024 ** 3, 1), limits="<= 15 GB videos, >= 15 GB free")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
