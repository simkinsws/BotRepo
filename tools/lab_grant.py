"""Lab GRANT: the bounded record of the USER's approval for agent-started lab batches (DRY capture, or --input).

A lab batch that is not started by the operator in an interactive terminal (an agent, a script, piped stdin) needs a
valid, unexpired grant that covers its map and bounds - and `input: true` for --input. tools/lab_batch.py checks it
before the batch and before every session; agent-started sessions re-check it. From the operator's own interactive
terminal nothing changes (typed YES).

Who writes it: the user, in their own terminal; or the lead session through the canonical command below, which the
project settings mark 'ask' - Claude Code itself then asks the USER to approve that exact command (remote approval).
Layers: that harness approval; harness deny rules for every file tool on the grant files; the project guard for
shell commands; these code checks (sessions re-check every second, so --revoke stops a running batch session).
A deliberately written script running as the same Windows user could still forge a grant - no check inside one
account prevents that without Windows account / UAC changes, which the user has not chosen. The physical gates
(lab client in front per key-down, leases, watchdog, F12, key release) stay the safety.
Every write / revoke is appended to data_lab/lab_grants.log.

CAPABILITIES beyond movement (2026-12-03): combat, potions and the native R-B8 pre-pass are each covered ONLY by their
own explicit flag (--combat, --potions, --native; combat and potions also need --input). A grant without that flag -
every movement grant - never covers them (check_capability). A capability is used live only if, in addition, its
*_LIVE_APPROVED constant in tools/smart_patrol_session.py is True (a reviewed commit): two independent approvals.

  python -m tools.lab_grant --quote "<the user's approval, verbatim>" --hours 8 --map 100040000 --sessions 10 \
         --max-seconds 90 --total-minutes 30 [--input] [--combat] [--potions] [--native]
  python -m tools.lab_grant --show        python -m tools.lab_grant --revoke"""
import argparse
import json
import math
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GRANT_FILE = ROOT / "data_lab" / "lab_authorization.json"          # fixed; tests patch this attribute
OPERATOR_FILE = ROOT / "data_lab" / "lab_operator_batch.json"      # a live, operator-confirmed batch (see below)
MAX_HOURS, MAX_SESSIONS, MAX_SESSION_S, MAX_TOTAL_MIN = 12.0, 20, 300.0, 60.0
CAPABILITIES = ("combat", "potions", "native")      # beyond input / warp: each only by its own explicit flag
NEEDS_INPUT = ("combat", "potions")                 # they press keys: never without input


def operator_console():
    """True only if stdin is a real interactive CONSOLE (the operator typing). Not isatty(): on Windows it is True for
    the NUL device, which is what an agent's `< /dev/null` gives (verified 2026-12-01, re-review B1)."""
    if sys.platform != "win32":
        return sys.stdin is not None and sys.stdin.isatty()
    try:
        import ctypes
        import msvcrt
        mode = ctypes.c_uint32()
        h = msvcrt.get_osfhandle(sys.stdin.fileno())
        return bool(ctypes.WinDLL("kernel32").GetConsoleMode(ctypes.c_void_p(h), ctypes.byref(mode)))
    except Exception:                                                # no stdin / not a console: not the operator
        return False


def write_operator_batch(map_id, max_session_s, total_minutes, pid, capabilities=()):
    """the runner, AFTER the operator typed YES at a console, records the live batch for its sessions to verify.
    capabilities: the ones the operator's question NAMED and the YES therefore covered (nothing else)."""
    OPERATOR_FILE.parent.mkdir(parents=True, exist_ok=True)
    OPERATOR_FILE.write_text(json.dumps(dict(pid=int(pid), map=str(map_id), max_session_s=float(max_session_s),
                                             expires_at=time.time() + total_minutes * 60 + 60,
                                             capabilities=sorted(c for c in capabilities if c in CAPABILITIES))))


def operator_batch_is(pid):
    """the operator record still names this runner (False once revoked or replaced)."""
    try:
        return json.loads(OPERATOR_FILE.read_text()).get("pid") == int(pid)
    except Exception:
        return False


def clear_operator_batch(pid):
    try:
        if json.loads(OPERATOR_FILE.read_text()).get("pid") == int(pid):
            OPERATOR_FILE.unlink()
    except Exception:
        pass


def check_batch_session(map_id, seconds, parent_pid, alive, now=None):
    """None if a lab batch SESSION (non-interactive) may send input: the user's grant covers input, or the batch is a
    live operator-confirmed one (its runner = the parent process, still alive, record unexpired, same map)."""
    if check(map_id, 1, seconds, 0.0, True, now, count_usage=False) is None:     # validity only: the runner already
        return None                                                              # counted this session
    now = time.time() if now is None else now
    try:
        r = json.loads(OPERATOR_FILE.read_text())
        if (parent_pid and int(r["pid"]) == int(parent_pid) and alive(int(parent_pid)) and now < float(r["expires_at"])
                and str(r["map"]) == str(map_id) and seconds <= float(r["max_session_s"])):
            return None
    except Exception:
        pass
    return "neither a lab grant covering input nor a live operator-confirmed batch"


def check(map_id, sessions=1, max_seconds=0.0, total_minutes=0.0, input_needed=False, now=None, count_usage=True):
    """None if a valid grant covers this request, else why not (fail closed). count_usage: the request must also fit
    the grant's REMAINING sessions (max_sessions counts across all batches; consume_session() spends them)."""
    try:
        g = json.loads(GRANT_FILE.read_text())
    except FileNotFoundError:
        return "no lab grant: an agent-started lab batch needs the user's approval (tools/lab_grant.py)"
    except Exception as e:
        return f"unreadable lab grant ({e!r})"
    now = time.time() if now is None else now
    try:
        nums = [float(g[k]) for k in ("granted_at", "expires_at", "max_session_s", "max_total_min")] + [int(g["max_sessions"])]
        if not all(math.isfinite(x) for x in nums):
            return "invalid lab grant (non-finite value)"
        granted, expires = float(g["granted_at"]), float(g["expires_at"])
        if not str(g.get("quote") or "").strip():
            return "lab grant without the user's approval text"
        if granted > now + 60:
            return "lab grant dated in the future"
        if now >= expires or expires - granted > MAX_HOURS * 3600:
            return "lab grant expired (or longer than the maximum)"
        if str(map_id) not in [str(m) for m in g["maps"]]:
            return f"lab grant does not cover map {map_id}"
        if input_needed and g.get("input") is not True:
            return "lab grant does not cover game input (DRY only)"
        if sessions > int(g["max_sessions"]) or max_seconds > float(g["max_session_s"]) \
                or total_minutes > float(g["max_total_min"]):
            return "request exceeds the lab grant's bounds"
        used = int(g.get("used_sessions", 0))
        if count_usage and sessions > int(g["max_sessions"]) - used:
            return f"the lab grant's sessions are used up ({used} of {int(g['max_sessions'])} started)"
    except (KeyError, TypeError, ValueError) as e:
        return f"invalid lab grant ({e!r})"
    return None


def check_warp(map_id, now=None):
    """None if a valid grant covering game input for this map ALSO covers relocation (`warp: true`), else why not."""
    why = check(map_id, 1, 0.0, 0.0, True, now, count_usage=False)
    if why:
        return why
    try:
        return None if json.loads(GRANT_FILE.read_text()).get("warp") is True else             "the lab grant does not cover relocation (warp)"
    except Exception as e:
        return f"unreadable lab grant ({e!r})"


def check_capability(map_id, cap, now=None):
    """None if a valid grant for this map ALSO covers the capability `cap` explicitly (`cap: true`; combat and potions
    also need input), else why not. A grant that only covers movement never covers any of them."""
    if cap not in CAPABILITIES:
        return f"unknown capability {cap!r}"
    why = check(map_id, 1, 0.0, 0.0, cap in NEEDS_INPUT, now, count_usage=False)
    if why:
        return why
    try:
        return None if json.loads(GRANT_FILE.read_text()).get(cap) is True else f"the lab grant does not cover {cap}"
    except Exception as e:
        return f"unreadable lab grant ({e!r})"


def check_batch_capability(cap, map_id, parent_pid, alive, now=None):
    """None if a lab batch SESSION may use the capability `cap`: the user's grant covers it explicitly, or the session's
    parent is the live operator-confirmed batch whose question named it (same conditions as check_batch_session)."""
    if check_capability(map_id, cap, now) is None:
        return None
    now = time.time() if now is None else now
    try:
        r = json.loads(OPERATOR_FILE.read_text())
        if (parent_pid and int(r["pid"]) == int(parent_pid) and alive(int(parent_pid)) and now < float(r["expires_at"])
                and str(r["map"]) == str(map_id) and cap in (r.get("capabilities") or [])):
            return None
    except Exception:
        pass
    return f"neither the lab grant nor an operator-confirmed batch covers {cap}"


def consume_session(map_id, max_seconds, input_needed):
    """spend ONE of the grant's sessions (just before a session starts). None if done, else why not."""
    why = check(map_id, 1, max_seconds, 0.0, input_needed)
    if why:
        return why
    g = json.loads(GRANT_FILE.read_text())
    g["used_sessions"] = int(g.get("used_sessions", 0)) + 1
    tmp = GRANT_FILE.with_name(GRANT_FILE.name + ".tmp")
    tmp.write_text(json.dumps(g, indent=1)); os.replace(tmp, GRANT_FILE)
    _log(f"SESSION {g['used_sessions']} of {g['max_sessions']} started")
    return None


def _log(line):
    with (GRANT_FILE.parent / "lab_grants.log").open("a", encoding="utf-8") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + line + "\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--quote"); ap.add_argument("--hours", type=float, default=8.0)
    ap.add_argument("--map", action="append"); ap.add_argument("--sessions", type=int, default=10)
    ap.add_argument("--max-seconds", type=float, default=90.0); ap.add_argument("--total-minutes", type=float, default=30.0)
    ap.add_argument("--input", action="store_true", help="the grant covers game input (default: DRY capture only)")
    ap.add_argument("--warp", action="store_true", help="the grant also covers relocation with the GM warp command "
                    "to its maps (tools/lab_warp.py; needs --input)")
    ap.add_argument("--combat", action="store_true", help="the grant also covers COMBAT (attacks; needs --input). Used "
                    "live only while COMBAT_LIVE_APPROVED is also True")
    ap.add_argument("--potions", action="store_true", help="the grant also covers HP / MP POTIONS (needs --input). Used "
                    "live only while POTIONS_LIVE_APPROVED is also True")
    ap.add_argument("--native", action="store_true", help="the grant also covers the NATIVE R-B8 pre-pass. Used live "
                    "only while NATIVE_LIVE_APPROVED is also True")
    ap.add_argument("--show", action="store_true"); ap.add_argument("--revoke", action="store_true")
    a = ap.parse_args(argv)
    if (a.combat or a.potions) and not a.input:
        print("--combat / --potions need --input (they press keys): nothing written"); return 2
    if a.show:
        print(GRANT_FILE.read_text() if GRANT_FILE.exists() else "no lab grant"); return 0
    if a.revoke:                          # ends EVERYTHING: running batch sessions re-check every second and stop
        for f in (GRANT_FILE, OPERATOR_FILE):
            if f.exists():
                f.unlink(); _log(f"REVOKED {f.name}")
        print("lab grant revoked; running lab batch sessions stop within about a second"); return 0
    if not a.quote or not a.quote.strip() or not a.map:
        print("--quote (the user's approval, verbatim) and --map are required"); return 2
    now, hours = time.time(), max(0.0, min(a.hours, MAX_HOURS))
    caps = [c for c in CAPABILITIES if getattr(a, c)]
    g = dict(quote=a.quote.strip(), granted_at=now, expires_at=now + hours * 3600, maps=a.map, input=bool(a.input),
             warp=bool(a.warp and a.input), **{c: c in caps for c in CAPABILITIES},
             max_sessions=max(1, min(a.sessions, MAX_SESSIONS)), max_session_s=min(a.max_seconds, MAX_SESSION_S),
             max_total_min=min(a.total_minutes, MAX_TOTAL_MIN),
             mode="product, movement only" if not caps else "product, movement + " + ", ".join(caps),
             expires=time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now + hours * 3600)))
    GRANT_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = GRANT_FILE.with_name(GRANT_FILE.name + ".tmp")              # atomic: a running batch never reads half a grant
    tmp.write_text(json.dumps(g, indent=1)); os.replace(tmp, GRANT_FILE)
    _log("GRANTED " + json.dumps(g))
    print(json.dumps(g, indent=1)); return 0


if __name__ == "__main__":
    sys.exit(main())
