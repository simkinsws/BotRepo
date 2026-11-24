"""Gate A dry run: replay a recorded session (live_runs/<id>/observations.jsonl) through the planner. No input.

Monster feet are recomputed with the CURRENT profile's feet offsets (recordings keep the boxes). Each decision is
made at the moment the observation was really available (capture time + recorded perception time).
Usage: .venv\\Scripts\\python.exe tools\\replay_planner.py live_runs\\20261121-204904 [--profile perion_live]"""
import argparse
import json
import sys
from collections import Counter
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from msbot.config import ConfigStore  # noqa: E402
from msbot.farm.config import load_farm  # noqa: E402
from msbot.farm.planner import Planner, State, allowed_dy, inside  # noqa: E402
from msbot.observation import (CaptureStatus, MinimapObs, MonsterObs, Observation, PlayerObs, Status,  # noqa: E402
                               VitalObs)


def obs_from_dict(d, feet=None):
    feet = feet or {}
    p = PlayerObs(**{**d["player"], "box": tuple(d["player"]["box"])}) if d.get("player") else None
    mons = tuple(MonsterObs(**{**m, "box": tuple(m["box"]),
                               "feet_y": float(m["box"][1] + feet[m["name"]]) if m["name"] in feet else m["feet_y"]})
                 for m in d.get("monsters", []))
    mm = MinimapObs(tuple(d["minimap"]["rect"]), d["minimap"]["source"], d["minimap"]["age_s"]) if d.get("minimap") else None
    kw = {k: d[k] for k in ("frame_id", "t", "capture_detail", "foreground", "player_detail", "monsters_detail",
                            "monsters_fresh", "monsters_frame_id", "monsters_age_s", "minimap_detail", "marker_detail",
                            "hp_detail", "mp_detail") if k in d}
    return Observation(capture=CaptureStatus(d["capture"]), frame_size=tuple(d["frame_size"]), player=p,
                       player_status=Status(d["player_status"]), monsters=mons, monsters_status=Status(d["monsters_status"]),
                       minimap=mm, minimap_status=Status(d["minimap_status"]),
                       marker=tuple(d["marker"]) if d.get("marker") else None, marker_status=Status(d["marker_status"]),
                       hp=VitalObs(**d["hp"]) if d.get("hp") else None, hp_status=Status(d["hp_status"]),
                       mp=VitalObs(**d["mp"]) if d.get("mp") else None, mp_status=Status(d["mp_status"]), **kw)


def replay(run_dir, profile, farm):
    feet = {m.name: m.feet_offset for m in profile.monsters}
    planner = Planner(farm); out = []
    src = Path(run_dir)
    if src.suffix == ".gz":
        import gzip
        lines = gzip.open(src, "rt", encoding="utf-8")
    else:
        lines = open(src / "observations.jsonl", encoding="utf-8")
    for line in lines:
        d = json.loads(line)
        o = obs_from_dict(d, feet)
        now = o.t + (d.get("perception_ms", 0) + 2) / 1000.0
        out.append((o, planner.decide(o, now)))
    return out


def targetable(o, m, farm):
    """Inside the farming edges (estimated map x), or already within attack range - the planner's own rule."""
    if o.marker is None or (farm.left_bound is None and farm.right_bound is None):
        return True
    dx = m.x - o.player.x
    return abs(dx) <= farm.attack_range_px or inside(farm, o.marker[0] + dx / farm.screen_px_per_minimap_px)


def check_invariants(pairs, farm):
    """Safety rules every decision must satisfy. Returns a list of violations (empty = pass)."""
    bad, last_attack, last_dir = [], None, None
    for o, d in pairs:
        if d.action is not None:
            if o.player is None:
                bad.append((o.frame_id, "action without character"))
            if not o.monsters_fresh and not o.monster_bars:
                bad.append((o.frame_id, "action on a cached monster list"))
            if d.state == State.SEARCH:
                if [m for m in o.monsters if abs(m.feet_y - o.player.feet_y) <= allowed_dy(farm, m.x - o.player.x)
                        and targetable(o, m, farm)]:
                    bad.append((o.frame_id, "SEARCH although a monster is on the platform"))
                continue
            if d.target is None or abs(d.target.feet_y - o.player.feet_y) > allowed_dy(farm, d.dx):
                bad.append((o.frame_id, "target not on the character's platform"))
            same = [m for m in o.monsters if abs(m.feet_y - o.player.feet_y) <= allowed_dy(farm, m.x - o.player.x)
                    and targetable(o, m, farm)]
            if (d.target is not None and same and d.state != State.ATTACK      # ATTACK may keep the engaged target
                    and abs(d.dx) > min(abs(m.x - o.player.x) for m in same) + farm.switch_margin_px + 1e-6):
                # (the planner keeps a committed side unless the other side is nearer by > switch_margin_px)
                bad.append((o.frame_id, "target is not the nearest"))
        if (d.state == State.APPROACH and last_attack is not None and o.t - last_attack <= farm.engage_hold_s
                and (d.direction != last_dir or abs(d.dx) > farm.attack_range_px + farm.follow_px)):
            # following on the side of the fight, just beyond reach, is allowed (follow_px); walking away is not
            bad.append((o.frame_id, "APPROACH to another monster while engaged"))
        if d.state == State.ATTACK:
            last_attack = o.t; last_dir = d.direction
        if d.state == State.PAUSED:
            last_attack = None
        if d.state == State.ATTACK and abs(d.dx) > farm.attack_range_px:
            bad.append((o.frame_id, "ATTACK outside range"))
        if d.state == State.APPROACH and abs(d.dx) <= farm.attack_range_px:
            bad.append((o.frame_id, "APPROACH although in range"))
    return bad


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("run"); ap.add_argument("--profile", default="perion_live")
    a = ap.parse_args()
    st = ConfigStore(); prof, _ = st.load_profile(a.profile); farm = load_farm(st.profiles_dir / a.profile)
    pairs = replay(a.run, prof, farm)
    print("states:", dict(Counter(d.state.value for _, d in pairs)))
    print("pause/wait reasons:", Counter(d.reason.split(" (")[0].split(":")[0] for _, d in pairs
                                         if d.state in (State.PAUSED, State.WAIT)).most_common(8))
    bad = check_invariants(pairs, farm)
    print("invariant violations:", len(bad), bad[:10])


if __name__ == "__main__":
    main()
