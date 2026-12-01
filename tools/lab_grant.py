"""Lab GRANT: the machine-checkable record of the USER's approval for agent-started (unattended) lab input.

Without a valid, unexpired grant that covers the requested map and bounds, game input is REFUSED whenever it is
started from a Claude Code agent (CLAUDECODE=1) - by tools/lab_batch.py and again by tools/smart_patrol_session.py.
From the operator's own terminal nothing changes (typed YES). The lead session writes a grant only when the user
approves in chat (the user's words are quoted); subagents can never write one (the project guard blocks it), and no
agent edits the file directly. Every write / revoke is appended to data_lab/lab_grants.log.

  python -m tools.lab_grant --quote "<the user's approval, verbatim>" --hours 8 --map 100040000 --sessions 10 \
         --max-seconds 90 --total-minutes 30
  python -m tools.lab_grant --show        python -m tools.lab_grant --revoke"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAX_HOURS, MAX_SESSIONS, MAX_SESSION_S, MAX_TOTAL_MIN = 12.0, 20, 300.0, 60.0


def path():
    return Path(os.environ.get("MSBOT_LAB_GRANT_FILE") or ROOT / "data_lab" / "lab_authorization.json")


def check(map_id, sessions=1, max_seconds=0.0, total_minutes=0.0, now=None):
    """None if a valid grant covers this request, else why not (fail closed)."""
    p = path()
    try:
        g = json.loads(p.read_text())
    except FileNotFoundError:
        return "no lab grant: unattended input needs the user's approval (tools/lab_grant.py)"
    except Exception as e:
        return f"unreadable lab grant ({e!r})"
    now = time.time() if now is None else now
    try:
        if not g.get("quote"):
            return "lab grant without the user's approval text"
        if now >= float(g["expires_at"]) or float(g["expires_at"]) - float(g["granted_at"]) > MAX_HOURS * 3600:
            return "lab grant expired (or longer than the maximum)"
        if str(map_id) not in [str(m) for m in g["maps"]]:
            return f"lab grant does not cover map {map_id}"
        if sessions > int(g["max_sessions"]) or max_seconds > float(g["max_session_s"]) \
                or total_minutes > float(g["max_total_min"]):
            return "request exceeds the lab grant's bounds"
    except (KeyError, TypeError, ValueError) as e:
        return f"invalid lab grant ({e!r})"
    return None


def _log(line):
    with (path().parent / "lab_grants.log").open("a", encoding="utf-8") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + line + "\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--quote"); ap.add_argument("--hours", type=float, default=8.0)
    ap.add_argument("--map", action="append"); ap.add_argument("--sessions", type=int, default=10)
    ap.add_argument("--max-seconds", type=float, default=90.0); ap.add_argument("--total-minutes", type=float, default=30.0)
    ap.add_argument("--show", action="store_true"); ap.add_argument("--revoke", action="store_true")
    a = ap.parse_args(argv)
    p = path()
    if a.show:
        print(p.read_text() if p.exists() else "no lab grant"); return 0
    if a.revoke:
        if p.exists():
            p.unlink(); _log("REVOKED")
        print("lab grant revoked"); return 0
    if not a.quote or not a.map:
        print("--quote (the user's approval, verbatim) and --map are required"); return 2
    now = time.time()
    g = dict(quote=a.quote, granted_at=now, expires_at=now + min(a.hours, MAX_HOURS) * 3600, maps=a.map,
             max_sessions=min(a.sessions, MAX_SESSIONS), max_session_s=min(a.max_seconds, MAX_SESSION_S),
             max_total_min=min(a.total_minutes, MAX_TOTAL_MIN), mode="product, movement only",
             expires=time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now + min(a.hours, MAX_HOURS) * 3600)))
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(g, indent=1))
    _log("GRANTED " + json.dumps(g))
    print(json.dumps(g, indent=1)); return 0


if __name__ == "__main__":
    sys.exit(main())
