# MS Farm Bot: Phase 1, recognition foundation

A standalone Windows desktop app that **observes** MapleStory Classic World (1366×768 client) with OpenCV template
matching and colour analysis. It produces structured observations: character, monsters, minimap marker and HP/MP.
**Phase 1 sends no keyboard or mouse input.** See [MASTER_PLAN.md](MASTER_PLAN.md) for later phases and
[ARCHITECTURE.md](ARCHITECTURE.md) for the design.

## Install

Requires Windows 10/11 and Python 3.12 or newer (developed on 3.14).

```powershell
cd C:\GIT\MapleStoryFarmingBot
py -3 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## Run

```powershell
.\run.cmd
```

The command is the same as `.venv\Scripts\python.exe -m msbot`. Data is stored in `data\` (override with the
`MSBOT_DATA_DIR` environment variable):
- `config.json`: app settings;
- `profiles\<name>\profile.json` plus `templates\*.png`;
- `logs\msbot.log`;
- `diagnostics\<timestamp>\` snapshots.

### Game setup
- Windowed mode, client area exactly **1366×768**. Anything else shows `WRONG_RESOLUTION` and perception is skipped.
- Windows display scaling is handled: the app is DPI-aware.
- Minimap expanded and visible at the top left, with the HP/MP bars visible.
- Keep the game in front. If it is behind another window, the capture shows that window and the app warns
  "not in front".

## Using the app
1. **Source:** *Game window* (title contains "MapleStory"; an exact title or a 1366×768 window is preferred over
   e.g. a browser tab with "MapleStory" in its title), or *Screenshot file/folder* for offline work. Tick "scale files
   to 1366x768" for recordings of a different size.
2. **START.** The preview shows the frame with an overlay:
   - green box, `ME` and a feet cross: your character;
   - red boxes: monsters matched **on this frame**;
   - grey boxes: a **cached** monster result from an earlier frame;
   - cyan rectangle: the minimap;
   - yellow circle: the player marker.
3. **Status table:** each row shows a value, a status code and a detail:
   - `OK`, `NOT_CONFIGURED`, `NOT_FOUND`, `AMBIGUOUS`, `TOO_MANY`, `OUT_OF_FRAME`, `EMPTY_OR_MISALIGNED`, `SKIPPED`,
     `ERROR`;
   - for capture: `WINDOW_NOT_FOUND`, `WINDOW_MINIMIZED`, `WRONG_RESOLUTION`, `CAPTURE_FAILED`, `EMPTY_FRAME`.

   A value is shown **only** when its status is `OK`; otherwise it is `-`. Nothing is guessed.
4. **Log panel:** each component's status is logged only when it changes, for example
   `CHARACTER_RECOGNITION NOT_FOUND best score left 0.71 ...`.
5. **Diagnostics:** shows the startup checks (PASS/FAIL) and saves the frame plus the observation JSON for bug reports.

## Calibration (Calibrate... button)

Calibration works on a **frozen** frame. Press START first; *Grab new frame* refreshes it. For each item:
1. Choose the target in the drop-down.
2. Drag (rectangle) or click (point) on the frame.
3. Press **Apply selection**.
4. Press **Test on this frame** to see the scores. Press **OK** to save the profile.

### Character (both facings)
1. Stand still, **not** hit or using a skill, and face **left**. Drag about **15×15 px** over a stable, distinctive
   part of the **hair, above the eyes**. The eyes blink about every 4 s (measured live), which drops the score. Leave out the name tag, background, effects and damage numbers.
   Target: *Character head - facing LEFT*.
2. Face **right**, then *Grab new frame* and select the **same body region**. Alternatively, press
   *RIGHT = mirror of LEFT*: on the real frames tested, mirrored templates found the character facing the other way
   (score 0.993).
3. Target *Character feet*: click the point where the feet touch the ground. This sets the head-to-feet offset.
4. Recapture after any outfit, effect, resolution, client or OS change.

### Monsters (one to three types to start)
1. *Monster: Add...* and give it a name, e.g. `orange_mushroom`.
2. Choose a monster with little animation. Drag about **10×10 px** over a stable part (top of the head, cap, eyes)
   while it faces **left**. Then do the same facing **right**, or use the mirror button.
3. Target *Monster feet*: click under the monster you just used.
4. **Test on this frame.** If unrelated things match, raise the monster threshold. If the monster is missed, check
   the template first (stable region, no background), then lower the threshold carefully.

### HP / MP bars
Drag **exactly over the coloured bar** (inside the frame line), first for HP, then for MP. The reading is the bar's
fill length (rightmost coloured column), not the text.
- An empty bar is drawn in light grey by the game and reads **0%** (verified live at HP 0/162).
- A region that is neither the bar colour nor that grey reads `EMPTY_OR_MISALIGNED` and no value is given.
- On a 1366×768 client the bars measured at HP (503,751)-(608,765) and MP (611,751)-(716,765), but always calibrate
  on your own screen.

### Minimap
- **Marker colour:** target *Player marker colour*, then click the centre of the yellow dot on the minimap.
  The default range already matched the real marker on the test frames and live on Perion Street Corner (red dots,
  i.e. other players, and blue portal rings are ignored).
- **Mode auto (default):** the rectangle is **locked** once the same rectangle was detected on 3 consecutive
  frames, then re-verified every frame from its own four frame lines.
  - It never switches silently.
  - If the minimap is covered, it is reported as `previous` with its age for up to 2 s, then released with a log
    warning, and searched again (e.g. after a map change).
  - If detections keep alternating, the detail says so and suggests manual mode.
- **Manual (recommended fallback):** press **"Minimap: use the detected rectangle as MANUAL (fixed)"**, or use target
  *Minimap content area* and drag over the map picture. A manual rectangle can never change between frames.

### Calibration safety
- A character template whose selection overlaps a detected monster, or matches a monster template, needs explicit
  confirmation, and the reverse for monster templates.
- Replacing an existing template asks first. **Undo** restores the previous state.
- After **Apply** the selection is cleared, so one drag can never be applied to two targets.

### Thresholds
- **Scores are template-similarity values, not probabilities.**
- Character default: colour CCOEFF at **0.90**. The researched grayscale CCORR at 0.995 is selectable.
- Monster default: **0.88**.
- Monster matching runs at most every 0.2 s. Between runs the observation says it is **cached**, gives its source
  frame id and its age, and the boxes are drawn grey.

## Observations for later phases

`msbot.observation.Observation` is a frozen dataclass:
- frame id, capture time and capture status;
- `player` (x, feet_y, box, confidence, facing) or `None`;
- `monsters` (name, x, feet_y, box, confidence, facing) with `monsters_fresh`, `monsters_frame_id` and
  `monsters_age_s`;
- `minimap` (rect, source `auto`/`manual`/`previous` plus its age), and `marker` (minimap-local x, y) or `None`;
- `hp` / `mp` percent or `None`;
- a status and detail for every field, plus per-component timings. `to_dict()` gives JSON.

## Tests

```powershell
.venv\Scripts\python.exe -m unittest discover -s tests -t .
```

**Result: 61 tests, all passing; exit code 0 on three consecutive runs.** Full output: [test_results.txt](test_results.txt).

| File | What it covers |
|---|---|
| `tests/test_perception.py` (16) | Matcher, character, monsters, minimap, HP/MP on synthetic frames, including the edge cases. |
| `tests/test_foundation.py` (18) | Capture states with fake windows, config, engine integration, the minimap lock (acquire, verify, covered, release, no silent switch), fast-search safety. |
| `tests/test_real_fixtures.py` (10) | Real game frames (compressed video, Southperry / Mushroom Garden). |
| `tests/test_stabilization.py` (12) | Regression tests for the problems fixed during stabilization:<br>- live frame: HP 0% and minimap lock<br>- alternating minimap detections never lock<br>- monster cache hard age limit<br>- GDI capture equals Pillow<br>- calibration safety: wrong object, overwrite, cleared selection, undo, fixed minimap, labels |
| `tests/test_ui.py` (5) | Real MainWindow and CalibrationDialog (offscreen). |

## Live validation tool (read-only)

```powershell
.venv\Scripts\python.exe tools\live_check.py --seconds 180
```

It records the real capture and recognition loop with the active profile into `live_runs\<timestamp>\`:
- `summary.json`: FPS, latency percentiles, status counts, minimap rectangle changes, marker and character jumps,
  HP/MP ranges, cached-monster ages;
- `observations.jsonl`: one line per frame;
- lossless sample frames.

It never sends input.

## Live results (21 Nov 2026, Perion Street Corner, real game window 1366×768, game in front)

Conditions: the character was dead (ghost, HP 0/162, MP 89/89) and standing still, with no monsters on screen.

| Measurement | Result |
|---|---|
| Capture (GDI, replaces Pillow ImageGrab) | 31 ms median, 35 ms p90 (was about 62–69 ms); pixel-identical to Pillow on static regions |
| Recorder loop, 45 s, 757 frames | **16.9 FPS**; perception 17.6 ms median, 46 ms p90 |
| App window, 25 s | **16.6 frames/s displayed**; observation age when shown 24 ms median, 52 ms p90; longest UI stall 27 ms |
| Capture status | OK on 757/757 frames |
| Character (head template from the old recordings) | OK on 757/757 frames, score 0.975–0.991, always on the character, facing left |
| Monsters (Orange Mushroom template, none on screen) | 0 found on all frames: no false hits; cached results never older than 0.2 s; fast search verified |
| Minimap | 1 locked rectangle (5,72,250,158); 0 changes; 2 acquisition frames without a rectangle |
| Marker | OK on 755/757 frames; ±1 px jitter while standing; 0 jumps |
| HP / MP | 0% and 100% on every frame (game: 0/162, 89/89) |

## Verified and unverified behaviour (after stabilization)

**Verified live:**
- capture speed and states, including window choice over a browser tab;
- minimap lock stability and the marker on Perion;
- HP at 0% and MP at 100%;
- character detection while standing (ghost) with a template from another recording;
- no monster false positives on Perion with a foreign template;
- app responsiveness.

**Verified on real recorded frames:**
- the character in several poses and both facings, and next to other players;
- Orange Mushrooms moving and overlapping, both facings;
- HP 94.9% read 97.1%;
- a 60% bar made from real pixels.

**Not verified live yet** (the character was dead, so nothing could move):
- the character walking, turning, attacking and standing next to other players;
- your Perion monsters moving and overlapping, and false hits during combat (damage numbers, skill effects);
- HP/MP at partial fill levels on live pixels;
- hours-long stability.

## Live test checklist (about 10 minutes, needs you)
1. In game, revive and stand on Perion Street Corner. Windowed 1366×768, minimap expanded, game in front.
2. Run `.\run.cmd`, press START, then **Calibrate**:
   - character head facing left, then right (or mirror), then the feet;
   - 1–2 Perion monsters, both facings, then their feet;
   - HP bar and MP bar;
   - press **"Minimap: use the detected rectangle as MANUAL (fixed)"**, then Test on this frame, then OK.
3. Close the app. Run `.venv\Scripts\python.exe tools\live_check.py --seconds 180` and during those 3 minutes:
   - walk left and right, turn around several times, jump;
   - attack monsters (let several overlap), take some damage, drink one HP and one MP potion;
   - stand next to another player for about 20 s if one is around.
4. Write down the HP/MP numbers shown in game at two moments, with the time.
5. Send me the `live_runs\<timestamp>` folder name. I will review the summary and sample frames against what
   happened.

## Live test checklist, full version (for later re-checks)
1. Start MapleStory windowed at 1366×768 on your training map, minimap expanded. Run `.\run.cmd` and press START.
   The Capture row should show `1366x768 OK` and Foreground `yes`.
2. Calibrate the character (left, right or mirror, feet), 1–3 monsters, the HP and MP bars, and the marker colour.
   Press **Test on this frame**, then OK.
3. Walk left and right for 2 minutes:
   - Character stays `OK`;
   - the green box stays on you;
   - it never jumps to another player;
   - `NOT_FOUND` only during heavy effects.
4. Watch monsters spawn and die:
   - new ones get red boxes;
   - no boxes on damage numbers, NPCs, decorations or pets;
   - boxes turn grey only between refreshes.
5. Drink a potion or take damage: HP/MP should follow the in-game numbers within about 3 points.
6. Walk across the map: the marker should move smoothly on the minimap; the minimap source should stay `auto` (or
   `manual`).
7. Minimize the game, resize it, cover it with another window: you should see `WINDOW_MINIMIZED`, `WRONG_RESOLUTION`
   and "not in front", with perception `SKIPPED`, and no crash.
8. Press **Diagnostics**, and send me the snapshot folder plus `data\logs\msbot.log` for anything that looks wrong.

Note: using automation can be against the game's rules.

## Phase 2: farming panel (dry run / movement only)

The **Farming** panel on the right of the main window has two modes:
- **Dry run:** decisions only, nothing is sent.
- **Movement only:** short LEFT/RIGHT key pulses toward the nearest monster on your platform. **No attacks yet** (Gate C).

**What the panel shows:**
- state: APPROACH / ATTACK / WAIT / PAUSED;
- the reason or pause reason, and the target;
- the attempted input;
- pulses sent and confirmed by the minimap;
- input latency.

**Safety:**
- Nothing is sent unless the game window is in front.
- Every pulse is released in `finally`.
- **F12 or the red button** latches an emergency stop, which stays on until "Reset E-stop".
- Three pulses that the minimap shows had no effect latch a stop.
- If the character is not seen for 3 s, the loop stops and tells you (death, map change or a verification window).
  **It never interacts with those.**

Farming settings are saved in `data\profiles\<name>arm.json`:
- attack range;
- same-platform tolerance;
- minimap boundaries ("Set LEFT/RIGHT boundary here" uses your current minimap position).

Gate A replay: `.venv\Scripts\python.exe tools
eplay_planner.py live_runs61121-204904`

## Setting up a new map (one profile per map)

Everything that belongs to the **character** carries over; everything that belongs to the **map** is set or measured
once per profile. Perion values are no longer hard-coded.

| Per character (copied to a new profile) | Per map (set or measured in the new profile) |
|---|---|
| hair template (both facings), HP/MP bar areas, minimap settings | monster templates (Calibrate: each type, both facings, feet) |
| attack key, attack range, HP stop limit | LEFT / RIGHT edges with the platform height (two buttons, saved at once) |
| | map scale (screen px per minimap px): **measured automatically** while walking |
| | HP-bar height per monster type: **learned automatically** while fighting |

Steps (about 5 minutes):
1. Go to the map, press START (capture).
2. **New...** → name it (e.g. `ellinia_slimes`) → answer **Yes** to copy your character from the current profile.
3. **Calibrate...** → choose **"Monster - QUICK SETUP"** → for each monster type of this map: drag a small box
   (~10x10) on its most distinctive part (e.g. the eye) while it stands **near your character** → **Apply** → type a
   name. The other facing (mirror), the feet (median over ~10 live frames, from your character's ground) and the
   checks (not background-like; found on N of the newer frames) are automatic. If the result says "LOW", pick a
   more distinctive part. (A single click instead of a drag was tried: choosing the patch automatically found only
   ~22% of the stumps on recorded frames, so the drag stays.)
4. Walk to the ends of the stretch you want to farm and press **Set LEFT edge here** / **Set RIGHT edge here**.
5. Walk along it once (by hand or in Movement only). The **Map setup** row in the Farming tab shows
   "map scale ... (measured, N walks)" once it is measured (a few walks of ~12 minimap px).
6. Dry run → Movement only → Movement + attacks. HP-bar heights are learned during the first fights and saved
   (Map setup row: "bar 80" instead of "bar ?").

Limits (any map): one stretch of connected ground between two edges (no ropes, ladders, jumps or platform changes);
no potions yet (runs stop below the HP limit); slopes steeper than Perion's may give a safe false stop.

## Monster Wizard (semi-automatic calibration, no technical knowledge needed)

Main window -> **Monster Wizard...** (the capture must be running; the bot sends no keys while it is open):
1. **Take picture**, drag a box around one whole monster near your character, type its name.
2. **Start recording** and fight only that kind of monster yourself for ~45 s (hit many, including fresh ones).
3. Wait ~1 minute while it analyses (HP bars show where the monsters you hit are; the moment just before the
   first hit shows them undamaged).
4. Look at 12 pictures from the LAST part of the recording (not used for choosing): **are the red boxes on the
   monster?** Yes / show another suggestion. Optionally add a second pose of the same monster.
5. It saves only when the checks pass (found >= 50 % of the monsters you hit, <= 6 boxes per picture, feet within
   10 px of the ground, enough fresh monsters seen). Otherwise it says why - record again, or use Calibrate ->
   Monster QUICK SETUP / the manual steps.

Poses of one monster are saved as one group (`slime`, `slime_pose2`, ... with `group = slime`): their detections
are merged into one target. Measured on recorded fights: Ellinia slimes - suggestion 1 found 86-88 % of hit slimes
on the unseen part (hand-made templates: 56-58 %), feet median within 1 px; Perion stumps - refused (brown ground
looks like stump bark: 41 %, too many matches) -> Quick Setup.


## Map library (run_maps.cmd) - added 24 Nov 2026

`run_maps.cmd` (or `run_maps_admin.cmd`) starts with **Choose your map** (and **Change map...** at the top of the bot window stops the bot and brings it back): the built-in maps, a photo of each
monster with a tick box, and **Find my map in the game** (reads the map name from the open minimap). Starting
with a map the game does not show asks first. Then the normal bot window opens with that map.

- Built-in maps live in `maps/<id>/` (read-only): Perion Street Corner (snail, stump, dark stump) and
  The Forest of Wisdom (slime with two poses counted as one monster, green mushroom).
- Your own data lives in `data_maps/` - separate from `data/`, which `run.cmd` keeps using unchanged. On first use
  the character, keys and HP limit are copied from your old active profile (read only).
- Monsters you add (Monster Wizard / Calibrate), edges you set and values learned while farming are kept; a newer
  map pack never overwrites them.
- New map for the library (developer): calibrate and test it as a normal profile, then
  `python tools/make_map_pack.py --profile <name> --id <id> --name "<Map name>" --region "<Region>" --screenshot <full
  screenshot with the minimap open> --title x1 y1 x2 y2 --preview x1 y1 x2 y2 [--group pose=monster]
  [--photos-from "<recorded frames glob>"]`.
- A full copy of the version before the library is in `C:\GIT\MapleStoryFarmingBot_backup_20261124` (its own
  run.cmd).

## Botview - see what the bot sees (tools/botview.py) - added 24 Nov 2026

A developer tool, nothing runs while farming. It uses the bot's own detection code on screenshots and recordings
(no game needed) and writes pictures to `live_runs/botview/`.

    .venv\Scripts\python.exe tools\botview.py maps
    .venv\Scripts\python.exe tools\botview.py detect <screenshot or recording frame> --map forest_of_wisdom
    .venv\Scripts\python.exe tools\botview.py sheet data\farm_runs\<run> --map forest_of_wisdom --from 40 --to 48
    .venv\Scripts\python.exe tools\botview.py hsv <screenshot> --rect x1 y1 x2 y2 [--range h1 s1 v1 h2 s2 v2]
    .venv\Scripts\python.exe tools\botview.py pack-check forest_of_wisdom --runs "data\farm_runs\farm_20261122-1[34]*"

In the pictures: green = monster found (+ score, thick line = its feet), grey dashed = "almost" (just under the
threshold), yellow = you, orange = monster HP bar, cyan triangle = what the bot saw at that moment, top banner =
what the bot was doing. `--profile <name>` uses an old-bot profile instead of a map pack.

### Fixed 24 Nov 2026: monster position off-centre (map packs v2)
Templates are small patches (a slime's face), and a face is not in the middle of the monster: Forest slimes were
reported 14 px towards the side they face, Perion monsters 6-10 px. Next to the character this could put a monster
just outside the 70 px reach (bot walked/held instead of attacking) or on the wrong side. New per-monster setting
`x_offset` (default 0 = unchanged); the map packs v2 set it from the HP-bar centre (botview pack-check measures it).
Result on the recordings: position error 14 px -> 0-2 px. The old run.cmd profiles are unchanged.
Also checked and NOT shipped: a template for the slime's "hurt" face - no patch was found that finds it without
nearly matching the forest leaves; the bot keeps using the HP bar for a monster being hit.

### Fixed 24 Nov 2026: standing still next to a monster after a hit (all monsters)
After an attack the bot holds up to 1 s when its target vanishes - right most of the time: in the recordings the
target came back after ~0.7 s in 37 of 55 cases (the damage numbers cover even its HP bar). But it also held when a
monster was standing just beyond the reach on the same side (the knocked-back target, or the next one): 44 such holds.
New rule (planner, every monster): during the hold, a monster within attack reach + `follow_px` (40) ON THE SIDE OF
THE FIGHT is followed at once; the other side and farther monsters are still held (walking away stays forbidden;
the Gate A safety replay checks exactly this). Replay of all recordings: hold decisions Perion 88 -> 57, Forest 43 -> 30.
Not fixed (no reliable signal in the recordings): the short wait after a real kill - a dead monster and one hidden by
its damage numbers look the same; even the HP bar fill just before did not tell them apart.

### Lie Detector: stop + alarm + phone push (24 Nov 2026)
Recorded 22 Nov 14:49: the "LIE DETECTOR GUIDE" countdown window was on screen and the bot kept attacking (only a
lost character stopped it). Now, while the farm runs, the window header is checked twice a second (score 0.99-1.00
on all 13 recorded frames with it, <= 0.49 on 2,510 others). On a match the bot STOPS (all keys released), never
touches the window, beeps on the PC, sends a phone push and keeps a screenshot in `<data>/alerts/`. You pass the Lie
Detector by hand, then start again.
Phone push: install the free **ntfy** app, press **New** next to "Phone alert (ntfy)" in the Farming tab, subscribe
to that exact channel name in the app, press **Test**. Only a short fixed text is sent ("Lie Detector on screen - bot
stopped"); keep the channel name private. Empty name = PC alarm only.
Limitation: only this one window was ever recorded; any other verification window is still caught only by the
character-lost watchdog (3 s).

## Markers on the game window (24 Nov 2026)
**Markers on game** (top row of the bot window, on by default): the bot's markers are drawn ON TOP of MapleStory
instead of in a preview picture - YOU (yellow), a box per monster with a thick feet line (green; grey = monster scan older than 0.5 s),
the TARGET (red), monster HP bars (orange), the LEFT/RIGHT EDGE lines and the bot's state line at the top. The bot
window then shows only buttons, status and log.
- Hidden from the bot's own screen capture (Windows 10 2004+ capture exclusion; measured: the bot's capture of the
  game differed from the real game picture in 0.0000 % of pixels with the markers on). If Windows refuses that, the
  markers stay off (the bot must never see its own markers) and the preview is used.
- Click-through, never takes keyboard focus, stays just above the game window only, hides when the game is minimized.
- Test without the game: `tools/overlay_standin_test.py` (a stand-in "game" window in a separate program plays real
  screenshots; the real bot captures it in dry run).

## Modern UI (branch ui-redesign-prototype) - NOT production-ready until the real-game check
`run_modern.cmd` (test environment `.venv-ui` = the bot's requirements + PySide6-Fluent-Widgets 1.11.3, GPLv3;
icons: Lucide 0.469.0, ISC, bundled in `msbot/assets/icons/lucide`). Pages: Dashboard, Farming, Monsters, Alerts,
Logs, Diagnostics; the map chooser, calibration and Monster Wizard dialogs use the same theme. Every action goes to
the classic window (hidden controller) - same methods, threads, settings and safety checks; "Classic window" in the
sidebar opens it as the fallback. Design tokens: `msbot/ui/modern/theme.py`; components: `components.py`; plain
language status: `status.py`. Screenshots: `tools/modern_screenshots.py`, `tools/modern_dialog_shots.py`;
CPU/memory: `tools/ui_benchmark.py classic|modern`.
Dialogs (map chooser, calibration, Monster Wizard) are subclasses in `msbot/ui/modern/dialogs.py`: same canvas,
selection logic, callbacks and saving as the classic ones (the classic dialog tests are rerun against them in
`tests/test_modern_dialogs.py`); the classic launchers keep the classic dialogs.
Known library issue: QFluentWidgets' SpinBox shows no value on PySide6 6.12 (text field laid out 1 px wide) - a
themed Qt spin box is used instead.

**UI redesign FROZEN (24 Nov 2026, tag `ui-modern-stable-3`).** No further redesign or new features; next priority
is manual validation and stability. Earlier stable points: `ui-modern-stable-1`, `ui-modern-stable-2`.

Remaining limitations (known, accepted for now):
- Not validated in the real game yet - every check so far used recordings and a stand-in window. Keep `run.cmd` /
  `run_maps.cmd` and the "Classic window" button as the fallback until the real-game check passes.
- Live input is never switched on automatically: the default mode is Practice; Walk / attack need your choice.
- QFluentWidgets is GPLv3 (fine for personal use; matters only if the bot is ever distributed).
- Cost vs the classic window: same CPU, about +45 MB memory, about +0.5 s start-up.
- The classic window still runs hidden as the controller; the modern window drives it.
- Lie Detector detection uses a template from one recording (13/13 frames found, 0 of 2,510 false alarms) - a
  different-looking challenge window may be missed. The bot only stops and alerts; it never touches the challenge.
- Map guard needs the minimap open with its title visible, otherwise farming stops after 6 s.
- The detection overlay is hidden from the bot's capture only on Windows 10 2004 or newer.
- A hurt (knocked-back) slime is followed by its HP bar, not by a template of that pose.
- The pause after a real kill is unchanged (only the wait for vanished monsters was shortened).
- Screenshots in `live_runs/` show in-game character names - check before sharing.

### Map guard (24 Nov 2026)
A map-library profile belongs to ONE map. While farming, the bot reads the minimap title every 2 s: if the game
shows another map (wrong choice, a portal, sent to town) it STOPS, beeps and sends the phone alert; if the chosen
map's title is not visible for 6 s (minimap closed/covered, unknown map) it stops too. START FARM is refused on the
wrong map or without a visible minimap title. In the map launcher the Profile dropdown and "New..." are hidden: only
**Change map** (which checks the map) switches. Classic run.cmd profiles are not checked (unchanged).
