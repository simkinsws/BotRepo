"""Lab batch runner - authorised private Cosmic lab ONLY. Unattended input needs the user's separate approval after a
SUPERVISED validation of this runner (C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/UNATTENDED_LAB_ASSESSMENT.md). Classic is
never a target (the session tool's gates refuse it).

  DRY (no key ever sent):  .venv-ui\\Scripts\\python.exe -m tools.lab_batch --map 100040000 --sessions 3
  INPUT: add --input.
Who may start it: the operator at an interactive CONSOLE (input: ONE typed YES for the whole batch; the runner then
records itself as a live operator-confirmed batch that its sessions verify), or anything else (an agent, a script,
NUL / piped stdin) only under a valid lab grant (tools/lab_grant.py: the user's approval, expiry, map, bounds;
`input: true` for --input), checked before the batch and before every session.
Capabilities beyond movement (--combat, --potions, --rb8-native): each needs its OWN explicit authorization - the
grant's flag for it, or the operator's YES to a question that names it - checked at the start and every second; a
movement grant never covers them. The session tool also needs the capability's *_LIVE_APPROVED constant. Every session still passes
every gate of tools/smart_patrol_session.py (lab environment + lab client in the foreground per key-down, map
registration, leases, watchdog, F12, key release on exit).

Runs the UNCHANGED session tool back to back as child processes; each session starts where the previous one ended.
  - lengths vary between --min-seconds and --max-seconds; with probability --hang-share a session is ended (the
    normal stop request: keys released) once its climb has been on the rope for 0.3 s -> the next start is on a rope
  - independent supervisor: keys released once at the start; hard kill at the session limit + KILL_GRACE_S; all bot
    keys released after EVERY session (crash and kill included); if the runner itself fails or is interrupted, the
    running session gets its normal stop request, then is killed, keys are released and the report is written.
    Sessions also see the batch STOP file and end themselves if the runner process is gone.
  - the batch STOPS on: a genuine safety stop or any unexpected end, a killed / failed child, a refused gate, two
    sessions in a row without calibration, the total time cap, a grant that is no longer valid, or a STOP file
Evidence: data_lab/lab_batches/batch_<ts>/ - sNN/session_<ts>/ (session.jsonl, summary.json, frames/), sNN/child.log,
batch.json, report.md, review GIFs (REAL frames)."""
import argparse
import io
import json
import os
import random
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAX_SESSIONS, MAX_TOTAL_MIN, MAX_SECONDS, KILL_GRACE_S = 20, 60.0, 300.0, 15.0
NORMAL_ENDS = ("session time limit", "stop request", "session ended", "climb attempt limit")   # the last: a test cap
ACTIVE = ("SEARCH", "TRAVEL", "WAIT", "CLIMB")
HANG_ROWS = 3                                    # consecutive CLIMB rows read ON the rope before a hang-start stop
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
    ap.add_argument("--video", action="store_true", help="one continuous MP4 of the game window (tools/lab_video.py)")
    ap.add_argument("--probe", choices=["jumps"], default=None,
                    help="run the session tool's bounded EXPERIMENT (tools/jump_probe.py) instead of Smart Patrol")
    ap.add_argument("--notify", action="store_true",
                    help="phone notification (tools/lab_notify.py, send only) when the batch ends on a blocker / safety stop")
    ap.add_argument("--rb8-log", action="store_true",
                    help="DIAGNOSTIC, log only: every session also logs R-B8 picture age / boxes (never used for decisions)")
    ap.add_argument("--rb8-native", action="store_true",
                    help="with --rb8-log: passed to every session. OFF by default; the session tool itself ignores it on "
                         "the real game window until the native path is approved there")
    ap.add_argument("--combat", action="store_true",
                    help="CAPABILITY: passed to every session (needs --input and --rb8-log). The batch refuses it unless "
                         "the lab grant (or the operator's confirmation) covers combat explicitly; the session tool "
                         "also needs COMBAT_LIVE_APPROVED")
    ap.add_argument("--potions", action="store_true",
                    help="CAPABILITY: passed to every session (needs --input). Refused unless the lab grant (or the "
                         "operator's confirmation) covers potions explicitly; the session tool also needs "
                         "POTIONS_LIVE_APPROVED")
    ap.add_argument("--stand-jump-grab", action="store_true",
                    help="passed to every session: rope / ladder entry by a STANDING jump + up where 'up' alone cannot "
                         "reach (J2; movement, no new capability)")
    ap.add_argument("--located-walk", action="store_true",
                    help="passed to every session: P-10 Occlusion Recovery Manager - while the character is hidden on "
                         "screen but the game's minimap marker locates it, the navigation intent (patrol, travel, climb, "
                         "jump leg) is suspended: in patrol the bot walks on along the platform; elsewhere, once the "
                         "marker is still, bounded walks one way then the other, then 'down' only if neither walk "
                         "moved (movement keys only; never up, jump, attack or potion; an interrupted leg is given up "
                         "after reacquisition). It changes how a hidden character is handled, so live use needs the "
                         "user's approval naming it; the 3 s character-loss stop is unchanged")
    ap.add_argument("--jump-attack", default=None, metavar="KINDS",
                    help="0.1.6 C3: passed to every session (needs --combat): jump attacks, comma-separated kinds "
                         "(in_place, advance, retreat). Only a pass-through: the session tool uses them only with "
                         "JUMP_ATTACK_LIVE_APPROVED and a run authorization that NAMES 'jump_attack' - none can yet "
                         "(no grant capability exists for it: the owner's decision), so every session reports them off")
    ap.add_argument("--milestone", default="unassigned", help="the milestone the batch's video belongs to ([A-Za-z0-9_.-])",
                    type=lambda s: s if re.fullmatch(r"[\w.-]{1,64}", s) else ap.error(f"invalid milestone {s!r}"))
    a = ap.parse_args(argv)
    if a.rb8_native and not a.rb8_log:
        ap.error("--rb8-native needs --rb8-log")
    if a.combat and not (a.input and a.rb8_log):
        ap.error("--combat needs --input and --rb8-log")
    if a.potions and not a.input:
        ap.error("--potions needs --input")
    if a.jump_attack is not None:                 # 0.1.6 C3: checked here as the session tool checks it
        from msbot.smart_patrol import jump_attack as JA
        kinds, bad = JA.parse_kinds(a.jump_attack)
        if bad or not kinds:
            ap.error(f"--jump-attack: {bad or 'no kind given'}")
        if not a.combat:
            ap.error("--jump-attack needs --combat")
        a.jump_attack = ",".join(kinds)
    a.capabilities = [c for c, on in (("combat", a.combat), ("potions", a.potions), ("native", a.rb8_native)) if on]
    if a.probe:                                   # an experiment: ONE session, no hang share (review: grant scope)
        a.sessions, a.hang_share = 1, 0.0
    a.sessions = max(1, min(a.sessions, MAX_SESSIONS)); a.total_minutes = min(a.total_minutes, MAX_TOTAL_MIN)
    a.max_seconds = min(a.max_seconds, MAX_SECONDS); a.min_seconds = min(a.min_seconds, a.max_seconds)
    a.hang_share = max(0.0, min(1.0, a.hang_share))
    return a


def base_keys():
    """the session executor's keys (walk, rope, jump, its attack key) and the arrows: in EVERY release list."""
    from msbot.smart_patrol.executor import ExecConfig
    c = ExecConfig()
    return {getattr(c, f) for f in vars(c) if f.startswith("key_")} | {"left", "right", "up", "down"}


def bot_keys(resolved=None, errors=None):
    """every key a lab session can press, from the configurations themselves (no second list to drift): the session
    executor's keys and every attack, turn and potion key set in the lab's farm settings
    (msbot.smart_patrol.session_keys.release_keys_lab). The session's key-release guard uses the same list. Key-ups are
    harmless, so a superset is the safe side; unreadable settings never shrink it below the executor's keys.
    resolved (0.1.6 C2, pre-flip item 1): a batch's list, resolved ONCE at the batch's start (main) - returned with the
    executor's keys and never re-read, so the supervisor and every session's guard release one unchanged list.
    errors: a list that gets the reason when the lab's list cannot be read and only the executor's keys are returned."""
    from msbot.smart_patrol.executor import ExecConfig
    base = base_keys()
    if resolved is not None:
        return sorted(base | set(resolved))
    try:
        from msbot.smart_patrol.session_keys import release_keys_lab
        return sorted(base | set(release_keys_lab(ROOT / "data_lab", ExecConfig())))
    except Exception as e:                                           # never fewer keys than before
        if errors is not None:
            errors.append(f"{type(e).__name__}: {e}")
        return sorted(base)


def release_keys(keys=None):
    """independent of the (possibly dead) session process: key-UP for every bot key (key-ups are never gated).
    keys: a batch's list resolved at its start (None: resolved now, as before - lab_warp)."""
    from msbot.farm.input import Win32Keyboard
    kb = Win32Keyboard()
    for k in (bot_keys() if keys is None else keys):
        try:
            kb.up(k)
        except Exception:                                            # keep releasing the others
            pass


def spawn(cmd, yes, log=None):
    env = dict(os.environ, MSBOT_LAB_BATCH="1")
    out = open(log, "w", encoding="utf-8") if log else subprocess.DEVNULL   # child output kept for crash analysis
    try:
        p = subprocess.Popen(cmd, cwd=ROOT, stdin=subprocess.PIPE, stdout=out, stderr=subprocess.STDOUT, text=True,
                             env=env)
    finally:
        if log:
            out.close()
    try:
        p.stdin.write("YES\n" if yes else "\n"); p.stdin.close()     # the batch's ONE approval, passed on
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
    for line in (d / "session.jsonl").read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            r = json.loads(line)
        except ValueError:                                           # a line being written / cut by a kill
            continue
        if isinstance(r, dict) and "t" in r:
            out.append(r)
    return out


class RopeWatch:
    """incremental reader of the child's log (no full re-parse every poll): True once HANG_ROWS consecutive CLIMB rows
    read ON the rope after after_s - a climb in progress, not a jump-grab in the air or the approach."""

    def __init__(self, sdir, after_s):
        self.sdir, self.after_s, self.pos, self.run, self.buf = sdir, after_s, 0, 0, ""

    def __call__(self):
        d = session_dir(self.sdir)
        if d is None or not (d / "session.jsonl").exists():
            return False
        with open(d / "session.jsonl", encoding="utf-8", errors="replace") as f:
            f.seek(self.pos); self.buf += f.read(); self.pos = f.tell()
        *lines, self.buf = self.buf.split("\n")
        for line in lines:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            on = r.get("state") == "CLIMB" and (r.get("loc") or [None])[0] == "ROPE" and r.get("t", 0) >= self.after_s
            self.run = self.run + 1 if on else 0
            if self.run >= HANG_ROWS:
                return True
        return False


def start_kind(rs):
    """classified from the session's own first decisions. Rows that only say 'calibrating marker height' (the usual
    first rows of every start until the height is known) are skipped (review 2026-12-01)."""
    pre = []
    for r in rs:                                                     # only the decisions BEFORE the first active one
        if r.get("state") in ACTIVE:
            break
        pre.append(r)
    if any("downward response observed" in (r.get("reason") or "") for r in pre):
        return "on a rope (descent attempt answered)"
    if any("descent attempt" in (r.get("reason") or "") for r in pre):
        return "at a rope (descent attempt, no response)"
    first = next((r for r in pre if r.get("loc") and not (r["loc"][0] == "UNCERTAIN" and "calibrating" in str(r["loc"][5:6])))
                 , None)
    if first is None:
        return "open ground" if any(r.get("state") in ACTIVE for r in rs) else "not localized"
    return {"PLATFORM": "open ground", "ROPE": "at a rope", "UNCERTAIN": "edge / between surfaces"}.get(first["loc"][0],
                                                                                                    str(first["loc"][0]).lower())


def summarize(k, sdir, killed, rc, length, hang_requested):
    d = session_dir(sdir); rs = rows(d)
    try:
        sm = json.loads((d / "summary.json").read_text()) if d is not None and (d / "summary.json").exists() else None
    except ValueError:                                               # cut by a kill
        sm = None
    active = next((r["t"] for r in rs if r.get("state") in ACTIVE), None)
    climbs = [r for r in rs if r.get("level_change")]
    return dict(session=k, folder=str(d) if d else None, planned_s=round(length, 1), killed=killed, returncode=rc,
                end=(sm or {}).get("end"), live=(sm or {}).get("live"), gate=(sm or {}).get("gate"),
                start=start_kind(rs), active_after_s=active,
                climbs_verified=sum(1 for r in climbs if r.get("verified")),
                climbs_unverified=sum(1 for r in climbs if not r.get("verified")),
                events=(sm or {}).get("events"), hang_requested=hang_requested,
                features={k: v for k, v in ((sm or {}).get("features") or {}).items()
                          if k in ("combat", "potions", "native", "notes")} or None,
                frames=len(list((d / "frames").glob("*.jpg"))) if d is not None and (d / "frames").exists() else 0)


def stop_reason(res, input_mode, unlocalized_in_a_row):
    if res["killed"]:
        return f"session {res['session']}: killed at the hard limit (child did not end)"
    if res["end"] is None:
        return f"session {res['session']}: no summary (child failed, return code {res['returncode']})"
    if input_mode and not res["live"]:
        return f"session {res['session']}: input gate refused ({res['gate']})"
    if str(res["end"]).startswith("lab authorization ended"):         # revoked / expired, noticed by the session
        return f"lab authorization ended during session {res['session']} (reported by the session)"
    if str(res["end"]).startswith("recovery exhausted"):              # Step 1 (2026-12-03): the batch still stops,
        return f"session {res['session']}: functional stop: {res['end']}"   # but it is never called a safety stop
    if not str(res["end"]).startswith(NORMAL_ENDS):
        return f"session {res['session']}: safety / unexpected stop: {res['end']}"
    if res["returncode"] not in (0, None):
        return f"session {res['session']}: return code {res['returncode']}"
    if unlocalized_in_a_row >= 2:
        return "two sessions in a row without calibration"
    return None


def make_gif(d, out, label):
    """phone-sized REAL review GIF (<= GIF_MAX_BYTES). ONE palette for all frames (taken from 5 frames across the
    session, the label colours exact, no dithering), so an unchanged background stays identical between frames and
    the GIF stores only the changes. Still too large (e.g. a scrolling view): keep every k-th frame, each shown k
    times longer, with k growing until it fits (one 400x300 frame always does)."""
    from PIL import Image, ImageDraw
    fr = sorted((d / "frames").glob("*.jpg")) if d is not None and (d / "frames").exists() else []
    ims = []
    for p in fr[:: max(1, len(fr) // 120)]:
        try:
            im = Image.open(p).convert("RGB")                        # a frame cut by a kill is skipped
        except Exception:
            continue
        im.thumbnail((400, 300))
        dr = ImageDraw.Draw(im); dr.rectangle([0, 0, im.width, 14], fill=LABEL_BG)
        dr.text((3, 2), f"REAL (lab batch) {label} t={p.stem.split('_')[-1]}s", fill=LABEL_FG)
        ims.append(im)
    if not ims:
        return None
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
    caps = getattr(a, "capabilities", [])
    keys, source = getattr(a, "release_keys", None), getattr(a, "release_list_source", None)
    (bdir / "batch.json").write_text(json.dumps(dict(map=a.map, input=a.input, capabilities=caps,
                                                     release_keys=keys, release_list_source=source, sessions=results,
                                                     stopped=why), indent=1, default=str))
    lines = [f"# Lab batch {bdir.name} - map {a.map}, {'INPUT' if a.input else 'DRY'}"
             + (f", capabilities requested: {', '.join(caps)}" if caps else ""), "",
             f"Batch end: {why or 'all sessions done'}", ""]
    if keys is not None:
        lines += [f"Key-release list ({source}): {', '.join(keys)}", ""]
    lines += [
             "| # | start | active after s | climbs verified / unverified | falls recovered | start-up steps | end |",
             "|---|---|---|---|---|---|---|"]
    for r in results:
        ev = r["events"] or {}
        lines.append(f"| {r['session']} | {r['start']} | {r['active_after_s']} | {r['climbs_verified']} / "
                     f"{r['climbs_unverified']} | {ev.get('displaced', 0)} | {ev.get('startup step', 0)} | {r['end']} |")
    (bdir / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv=None, spawn_fn=spawn, release_fn=release_keys, confirm=None, child=None, kill_grace=KILL_GRACE_S,
         poll_s=0.2, notify_push=None):
    a = parse(argv)
    # 0.1.6 C2, pre-flip item 1: the release list is resolved ONCE, here, before anything else. The supervisor's every
    # release AND every session's key-release guard use it unchanged (--release-keys); a session never re-reads it, so
    # a key the files name only later (a combat skill, an MP potion) is not in its guard list -> that feature is off
    errs = []
    a.release_keys = bot_keys(errors=errs)
    a.release_list_source = (f"fallback: base keys only ({errs[0]})" if errs   # review MINOR-2: never silent
                             else "lab configuration (resolved at the batch start)")
    if release_fn is release_keys:
        release_fn = lambda: release_keys(a.release_keys)              # noqa: E731
    rng = random.Random(a.seed)
    plan = [rng.uniform(a.min_seconds, a.max_seconds) for _ in range(a.sessions)]
    from tools import lab_grant as LG
    from tools import lab_notify as LN
    from tools import lab_video as LV
    from tools.lab_grant import check
    # anything but the operator's interactive CONSOLE (not isatty: True for NUL) is an agent / script: needs the grant.
    # No parameter overrides this (re-review N2); tests patch tools.lab_grant.operator_console.
    agent = os.environ.get("CLAUDECODE") == "1" or not LG.operator_console()
    if agent:
        g = check(a.map, a.sessions, a.max_seconds, a.total_minutes, a.input)
        for cap in a.capabilities:                                     # each beyond movement: explicitly, or refused
            g = g or LG.check_capability(a.map, cap)
        if g:
            print(f"refused: {g}"); return 4
        confirm = lambda: "YES"                                       # noqa: E731 - the grant is the user's approval
    if a.input:
        what = "movement only" if not a.capabilities else "movement + " + ", ".join(c.upper() for c in a.capabilities)
        ask = confirm or (lambda: input(
            f"\nLAB BATCH: SEND KEYS in {a.sessions} sessions of {a.min_seconds:.0f}-{a.max_seconds:.0f} s on map "
            f"{a.map} (product mode, {what}; total <= {a.total_minutes:.0f} min; STOP file or F12 to stop)? "
            f"Type YES: ").strip())
        if ask() != "YES":
            print("not confirmed: no session started"); return 3
    # (a DRY operator batch writes no operator record: its sessions cannot prove a capability and ignore --rb8-native
    #  on the real game window; --combat / --potions need --input anyway)
    bdir = (Path(a.out) if a.out else ROOT / "data_lab" / "lab_batches") / ("batch_" + time.strftime("%Y%m%d-%H%M%S"))
    bdir.mkdir(parents=True)
    child = child or [sys.executable, "-m", "tools.smart_patrol_session"]
    results, why, unloc, t0 = [], None, 0, time.monotonic()
    print(f"batch -> {bdir}")
    if a.input:
        release_fn()                                                   # nothing left held from an earlier crash
    operator = a.input and not agent

    def authorization():
        """None while this batch may go on: the grant (agent batch) / its own operator record (operator batch).
        Checked before every session AND every second during it: a revocation stops the RUNNING session."""
        if agent:                                                      # validity (its sessions are counted on start)
            why = check(a.map, 1, a.max_seconds, a.total_minutes, a.input, count_usage=False)
            for cap in a.capabilities:                                 # a grant replaced without it stops the session
                why = why or LG.check_capability(a.map, cap)
            return why
        if operator and not LG.operator_batch_is(os.getpid()):
            return "operator batch record revoked"
        return None

    p, stopf, video, revoked = None, None, None, None
    try:
        if operator:                                                   # its sessions verify THIS live runner
            LG.write_operator_batch(a.map, a.max_seconds, a.total_minutes, os.getpid(), a.capabilities)
        if a.video:                                                    # one continuous MP4 for the whole batch
            try:
                video = LV.start(bdir, a.milestone, a.total_minutes, os.getpid())
            except Exception as e:                                     # a video never costs the batch
                video = f"video start failed: {e!r}"
            if isinstance(video, str):
                print(f"no video: {video}"); video = None
        for k, length in enumerate(plan, 1):
            if (bdir / "STOP").exists():
                why = "operator STOP file"; break
            if (time.monotonic() - t0) + length + kill_grace > a.total_minutes * 60:
                why = "total time cap"; break
            g = authorization()                                        # revoked or expired between sessions
            if g:
                why = f"lab authorization no longer valid ({g})"; break
            if agent:                                                  # spend one of the grant's sessions (all batches)
                g = LG.consume_session(a.map, a.max_seconds, a.input)
                if g:
                    why = f"lab grant: {g}"; break
            sdir = bdir / f"s{k:02d}"; sdir.mkdir()
            stopf = sdir / "stop_request"
            cmd = child + ["--map", a.map, "--seconds", f"{length:.1f}", "--runs-dir", str(sdir), "--stop-file", str(stopf),
                           "--stop-file", str(bdir / "STOP"), "--parent-pid", str(os.getpid()),
                           "--release-keys", ",".join(a.release_keys)]                  # the batch's ONE list
            cmd += ([] if a.no_frames else ["--frames"]) + (["--input"] if a.input else [])
            cmd += ["--probe", a.probe] if a.probe else []
            cmd += ["--rb8-log"] if a.rb8_log else []
            cmd += ["--rb8-native"] if a.rb8_native else []
            cmd += ["--combat"] if a.combat else []
            cmd += ["--potions"] if a.potions else []
            cmd += ["--stand-jump-grab"] if a.stand_jump_grab else []
            cmd += ["--located-walk"] if a.located_walk else []
            cmd += ["--jump-attack", a.jump_attack] if a.jump_attack else []                # 0.1.6 C3: pass-through
            lo = min(3.0, length / 3)
            hang = rng.random() < a.hang_share
            watch = RopeWatch(sdir, rng.uniform(lo, max(lo, length / 2))) if hang else None
            p = spawn_fn(cmd, a.input, sdir / "child.log") if spawn_fn is spawn else spawn_fn(cmd, a.input)
            deadline, killed, next_auth = time.monotonic() + length + kill_grace, False, time.monotonic() + 1.0
            while p.poll() is None:
                if time.monotonic() > deadline:
                    p.kill(); killed = True; break
                if not revoked and time.monotonic() >= next_auth:      # revocation stops the RUNNING session
                    next_auth = time.monotonic() + 1.0
                    revoked = authorization()
                if not stopf.exists() and ((bdir / "STOP").exists() or revoked or (watch is not None and watch())):
                    stopf.touch()                                      # the session's NORMAL end (keys released)
                time.sleep(poll_s)
            rc = p.wait(); p = None
            if a.input:
                release_fn()                                           # independent of the child: crash / kill too
            res = summarize(k, sdir, killed, rc, length, hang and stopf.exists() and not revoked)
            results.append(res)
            unloc = unloc + 1 if res["active_after_s"] is None else 0
            print(json.dumps({x: res[x] for x in ("session", "start", "active_after_s", "end")}, default=str))
            why = (f"lab authorization ended during session {k} ({revoked})" if revoked
                   else stop_reason(res, a.input, unloc))
            if why:
                break
    except BaseException as e:                                         # the runner itself failed / was interrupted
        why = f"runner stopped: {e!r}"
        raise
    finally:
        if p is not None:                                              # never leave a session running behind
            if p.poll() is None and stopf is not None:
                stopf.touch()                                          # first its normal end (keys released) ...
                try:
                    p.wait(timeout=3.0)
                except subprocess.TimeoutExpired:
                    pass
            if p.poll() is None:
                p.kill(); p.wait()                                     # ... then the hard kill
            if a.input:
                try:
                    release_fn()
                except Exception as e:                                 # never costs the report
                    why = f"{why}; key release failed: {e!r}"
        if operator:
            LG.clear_operator_batch(os.getpid())
        if video is not None:
            try:
                why_v = LV.stop(video)                                 # registered as 'unreviewed' (never pruned)
                if why_v:
                    print(f"video: {why_v}")
            except Exception as e:                                     # a video never costs the report
                print(f"video stop failed: {e!r}")
        report(bdir, a, results, why)                                  # evidence before anything that can fail
    for r in results:
        d = Path(r["folder"]) if r["folder"] else None
        try:
            g = make_gif(d, bdir / f"s{r['session']:02d}_REAL.gif", f"s{r['session']:02d} {r['start']}")
        except Exception as e:                                         # a GIF never costs the report
            g = None; r["gif_error"] = repr(e)
        r["gif"] = str(g) if g else None
    report(bdir, a, results, why)
    print(f"batch end: {why or 'all sessions done'} -> {bdir / 'report.md'}")
    msg = LN.batch_message(why) if a.notify else None                 # phone: a blocker / safety stop (send only)
    if msg:
        print("phone notification: " + LN.notify("blocker", msg, push=notify_push)[1])
    return 0 if why is None else 1


if __name__ == "__main__":
    sys.exit(main())
