"""Test / QA helper (not a test): run an existing single-process harness with the Restricted Patrol Area ON over the
WHOLE map (area.WHOLE_MAP: every platform allowed, every clip = the platform's own span). The identity proof
(RESTRICTED_PATROL_AREA_RUNTIME_DESIGN.md section 4.4) requires such a run to equal the OFF run tick for tick.

  install()  every Controller built afterwards in THIS process gets patrol_area=WHOLE_MAP (a config that already has an
             area keeps it; strict validation / no recovery still build no policy, as in the product);
  python -m tests.patrol_area_whole <script.py> [args...]
             install(), then run the script as __main__ (e.g. the replay identity dump). Run it from the repository root
             whose code is tested, with the script's REPO pointing at the same checkout.

Multiprocessing workers (spawn) do NOT inherit the patch: a pooled harness sets the area itself, e.g. after its
profile.product(...) call: cfg = dataclasses.replace(cfg, patrol_area=msbot.smart_patrol.area.WHOLE_MAP)."""
import runpy
import sys
from dataclasses import replace

from msbot.smart_patrol import area as AREA
from msbot.smart_patrol import controller as C

_ORIGINAL = C.Controller.__init__


def install():
    if getattr(C.Controller.__init__, "whole_map", False):
        return

    def init(self, geojson, farm_cfg, cfg=C.SmartPatrolConfig(), *a, **kw):
        if cfg.patrol_area is None:
            cfg = replace(cfg, patrol_area=AREA.WHOLE_MAP)
        _ORIGINAL(self, geojson, farm_cfg, cfg, *a, **kw)

    init.whole_map = True
    C.Controller.__init__ = init


def uninstall():
    C.Controller.__init__ = _ORIGINAL


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    install()
    script = sys.argv[1]
    sys.argv = sys.argv[1:]
    runpy.run_path(script, run_name="__main__")
