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
| `empty` `{file, sha256}` | required: a window-sized picture; its `empty: true` cells are the empty-cell references (a cell without one is never Found) |
| `mask` `{file, sha256}` | optional: a window-sized black / white picture; white = never compared (the keys' drawn labels), fixed to the cell while the icon slides |
| `count` `{y, h, folders, provisional}` | optional, PROVISIONAL: the stack-count band, cell rows `y` .. `y + h - 1` over the full cell width, never compared for a picture of the pack `folders` |
| `sources` `[{file, sha256}]` | optional: the pictures the data was cut from (`tools/km_scan_eval.py` refuses to evaluate them as unseen) |
| `cells` `[{code, x, y, w, h, empty}]` | each key cell in the window: a layout code (`keys/layout.json`) or `F12`, once |
| `thresholds` | `anchor_score`, `anchor_margin`, `search_px`, `mask_alpha`, `min_pixels`, `found_score`, `found_margin`, `check_score`, `check_band`, `max_candidates`, `shortlist`, `empty_rms`, `diff_px`, `max_unexplained` (all PROVISIONAL) |

GAME IMAGE (owner decisions O-3 / O-4, 2026-12-10): the anchor, the empty-cell reference and the label mask are cut
from game screenshots of the authorized lab client. They are game images, for internal development and testing only.
Owner Option A (2026-12-10): `release_build/bundle_manifest.py` takes `keys/scan/*/scan.json` and `keys/scan/*/*.png`
(not this README) into the internal portable candidate, for internal testing only. They are listed under the GAME
ASSETS gate in `release_build/decisions.py`: while `GAME_ASSET_DISTRIBUTION_DECISION` is open, every distributable build
is refused (INV-46), and publication needs the owner's explicit release approval. `tests/test_key_scan.py` pins both.

## `cosmic/` (version `cosmic.1`, 2026-12-10)

Cut by `tools/km_cut_scan_data.py` from the owner's two T pictures (both in `C:/MapleBot_KM_inputs/`, outside the
repository; never evaluated as unseen):

| file | from |
|---|---|
| `anchor.png` (126 x 20) | `shot1.png` (SHA-256 `b271998f256757b2...`, the owner's keys): the title bar "KEYBOARD SETTING", window (4, 4); the window is at (72, 118) in shot 1 |
| `empty.png` (629 x 373) | `shot9.png` (SHA-256 `fd578cf40e812ecf...`, CLEAR ALL then captured, then CANCEL in game): the whole window, located by the anchor at (98, 27); every one of the 71 cells is an empty reference |
| `mask.png` (629 x 373) | `shot9.png`: the drawn key labels (red; blue on the F-keys) +- 2 px, within the cells +- 8 px |
| `scan.json` `cells` | the 71 key slots (32 x 32) measured on shot 1 (a slot = a key with a red or blue label; its top-left = the label's top-left - (6, 6), except Space, whose label starts 2 px further in, and both Shifts, measured on the Haste icons of `01.png` (SHA-256 `0b440546e0decdf2...`, the owner's earlier screenshot, outside the repository; used for nothing else)). Grey-labelled keys (Esc MENU, Tab MOVE MENU, ScrollLock SCREEN SHOT, CapsLock, Backspace, Enter, ...) have no slot |
| `scan.json` `count` | rows 19-31 (PROVISIONAL, one sample): shot 1's Delete cell (White Potion with the count 237) differs from shot 9's empty Delete cell with the pack picture drawn on it only on rows 20-30; +- 1 row, full width; applied to the pack's `consume` pictures only. Its alignment and rows for other items are not established |
| `scan.json` `thresholds` | fixed on shot 1 + shot 9 only, before any E / N picture was opened (the measurements are beside `THRESHOLDS` in the tool); PROVISIONAL until the D-4 gate |

Re-cut (development checkout): `.venv-ui\Scripts\python.exe -m tools.km_cut_scan_data <shot1.png> <shot9.png>`; it
reproduces these files byte for byte (`tests/test_km_cut_scan_data.py`; `scan.json` is written with CRLF line ends
on every system, and `.gitattributes` keeps this folder's bytes as committed).

Pack coverage (review M-2): only pictures in the icon pack (`keys/icons/cosmic/`) compete. The pack holds 484 Use
pictures from selected Use ID blocks (200, 201, 202, 203, 205, 221, 237 and 245 x 10,000), not every consumable: an
item the pack lacks that looks like a packed one can be Found as the packed item. The user confirms every row.
