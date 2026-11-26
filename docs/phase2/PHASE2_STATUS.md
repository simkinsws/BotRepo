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

## Benchmark: monster stage per search (ms), 1366×768, band of 270 rows × full width (D18)
| Pack | Species | Before median / p95 | After median / p95 | Boxes per frame before → after |
|---|---|---|---|---|
| Perion Street Corner (tested) | 3 | 51.7 / 182 | 50.8 / 160 (15 repeats; first run 62 = noise) | 1.43 → 1.43 |
| Forest of Wisdom (tested) | 3 | 55.4 / 165 | 55.5 / 169 | 3.23 → 3.23 |
| Forest South of Ellinia (draft) | 4 → 5 | 68.3 / 205 | 85.0 / 256 | 0.66 → 2.67 |
| Henesys Hunting Ground I (draft) | 4 → 12 | 66.0 / 200 | **212.3 / 634** | **0.00 → 3.01** |

- p95 includes the engine's periodic exact check (every 10th search).
- The library loads in 0.02–0.03 s.
- Each species costs about 17 ms (coarse search) in this band, roughly independent of template size, so the time
  grows linearly with species count.

## Open blocker: Henesys Hunting Ground I monster stage is 212 ms (target ≤ 80 ms)
This is a genuine performance blocker, not a correctness problem: the stage grows with the 12 templates on that map.
Measured options (Classic dev clip):
1. **Search species in parallel threads inside `detect_monsters`** (results identical; OpenCV `matchTemplate` releases
   the GIL). Henesys: 200 → 103 ms (4 threads), 95 ms (6 threads). Ellinia: 41 ms.
2. **Default-off for the two weakest Orange Mushroom poses on this map** (`hit`, `pose2`; together 12 of 256 boxes
   on the dev clip, 4.7 %). They stay in the library and the pack, and the user can tick them. That is about
   −35 ms.

Recommended: 1 + 2 → about 80 ms expected for Henesys. Both need the user's approval:
- option 1 changes the detector's execution, not its results;
- option 2 changes a pack default.

## Second blocker: Cosmic map titles are not recognised (Practice check, deliverable 8)
- The map chooser and the map guard identify the map by its minimap title, and the packs hold **Classic** title
  images.
- On v83 lab frames, the best title scores are 0.48–0.50 (Dangerous Forest 0.84), below the required 0.90. So with
  the Classic packs, the bot would refuse to start in the Cosmic lab, or the map guard would stop it.
- Simplest proposal: a **lab launcher** `run_modern_lab.cmd`:
  - 800×600 allowed (`MSBOT_TEST_800X600=1`), with its own data folder `data_lab`;
  - the map is chosen by hand;
  - a title mismatch only **warns** in this test mode (Practice only), and never in the normal launchers.
  - No v83 metadata is mixed into the Classic packs (D11).

## Tests
- `.venv-ui`: 332 OK (1 skipped).
- `.venv`: 315 OK (48 skipped).
- Previously 318 / 301; 14 new tests (`test_library`, `test_migrate`).

## Not done yet
- **Practice check in the Cosmic lab** (deliverable 8). It depends on the lab launcher above and the user's game
  session.
