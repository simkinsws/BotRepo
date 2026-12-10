# Keyboard Mapping Import: per-client scan reference data (C-9, Level 2)

One folder per game client, `scan/<client>/`, holds `scan.json` (schema `keyscan.1`, checked by
`msbot.key_scan.data_problems` / `load_from`) and the pictures it names. The code is generic; everything specific to a
client is data in this folder. No folder for a client = no automatic suggestions for it ("not available"); manual
mapping (Level 1) is unaffected.

`scan.json`:

| field | meaning |
|---|---|
| `schema`, `client`, `pack`, `version` | `keyscan.1`; the client (`msbot.client.client()`); the icon pack under `keys/icons/`; this data's version |
| `provisional` | required text: every threshold is PROVISIONAL until the D-4 gate (`tools/km_scan_eval.py`) measured it |
| `game_image` | required text: where the pictures come from and their distribution status (below) |
| `window` `{w, h}` | the key settings window's size in game pixels |
| `anchor` `{file, sha256, x, y, w, h}` | an opaque cut-out of the window and its place in it: locates the window |
| `empty` `{file, sha256}` | optional: a window-sized picture; its `empty: true` cells are the empty-cell references |
| `cells` `[{code, x, y, w, h, empty}]` | each key cell in the window: a layout code (`keys/layout.json`) or `F12`, once |
| `thresholds` | `anchor_score`, `anchor_margin`, `search_px`, `mask_alpha`, `min_pixels`, `found_score`, `found_margin`, `check_score`, `check_band`, `max_candidates`, `shortlist`, `empty_rms`, `diff_px`, `max_unexplained` (all PROVISIONAL) |

GAME IMAGE (owner decisions O-3 / O-4, 2026-12-10): the anchor (cut from the owner's screenshot 1) and the empty-cell
reference are cut from game screenshots of the authorized lab client. They are game images.
They are not in the release bundle: `release_build/bundle_manifest.py` takes only `keys/catalog.json`,
`keys/layout.json` and `keys/icons/**`, and `tests/test_key_scan.py` pins that this folder is outside it. Shipping them is the owner's INV-46 distribution
decision, never a side effect of adding data here. Until then an installed build offers no suggestions.

Status (2026-12-10): no client data exists yet; it is cut once the owner's screenshots arrive.
