# Architecture and Phase 1 implementation plan

## Data flow

```
 Capture ──Frame──▶ PerceptionEngine ──Observation──▶ (UI today; Decision engine in Phase 2)
 (window / file)     character · monsters · minimap · vitals
                            ▲
 Configuration ─────────────┘  (immutable Profile snapshot per frame)
```

One background thread (`VisionWorker`) runs capture → perception → overlay drawing, and publishes the newest
`(Observation, annotated image)` behind a lock. The Qt UI polls it on a timer and never blocks on capture or matching.

## Packages (`msbot/`)

| Module | Responsibility | Depends on |
|---|---|---|
| `config.py` | `Profile` dataclasses (templates, thresholds, regions, marker colour), JSON load/save (atomic), validation, data folder | – |
| `capture.py` | Find the MapleStory window (Win32 via ctypes), client rect, minimized/size/foreground checks, `ImageGrab` grab → BGR `Frame`; `FileSource` for screenshots | – |
| `perception/matching.py` | `match()` (masked, NaN-safe), threshold, distance NMS | OpenCV |
| `perception/character.py` | Left/right head templates → one player or `NOT_FOUND`/`AMBIGUOUS` | matching |
| `perception/monsters.py` | Per monster type, left/right templates → list of targets; `TOO_MANY` guard | matching |
| `perception/minimap.py` | Minimap rect (auto contours in a top-left ROI, or manual) + yellow marker (HSV, size filter, exactly one) | OpenCV |
| `perception/vitals.py` | HP/MP % by colour column votes in calibrated bar regions | NumPy |
| `observation.py` | Frozen dataclasses: `Observation`, `PlayerObs`, `MonsterObs`, `MinimapObs`, `VitalObs`, `Status` codes; `to_dict()` | – |
| `engine.py` | `PerceptionEngine.process(frame)` (pure, testable); monster cadence with an explicit cache flag; `VisionWorker` thread | all above |
| `overlay.py` | Draw an Observation on a copy of the frame | OpenCV |
| `diagnostics.py` | Logging setup (file + UI queue), status-change logging, startup check report, snapshot export | – |
| `ui/` | PySide6 main window (source, start/stop, preview, status table, log), calibration dialog (template capture, feet point, bar/minimap regions, marker colour pick) | engine, config |

## Key rules in code
- Each component returns a value **and** a `Status` (`OK`, `NOT_CONFIGURED`, `NOT_FOUND`, `AMBIGUOUS`, `TOO_MANY`,
  `OUT_OF_FRAME`, `SKIPPED`, …). Any value is `None` unless the status is `OK`.
- Character: best match per facing; if two different locations both pass and their scores are within a margin → `AMBIGUOUS`.
- Minimap marker: exactly one component, else `None`.
- Monsters are matched at a configurable interval; in between, the Observation carries the last result with
  `monsters_fresh=False`, its source frame id and its age.
- Invalid capture (no window, minimized, wrong size, black frame) → perception is `SKIPPED`, never run on garbage.
- The profile is an immutable snapshot swapped atomically, so the worker never sees a half-edited profile.

## Data on disk (`data/`, override with `MSBOT_DATA_DIR`)
```
data/config.json                 app settings (window title, active profile)
data/profiles/<name>/profile.json thresholds, regions, marker colour, monster list
data/profiles/<name>/templates/  character_left.png, character_right.png, <monster>_left.png, ...
data/logs/msbot.log              rotating log
data/diagnostics/                snapshots (frame PNG + observation JSON)
```

## Tests (`tests/`, unittest)
- Synthetic 1366×768 frames generated in code (textured background, sprites, minimap panel with marker, HP/MP bars)
  for each component, plus edge cases (missing, ambiguous, mirrored, too many, misaligned bars, out-of-frame regions).
- Real screenshot fixtures (Game Bar frames resized to 1366×768) for minimap rectangle, HP/MP and cross-frame
  template matching.
- Engine integration (cadence, cache labelling, skipped capture), config round-trip and corrupt-file recovery,
  capture validation with fake windows, and offscreen UI smoke tests.
