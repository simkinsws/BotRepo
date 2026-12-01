"""Lab batch runner - authorised private Cosmic lab ONLY. Unattended input needs the user's separate approval after a
SUPERVISED validation of this runner (C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/UNATTENDED_LAB_ASSESSMENT.md). Classic is
never a target (the session tool's gates refuse it).

  DRY (default, no key ever sent):  .venv-ui\\Scripts\\python.exe -m tools.lab_batch --map 100040000 --sessions 3
  INPUT: add --input. From the operator's terminal: ONE typed YES for the whole batch. From a Claude Code agent
         (CLAUDECODE=1): only under a valid lab grant (tools/lab_grant.py: the user's approval, expiry, map, bounds),
         re-checked by every session. Every session still passes every gate of tools/smart_patrol_session.py (lab
         environment + lab client in the foreground, map registration, leases, watchdog, F12, ...).

Runs the UNCHANGED session tool back to back as child processes; each session starts where the previous one ended.
  - lengths vary between --min-seconds and --max-seconds; with probability --hang-share a session is ended (the
    normal stop request: keys released) right after its first climb is on the rope -> the next start is on a rope
  - independent supervisor: hard kill at the session limit + KILL_GRACE_S; after EVERY session (crash and kill
    included) all bot keys are released again (input mode)
  - the batch STOPS on: a genuine safety stop or any unexpected end, a killed / failed child, a refused gate, two
    sessions in a row without localization, the total time cap, or a file named STOP in the batch folder
Evidence: data_lab/lab_batches/batch_<ts>/ - s01.../session_<ts>/ (session.jsonl, summary.json, frames/),
batch.json, report.md, review GIFs (REAL frames, --frames)."""
import argparse
import io
import json
import os
import random
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAX_SESSIONS, MAX_TOTAL_MIN, MAX_SECONDS, KILL_GRACE_S = 20, 60.0, 300.0, 15.0
NORMAL_ENDS = ("session time limit", "stop request", "session ended")
ACTIVE = ("SEARCH", "TRAVEL", "WAIT", "CLIMB")
BOT_KEYS = ("left", "right", "up", "down", "alt", "ctrl")
GIF_MAX_BYTES, GIF_COLOURS, GIF_FRAME_MS = 1_400_000, 128, 250      # review GIFs: phone-friendly (<= 1.5 MB)
LABEL_BG, LABEL_FG = (0, 0, 0), (255, 160, 60)


def parse(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--map", required=True)
    ap.add_argument("--sessions", type=int, default=5)
    ap.add_argument("--min-seconds", type=float, default=20.0)
    ap.add_argument("--max-seconds", type=float, default=90.0)
    ap.add_argument("--total-minutes", type=float, default=30.0)
    ap.add_argument("--hang-share", type=float, default=0.3)
    ap.add_argument("--no-frames", action="store_true")
    ap.add_argument("--input", action="store_true")
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--out", default=None, help="batch parent folder (default data_lab/lab_batches)")
    a = ap.parse_args(argv)
    a.sessions = max(1, min(a.sessions, MAX_SESSIONS)); a.total_minutes = min(a.total_minutes, MAX_TOTAL_MIN)
    a.max_seconds = min(a.max_seconds, MAX_SECONDS); a.min_seconds = min(a.min_seconds, a.max_seconds)
    a.hang_share = max(0.0, min(1.0, a.hang_share))
    return a


def release_keys():
    """independent of the (possibly dead) session process: key-UP for every bot key (key-ups are never gated)."""
    from msbot.farm.input import Win32Keyboard
    kb = Win32Keyboard()
    for k in BOT_KEYS:
        try:
            kb.up(k)
        except Exception:                                            # keep releasing the others
            pass


def spawn(cmd, yes):
    env = dict(os.environ, MSBOT_LAB_BATCH="1")                      # the session tool re-checks the grant itself
    p = subprocess.Popen(cmd, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT,
                         text=True, env=env)
    try:
        p.stdin.write("YES\n" if yes else "\n"); p.stdin.close()     # the batch's ONE typed YES, passed on
    except OSError:
        pass
    return p


def session_dir(sdir):
    s = sorted(sdir.glob("session_*"))
    return s[-1] if s else None


def rows(d):
    if d is None or not (d / "session.jsonl").exists():
        return []
    out = []
    for line in (d / "session.jsonl").read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
        except ValueError:                                           # a line being written
            continue
        if "t" in r:
            out.append(r)
    return out


def on_rope_climbing(d, after_s):
    """the child's log shows a climb in progress ON the rope (not the approach) after after_s."""
    return any(r.get("state") == "CLIMB" and (r.get("loc") or [None])[0] == "ROPE" and r["t"] >= after_s for r in rows(d))


def start_kind(rs):
    """classified from the session's own first decisions (the existing localizer / start-up rules)."""
    pre = [r for r in rs if r.get("state") not in ACTIVE]
    first = next((r for r in rs if r.get("loc")), None)
    if any("downward response observed" in (r.get("reason") or "") for r in pre):
        return "on a rope (descent attempt answered)"
    if first is None:
        return "not localized"
    kind = first["loc"][0]
    return {"PLATFORM": "open ground", "ROPE": "at a rope", "UNCERTAIN": "edge / between surfaces"}.get(kind, kind.lower())


def summarize(k, sdir, killed, rc, length, hang_requested):
    d = session_dir(sdir); rs = rows(d)
    sm = json.loads((d / "summary.json").read_text()) if d is not None and (d / "summary.json").exists() else None
    active = next((r["t"] for r in rs if r.get("state") in ACTIVE), None)
    climbs = [r for r in rs if r.get("level_change")]
    return dict(session=k, folder=str(d) if d else None, planned_s=round(length, 1), killed=killed, returncode=rc,
                end=(sm or {}).get("end"), live=(sm or {}).get("live"), gate=(sm or {}).get("gate"),
                start=start_kind(rs), active_after_s=active,
                climbs_verified=sum(1 for r in climbs if r.get("verified")),
                climbs_unverified=sum(1 for r in climbs if not r.get("verified")),
                events=(sm or {}).get("events"), hang_requested=hang_requested,
                frames=len(list((d / "frames").glob("*.jpg"))) if d is not None and (d / "frames").exists() else 0)


def stop_reason(res, input_mode, unlocalized_in_a_row):
    if res["killed"]:
        return f"session {res['session']}: killed at the hard limit (child did not end)"
    if res["end"] is None:
        return f"session {res['session']}: no summary (child failed, return code {res['returncode']})"
    if input_mode and not res["live"]:
        return f"session {res['session']}: input gate refused ({res['gate']})"
    if not str(res["end"]).startswith(NORMAL_ENDS):
        return f"session {res['session']}: safety / unexpected stop: {res['end']}"
    if res["returncode"] not in (0, None):
        return f"session {res['session']}: return code {res['returncode']}"
    if unlocalized_in_a_row >= 2:
        return "two sessions in a row without localization"
    return None


def make_gif(d, out, label):
    """phone-sized REAL review GIF (<= GIF_MAX_BYTES). ONE palette for all frames (taken from 5 frames across the
    session, the label colours exact, no dithering), so an unchanged background stays identical between frames and
    the GIF stores only the changes. Still too large (e.g. a scrolling view): keep every k-th frame, each shown k
    times longer, with k growing until it fits (one 400x300 frame always does)."""
    from PIL import Image, ImageDraw
    fr = sorted((d / "frames").glob("*.jpg")) if d is not None and (d / "frames").exists() else []
    if not fr:
        return None
    ims = []
    for p in fr[:: max(1, len(fr) // 120)]:
        im = Image.open(p).convert("RGB"); im.thumbnail((400, 300))
        dr = ImageDraw.Draw(im); dr.rectangle([0, 0, im.width, 14], fill=LABEL_BG)
        dr.text((3, 2), f"REAL (lab batch) {label} t={p.stem.split('_')[-1]}s", fill=LABEL_FG)
        ims.append(im)
    sample = [ims[i * (len(ims) - 1) // 4] for i in range(5)]
    strip, x = Image.new("RGB", (sum(im.width for im in sample), max(im.height for im in sample))), 0
    for im in sample:
        strip.paste(im, (x, 0)); x += im.width
    pal = strip.quantize(GIF_COLOURS - 2, dither=Image.Dither.NONE)
    pal.putpalette(pal.getpalette()[: 3 * (GIF_COLOURS - 2)] + [*LABEL_BG, *LABEL_FG])
    ims = [im.quantize(palette=pal, dither=Image.Dither.NONE) for im in ims]
    k = 1
    while True:
        buf, sel = io.BytesIO(), ims[::k]
        sel[0].save(buf, format="GIF", save_all=True, append_images=sel[1:], duration=GIF_FRAME_MS * k, loop=0,
                    optimize=True)
        if buf.tell() <= GIF_MAX_BYTES or len(sel) == 1:
            break
        k = max(k + 1, -(-k * buf.tell() // GIF_MAX_BYTES))
    Path(out).write_bytes(buf.getvalue())
    return out


def report(bdir, a, results, why):
    (bdir / "batch.json").write_text(json.dumps(dict(map=a.map, input=a.input, sessions=results, stopped=why),
                                                indent=1, default=str))
    lines = [f"# Lab batch {bdir.name} - map {a.map}, {'INPUT' if a.input else 'DRY'}", "",
             f"Batch end: {why or 'all sessions done'}", "",
             "| # | start | active after s | climbs verified / unverified | falls recovered | start-up steps | end |",
             "|---|---|---|---|---|---|---|"]
    for r in results:
        ev = r["events"] or {}
        lines.append(f"| {r['session']} | {r['start']} | {r['active_after_s']} | {r['climbs_verified']} / "
                     f"{r['climbs_unverified']} | {ev.get('displaced', 0)} | {ev.get('startup step', 0)} | {r['end']} |")
    (bdir / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv=None, spawn_fn=spawn, release_fn=release_keys, confirm=None, child=None, kill_grace=KILL_GRACE_S,
         poll_s=0.2):
    a = parse(argv)
    rng = random.Random(a.seed)
    plan = [rng.uniform(a.min_seconds, a.max_seconds) for _ in range(a.sessions)]
    agent = os.environ.get("CLAUDECODE") == "1"
    if a.input and agent:                       # started by a Claude Code agent: only under the USER's lab grant
        from tools.lab_grant import check
        why = check(a.map, a.sessions, a.max_seconds, a.total_minutes)
        if why:
            print(f"input refused: {why}"); return 4
        confirm = lambda: "YES"                 # noqa: E731 - the grant is the user's approval (quoted in it)
    if a.input:
        ask = confirm or (lambda: input(
            f"\nLAB BATCH: SEND KEYS in {a.sessions} sessions of {a.min_seconds:.0f}-{a.max_seconds:.0f} s on map "
            f"{a.map} (product mode, movement only; total <= {a.total_minutes:.0f} min; STOP file or F12 to stop)? "
            f"Type YES: ").strip())
        if ask() != "YES":
            print("not confirmed: no session started"); return 3
    bdir = (Path(a.out) if a.out else ROOT / "data_lab" / "lab_batches") / ("batch_" + time.strftime("%Y%m%d-%H%M%S"))
    bdir.mkdir(parents=True)
    child = child or [sys.executable, "-m", "tools.smart_patrol_session"]
    results, why, unloc, t0 = [], None, 0, time.monotonic()
    print(f"batch -> {bdir}")
    for k, length in enumerate(plan, 1):
        if (bdir / "STOP").exists():
            why = "operator STOP file"; break
        if (time.monotonic() - t0) + length + kill_grace > a.total_minutes * 60:
            why = "total time cap"; break
        sdir = bdir / f"s{k:02d}"; sdir.mkdir()
        stopf = sdir / "stop_request"
        cmd = child + ["--map", a.map, "--seconds", f"{length:.1f}", "--runs-dir", str(sdir), "--stop-file", str(stopf)]
        cmd += ([] if a.no_frames else ["--frames"]) + (["--input"] if a.input else [])
        lo = min(3.0, length / 3)
        hang = rng.random() < a.hang_share; hang_after = rng.uniform(lo, max(lo, length / 2))
        p = spawn_fn(cmd, a.input)
        deadline, killed = time.monotonic() + length + kill_grace, False
        while p.poll() is None:
            if time.monotonic() > deadline:
                p.kill(); killed = True; break
            if not stopf.exists() and ((bdir / "STOP").exists() or (hang and on_rope_climbing(session_dir(sdir), hang_after))):
                stopf.touch()                                          # the session's NORMAL end (keys released)
            time.sleep(poll_s)
        rc = p.wait()
        if a.input:
            release_fn()                                               # independent of the child: crash / kill too
        res = summarize(k, sdir, killed, rc, length, hang and stopf.exists())
        results.append(res)
        unloc = unloc + 1 if res["active_after_s"] is None else 0
        print(json.dumps({x: res[x] for x in ("session", "start", "active_after_s", "end")}, default=str))
        why = stop_reason(res, a.input, unloc)
        if why:
            break
    for r in results:
        d = Path(r["folder"]) if r["folder"] else None
        g = make_gif(d, bdir / f"s{r['session']:02d}_REAL.gif", f"s{r['session']:02d} {r['start']}")
        r["gif"] = str(g) if g else None
    report(bdir, a, results, why)
    print(f"batch end: {why or 'all sessions done'} -> {bdir / 'report.md'}")
    return 0 if why is None else 1


if __name__ == "__main__":
    sys.exit(main())
