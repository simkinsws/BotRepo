"""Monster-stage benchmark (read-only, offline): the engine's real monster search (band around the character's feet,
coarse pre-pass with its periodic exact check) on recorded 1366x768 frames, per map pack.
  python tools/bench_monsters.py [--maps DIR] [--repeat N] [--json OUT]
--maps: pack folder to measure (default maps/; e.g. a checkout of tag pre-phase2 for the 'before' numbers).
Search region (D18): rows feet-band_up ... feet+100 of the full frame width; feet = the typical monster feet row of
each recording (FEET), since the recordings have no calibrated character. Frames are local recordings, not in Git."""
import argparse
import glob
import json
import statistics
import sys
import time
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from msbot import library, maplib                    # noqa: E402
from msbot.config import Profile                      # noqa: E402
from msbot.engine import MON_BAND_DOWN, PerceptionEngine   # noqa: E402
from msbot.perception import monsters                    # noqa: E402

CL = "research/l1_coverage/classic"
REC = {  # pack: (frames, feet row)
    "perion_street_corner": (sorted(glob.glob(str(ROOT / "tests/fixtures/live/perion_*.png")))
                             + [str(ROOT / "live_runs/live_first.png")], 540),
    "forest_of_wisdom": (sorted(glob.glob(str(ROOT / "live_runs/setup_forest_of_wisdom/*.png"))), 424),
    "henesys_hunting_ground_1": (sorted(glob.glob(str(ROOT / CL / "dev_hhg1_omw_stump/frame_*.png")))[::3], 550),
    "forest_south_of_ellinia": (sorted(glob.glob(str(ROOT / CL / "val_ellinia_south/frame_*.png")))[:90], 548),
}


def bench(pack, files, feet, repeat):
    prof = Profile(name=pack.id, monsters=pack.monsters, templates=pack.templates)
    ims = [im for f in files if (im := cv2.imread(f)) is not None]
    eng = PerceptionEngine(prof)
    band = (max(0, feet - eng._band_up(prof)), min(768, feet + MON_BAND_DOWN))
    ms, cpu, found = [], [], 0
    for _ in range(repeat):
        for im in ims:
            t, c = time.perf_counter(), time.process_time(); mons, _, _ = eng._monsters(im, prof, band)
            ms.append((time.perf_counter() - t) * 1000); cpu.append((time.process_time() - c) * 1000); found += len(mons)
    ms.sort()
    return {"frames": len(ims), "species": len(prof.monsters), "band_rows": band, "median_ms": round(statistics.median(ms), 1),
            "p95_ms": round(ms[int(0.95 * (len(ms) - 1))], 1), "boxes_per_frame": round(found / len(ms), 2),
            "coarse_ok": eng.coarse_ok, "cpu_ms_per_search": round(statistics.mean(cpu), 1),
            "cores_busy": round(sum(cpu) / sum(ms), 2), "threads": monsters._workers()}


if __name__ == "__main__":
    a = argparse.ArgumentParser(); a.add_argument("--maps", default=None); a.add_argument("--repeat", type=int, default=3)
    a.add_argument("--json"); o = a.parse_args()
    t = time.perf_counter(); lib = library.load_library(); load_s = time.perf_counter() - t
    packs = {p.id: p for p in maplib.load_packs(o.maps, lib)}
    out = {"library_load_s": round(load_s, 3), "library_templates": len(lib), "packs": {}}
    for pid, (files, feet) in REC.items():
        if pid in packs and files:
            r = bench(packs[pid], files, feet, o.repeat); out["packs"][pid] = r
            print(f"{pid:26s} {r['species']:2d} species  {r['frames']:3d} frames  rows {r['band_rows']}  "
                  f"median {r['median_ms']:6.1f} ms  p95 {r['p95_ms']:6.1f} ms  boxes/frame {r['boxes_per_frame']}"
                  f"  coarse {'on' if r['coarse_ok'] else 'OFF (exact search)'}  cpu {r['cpu_ms_per_search']} ms/search"
                  f" ({r['cores_busy']} cores busy, {r['threads']} threads)")
    print(f"library load {out['library_load_s']} s ({out['library_templates']} templates)")
    if o.json:
        Path(o.json).write_text(json.dumps(out, indent=1))
