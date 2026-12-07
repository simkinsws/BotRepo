"""Smart Patrol stage 1: READ-ONLY live dry run. Decisions are computed on the live observation stream and LOGGED;
nothing is sent - this module never imports or calls msbot.farm.input and has no action sink.

DryRun runs in its own thread (like R-B8 diagnostics): every interval it reads the newest worker result (engine
Observation + picture), the newest R-B8 result for the identified map, registers the frozen geometry on the minimap
(existing registration, RegistrationOffset) and ticks the Controller. Enabled only by the launcher environment
variable MSBOT_SMART_PATROL_DRY=1 AND while R-B8 diagnostics run (R-B8 = the monster source); no UI.
Log: <data>/smart_patrol_runs/<timestamp>/decisions.jsonl (+ summary.json on stop). In a dry run the human moves
the character, so latched stops (e.g. a manual level change) are logged and the controller is reset after
RESET_AFTER_S to keep observing - never in a real run."""
import json
import logging
import statistics
import threading
import time
from pathlib import Path

from ..farm.config import FarmConfig
from .controller import Controller, SmartPatrolConfig
from .localize import RegistrationOffset, reference_marker
from .monster_source import NO_PICTURE_T, from_rb8

log = logging.getLogger("msbot.smart_patrol")
RESET_AFTER_S = 3.0
RES_EVERY_S = 1.0


def _ram_mb():
    try:
        from rb8.diagnostics import _process_ram_mb
        return _process_ram_mb()
    except Exception:
        return None


def q(v, p):
    v = sorted(v); return round(v[min(len(v) - 1, int(p * len(v)))], 3) if v else None


class DryRun:
    def __init__(self, catalog, out_root, farm_cfg=None, interval_s=0.1):
        self.catalog, self.out_root, self.interval = catalog, Path(out_root), interval_s
        self.farm_cfg = farm_cfg or FarmConfig()
        self._thread = None; self._stop = threading.Event(); self.dir = None
        self.map_id = None; self.ctl = None; self.reg = None; self.latched_t = None
        self.stats = None

    # ------------------------------------------------------------------ lifecycle
    @property
    def running(self):
        return self._thread is not None

    def start(self, get_result, get_rb8, get_map_id):
        if self._thread is not None:
            return
        self.dir = self.out_root / time.strftime("%Y%m%d-%H%M%S"); self.dir.mkdir(parents=True, exist_ok=True)
        self._fh = open(self.dir / "decisions.jsonl", "w", encoding="utf-8")
        self.stats = dict(ticks=0, states={}, loc={}, ages=[], tick_ms=[], cpu_thread=[], cpu_proc=[], ram=[],
                          latches=[], climbs=0, maps=set(), t0=time.monotonic())
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, args=(get_result, get_rb8, get_map_id), daemon=True,
                                        name="smart-patrol-dry")
        self._thread.start(); log.info("Smart Patrol DRY RUN started (decisions logged, nothing sent) -> %s", self.dir)

    def stop(self):
        if self._thread is None:
            return
        self._stop.set(); self._thread.join(timeout=3); self._thread = None
        self._fh.close(); (self.dir / "summary.json").write_text(json.dumps(self.summary(), indent=1))
        log.info("Smart Patrol DRY RUN stopped: %s", self.summary())

    # ------------------------------------------------------------------ work
    def _for_map(self, mid):
        if mid == self.map_id:
            return self.ctl is not None
        self.map_id, self.ctl, self.reg = mid, None, None
        if mid is None or not self.catalog.has(mid):
            return False
        e = self.catalog.maps[mid]; root = Path(self.catalog.root)
        from . import map_data                    # the map's WZ semantics (scale, ladder / foothold flags) when known
        geo, farm_cfg, _ = map_data.load(self.catalog, mid, self.farm_cfg)
        self.ctl = Controller(geo, farm_cfg, SmartPatrolConfig(enabled=True))
        self.reg = RegistrationOffset(root / e["json"], root / e["png"]); self.stats["maps"].add(mid)
        return True

    def _run(self, get_result, get_rb8, get_map_id):
        last_fid, res_t = None, time.monotonic(); cpu0, th0 = time.process_time(), time.thread_time()
        while not self._stop.wait(self.interval):
            try:
                r = get_result()
                if r is None or r.obs.frame_id == last_fid:
                    continue
                last_fid = r.obs.frame_id
                self.tick(r, get_rb8(), get_map_id(), time.monotonic())
                now = time.monotonic()
                if now - res_t >= RES_EVERY_S:
                    cpu, th = time.process_time(), time.thread_time()
                    self.stats["cpu_proc"].append((cpu - cpu0) / (now - res_t))
                    self.stats["cpu_thread"].append((th - th0) / (now - res_t))
                    ram = _ram_mb()
                    if ram is not None:
                        self.stats["ram"].append(ram)
                    self._w({"k": "res", "t": round(now - self.stats["t0"], 1), "cpu_process_cores": round(self.stats["cpu_proc"][-1], 2),
                             "cpu_smart_patrol_thread": round(self.stats["cpu_thread"][-1], 3), "ram_mb": ram})
                    res_t, cpu0, th0 = now, cpu, th
            except Exception:                                   # read-only diagnostics: never break the app
                log.exception("Smart Patrol dry run tick failed")

    def tick(self, r, rb8_result, map_id, now):
        """one decision on one live result; returns the logged record (also used by tests)."""
        st = self.stats; t0 = time.perf_counter()
        rec = {"k": "dec", "t": round(now - st["t0"], 3), "frame": r.obs.frame_id, "map": map_id}
        if not self._for_map(map_id):
            rec.update(state="PAUSED", reason="no verified map identity with catalog geometry" if map_id is None or
                       self.catalog is None or not self.catalog.has(map_id) else "no geometry")
            return self._done(rec, t0)
        if self.latched_t is not None and now - self.latched_t >= RESET_AFTER_S:
            self.ctl.reset(); self.latched_t = None; rec["reset"] = True                 # dry run only
        mm = r.obs.minimap
        crop = None
        if mm is not None and r.image is not None:
            x1, y1, x2, y2 = (int(v) for v in mm.rect); crop = r.image[y1:y2, x1:x2]
        off = self.reg(crop) if crop is not None else None
        obs = reference_marker(r.obs, r.image, self.reg, off)            # map art left out (confirmed reference only)
        mv = from_rb8(rb8_result) if rb8_result is not None and rb8_result.map_id == map_id else None
        it = self.ctl.tick(obs, off, mv, now)
        aged = mv is not None and mv.picture_t > NO_PICTURE_T           # unknown capture time: no age (I1, statistics)
        L = self.ctl.last_loc if it.state != "LATCHED" else None
        if L is not None:
            st["loc"][L.status] = st["loc"].get(L.status, 0) + 1
        rec.update(loc=None if L is None else [L.status, L.platform, None if L.x is None else round(L.x, 2), L.rope, L.reason],
                   state=it.state, action=it.action, reason=it.reason, platform=it.platform,
                   would_send=it.action if it.state not in ("PAUSED", "LATCHED") else None,
                   leg=None if it.leg is None else [it.leg.rope, it.leg.direction, it.leg.to],
                   level_change=it.accepted_level_change, marker=obs.marker,
                   offset=None if off is None else [off[0], off[1], round(off[2], 3)],
                   height=self.ctl.loc.height(), monsters=None if mv is None else len(mv.monsters),
                   monster_age_ms=None if not aged else round(mv.age(now) * 1000),
                   obs_age_ms=round((now - r.obs.t) * 1000))
        if aged:
            st["ages"].append(mv.age(now))
        if it.state == "LATCHED" and self.latched_t is None:
            self.latched_t = now; st["latches"].append(it.reason)
        if it.accepted_level_change:
            st["climbs"] += 1
        return self._done(rec, t0)

    def _done(self, rec, t0):
        st = self.stats; ms = (time.perf_counter() - t0) * 1000; rec["tick_ms"] = round(ms, 2)
        st["ticks"] += 1; st["tick_ms"].append(ms); st["states"][rec["state"]] = st["states"].get(rec["state"], 0) + 1
        self._w(rec)
        return rec

    def _w(self, d):
        if getattr(self, "_fh", None) is not None and not self._fh.closed:
            self._fh.write(json.dumps(d, default=str) + "\n"); self._fh.flush()

    def summary(self):
        st = self.stats
        if not st:
            return {}
        n = max(1, st["ticks"])
        return dict(seconds=round(time.monotonic() - st["t0"], 1), ticks=st["ticks"], maps=sorted(st["maps"]),
                    states={k: round(v / n, 3) for k, v in st["states"].items()},
                    localisation={k: round(v / n, 3) for k, v in st["loc"].items()},
                    monster_picture_age_s=dict(median=q(st["ages"], .5), p95=q(st["ages"], .95)),
                    tick_ms=dict(median=q(st["tick_ms"], .5), p99=q(st["tick_ms"], .99), max=q(st["tick_ms"], 1.0)),
                    cpu_smart_patrol_thread=dict(mean=round(statistics.mean(st["cpu_thread"]), 3) if st["cpu_thread"] else None),
                    cpu_process_cores=dict(mean=round(statistics.mean(st["cpu_proc"]), 2) if st["cpu_proc"] else None),
                    ram_mb=dict(first=st["ram"][0] if st["ram"] else None, max=max(st["ram"]) if st["ram"] else None,
                                last=st["ram"][-1] if st["ram"] else None),
                    latches=st["latches"][:20], accepted_climbs=st["climbs"], log=str(self.dir))
