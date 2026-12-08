# rb8 - R-B8 read-only monster recognition diagnostics (Cosmic lab)

Validated research baseline (R-B8), packaged for read-only visual diagnostics through the bot's EXISTING
game-window overlay. See FROZEN_BASELINE.md for the frozen hash, evidence and guard differences.

## Use
React dashboard (lab launcher) -> Settings -> "R-B8 diagnostics (overlay, lab)" -> Turn on -> Connect / Start
(Practice). The overlay's monster boxes then come from R-B8 (original sprites + map metadata + automatic references +
persistent cache); the engine's own monster search is OFF meanwhile (one recognition at a time). Turn off -> back to
the engine. Paused automatically while a Walk mode runs. Maps without catalog geometry: calibrate their title once
with the existing "Calibrate map title..." wizard (title only).

## Pieces
| file | role |
|---|---|
| `rb8/catalog.py` | frozen catalog / references / cache (do not edit) |
| `rb8/diagnostics.py` | adapter: per-map profile + feet / centre offsets for drawing, display names + heights, background thread on the worker's latest frame |
| `msbot/engine.py` | `PerceptionEngine.monster_search` (default True) |
| `msbot/ui/main_window.py` | setting `rb8_diagnostics`, `_sync_rb8` (exclusive source), `_overlay_picture` (one picture for the HUD age and the lab-only diagnostic rings) |
| `msbot/ui/command_bridge.py`, `page_data.py` | `settings.set rb8_diagnostics`; `settings.rb8` state |

Catalog location: env `RB8_CATALOG` (default `C:\GIT\MAPLE_BOT_CONTEXT\MONSTER_INDEX_TEST\Monster_test`, outside Git);
cache: `<data folder>\rb8_cache` (data_lab, git-ignored). Detection rate: one detection per new frame, at most every
`profile.monster_interval_s` (0.2 s) - the engine's own monster-search interval; actual rate is bounded by the
detection time (~130-290 ms per frame measured), i.e. about 3-5 per second.

Isolation: R-B8 results live only in `rb8.diagnostics.Diagnostics`; the engine Observation (`r.obs`), farm loop,
targeting, map guard, HP / emergency stop never receive them. Classic: unavailable (no lab layer).

Tests: `python -m unittest rb8.tests.test_catalog rb8.tests.test_frozen tests.test_rb8_diagnostics`.
