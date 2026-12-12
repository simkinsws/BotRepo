"""Smart Patrol's view of one catalog map: its geometry plus the WZ semantics the catalog knows (map coverage,
2026-12-06; msbot.wz_map, msbot.geometry_catalog). One generic rule for every map; a map without WZ semantics gets
exactly what it got before (the default scale, no ladder flags, no foothold flags) and a logged warning."""
import logging
from dataclasses import replace

from .. import wz_map as WZ
from . import geograph as GG

log = logging.getLogger("msbot.smart_patrol")
NO_FALL_DOWN = "forbidFallDown"          # the WZ foothold flag: no down-jump (drop-through) from this foothold
CANNOT_JUMP_DOWN = 0x20000               # the WZ map fieldLimit bit: no down-jump anywhere on the map (the lab server's
                                         # server/maps/FieldLimit.java names it CANNOTJUMPDOWN)


def load(catalog, mid, farm_cfg):
    """(geojson, farm_cfg, info) for catalog map `mid`.
      geojson   the catalog source file as stored, plus - only when the map has WZ semantics - "ladder" (per rope index:
                True ladder / False rope; geograph puts it on its rope objects, nothing decides on it yet) and
                "no_fall_down" (floor indexes whose WZ foothold forbids a down-jump - every floor when the map's
                fieldLimit has CANNOT_JUMP_DOWN; jumps.drop_edges plans no drop-through take-off over them) and, when
                the map's WZ foothold chain passes msbot.wz_map.wall_ends' orientation check, "wall_ends" ({floor index:
                [x1 end, x2 end]}: True where the floor continues into a WZ wall; world.World.wall_end; read only by the
                jump attacks' R1 rule). Without it every platform end stays uncertain, as before (a logged note).
      farm_cfg  screen_px_per_minimap_px = the map's WZ scale (2 ** mag) when known, else unchanged (default 16.0)
      info      what was used, for the session record: scale, its source ('wz' | 'default'), counts, notes"""
    e = catalog.maps[mid]
    j = GG.load(catalog.root / e["json"])
    scale = catalog.scale(mid)
    info = dict(scale=farm_cfg.screen_px_per_minimap_px, scale_source="default", ladders=None, no_fall_down=None,
                no_jump_down=None, wall_ends=None, notes=[])
    if scale is None:
        info["notes"].append(f"map {mid}: no WZ semantics in the catalog - map scale {farm_cfg.screen_px_per_minimap_px} "
                             f"(default), ladder and foothold flags unknown")
        log.warning(info["notes"][-1])
        return j, farm_cfg, info
    if scale != farm_cfg.screen_px_per_minimap_px:
        info["notes"].append(f"map {mid}: map scale {scale} from the WZ data replaces {farm_cfg.screen_px_per_minimap_px}")
        log.info(info["notes"][-1])
    farm_cfg = replace(farm_cfg, screen_px_per_minimap_px=scale)
    j["ladder"] = catalog.ladders(mid)
    # the map's fieldLimit: None = UNKNOWN (a schema-1 sidecar, which did not carry it; wz_map.summary). Unknown applies
    # no map-wide limit - exactly what such a map got before fieldLimit was carried (9825d69) - while the WZ data the
    # sidecar does carry (scale, ladder and foothold flags) stays in use; info says None (unknown), never False
    fl = catalog.field_limit(mid)
    no_jump_down = None if fl is None else bool(fl & CANNOT_JUMP_DOWN)
    j["no_fall_down"] = (list(range(len(j["floors"]))) if no_jump_down else
                         sorted(i for i, f in catalog.floor_flags(mid).items() if f.get(NO_FALL_DOWN)))
    if no_jump_down:
        info["notes"].append(f"map {mid}: the WZ fieldLimit forbids down-jumps on the whole map - no drop-through")
        log.info(info["notes"][-1])
    elif no_jump_down is None:
        info["notes"].append(f"map {mid}: the WZ fieldLimit is unknown (old sidecar) - no map-wide down-jump limit")
        log.warning(info["notes"][-1])
    walls, why = WZ.wall_ends(j["floors"], catalog.floor_chain(mid))
    if walls is None:
        info["notes"].append(f"map {mid}: no WZ wall data ({why}) - every platform end stays uncertain for jump attacks")
        log.warning(info["notes"][-1])
    else:
        j["wall_ends"] = walls
    info.update(scale=scale, scale_source="wz", ladders=sum(j["ladder"]), no_fall_down=len(j["no_fall_down"]),
                no_jump_down=no_jump_down, wall_ends=None if walls is None else sum(sum(w) for w in walls.values()))
    return j, farm_cfg, info
