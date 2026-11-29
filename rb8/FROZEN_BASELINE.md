# R-B8 frozen baseline (validated 2026-11-29) - read-only visual diagnostics only

`rb8/catalog.py` is a byte-identical copy of the validated research module
`C:\GIT\MAPLE_BOT_CONTEXT\MONSTER_INDEX_TEST\rb_tools\rbcatalog.py`:

| file | SHA-1 | origin |
|---|---|---|
| rb8/catalog.py | 72ac7b38ebcf1cb802a03a92a8d173b09d7b9b58 | rb_tools/rbcatalog.py (frozen) |
| rb8/tests/reference_rules.py | (copy of rb_tools/rbcache.py) | rule reference for the regression test only |
| rb8/tests/test_catalog.py | adapted imports + catalog path only | rb_tools/test_rbcatalog.py (17 tests) |

Do not edit `rb8/catalog.py`; `rb8/tests/test_frozen.py` checks its hash.

## What it is
Catalog of the user's original monster sprites + map metadata (`<catalog>/<monster id>/meta.json + sprites`, default
`C:\GIT\MAPLE_BOT_CONTEXT\MONSTER_INDEX_TEST\Monster_test`, env `RB8_CATALOG`), automatic references (largest fully
opaque rectangle; mostly-opaque rule for semi-transparent sprites), crash-safe persistent cache, map statuses
(ok / partial / no_usable_references / unknown_map / invalid_map_id). Matching = the production
`msbot.perception.monsters.detect_monsters` (unchanged), threshold 0.85.

## Guard differences vs the production engine (NOT changed; display only)
- `max_matches` 10 000 (production TOO_MANY guard default 25 is not active for R-B8 profiles);
- one threshold 0.85 (production: per template 0.80-0.88);
- references are interior rectangles; `rb8/diagnostics.py` adds feet / centre offsets for drawing only;
- no cross-species merge: look-alike species on one map give duplicate boxes (~50 % on 2 of 7 validated maps);
- full-frame search (no feet band, no exact-search verification, no interval cache of its own).
R-B8 results are NEVER passed to the farm loop, targeting, map guard, HP / emergency stop or any engine decision.

## Evidence (outside Git, preserved)
`C:\GIT\MAPLE_BOT_CONTEXT\MONSTER_INDEX_TEST\rb_out\` (R-B2..R-B8 reports, R-B_RESEARCH_STATUS.md,
LIVE_VALIDATION_REPORT.md, PERFORMANCE_ASSESSMENT.md, R-B8_VS_ENGINE_REVIEW.md), `live_sessions\`,
`perf_ab\AB_REPORT.md`. Known limits: single-run timings; untested heavy maps / long sessions; Classic not tested.
