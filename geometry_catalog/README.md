Generic static map GEOMETRY CATALOG (D50) for the Cosmic lab's PASSIVE geometry layer - display only.

- `source/` - map data as received: any folder layout, `<map id>.json` + `<map id>.png` (the FILE name is the map id;
  folder names are ignored, mismatches are only reported). Current content: the 8 samples from
  C:/GIT/sprite_check/map_geometry_research (originals untouched; 4 source folders are swapped). Provided by a friend;
  permission to use them in this project confirmed by the user; exact source version unknown.
  Format: minimap pixels (w, h = minimap size); floors = foothold segments [x1, y1, x2, y2]; ropes = [x, y_top,
  y_bottom, kind].
- `titles/<client>/<map id>.png` - optional minimap title evidence, cut from a LOSSLESS frame of that client. Only
  maps with title evidence can be identified and drawn over the game; the others are geometry-only previews.
  cosmic/104040000 = lab_titles/henesys_hunting_ground_1.png; cosmic/104040001 = raw crop of 2026-11-27
  (sprite_check/d50_raw, validated in f1f2_validation). classic/<id> (0.1.7 C3) = maps/<pack>/title.png, byte-identical,
  ONLY for the maps whose Classic identity was verified offline on stored Classic recordings (tools/link_packs.py
  CLASSIC_VERIFIED; evidence C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/poc_out/v017_classic_compat/README.md, C3).
- `catalog.json` - GENERATED: `python tools/geometry_catalog.py build` (or automatically when the geometry toggle is
  switched on and the files changed). Never edit it by hand. `check` reports a stale index and invalid maps;
  `preview <id>` renders a map's geometry over its own minimap image.
No offsets are stored anywhere: the position on the live minimap is always measured (registration).
- `map_names.json` - GENERATED Cosmic v83 map names (`python tools/map_names.py import`) from `names_source/Map.img.xml`
  (stored unchanged; URL, pinned revision and SHA-256 in `names_source/SOURCE.json`). 4,416 ids, 9 digits. Descriptive
  metadata only - NOT map identity; independent of geometry; joined by id at `build`. A map without a known name is
  still imported and previewable ("Unknown map <id>"). Search: `python tools/geometry_catalog.py search <text>`.
- `title_bands/<client>/<map id>.png` - lossless reference title band (the area above the minimap) of each built-in
  title, cut from existing lab frames (sprite_check/map_titles_validation/make_bands.py). Used by the self-service
  calibration (msbot/map_titles.py) to check that a NEW title is not also accepted on another map's screen.
  classic/<id> (0.1.7 C3): cut from the first stored Classic recording frame its title matches (the C3 evidence
  script c3_install_titles.py).
- User title calibrations are NOT stored here: they live in the local data folder (data_lab/map_titles/<client>/<id>/)
  and only CONFIRMED ones are used, next to (or instead of) the built-in evidence.
- `pack_links.json` - GENERATED (`python tools/link_packs.py`; `--check` verifies): links each legacy map pack
  (`maps/<pack>/`) to its CLIENT-SCOPED identity (client, game map id). Linked only with exact, unique name + street in
  map_names.json AND Cosmic title evidence (lab_titles); "verified" when that title is byte-identical to the built-in
  catalog title. Everything else is listed as unresolved with candidates and reason. Classic (0.1.7 C3): linked only
  for a pack in CLASSIC_VERIFIED whose Cosmic link names the same id and whose catalog Classic title is the pack's own;
  every other pack is listed under classic_unlinked with the reason (Classic pack titles stay the fallback). A link
  implies nothing about geometry, configuration or operational support; pack metadata stays in maps/<pack>/map.json.
- WZ semantics (`enrichment/`, the catalog's "wz") are the COSMIC client's data: Catalog.scale / ladders / floor_flags /
  field_limit / x_extent / enrichment give None (unknown) when another client is named (0.1.7, WZ_CLIENTS).
