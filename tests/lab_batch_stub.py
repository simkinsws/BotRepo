"""TEST STUB for tools/lab_batch.py (no game, no keys): behaves like tools/smart_patrol_session.py on the command line
(--map --seconds --runs-dir --stop-file (repeatable) --parent-pid --frames --input --release-keys) and writes the same
files (summary.json also records the --release-keys it got).
STUB_MODE selects the behaviour: normal | hang (ignores time and stop) | crash (exit 1, no summary) | lost (safety
stop) | unlocalized | climb (on a rope from 0.3 s, ends only by the stop request or time) | refused (input gate
refused) | climbcap (the supervised test cap 'climb attempt limit 10') | nativefault (the safe stop after a fault in
native code: its end reason and exit code 5)."""
import argparse
import json
import os
import sys
import time
from pathlib import Path

ap = argparse.ArgumentParser()
for opt in ("--map", "--seconds", "--runs-dir", "--parent-pid", "--release-keys"):   # --release-keys: recorded only
    ap.add_argument(opt)
ap.add_argument("--stop-file", action="append", default=[])
ap.add_argument("--frames", action="store_true"); ap.add_argument("--input", action="store_true")
a = ap.parse_args()
mode = os.environ.get("STUB_MODE", "normal")
answer = sys.stdin.readline().strip()
out = Path(a.runs_dir) / ("session_" + time.strftime("%Y%m%d-%H%M%S")); out.mkdir(parents=True)
if a.frames:
    from PIL import Image
    (out / "frames").mkdir()
    for k in range(3):
        Image.new("RGB", (80, 60), (40 * k, 80, 120)).save(out / "frames" / f"frame_{k * 0.5:07.2f}.jpg")
log = (out / "session.jsonl").open("w", encoding="utf-8")
t0, end, seconds = time.monotonic(), None, float(a.seconds)
if mode == "crash":
    sys.stderr.write("stub crash: simulated failure\n"); sys.exit(1)
cal = ["UNCERTAIN", None, 50.0, None, None, "calibrating marker height"]       # the real first rows of every start
while True:
    t = round(time.monotonic() - t0, 2)
    if mode == "hang":
        time.sleep(0.05); continue
    if any(Path(p).exists() for p in a.stop_file):
        end = "stop request"; break
    if t >= seconds:
        end = f"session time limit {seconds:.0f} s"; break
    if mode == "lost" and t > 0.3:
        end = "character lost for 3.0 s"; break
    if mode == "climbcap" and t > 0.3:
        end = "climb attempt limit 10"; break
    if mode == "nativefault" and t > 0.3:                       # the session tool's safe stop after a native fault
        end = "R-B8 native fault: session stopped"; break
    if mode == "unlocalized":
        state, loc = "PAUSED", ["ROPE", None, None, 1, None, ""]
    elif t < 0.2:
        state, loc = "PAUSED", cal
    elif mode == "climb" and t > 0.3:
        state, loc = "CLIMB", ["ROPE", None, None, 2, 3.4, ""]
    else:
        state, loc = "SEARCH", ["PLATFORM", 5, 50.0, None, 3.4, ""]
    log.write(json.dumps(dict(t=t, state=state, loc=loc, reason="", level_change=None, verified=None)) + "\n"); log.flush()
    time.sleep(0.05)
log.close()
live = a.input and mode != "refused"
(out / "summary.json").write_text(json.dumps(dict(live=live, gate=None if live else ("refused by stub" if a.input else "dry run"),
                                                  map=a.map, end=end, events={"displaced": 0, "startup step": 0},
                                                  stub_stdin=answer, lab_batch_env=os.environ.get("MSBOT_LAB_BATCH"),
                                                  release_keys=a.release_keys)))
if mode == "nativefault":
    sys.exit(5)                                                 # the session tool's NATIVE_FAULT_EXIT
