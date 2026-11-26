# Phase 2 status: Global Monster Library in the product

Branch `phase2-global-library` (from `map-drafts` 5c9adaa). Last working configuration before Phase 2: tag
**`pre-phase2`** (= 5c9adaa).

## Done
| WP | What | Commit |
|---|---|---|
| 1+2 | `library/` v1: 15 templates = 10 looks, each with `template.json` (label, game names, default settings, status, provenance, known limitations) and `photo.png`; SHA-256 `manifest.json`; stored byte for byte (`.gitattributes`). `msbot/library.py` loads and resolves templates. `map.json` entries `{name, template, overrides}`; per-template thresholds plus optional map-level overrides. **Old packs with their own templates still load.** All 9 packs converted; per-pack template copies removed. | 2142248, 25ab14b |
| 3 | `msbot/migrate.py`: one-time, verified full backup of `data_maps` (`data_maps.bak-phase2-library-<time>`) before the first start, recorded in `data_maps/migrations.json`. Repeatable; a failed backup changes nothing and the bot does not open a map. Profiles need no rewrite: monster names are unchanged, so choices, learned HP-bar heights, edges, keys, character and user-added monsters are kept (tested). | 40b1470 |
| 4 | Modern UI: profile combo and "New setup" removed from the Monsters page; the map is the setup. The classic window keeps its dropdown. Screenshots: `monsters_before.png`, `monsters_after.png`, `monsters_after_map_mode.png`. | 032811b |
| 5 | `tools/bench_monsters.py`: the engine's real monster stage (band plus coarse pre-pass) on local recordings; `bench_before.json` / `bench_after.json`. | (this commit) |

## Pack changes (as approved)
- **Live-tested packs** (Perion Street Corner, Forest of Wisdom): settings and template pixels identical to before.
  Thresholds are pinned (Perion `dark_stump` 0.88; learned HP-bar heights kept as overrides). Pack versions
  unchanged.
- **Draft packs:** use the L1 thresholds for `shroom`, `dark_stump`, `snail_green` (0.80); version +1.
  - Henesys Hunting Ground I gains Orange Mushroom (5 poses, one monster), Shroom, Stump and Blue Snail.
  - Forest South of Ellinia gains Green Snail.
- **Equivalence tests** (`tests/test_library.py`) compare every pack with the pre-Phase 2 snapshot.

## Benchmark: monster stage per search, 1366×768 Classic frames, band of 270 rows × full width (D18)
Bounded parallel search, 3 threads (`MSBOT_MONSTER_THREADS`; 1 = sequential). Identical results: **2,214
comparisons on 123 real frames, 0 differences** (permanent test `tests/test_parallel_monsters.py`).

| Pack | Species | Before, sequential: median / p95 / CPU per search | Phase 2, 3 threads: median / p95 / CPU per search |
|---|---|---|---|
| Perion Street Corner (tested) | 3 | 50.5 / 175 / 100 ms | **23.2 / 96 / 99 ms** |
| Forest of Wisdom (tested) | 3 | 52.3 / 156 / 82 ms | **26.1 / 102 / 105 ms** |
| Forest South of Ellinia (draft) | 5 | 87.6 / 268 / 135 ms | **47.3 / 161 / 176 ms** |
| Henesys Hunting Ground I (draft) | 12 | 212.6 / 644 / 331 ms | **104.1 / 371 / 452 ms** (target 95–110 ms) |

- p95 includes the engine's periodic exact check.
- 4 threads gave 96 ms on Henesys for about 15 % more CPU, so 3 threads were chosen.
- All Orange Mushroom poses stay enabled.
- The library loads in 0.02 s.

## Cosmic lab (`run_modern_lab.cmd`)
- **Setup:**
  - 800×600, data folder `data_lab`;
  - Cosmic minimap titles in `lab_titles/` (Henesys Hunting Ground I, Forest South of Ellinia, Perion Street
    Corner), made with `tools/lab_title.py`; Classic packs untouched;
  - a recognised map gets the normal map guard;
  - an unconfirmed map allows Dry run only (warning), with no input engine; Walk/Attack refused or stopped;
  - normal launchers unchanged.
- **Calibration** (2026-11-26, `data_lab` only): head template facing left and right (both detected at 1.000, correct
  facing), feet 63 px, HP and MP bars (100 % read correctly). Done with the existing profile API on 2 read-only
  frames; the user turned the character once.

## Read-only Practice verification in Cosmic (2026-11-26, Henesys Hunting Ground I)
- **Lab app:** Practice started and stopped by the user. The farm loop ran in `dry_run`; no map-guard warning, so
  the map was confirmed by its lab title.
- **Headless check, 60 s, 377 frames:** the same components (PerceptionEngine + FarmLoop dry_run, no input
  engine) with the `data_lab` setup.
  - Map confirmed in 38 of 38 checks; character found in 377 of 377 frames.
  - Monsters recognised: Blue Snail (338 frame-observations), red snail "snail" (389), Shroom (358).
  - Dry-run decisions included "would walk left/right"; nothing was sent.
  - Monster stage at 800×600: 72 ms median, 297 ms p95.
  - The planner was mostly PAUSED with **"game window is not in front"**: the existing safety pause, because the bot
    or terminal was in front. That is correct behaviour.
- **Offline lab recognition on saved v83 recordings:** Perion Street Corner 60/60, Forest South of Ellinia 60/60;
  Henesys Hunting Ground II (no pack) correctly not recognised 60/60.

## Known limitations (carried forward, not fixed: D30/D32)
- **Cosmic minimap:** several yellow dots make the player marker AMBIGUOUS. This affects edges and map-position
  search in the lab, not monster recognition.
- **Live Practice in Cosmic was done on one map** (Henesys Hunting Ground I). The other two lab maps were checked
  offline only.
- **The white-face Orange Mushroom was not seen** in the live Henesys Hunting Ground I check; none were in the
  searched band.
- **Inherited from L1:** the bridge snail miss; `red_snail` + `snail_perion` double boxes; limited cross-map
  validation.
- **CPU:** the parallel search uses about 1.0–1.4× the CPU per search of the sequential one, spread over up to
  about 3 cores.

## Tests
- `.venv-ui`: 340 OK (1 skipped).
- `.venv`: 323 OK (48 skipped).
- Before Phase 2: 318 / 301. New test files: `test_library`, `test_migrate`, `test_lab`, `test_parallel_monsters`.
