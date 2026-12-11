"""Smart Patrol V1 - SUPERVISED stage-2 session (authorised private Cosmic lab ONLY). Run with the bot app CLOSED.

  DRY (default, no key ever sent):  .venv-ui\\Scripts\\python.exe -m tools.smart_patrol_session --seconds 120
  INPUT (operator present, F12 ready): add --input  (asks for a typed confirmation; every gate must pass)
  options: --map 104030001 (catalog id, default Mushroom Garden)  --jump-grab (rope entry by jump + up)
           --estop-test (input: walk only, waits for F12 and measures the key release)  --seconds <= 300
           --validate (strict validation: an optional technical test mode that latches on unverified transitions)
           --stop-file <path> (repeatable: the session ends normally - keys released - once one exists; lab batch)
           --parent-pid <pid> (lab batch: end normally if the runner is gone)
Input from anything but the operator's interactive terminal: only as a lab batch session (tools/lab_batch.py; an
agent-started batch also needs the user's lab grant, re-checked here).
           --runs-dir <dir> (where session_<ts>/ is written)  --frames (a half-size JPEG every 0.5 s, for review GIFs)
PRODUCT (recovery) mode is the default (D70): ordinary gameplay failures re-plan instead of ending the session; every
accepted climb is logged as verified / unverified ('verified' field) and an unverified one never counts as a success.
The genuine safety guards are the same in both modes.
Movement-only by default (monsters ignored, attack key never used). CAPABILITIES beyond movement - --combat (R-B8 as
the monster source, attacks through the farm loop's gate; needs --rb8-log), --potions (the map's potion settings),
--rb8-native - are used on the real game window only with BOTH approvals: their *_LIVE_APPROVED constant (a reviewed
commit; approved by the user 2026-12-03 for the private Cosmic lab) AND the explicit authorization of that capability
for the run (the lab grant's own flag, or the operator's YES to a question naming it); combat and potions also need
game input. A movement permission never authorizes them. With a constant False they work on injected frames only.
0.1.6 C3: --jump-attack <kinds> (jump attacks in the combat gate) follows the C2 rule of the combat skill / MP potions:
on the real game window only with JUMP_ATTACK_LIVE_APPROVED (False) AND a lab batch run authorization that NAMES
'jump_attack' (c2_authorized; none can yet), re-checked every second; otherwise off with a note.
Every session writes a per-component profile into summary.json ('profile': latency, CPU, calls per second, RAM;
recording separated) - measurement only, never used for a decision.

Gates for --input (all must pass, fail closed): S1 Cosmic lab environment + the Cosmic client window (existing
input_blocked_reason); the frozen geometry of --map registers on the live minimap (registration_gate: 5 of the 6
frames after the minimap rectangle is locked score >= 0.80; every sampled frame is logged in summary.json); typed
"YES". Keys go only through the existing InputEngine (foreground check per key-down, S1 gate in Win32Keyboard, 0.5 s
leases + watchdog, latched F12 emergency stop, release_all on exit). Log: data_lab/smart_patrol_runs/session_<ts>/."""
import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from msbot.smart_patrol import assembly  # noqa: E402  (the ONE session assembly, shared with the app: F-13 D4)
from msbot.smart_patrol import skill as SKILL  # noqa: E402  (0.1.6 C2: the two live constants, read at call time)
from msbot.smart_patrol import jump_attack as JA  # noqa: E402  (0.1.6 C3: its live constant, read at call time)
from msbot.smart_patrol.assembly import RecordingKeyboard  # noqa: E402,F401  (DRY keyboard; module-level for the tests)
# F-13 completion A1: the start gate, the R-B8 log statistics and the effective key configuration live in the shared
# assembly (the app's run uses them too); re-exported here as the SAME objects - behaviour unchanged.
from msbot.smart_patrol.assembly import (  # noqa: E402,F401
    GATE_FRAMES, GATE_LOCK_WAIT_S, GATE_MAX_FRAMES, GATE_NEED, effective_config, rb8_stats, registration_gate)

MAX_SECONDS = 300.0
NATIVE_LIVE_APPROVED = True        # --rb8-native on the REAL game window: APPROVED by the user 2026-12-03 for the
                                   # authorized private Cosmic lab - used live ONLY under a lab grant (or an operator's
                                   # YES) that names the native capability. False: injected frames only
NATIVE_FAULT_EXIT = 5              # exit code after an unrecoverable native fault: the session was stopped, keys released
COMBAT_LIVE_APPROVED = True        # --combat / --potions on the REAL game window: APPROVED by the user 2026-12-03 (D58
POTIONS_LIVE_APPROVED = True       # decided for the lab; HP potions) - used live ONLY under a lab grant (or an operator's
                                   # YES) that names that capability, with game input granted. False: injected frames only
# 0.1.6 C2: SKILL_ATTACK_LIVE_APPROVED (the combat skill in the gated attack) and MP_POTION_LIVE_APPROVED (Keyboard
# Mapping MP potions) are False - NOT approved. They live in msbot/smart_patrol/skill.py (the app's Smart Patrol path
# reads the same two; msbot never imports tools) and apply to EVERY session this tool runs, injected frames included:
# assembly.combat_extras below and the guard's release list (session_keys.release_keys_lab). With both False a session
# presses exactly the C1 keys (the basic attack; HP potions; on injected frames a map's MP key). One deliberate change
# from C1 on injected frames: that MP key is no longer drunk during a recovery episode (RECOVER) - the policy's new
# mp_potion row (MP_POTION_PHASES) leaves it out; HP potions there are unchanged. Safety review M1: on the REAL game
# window a constant flip alone never grants either one - each also needs a run authorization that NAMES it ("skill",
# "mp_potions"; c2_authorized below). An existing --combat / --potions authorization (the lab grant, an operator-
# confirmed batch, the console YES) never covers them, and no lab grant can name them yet, so both stay refused there
# even with the constants True. A dedicated capability is an open owner decision before either constant changes.
# GATE_FRAMES, GATE_NEED, GATE_LOCK_WAIT_S, GATE_MAX_FRAMES and registration_gate (the START GATE): re-exported above
# from msbot.smart_patrol.assembly (F-13 completion A1), unchanged.


class TimedKeyboard:
    """wraps the real keyboard and timestamps key-ups (E-stop latency measurement)."""

    def __init__(self, kb):
        self.kb, self.ups = kb, []

    def down(self, key):
        self.kb.down(key)

    def up(self, key):
        self.kb.up(key); self.ups.append((key, time.monotonic()))


def parse(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--map", default="104030001")
    ap.add_argument("--seconds", type=float, default=120.0)
    ap.add_argument("--input", action="store_true")
    ap.add_argument("--jump-grab", action="store_true")
    ap.add_argument("--stand-jump-grab", action="store_true",
                    help="J2: ropes out of reach of 'up' by a STANDING jump-grab (implies --jump-grab)")
    ap.add_argument("--located-walk", action="store_true",
                    help="P-10 Occlusion Recovery Manager, OFF by default: while the character is hidden on screen but "
                         "the game's minimap marker still locates it (LOCATED, never RECOGNIZED), the navigation intent "
                         "is suspended: in patrol the bot walks on along the platform; in travel / climb / jump legs, "
                         "once the marker is still, bounded walks one way then the other, then 'down' only if neither "
                         "walk moved (never up, jump, attack or potion); an interrupted leg is given up after "
                         "reacquisition and never verified. The 3 s character-loss stop is unchanged. Product mode only "
                         "(not with --validate)")
    ap.add_argument("--estop-test", action="store_true")
    ap.add_argument("--validate", action="store_true", help="strict validation mode (optional technical test)")
    ap.add_argument("--title", default=None)
    ap.add_argument("--stop-file", action="append", default=[], help="end the session normally once this file exists "
                    "(repeatable: the batch STOP file reaches the session even without the runner)")
    ap.add_argument("--parent-pid", type=int, default=None, help="lab batch runner: end the session if it is gone")
    ap.add_argument("--release-keys", default=None,
                    help="lab batch runner: its key-release list (comma-separated, with every executor key), resolved "
                         "ONCE at the batch's start. The guard releases it unchanged and it is never re-read; a feature "
                         "whose key is not in it is off. A lab batch session without it gets no game input; a console "
                         "session without it resolves its own list (as before)")
    ap.add_argument("--runs-dir", default=None, help="directory for session_<ts>/ (default data_lab/smart_patrol_runs)")
    ap.add_argument("--frames", action="store_true", help="save a half-size JPEG frame every 0.5 s (review GIFs)")
    ap.add_argument("--probe", choices=["jumps"], default=None,
                    help="EXPERIMENT instead of Smart Patrol: tools/jump_probe.py (bounded jumps on a safe spot; same gates)")
    ap.add_argument("--rb8-log", action="store_true",
                    help="R-B8 monster recognition runs beside the session and its picture age / boxes are logged "
                         "(rb8_log.jsonl, rb8/). Its results reach the session ONLY as the monster source of --combat")
    ap.add_argument("--rb8-native", action="store_true",
                    help="with --rb8-log: R-B8 uses the native pre-pass (msbot/native/README.md). OFF by default and "
                         "used on the real game window only with NATIVE_LIVE_APPROVED and the run's native authorization")
    ap.add_argument("--combat", action="store_true",
                    help="CAPABILITY: R-B8 drives targeting, attacks through the farm loop's gate (needs --rb8-log). "
                         "On the real game window only with COMBAT_LIVE_APPROVED, game input and the run's combat "
                         "authorization; otherwise ignored and reported")
    ap.add_argument("--potions", action="store_true",
                    help="CAPABILITY: HP / MP potions with the map's potion settings. On the real game window only with "
                         "POTIONS_LIVE_APPROVED, game input and the run's potions authorization; otherwise ignored "
                         "and reported")
    ap.add_argument("--jump-attack", default=None, metavar="KINDS",
                    help="0.1.6 C3: jump attacks in the combat gate, comma-separated kinds (in_place, advance, retreat; "
                         "msbot/smart_patrol/jump_attack.py). With --combat only; on the real game window only with "
                         "JUMP_ATTACK_LIVE_APPROVED (False: NOT approved) AND a lab batch run authorization that NAMES "
                         "'jump_attack' (none can yet): otherwise off and reported")
    a = ap.parse_args(argv)
    if a.rb8_native and not a.rb8_log:
        ap.error("--rb8-native needs --rb8-log")
    if a.combat and not a.rb8_log:
        ap.error("--combat needs --rb8-log (R-B8 is the monster source)")
    if a.located_walk and a.validate:
        ap.error("--located-walk is product mode only (not with --validate)")
    given = a.jump_attack is not None                    # 0.1.6 C3: the kinds, checked whole (() without the option)
    a.jump_attack, bad = JA.parse_kinds(a.jump_attack)
    if bad or (given and not a.jump_attack):
        ap.error(f"--jump-attack: {bad or 'no kind given'}")
    if a.release_keys is not None:                       # 0.1.6 C2, pre-flip item 1: the batch's list, checked whole
        from msbot.farm.input import SCAN
        from tools.lab_batch import base_keys
        a.release_keys = [k for k in a.release_keys.split(",") if k]
        bad = [k for k in a.release_keys if k not in SCAN]
        if bad or not a.release_keys:
            ap.error(f"--release-keys: not a list of releasable keys ({bad or 'empty'})")
        missing = sorted(base_keys() - set(a.release_keys))  # review MINOR-1: the guard's list = the supervisor's list
        if missing:
            ap.error(f"--release-keys: the executor's keys are missing ({', '.join(missing)})")
    a.seconds = min(a.seconds, MAX_SECONDS)
    return a


def native_allowed(args, source):
    """(use the native pre-pass?, note for the log). On the real game window (no injected frame source) it stays off
    until NATIVE_LIVE_APPROVED is set by a reviewed change - whatever the command line says."""
    if not getattr(args, "rb8_native", False):
        return False, None
    if source is None and not NATIVE_LIVE_APPROVED:
        return False, "--rb8-native ignored: the native path is not approved for sessions on the real game window"
    return True, None


def features_allowed(args, source):
    """(combat, potions, notes): which prepared features this session may use. On the real game window (no injected
    frame source) each stays off until its *_LIVE_APPROVED constant is set by a reviewed commit - whatever the command
    line says. Off unless asked."""
    combat, potions, notes = bool(getattr(args, "combat", False)), bool(getattr(args, "potions", False)), []
    if source is None:
        if combat and not COMBAT_LIVE_APPROVED:
            combat = False; notes.append("--combat ignored: combat is not approved for sessions on the real game "
                                         "window (D58) - movement-only")
        if potions and not POTIONS_LIVE_APPROVED:
            potions = False; notes.append("--potions ignored: potions are not approved for sessions on the real game "
                                          "window")
    return combat, potions, notes


CAPABILITY_FLAG = {"combat": "--combat", "potions": "--potions", "native": "--rb8-native"}


def operator_question(args, named):
    """The operator's typed confirmation for game input. It NAMES every capability beyond movement this session would
    use, so the YES covers exactly those - and a YES to 'movement only' never covers one."""
    what = "movement only" if not named else "movement + " + ", ".join(c.upper() for c in named)
    return (f"\nSEND KEYS to the game (Smart Patrol, map {args.map}, {'validate' if args.validate else 'product'} mode, "
            f"{what}, {args.seconds:.0f} s, F12 = stop)? Type YES: ")


def batch_capability(cap, map_id, parent_pid):
    """None while a lab batch session may use the capability `cap` (the user's grant covers it explicitly, or the
    operator-confirmed batch that is its parent named it); checked at the start AND every second while it runs."""
    from tools.lab_grant import check_batch_capability
    return check_batch_capability(cap, map_id, parent_pid, process_alive)


def capability_authorized(cap, args, live, env=None, interactive=None, batch_check=None):
    """(ok, note) for a capability on the REAL game window, after its *_LIVE_APPROVED constant allowed it
    (features_allowed / native_allowed): the user's explicit authorization of THIS capability - never implied by a
    movement permission (an input grant, or a YES to a question that did not name it).
      - combat / potions also need game input really granted to this session;
      - lab batch session: the grant's own flag for it, or the operator-confirmed batch whose question named it
        (tools.lab_grant.check_batch_capability) - re-checked every second while the session runs;
      - the operator's own console session: the typed YES to the question that named it (`live` here means exactly
        that), for every capability. Never for an agent outside a lab batch (CLAUDECODE=1)."""
    env = os.environ if env is None else env
    flag = CAPABILITY_FLAG[cap]
    if cap in ("combat", "potions") and not live:
        return False, f"{flag} off: it needs game input, which this session does not have"
    if env.get("MSBOT_LAB_BATCH") == "1":
        why = (batch_check or batch_capability)(cap, args.map, getattr(args, "parent_pid", None))
        return (True, None) if why is None else (False, f"{flag} off: {why}")
    if env.get("CLAUDECODE") == "1":                 # an agent never authorizes a capability outside a lab batch
        return False, f"{flag} off: started by an agent outside a lab batch"
    if interactive is None:
        from tools.lab_grant import operator_console
        interactive = operator_console()
    if not interactive:
        return False, f"{flag} off: neither a lab batch session nor the operator's console"
    if not live:                                     # every capability, native included: only the typed YES to the
        return False, f"{flag} off: outside a lab batch it needs the operator's YES to a question naming it"
    return True, None                                # question that named it authorizes it (live = that YES)


def c2_authorized(cap, args, live, env=None, batch_check=None):
    """0.1.6 C2, safety review M1: (ok, why) for a C2 capability (skill.CAPABILITY_SKILL "skill" / CAPABILITY_MP
    "mp_potions") on the REAL game window, asked only after its live constant allowed it. Fail closed:
      - it needs game input really granted to this session;
      - only a lab batch session, and only a run authorization that NAMES this capability (the same batch check as
        the others, re-checked every second); no lab grant or operator-confirmed batch can name it yet, so it is
        refused today. An existing --combat / --potions authorization is never asked here;
      - the operator console's typed YES never covers it (its question never names it), nor does anything else."""
    env = os.environ if env is None else env
    if not live:
        return False, f"no game input for {cap!r}"
    if env.get("MSBOT_LAB_BATCH") != "1":
        return False, f"only a lab batch run authorization naming {cap!r} allows it (none can name it yet)"
    try:
        why = (batch_check or batch_capability)(cap, args.map, getattr(args, "parent_pid", None))
    except Exception as e:                           # fail closed
        why = f"the authorization of {cap!r} could not be checked ({type(e).__name__})"
    return (True, None) if why is None else (False, f"no run authorization names {cap!r}: {why}")


def c2_extras(store, farm_cfg, combat, potions, notes, guard_keys, args, live, source, env=None, batch_check=None):
    """assembly.combat_extras with this tool's authorization of the C2 capabilities by name (M1): on injected frames
    (source given) the live constants alone decide (offline tests); on the real game window each also needs
    c2_authorized. Returns (farm settings, skill spec or None, notes, keys, the C2 capabilities in use)."""
    if source is not None:
        authorize = lambda cap: (True, None)                                          # noqa: E731
    else:
        authorize = lambda cap: c2_authorized(cap, args, live, env=env, batch_check=batch_check)   # noqa: E731
    cfg, spec, notes, keys = assembly.combat_extras(store, farm_cfg, combat, potions, notes, guard_keys,
                                                    authorize=authorize)
    # in use: the skill when one resolved; MP potions when an MP key is set on the real game window (effective_config
    # dropped the map's own there, so it is the Keyboard Mapping one) or a key changed on injected frames
    mp = bool(cfg.mp_potion_key) and (source is None or cfg.mp_potion_key != farm_cfg.mp_potion_key)
    in_use = (("skill",) if spec is not None else ()) + (("mp_potions",) if mp else ())
    return cfg, spec, notes, keys, in_use


def jump_attack_setup(kinds, combat, keys, guard_keys, args, live, source, env=None, batch_check=None):
    """0.1.6 C3: (kinds, note, authorize) for --jump-attack through the ONE rule jump_attack.setup (combat, the live
    constant, the run authorization naming "jump_attack", the jump / walk / attack keys in this session's keys AND the
    guard's list; fail closed: jump attacks only). The authorization as c2_extras': on injected frames (source given)
    the live constant alone decides (offline tests); on the real game window c2_authorized - game input, a lab batch
    session and a run authorization that NAMES it (none can yet: refused today). authorize goes to ExecConfig for the
    session's own check at execution (jump_attack.refused); None when no kind is set up."""
    from msbot.smart_patrol.executor import ExecConfig
    if source is not None:
        authorize = lambda cap: (True, None)                                          # noqa: E731
    else:
        authorize = lambda cap: c2_authorized(cap, args, live, env=env, batch_check=batch_check)   # noqa: E731
    got, note = JA.setup(kinds, combat, keys, guard_keys, authorize, ExecConfig())
    return got, note, (authorize if got else None)


# effective_config (the effective key configuration, fail closed): re-exported above from msbot.smart_patrol.assembly
# (F-13 completion A1), unchanged.


def release_guard(keys, log):
    """The out-of-process key-release guard of an input session (msbot/farm/release_guard.py). Tests replace it."""
    from msbot.farm.release_guard import ReleaseGuard
    return ReleaseGuard(keys, log=log)


# rb8_stats (the --rb8-log summary): re-exported above from msbot.smart_patrol.assembly (F-13 completion A1), unchanged.


def process_alive(pid):
    """True while the process exists (Windows: SYNCHRONIZE handle not yet signalled). Never os.kill: on Windows that
    terminates the process. Fail safe: any doubt counts as gone (the session then ends normally)."""
    if sys.platform != "win32":
        try:
            os.kill(pid, 0); return True
        except OSError:
            return False
    import ctypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = ctypes.c_void_p
    h = k.OpenProcess(0x00100000, False, int(pid))                            # SYNCHRONIZE
    if not h:
        return False
    try:
        return k.WaitForSingleObject(ctypes.c_void_p(h), 0) == 0x102          # WAIT_TIMEOUT: still running
    finally:
        k.CloseHandle(ctypes.c_void_p(h))


AGENT_REFUSAL = ("game input only from the operator's interactive terminal, or as a tools/lab_batch.py session (an "
                 "agent-started batch under a valid lab grant): ")


def batch_authorization(map_id, seconds, parent_pid):
    """None while a lab batch session is authorized (the user's grant covering input, or its live operator-confirmed
    runner); checked at the start AND every second while it runs, so a revoked or expired grant stops it."""
    from tools.lab_grant import check_batch_session
    return check_batch_session(map_id, seconds, parent_pid, process_alive)


def gate_input(args, hwnd, offset_ok, confirm, blocked_reason=None, env=None, batch_check=None, interactive=None):
    """None if keys may be sent, else the reason (fail closed). blocked_reason / env / batch_check / interactive
    injectable for tests. The operator is recognized by a real CONSOLE on stdin (an agent's command never has one; not
    isatty, which is True for NUL), never by the absence of an environment variable (reviews 2026-12-01).
    A lab batch session (non-interactive) proves its authorization itself: the user's grant covering input, or a live
    operator-confirmed batch whose runner is its parent process. It also needs the batch's release list (--release-keys,
    0.1.6 C2 review MAJOR-1): its supervisor releases only that list, so a list of the session's own could hold a key
    the supervisor never releases. A console session (no supervisor) keeps resolving its own list."""
    if not args.input:
        return "dry run: --input not given"
    env = os.environ if env is None else env
    if interactive is None:
        from tools.lab_grant import operator_console
        interactive = operator_console()
    batch = env.get("MSBOT_LAB_BATCH") == "1"
    if env.get("CLAUDECODE") == "1" and not batch:
        return AGENT_REFUSAL + "started by a Claude Code agent outside a lab batch"
    if not interactive and not batch:
        return AGENT_REFUSAL + "not an interactive console and not a lab batch session"
    if batch and getattr(args, "release_keys", None) is None:      # fail closed: no list the supervisor also releases
        return "refused: no batch release list (a lab batch session needs the runner's --release-keys)"
    if batch:                                                        # a batch session always proves its batch
        why = (batch_check or batch_authorization)(args.map, args.seconds, getattr(args, "parent_pid", None))
        if why:
            return AGENT_REFUSAL + why
    if blocked_reason is None:
        from msbot.farm.input import input_blocked_reason as blocked_reason
    why = blocked_reason(hwnd)
    if why:
        return why
    if not offset_ok:
        return f"the geometry of map {args.map} does not match the live minimap (wrong map or minimap not found)"
    if confirm() != "YES":
        return "not confirmed by the operator"
    return None


def main(argv=None, source=None, confirm=None, runs_dir=None, rb8_diag=None):
    """rb8_diag: an injectable R-B8 Diagnostics-like object for --rb8-log (tests); default: rb8.diagnostics.Diagnostics."""
    args = parse(argv)
    os.environ.setdefault("MSBOT_LAB", "1"); os.environ.setdefault("MSBOT_TEST_800X600", "1")
    from msbot import geometry_catalog as GC
    from msbot.capture import WindowSource, enable_dpi_awareness
    from msbot.config import ConfigStore
    from msbot.engine import PerceptionEngine
    from msbot.farm.input import ESTOP_VK, EmergencyStop, InputEngine, Win32Keyboard, authorized_foreground
    from msbot.smart_patrol import profile as PROFILE
    from msbot.smart_patrol import session_keys as SK
    from msbot.smart_patrol.controller import Controller, SmartPatrolConfig
    from msbot.smart_patrol.executor import ExecConfig
    from msbot.smart_patrol.localize import FLOOR_OK

    cat = GC.Catalog(GC.ROOT)
    try:
        _, reg = assembly.registration(cat, args.map)     # the map's RegistrationOffset (the shared assembly)
    except assembly.NoGeometry as err:                  # only "no catalog geometry" (as before); other errors raise
        print(err); return 2
    enable_dpi_awareness()
    store = ConfigStore(ROOT / "data_lab"); app = store.load_app(); prof, _ = store.load_profile(app["active_profile"])
    src = source if source is not None else WindowSource(args.title or app.get("window_title") or "MapleStory")
    eng_p = PerceptionEngine(prof); eng_p.monster_search = False
    runs =(runs_dir if runs_dir is not None else Path(args.runs_dir) if args.runs_dir
            else ROOT / "data_lab" / "smart_patrol_runs")
    out = runs / ("session_" + time.strftime("%Y%m%d-%H%M%S")); out.mkdir(parents=True)
    stop_files = [Path(p) for p in args.stop_file]
    parent_check = [time.monotonic()]
    frames_dir = out / "frames" if args.frames else None
    if frames_dir is not None:
        frames_dir.mkdir()
    last_frame = [None]
    sprof = [None]                  # the session's StageProfiler once the session loop runs (measurement only)

    def timed(name, fn):
        p = sprof[0]
        if p is None:
            return fn()
        tok = p.start()
        try:
            return fn()
        finally:
            p.stop(name, tok)

    def save_frame(image, t):
        """review evidence only: a half-size JPEG every 0.5 s (never used for any decision). Live, only while the game
        window is the foreground window: a covered client captures whatever lies on top (found in the first DRY batch)."""
        if frames_dir is None or image is None or (last_frame[0] is not None and t - last_frame[0] < 0.5):
            return
        h = getattr(src, "hwnd", None)
        if h is not None and not src.api.is_foreground(h):
            return
        import cv2
        last_frame[0] = t

        def write():
            small = cv2.resize(image, (image.shape[1] // 2, image.shape[0] // 2), interpolation=cv2.INTER_AREA)
            cv2.imwrite(str(frames_dir / f"frame_{t:07.2f}.jpg"), small, [cv2.IMWRITE_JPEG_QUALITY, 70])
        timed("recording: frames", write)

    rb8_frame = [None]              # --rb8-log: the newest captured frame, read by the R-B8 thread (no second capture)

    def frame():
        s = time.monotonic()
        f = timed("capture", src.grab)
        if args.rb8_log and f.image is not None:
            rb8_frame[0] = (f.image, f.frame_id, f.t, (time.monotonic() - s) * 1000)
        o, off = assembly.register(eng_p.process(f), f.image, reg, prof.minimap, timed)   # (its stages: 'perception:
        return f, o, off                                                  # <name>', 'map: registration' / 'reference marker')

    offset_ok, gate_check = registration_gate(frame, FLOOR_OK)            # registration check (read-only, logged)
    hwnd = getattr(src, "hwnd", None)
    combat, potions, feat_notes = features_allowed(args, source)              # 1) the live locks (reviewed constants)
    use_native, native_note = native_allowed(args, source)
    named = [c for c, on in (("combat", combat), ("potions", potions), ("native", use_native)) if on]
    why = gate_input(args, hwnd, offset_ok, confirm or (lambda: input(operator_question(args, named)).strip()))
    live = why is None
    from tools.lab_batch import bot_keys      # the release list of the guard AND of the batch supervisor (one function)
    # 0.1.6 C2, pre-flip item 1: a batch session uses the batch's list (resolved once at the batch's start) unchanged,
    # never re-read; without --release-keys a console session resolves its own full list here, once, exactly as before
    # (gate_input refuses input to a batch session without it). Either way every key this session can press is checked
    # against guard_keys below (effective_config, c2_extras): a key not in it switches its feature off (fail closed)
    guard_keys = bot_keys() if args.release_keys is None else bot_keys(args.release_keys)
    estop = EmergencyStop(); trig = {}
    estop.on_trigger(lambda: trig.setdefault("t", time.monotonic()))        # before the engine's release_all
    guard = None
    if live:                                   # dead man's switch BEFORE any key can be sent: if this process dies abruptly
        guard = release_guard(guard_keys, out / "release_guard.jsonl")      # (crash, kill), a separate process releases
                                                                            # the keys. Fail closed.
        if not guard.start():
            why, live = f"refused: the key-release guard is not running ({guard.status()['state']})", False
    if live:
        real = Win32Keyboard()
        if not real.owner.acquire():                                   # I1a: one input owner - a conflict is a refused gate
            why, live = "refused: game input is owned by another controller (another bot loop, session or tool)", False
    if guard is not None and not live:                                 # no input after all: the guard goes, sending nothing
        guard.disarm()
    if source is None:                         # 2) the user's explicit authorization of each capability (real window)
        for cap in named:
            ok, note = capability_authorized(cap, args, live)
            if not ok:
                feat_notes.append(note)
                if cap == "combat":
                    combat = False
                elif cap == "potions":
                    potions = False
                else:
                    use_native, native_note = False, note
    farm_cfg, combat, potions, notes2, keys = effective_config(store, args.map, combat, potions, guard_keys,   # 3)
                                                               hp_only=source is None)
    feat_notes += notes2
    farm_cfg, skill_spec, feat_notes, keys, c2_in_use = c2_extras(store, farm_cfg, combat, potions, feat_notes,
                                                                  guard_keys, args, live, source)   # 0.1.6 C2 (inert
                                                                  # while False; M1: refused by name on the real window)
    jump_kinds, jump_note, jump_auth = jump_attack_setup(args.jump_attack, combat, keys, guard_keys, args, live,
                                                         source)                  # 0.1.6 C3 (refused by name today)
    if jump_note:
        feat_notes.append(jump_note)
    for n_ in feat_notes:
        print(n_)
    if live:
        fg = lambda: hwnd is not None and src.api.is_foreground(hwnd) and authorized_foreground(hwnd)   # noqa: E731
        kb = TimedKeyboard(real)
        estop.start_hotkey(ESTOP_VK)                                          # S4: always F12 (never a setting)
    else:
        fg = lambda: True                                                     # noqa: E731
        kb = TimedKeyboard(RecordingKeyboard())
    engine = InputEngine(kb, fg, estop); engine.start_watchdog()
    print(("INPUT ACTIVE" if live else f"DRY RUN ({why})") + f" [{'VALIDATE' if args.validate else 'PRODUCT'} mode] -> {out}")
    if not offset_ok:
        print(f"start gate: {gate_check['reason']} (every sampled frame: summary.json 'gate_check')")
    if args.probe == "jumps":
        from tools.jump_probe import JumpProbe as Controller                  # noqa: F811 - same interface, same gates
    # --rb8-log: the existing R-B8 thread analyses the frames this loop captures. Its results are read to log their age
    # at each decision tick. They reach ses.tick as the monster source ONLY with --combat (on the real game window: the
    # constant AND the run's combat authorization, decided above); otherwise the monster source stays None. A failure
    # of R-B8 never changes or stops a movement-only session (a combat session stops on its own perception-stall rule) -
    # with
    # ONE exception: an unrecoverable fault inside native code (--rb8-native) ends the session safely (keys released,
    # exit code NATIVE_FAULT_EXIT), because the process memory can no longer be trusted.
    diag, rb8_rows, rb8_err, rb8_fh = None, [], None, None
    if native_note:                                                          # (decided above: lock + authorization)
        print(native_note)
    if args.rb8_log:
        try:
            if rb8_diag is None:
                from rb8.diagnostics import DEFAULT_CATALOG, Diagnostics
                rb8_diag = Diagnostics(Path(os.environ.get("RB8_CATALOG", DEFAULT_CATALOG)),
                                       ROOT / "data_lab" / "rb8_cache", native=use_native)
                if rb8_diag.load() is None:                                # catalog + references before the clock starts
                    raise RuntimeError(rb8_diag.error or "R-B8 catalog unavailable")
                rb8_diag.map_profile(args.map)
            rb8_fh = open(out / "rb8_log.jsonl", "w", encoding="utf-8")
            rb8_diag.start(lambda: rb8_frame[0], lambda: args.map, interval_s=prof.monster_interval_s,
                           record_dir=out / "rb8")
            diag = rb8_diag
        except Exception as err:                                  # (not 'e': that is the map's catalog entry)
            rb8_err = f"not started: {type(err).__name__}: {err}"
    if combat and diag is None:                                               # no monster source: no combat (fail closed)
        combat = False; feat_notes.append(f"--combat off: R-B8 is not running ({rb8_err})"); print(feat_notes[-1])
        keys = SK.session_keys(ExecConfig(), farm_cfg, False, potions); skill_spec = None
        c2_in_use = tuple(c for c in c2_in_use if c != "skill")
        if jump_kinds:                                                        # 0.1.6 C3: no combat, no jump attack
            jump_kinds, jump_auth = (), None
            feat_notes.append("jump attacks off (standing attacks are used): they need combat"); print(feat_notes[-1])
    sp_cfg, ex_cfg, limits = PROFILE.product(combat=combat, validate=args.validate, jump_grab=args.jump_grab,
                                             stand_jump_grab=args.stand_jump_grab, located_walk=args.located_walk,
                                             seconds=args.seconds)        # the ONE production profile (M1)
    if combat and skill_spec is not None:                                     # 0.1.6 C2: only from combat_extras
        from dataclasses import replace as _replace
        ex_cfg = _replace(ex_cfg, skill=skill_spec, session_keys=tuple(keys))   # m6: the executor checks the key
    if combat and jump_kinds:                                                 # 0.1.6 C3: only from jump_attack_setup;
        from dataclasses import replace as _replace                           # the session checks the constant, the
        ex_cfg = _replace(ex_cfg, jump_attack=tuple(jump_kinds), authorize=jump_auth,   # name and the keys again
                          session_keys=tuple(keys))
    # the map's geometry with its WZ semantics (map coverage): the WZ map scale, ladder and foothold flags; a map
    # without them keeps the default scale (logged)
    ses, ctl, farm_cfg, map_info = assembly.build(cat, args.map, farm_cfg, engine, estop, out, sp_cfg, ex_cfg, limits,
                                                  controller_cls=Controller)       # (Controller: JumpProbe for --probe)
    for n_ in map_info["notes"]:
        print(n_)
    if combat or potions:
        where = "injected frames" if source is not None else "real game window: approved and authorized"
        print(f"CAPABILITIES ON: combat={combat} potions={potions} ({where}); keys {keys}")
    from msbot.smart_patrol.monster_source import from_rb8
    from msbot.stage_profile import StageProfiler
    sp = StageProfiler(); sprof[0] = sp; eng_p.profiler = sp; ses.profiler = sp
    if diag is not None:
        diag.profiler = sp
    age_limit = SmartPatrolConfig().max_monster_age_s                         # the controller's S6 freshness limit

    def rb8_note(r, now, t0):
        """one row per decision tick: what a decision at `now` could have seen (never used for one)."""
        nonlocal rb8_err
        try:
            age = None if r is None or r.frame_t is None else now - r.frame_t
            rb8_rows.append((age, None if r is None else r.status, None if r is None else r.ms))
            if r is not None:
                diag.presented(r, now)                                       # the Recorder's own picture-age measure
            rb8_fh.write(json.dumps({"t": round(now - t0, 3), "age_ms": None if age is None else round(age * 1000, 1),
                                     "status": None if r is None else r.status, "frame": None if r is None else r.frame_id,
                                     "det_ms": None if r is None else round(r.ms, 1),
                                     "boxes": None if r is None else len(r.monsters)}) + "\n")
        except Exception as e:
            rb8_err = rb8_err or f"log: {type(e).__name__}: {e}"

    t0, cpu0, rams = time.monotonic(), time.process_time(), []
    estop_t = None; ticks = 0; native_fault = None
    if args.estop_test and not live:
        print("E-stop test needs --input (keys must actually be held to measure their release)")
    try:
        from rb8.diagnostics import _process_ram_mb
    except Exception:                                                        # pragma: no cover
        _process_ram_mb = lambda: None                                       # noqa: E731
    prev_s = None
    try:
        while time.monotonic() - t0 < args.seconds and not ses.stopped:
            s = time.perf_counter()
            if prev_s is not None:
                sp.value("loop: tick period ms", (s - prev_s) * 1000)
            prev_s = s
            if any(p.exists() for p in stop_files):                         # external stop request (batch runner)
                ses.stop("stop request"); break
            if time.monotonic() - parent_check[0] >= 1.0:                   # once a second
                parent_check[0] = time.monotonic()
                if args.parent_pid and not process_alive(args.parent_pid):  # the runner is gone: end normally
                    ses.stop("batch runner gone"); break
                if live and os.environ.get("MSBOT_LAB_BATCH") == "1":       # revoked / expired: stop NOW, not later
                    lost = batch_authorization(args.map, args.seconds, args.parent_pid)
                    if lost:
                        ses.stop(f"lab authorization ended ({lost})"); break
                if source is None and os.environ.get("MSBOT_LAB_BATCH") == "1":   # each capability in use, too
                    lost = None                                     # (e.g. a grant replaced by one without it)
                    for c, on in (("combat", combat), ("potions", potions), ("native", use_native),
                                  ("skill", "skill" in c2_in_use), ("mp_potions", "mp_potions" in c2_in_use),
                                  ("jump_attack", bool(ex_cfg.jump_attack))):                  # 0.1.6 C3
                        w = batch_capability(c, args.map, args.parent_pid) if on else None
                        if w:
                            lost = f"{c}: {w}"; break
                    if lost:
                        ses.stop(f"lab authorization ended ({lost})"); break
                if live and guard is not None and not guard.alive():        # no dead man's switch any more: no input
                    ses.stop("key-release guard lost"); break
            if live and estop.watch_lost and not estop.latched:             # INV-65: F12 no longer watched: no input
                ses.stop("F12 emergency stop watch lost"); break            # (every tick, a thread check; a latched
                                                                            # stop - a failed watch - owns the stop)
            if diag is not None and getattr(diag, "fatal", None):           # an unrecoverable native fault in R-B8:
                native_fault = str(diag.fatal)                              # memory can no longer be trusted - the
                ses.stop("R-B8 native fault: session stopped"); break       # session ends safely, it does not go on
            if args.estop_test:                                              # walk only, until F12
                from msbot.smart_patrol.controller import Intent
                ses.ex.apply(Intent("TRAVEL", "right" if int(time.monotonic() - t0) % 4 < 2 else "left"))
                if estop.latched:
                    estop_t = trig.get("t", time.monotonic()); ses.stop("E-stop test"); break
            else:
                f, o, off = frame()
                r8 = diag.latest() if diag is not None else None       # --rb8-log: read for the log (and --combat)
                t_dec = time.monotonic(); ticks += 1
                mv = from_rb8(r8) if combat and r8 is not None else None   # movement-only: None (R-B8 never reaches it)
                timed("decision: session tick", lambda: ses.tick(o, off, mv, image=f.image))
                if diag is not None:
                    timed("recording: R-B8 log", lambda: rb8_note(r8, t_dec, t0))
                save_frame(f.image, time.monotonic() - t0)
            if int(time.monotonic() - t0) % 5 == 0:
                rams.append(_process_ram_mb())
            sp.sample(_process_ram_mb)
            sp.value("loop: busy ms", (time.perf_counter() - s) * 1000)
            time.sleep(max(0.0, 0.1 - (time.perf_counter() - s)))
    except KeyboardInterrupt:
        pass
    finally:
        sp.finish()                                    # every thread's CPU, BEFORE the session's threads are stopped
        reason = ses.stop(ses.stopped or "session ended")
        engine.stop_watchdog(); estop.stop_hotkey(); engine.release_all()
        if diag is not None and native_fault is None and getattr(diag, "fatal", None):   # a fault in the very last tick
            native_fault = str(diag.fatal)
        if guard is not None and live:                                 # every key is released: the guard goes, sending
            guard.disarm()                                             # nothing (after a crash it would release instead)
        release_ms = None
        if estop_t is not None:
            ups = [t for k, t in kb.ups if t >= estop_t]                   # key-ups caused by the E-stop
            release_ms = round((max(ups) - estop_t) * 1000, 1) if ups else None
        summary = dict(live=live, gate=why, gate_check=gate_check, map=args.map, map_data=map_info,
                       mode="validate" if args.validate else "product",
                       jump_grab=sp_cfg.jump_grab, stand_jump_grab=args.stand_jump_grab,
                       located_walk=args.located_walk,
                       seconds=round(time.monotonic() - t0, 1),
                       end=reason, counts=ses.counts, events=ses.events, cpu_cores=round((time.process_time() - cpu0) / max(0.1, time.monotonic() - t0), 2),
                       ram_mb=[r for r in rams if r is not None][-1:] or None, estop_release_ms=release_ms,
                       keys_down=sum(1 for e_ in getattr(kb.kb, "events", []) if e_[0] == "down") if not live else None,
                       release_guard=None if guard is None else guard.status(), native_fault=native_fault,
                       features=dict(combat_requested=args.combat, potions_requested=args.potions,
                                     native_requested=args.rb8_native, combat=combat, potions=potions,
                                     native=use_native, notes=feat_notes, session_keys=keys, release_keys=guard_keys,
                                     combat_live_approved=COMBAT_LIVE_APPROVED,
                                     potions_live_approved=POTIONS_LIVE_APPROVED,
                                     native_live_approved=NATIVE_LIVE_APPROVED,
                                     skill_attack_live_approved=SKILL.skill_live(),
                                     mp_potion_live_approved=SKILL.mp_live(),
                                     skill=None if ex_cfg.skill is None else ex_cfg.skill.to_json(),
                                     c2_in_use=list(c2_in_use),
                                     jump_attack_requested=list(args.jump_attack),            # 0.1.6 C3
                                     jump_attack=list(ex_cfg.jump_attack),
                                     jump_attack_live_approved=JA.live(),
                                     configuration=SK.configuration_report(store, args.map)))
        try:
            summary["profile"] = sp.summary()                       # measurement only (msbot/stage_profile.py)
        except Exception as err:                                     # a profile never costs the session's record
            summary["profile"] = {"error": f"{type(err).__name__}: {err}"}
        if args.probe:                                                       # the experiment's own measurements
            summary["probe"] = dict(kind=args.probe, stand=getattr(ctl, "stand_j", None), walk=getattr(ctl, "walk_j", None),
                                    sdir=getattr(ctl, "sdir_j", None), notes=getattr(ctl, "notes", None))
        if args.rb8_log:                                     # AFTER every key is released and input ownership is given up
            alive = None
            if diag is not None:
                th = getattr(diag, "_thread", None)
                try:
                    diag.stop()
                    alive = bool(th is not None and th.is_alive())
                except Exception as e:
                    rb8_err = rb8_err or f"stop: {type(e).__name__}: {e}"
            if rb8_fh is not None:
                rb8_fh.close()
            path = getattr(diag, "native_status", None)                    # which pre-pass path ran, and why
            summary["rb8_log"] = dict(rb8_stats(rb8_rows, age_limit, ticks), started=diag is not None,
                                      thread_alive_after_stop=alive, error=rb8_err, native_requested=args.rb8_native,
                                      native_note=native_note, native=path() if callable(path) else None)
        (out / "summary.json").write_text(json.dumps(summary, indent=1, default=str))
        print(json.dumps(summary, indent=1, default=str))
    return NATIVE_FAULT_EXIT if native_fault else 0


if __name__ == "__main__":
    sys.exit(main())
