# UI redesign phase - handover (closed 24 Nov 2026)

The redesign is approved and **frozen at tag `ui-modern-stable-3`** (commit `1657f88`, branch
`ui-redesign-prototype`). No further UI or engine changes in this phase. Future bugs or improvements are separate
tasks.

## 1. Launchers

| Launcher | Opens | Environment | Data folder |
|---|---|---|---|
| `run.cmd` | Classic window, profile based (original version) | `.venv` | `data\` |
| `run_admin.cmd` | Same as `run.cmd`, as administrator | `.venv` | `data\` |
| `run_maps.cmd` | Map chooser, then the classic window for that map (map guard on) | `.venv` | `data_maps\` |
| `run_maps_admin.cmd` | Same as `run_maps.cmd`, as administrator | `.venv` | `data_maps\` |
| `run_modern.cmd` | Modern map chooser, then the **redesigned window** (map guard on) | `.venv-ui` | `data_maps\` |

- Use an `_admin` launcher only if MapleStory itself runs as administrator (Windows blocks input otherwise).
- `run_maps.cmd` and `run_modern.cmd` share `data_maps\`: a map set up in one is there in the other. Do not run
  both at the same time.
- `run_modern.cmd` has no admin variant. If the game runs as administrator, start a terminal as administrator and
  run `run_modern.cmd` from it.
- The modern window contains the classic window as its hidden controller; "Classic window" in its sidebar opens it.

## 2. Rolling back

User data (`data\`, `data_maps\`) and the environments (`.venv`, `.venv-ui`) are not in Git, so switching
versions does not touch your maps, settings or alert channel. Close the bot first.

Back to the previous stable UI (before the final cosmetic pass):

```powershell
git switch -c rollback-stable-2 ui-modern-stable-2
```

Earlier stable points: `ui-modern-stable-1` (pages migrated, before the dialog redesign). Back to no modern UI at
all: `git switch main` (classic + map library + map guard; `run_modern.cmd` is absent there).

Return to the frozen version:

```powershell
git switch ui-redesign-prototype
```

Without Git at all: the classic launchers (`run.cmd`, `run_maps.cmd`) are always present on every tag and need
only `.venv`. A full pre-library copy is in `C:\GIT\MapleStoryFarmingBot_backup_20261124`.

Do not delete or move the tags; `git tag` should list `ui-modern-stable-1`, `-2` and `-3`.

## 3. Manual validation checklist

Record pass / fail and a screenshot for anything that fails. Stop at the first safety failure (sections D and E).

**Before starting:** the game is open at 1366x768, you are on The Forest of Wisdom or Perion Street Corner, the
minimap is open with its title visible, and you are at the keyboard.

### A. Start-up and map chooser (`run_modern.cmd`)
- [ ] The chooser opens with both map cards; clicking a card selects it (blue outline, "Selected").
- [ ] The description is plain language (no "v2" or test notes); the monster list matches the map.
- [ ] "Hunt" checkboxes show a visible checkmark; a monster you untick shows as "Off" on the Monsters page.
- [ ] "Find my map in the game" picks the map you are standing on.
- [ ] "Open the bot with this map" opens the modern window; the map name shows on the Dashboard.
- [ ] Cancel closes without opening the bot.

### B. Redesigned window
- [ ] Each sidebar page opens: Dashboard, Farming, Monsters, Alerts, Logs, Diagnostics, and "Classic window".
- [ ] Narrow the window below about 760 px: compact layout, sidebar collapses to icons, nothing is cut off; the
      Monsters cards stack full width and the gallery shows two columns.
- [ ] Widen again: sidebar expands, layout returns.
- [ ] Hovering a monster on the Monsters page shows template size, threshold and feet offset.
- [ ] Logs: search, level filter, Follow newest and Copy work.
- [ ] Diagnostics: connect / disconnect; the recognition details fill in.

### C. Recognition-only Practice mode (no keys pressed)
- [ ] Mode is **Practice** when the window opens (never Walk / attack by default).
- [ ] Start: the Dashboard shows the game, character, monsters, HP and map tiles as found; the character does
      **not** move and no keys are pressed.
- [ ] Move your character by hand: the position on the area bar follows.
- [ ] "Show detection overlay": squares appear on the monsters in the game window; switching off removes them.
- [ ] Stop returns the Dashboard to idle.
- [ ] Change map with the bot running: it stops first, then the chooser opens.

### D. Map guard
- [ ] Start Practice on the wrong map: refused, with a message naming the expected map.
- [ ] Close the minimap while running: the bot stops within about 6 s, the Dashboard says why.

### E. Emergency stop (do this before any live-input test)
- [ ] In Practice, press **F12** with the game in front: the bot stops, the Dashboard shows the emergency stop.
- [ ] Start is refused until you press Reset.
- [ ] The red Emergency stop button on the Farming page does the same.
- [ ] Only after D and E pass, and only by your own choice: Walk only with "I am watching the game" ticked, then
      F12 stops movement immediately.

### F. Dialogs
- [ ] Monster Wizard (Monsters page): steps 1-4 shown; the empty state before Capture; a too-small box gives an amber
      message; Back / Continue work; Cancel saves nothing.
- [ ] Calibration: the "What to set" options are short and the instructions underneath change with the option;
      Grab new frame, drag, Apply selection, Undo; the templates gallery updates; Advanced opens the thresholds;
      Cancel discards, Save calibration keeps.

### G. Settings persistence (close and reopen `run_modern.cmd` after each)
- [ ] Farming edges (Set left / right) and combat settings saved with Save.
- [ ] Alert channel on the Alerts page; "Send test" reaches your phone.
- [ ] Detection overlay switch on / off.
- [ ] Hunted monsters chosen in the map chooser.
- [ ] Calibration saved with Save calibration; a new monster from the Wizard appears in the gallery.
- [ ] The same map opened with `run_maps.cmd` (classic) shows the same edges and monsters.

### H. Lie Detector (only if it happens naturally - never provoke it)
- [ ] The bot stops, beeps and sends the phone alert; a screenshot is saved. Solve it yourself; the bot never
      touches it.

### I. Fallback
- [ ] "Classic window" opens the classic window with the same state.
- [ ] `run_maps.cmd` still works as before.

## 4. Dependencies

Both environments use Python 3.14.4 (Windows 10, 64-bit) and pip 26.0.1, and `pip check` reports no broken
requirements.

- `requirements.txt` - the direct dependencies, pinned (`==`).
- `requirements-lock.txt` - every package in `.venv` exactly as tested.
- `requirements-ui-lock.txt` - every package in `.venv-ui` exactly as tested (adds PySide6-Fluent-Widgets 1.11.3,
  GPLv3, and its helpers).
- Lucide icons (0.469.0, ISC) are bundled in the repository, so nothing is downloaded at run time.

Rebuild an environment from scratch:

```powershell
py -3.14 -m venv .venv-ui
```

```powershell
.venv-ui\Scripts\python.exe -m pip install -r requirements-ui-lock.txt
```

Limits: versions are pinned but there are no package hashes, so a reinstall trusts PyPI to serve the same files.

## 6. Final checks (24 Nov 2026, before closing the phase)

- **Reproducibility:** two fresh virtual environments were built from the lock files with pip's cache off (fresh
  downloads from PyPI). The installed packages equal the lock files exactly and `pip check` is clean. Full suite
  in them: 295 tests OK (modern) and 278 OK (classic, 46 skipped because they need QFluentWidgets). The existing
  `.venv` / `.venv-ui` were not touched; the temporary environments were deleted afterwards.
- **Backup:** `C:\GIT\MapleStoryFarmingBot_data_backup_20261124-225538` holds `data\`, `data_maps\` and `maps\`
  (2,557 files, 214 MB, every file verified by SHA-256). It is outside the repository, so it can never be committed.
  `data_maps\` was still empty (the map launchers have not been used on the real game yet).
  Restore: close the bot and copy the folders back.
- **Private configuration:** `data\`, `data_maps\`, `live_runs\` and both environments are ignored by Git; no
  settings file was ever committed and the repository has no remote. The real alert channel name was hard-coded in
  two screenshot tools; they now use a placeholder (commit `236a950`). Older commits still contain that name -
  harmless while the repository stays local, but pick a private channel (Alerts -> Generate) before sharing it.
- **Rollback:** the documented commands were run in the project folder: `ui-modern-stable-2` (tests OK),
  `ui-modern-stable-1` (272 tests OK) and `main` (233 tests OK, no `run_modern.cmd` as documented), then back to
  `ui-redesign-prototype`. Data folders were byte-identical before and after.
- **Compatibility with saved configuration:** on every version a copy of the backup loaded with no loss (app
  settings incl. alert channel, both profiles with 3 monsters and 8 templates each, farm settings not reset to
  defaults, no file quarantined), map profiles were built from both map packs reusing the saved character, and the
  classic and modern windows opened with it. The settings, map and farm code is identical on all versions.

## 5. Remaining limitations

See "Remaining limitations" in README.md (Modern UI section).
