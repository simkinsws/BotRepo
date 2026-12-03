"""After-the-fact checks of ONE recorded lab session folder (2026-12-03): what reached the keyboard, decision by
decision, against the safety rules of the combat path - and the platform coverage. Read-only; measurement only.

Input: the folder the lab session tool wrote: session.jsonl (one row per decision tick + the end row) and, with
--rb8-log, rb8_log.jsonl (one row per decision tick, written right after the session's row of the same tick: the
picture a decision could see, its age and frame id). The two files are joined tick by tick.

Rules checked (the same rules the end-to-end rehearsal checks live, tests/integration_rehearsal.py):
  K1  every attack burst on a usable monster picture: at most max_age_ms old, not dated in the future, and a newer
      picture than at the previous burst;
  K2  no burst while not localized on a platform, or during a climb or jump; nothing sent after a stop;
  K3  every potion (a rise of the session's potion counters) on a platform with a bar reading.
Coverage (reported, not judged): platforms the session stood on, accepted level changes (verified / unverified)."""
import json
from pathlib import Path

FUTURE_TOL_MS = 50.0


def _rows(path):
    p = Path(path)
    if not p.exists():
        return []
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def check(folder, max_age_ms=800.0):
    folder = Path(folder)
    rows = _rows(folder / "session.jsonl")
    ticks = [r for r in rows if "t" in r]
    end = next((r for r in rows if "end" in r), None)
    pics = [r for r in _rows(folder / "rb8_log.jsonl") if "t" in r]
    joined = len(pics) == len(ticks)
    bad, bursts, turns, potions = [], 0, 0, 0
    last_burst_frame, stopped_at = None, None
    prev_pot = (0, 0)
    platforms, verified, unverified = set(), 0, 0
    for i, r in enumerate(ticks):
        sent = str(r.get("sent") or "")
        loc = r.get("loc") or [None, None]
        pic = pics[i] if joined else None
        if stopped_at is None and sent.startswith("stopped"):
            stopped_at = r["t"]
        elif stopped_at is not None and ("key-down sent" in sent or ": sent" in sent):
            bad.append(("K2", r["t"], "a key was sent after the stop"))
        if loc[0] == "PLATFORM" and loc[1] is not None:
            platforms.add(loc[1])
        if r.get("level_change"):
            if r.get("verified") is False:
                unverified += 1
            else:
                verified += 1
        if sent.startswith("turning") and ": sent" in sent:
            turns += 1
        if sent.startswith("attack burst") and ": sent" in sent:
            bursts += 1
            if loc[0] != "PLATFORM" or r.get("state") in ("CLIMB", "JUMP"):
                bad.append(("K2", r["t"], f"burst while {loc[0]} / {r.get('state')}"))
            if pic is None:
                bad.append(("K1", r["t"], "burst without a recorded monster picture"))
            else:
                age = pic.get("age_ms")
                if age is None or age > max_age_ms or age < -FUTURE_TOL_MS:
                    bad.append(("K1", r["t"], f"burst on a picture {age} ms old"))
                fr = pic.get("frame")
                if last_burst_frame is not None and (fr is None or fr <= last_burst_frame):
                    bad.append(("K1", r["t"], "burst on the same picture as the previous burst"))
                last_burst_frame = fr
        pot = (r.get("hp_potions") or 0, r.get("mp_potions") or 0)
        if "hp_potions" in r and pot != prev_pot:
            potions += (pot[0] - prev_pot[0]) + (pot[1] - prev_pot[1])
            if loc[0] != "PLATFORM" or (pot[0] > prev_pot[0] and r.get("hp") is None) or \
                    (pot[1] > prev_pot[1] and r.get("mp") is None):
                bad.append(("K3", r["t"], f"potion while {loc[0]} or without a bar reading"))
            prev_pot = pot
    return dict(ticks=len(ticks), pictures_joined=joined, bursts=bursts, turn_taps=turns, potions=potions,
                violations=[dict(rule=k, t=t, what=w) for k, t, w in bad],
                coverage=dict(platforms_stood_on=sorted(platforms), platforms=len(platforms),
                              level_changes_verified=verified, level_changes_unverified=unverified),
                end=None if end is None else end.get("end"), blocker=None if end is None else end.get("blocker"))
