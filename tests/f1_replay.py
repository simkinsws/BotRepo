"""F1 test helper: replay a RECORDED lab session (open loop) through the controller in its COMBAT configuration, with
the monsters the session itself recognised - rebuilt from the F0 funnel log (each recognised monster's map position,
logged on the planner's FARM ticks; screen positions recovered with the same rule that produced them). Sessions
recorded from F0 on only (the funnel is needed). No game, no keys: decisions only.

Open loop: the recorded character never follows the replay's decisions, so only the decisions up to the first
divergence from the live run are comparable - after a different decision the frames belong to another run."""
import json
from pathlib import Path

from msbot import geometry_catalog as GC
from msbot.farm.config import FarmConfig
from msbot.observation import CaptureStatus, MonsterObs, Observation, PlayerObs, Status, VitalObs
from msbot.smart_patrol import geograph
from msbot.smart_patrol.controller import Controller, SmartPatrolConfig
from msbot.smart_patrol.executor import SessionLimits
from msbot.smart_patrol.monster_source import MonsterView

ROOT = Path(__file__).resolve().parents[1]
B0_FSOE = ROOT / "data_lab/lab_batches/batch_20261203-124219/s01/session_20261203-124220"
B0_HHG2 = ROOT / "data_lab/lab_batches/batch_20261203-124745/s01/session_20261203-124746"
B1_S1 = ROOT / "data_lab/lab_batches/batch_20261203-142438/s01/session_20261203-142440"
B1_S2 = ROOT / "data_lab/lab_batches/batch_20261203-142438/s02/session_20261203-142945"
FEET = 450.0                                   # the replay's character feet (screen y), as in the movement replays


def rows(d):
    return [r for r in map(json.loads, (d / "session.jsonl").read_text(encoding="utf8").splitlines())
            if "t" in r and ((r.get("offset") and r.get("marker")) or str(r.get("sent", "")).startswith("character missing"))]


def views(ctl, rs):
    """{row index: MonsterView} rebuilt from the funnel log (FARM ticks only)."""
    sc = ctl.farm_cfg.screen_px_per_minimap_px
    out = {}
    for k, r in enumerate(rs):
        f = r.get("funnel")
        if not f or f.get("rec") is None or f.get("movement_only"):
            continue
        loc, p = r.get("loc") or [], r.get("platform")
        if p is None or len(loc) < 3 or loc[2] is None:
            continue
        x0, y0 = loc[2], ctl.world.surface_y(p, loc[2])
        mons = tuple(MonsterObs("m", r["player_x"] + (gx - x0) * sc, FEET + (gy - y0) * sc,
                                (0, 0, 1, 1), 0.9, "left") for gx, gy, _ in f.get("mons") or ())
        out[k] = MonsterView("rb8", True, mons, r["t"] - (f.get("age") or 0) / 1000.0, f.get("fid", -1))
    return out


def replay(d, map_id, goals=True, until=None, **kw):
    """[(row, intent)] of the controller in the combat product configuration (goals on / off; kw: other switches)."""
    ctl = Controller(geograph.load(GC.ROOT / GC.Catalog(GC.ROOT).maps[map_id]["json"]), FarmConfig(),
                     SmartPatrolConfig(enabled=True, movement_only=False, monster_goals=goals, **kw))
    rs = rows(d)
    vs = views(ctl, rs)
    out, mv = [], None
    for k, r in enumerate(rs):
        if until is not None and r["t"] > until:
            break
        if not r.get("offset") or r.get("player_x") is None:      # (M5: a row without a recognised character - a
            ctl.interrupt_observation(keep_s=SessionLimits().stale_s); continue   # LOCATED one - as a missing frame)
        mv = vs.get(k, mv)
        o = Observation(frame_id=k, t=r["t"], capture=CaptureStatus.OK, foreground=True,
                        player=PlayerObs(r["player_x"], FEET, (int(r["player_x"]) - 7, 390, int(r["player_x"]) + 8, 405),
                                         1.0, "left"),
                        player_status=Status.OK, marker=tuple(r["marker"]), marker_status=Status.OK, hp=VitalObs(100.0))
        sr = r.get("screen_rope")
        it = ctl.tick(o, (r["offset"][0], r["offset"][1], 0.9), mv, r["t"], lambda leg, sr=sr: sr and sr.get("x"))
        out.append((r, it))
    return ctl, out
