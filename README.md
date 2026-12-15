# VORQETIX (MS Farm Bot) — Source Code Guide

Developer hand-over document. Version **0.1.7**, branch `owner/personal-dev-017` (`msbot/version.py`: `VERSION = "0.1.7"`).
Written from the source tree; it describes what the code does, not what it is intended to do.
The previous "Phase 1" README is preserved at [docs/README_PHASE1_LEGACY.md](docs/README_PHASE1_LEGACY.md).

Contents: 1 Overview · 2 Architecture and flow · 3 Source map · 4 Functional map · 5 Status · 6 Development and build

Scope: first-party tracked files only. Excluded: `.venv/`, `.venv-ui/`, `webui/node_modules/`, `firebase/node_modules/`, `msbot/ui/web/` (generated React build), `release_build/out/`, `data/`, `data_lab/`, `data_maps/`, `live_runs/`, `account/`, caches, `*.pyc`.

---

## 1. Project overview

### 1.1 What it does
A MapleStory farming bot. It **only reads the game window's pixels** (no memory access, no injection). It recognises the character, monsters, minimap, HP/MP, map identity and the Lie Detector, and — when authorised — sends keyboard input (walk, jump, attack, potions, rope/ladder climbing) through Win32. Two movement modes:

* **Farm loop** (`msbot/farm/`): single-platform patrol/attack planner.
* **Smart Patrol** (`msbot/smart_patrol/`): multi-platform navigation over map geometry (ropes, ladders, jumps, drops), with recovery.

It also provides calibration wizards, keyboard-mapping import, per-map settings, a restricted patrol area editor, dashboard/statistics, session history, phone notifications, an account (Firebase) entitlement gate and a signed auto-update mechanism.

**Compatibility:** one core serves *Cosmic* (800×600 client) and *Classic* (1366×768); `msbot/client.py` selects the variant. Smart Patrol navigation was validated only in a private Cosmic lab (see §5).

### 1.2 Languages, frameworks, dependencies
| Layer | Technology |
|---|---|
| Backend / logic | Python 3.14 (lab), `unittest`. `requirements.txt`: opencv-python 5.1.0.95, numpy 2.5.5, pillow 13.0.0, PySide6-Essentials 6.12.1 (locks: `requirements-lock.txt`, `requirements-ui-lock.txt`). Win32 via `ctypes` (no pywin32). |
| Host window | PySide6 (`QWebEngineView`) — `msbot/ui/shell/host.py` |
| Frontend | React 18 + TypeScript ~5.7, Vite 6, Tailwind 4, Radix UI, class-variance-authority, lucide-react (`webui/package.json`) |
| Native | C: `msbot/native/rb8_norm2.c` → `rb8_norm2.dll`, loaded with `ctypes` |
| Account | Firebase REST (Auth + Firestore) from Python `urllib`; rules in `firebase/` |
| Update | GitHub Releases + ECDSA P-256 signatures (Windows CNG through `ctypes`) |
| Packaging | PyInstaller (one-folder) + Inno Setup (one installer EXE) — `release_build/` |
| Legacy UI | QFluentWidgets (`msbot/ui/modern/`), plain Qt (`msbot/ui/main_window.py`) — not in customer builds |

### 1.3 How the parts communicate
```
 React page (webui)  ──console.log("MSBOT_CMD {json}")──▶  QWebEngine host (host.py)
        ▲                                                       │ javaScriptConsoleMessage
        │ runJavaScript(window.__msbotPush(channel, payload))   ▼
        └───────────────────────────────────────────────  CommandBridge (allow-list, length cap)
                                                                │ → *_commands.py handlers → services
 Python ── ctypes ──▶ Win32 (GDI capture, SendInput, mutex, DPAPI, CNG)   and   rb8_norm2.dll
```
* **Page → Python:** one console line `MSBOT_CMD <json>` (`CMD_PREFIX` in `webui/src/bridge/core.ts`; `PREFIX` in `msbot/ui/command_bridge.py`). No QWebChannel, no file chooser; unknown commands refused.
* **Python → page:** `window.__msbotPush(channel, payload)` (`push_js` / `deliver_js` in `host.py`) plus legacy globals (`__msbotSnapshot`, `__msbotReply`, …). Channels: `snapshot, pages, prompt, notify, app, calib, monster, onboarding, update, dash, history, resources, account, keys_catalog, keys_state`.
* **Native:** `msbot/perception/native_match.py` binds the DLL; the DLL is a bit-exact, optional pre-pass for template-match normalisation (see §4.12).
* **Out-of-process:** `msbot/farm/release_guard.py` runs as a separate process that releases keys if the bot dies.

---

## 2. Architecture and flow

### 2.1 Diagram
```
MSFarmBot.exe (release_build/launcher.py) ── asks msbot/update/startup.py which version ──▶ app EXE
                                   │
                    msbot/modern_app.py  (customer entry; Qt app, single-instance mutex)
                                   │
        ┌──────────────────────────┴───────────────────────────┐
  ui/shell/host.py (QWebEngine + CommandBridge)          ui/shell/session.py (ShellSession)
        │  React UI: webui/src (account → map chooser → main)      │ owns per-map session
        │                                                          ▼
  ui/*_commands.py, status_service, page_data           VisionWorker thread (engine.py)
        │                                                capture.py → PerceptionEngine → Observation
        ▼                                                          │ (perception/*, rb8 diagnostics)
  account/*  update/*  config/profile storage                       ▼
                                                    FarmPanel (ui/farm_panel.py)
                                                      ├─ FarmLoop thread + Planner (farm/)   or
                                                      └─ SmartPatrolRun (smart_patrol/app_run.py)
                                                              Controller → Executor → InputEngine (farm/input.py)
                                                                                            │ Win32 SendInput
                                                   release_guard process ◀── key lists ─────┘ (dead-man release)
```

### 2.2 Startup → shutdown
1. **Launcher** `release_build/launcher.py` (installed) asks `msbot/update/startup.py` for the active version and starts it (frozen entry: `release_build/msbot_entry.py` → `msbot.modern_app`). From source use `run_modern.cmd`.
2. `modern_app.py`: DPI awareness (`capture.enable_dpi_awareness`), single-instance mutex (`single_instance.py`), logging (`diagnostics.py`), data-root/migration (`release.py`, `migrate.py`), builds the Qt app and the shell host.
3. **React boot** (`webui/src/App.tsx`): phase 1 account gate, phase 2 map chooser, phase 3 main layout (Full / Compact / Mini). Account state from `account/service.py`; game input requires entitlement (`account/entitlement.py`).
4. **Connect:** `ShellSession` (`ui/shell/session.py`) loads the map pack/settings (`maplib.py`, `map_settings.py`), verifies the game window, and starts `VisionWorker` (`engine.py`). R-B8 diagnostics are prepared off the UI thread (`ui/rb8_prepare.py`).
5. **Observe:** each tick capture → perception → immutable `Observation`; the host publishes status snapshots to the page.
6. **Start:** `FarmPanel.start_farm` starts the key-release guard first (no guard → no start), then either `FarmLoop` or `SmartPatrolRun`. Input passes through `InputEngine` gates (authorisation, foreground pin, F12 `EmergencyStop`, input leases, conflicting-key refusal).
7. **Stop:** user stop / F12 / safety stop → loop ends, all keys released, then the guard is told of the clean stop. Sessions are logged (`session_history.py`, `dashboard_stats.py`).
8. **Shutdown:** worker threads joined, overlay closed, mutex released.

---

## 3. Source map (first-party)

"Deps" lists the main project modules imported. Class/function lists are the principal ones, not exhaustive. Status: **Active**, **Legacy** (kept, not the customer path), **Dev/Lab** (tooling), **Generated** excluded.

### 3.1 Entry points and shared core (`msbot/*.py`)
| File | Responsibility / logic | Main symbols | Deps | Status |
|---|---|---|---|---|
| `msbot/modern_app.py` | Customer application entry; builds Qt app, shell host, workers | `main` | ui/shell, release, account, update | Active |
| `msbot/app.py`, `msbot/__main__.py` | `python -m msbot` developer window | `main` | ui/main_window | Legacy |
| `msbot/maps_app.py` | Map-library developer launcher (`run_maps.cmd`) | `main` | maplib, library | Legacy/Dev |
| `msbot/version.py`, `msbot/branding.py` | Version string; product name/branding | `VERSION` | — | Active |
| `msbot/release.py` | Dev/lab vs customer split; `data_root`, `resource_path`, `is_frozen`, `may_write_screen_images()`; customer builds never write screen images | — | — | Active |
| `msbot/install_layout.py` | Install/version directory contract used by launcher/updater | — | release | Active |
| `msbot/single_instance.py` | Named-mutex single instance | — | — | Active |
| `msbot/diagnostics.py`, `diag_record.py`, `stage_profile.py` | Logging/crash log; diagnostic recording (dev only); per-stage timing profile | — | release | Active |
| `msbot/migrate.py` | Move legacy data into the per-user data root | — | release, config | Active |

### 3.2 Capture, observation, engine
| File | Responsibility | Main symbols | Deps |
|---|---|---|---|
| `msbot/capture.py` | Read-only Win32 GDI window capture; file replay source | `WindowSource`, `FileSource`, `Frame`, `enable_dpi_awareness` | — |
| `msbot/client.py` | Client variant (Cosmic 800×600 / Classic 1366×768) and geometry constants | variant helpers | — |
| `msbot/observation.py` | Immutable result types | `Observation`, `PlayerObs`, `MonsterObs`, `MinimapObs`, `VitalObs`, `Status` | — |
| `msbot/engine.py` | `PerceptionEngine` (pure Frame→Observation) and `VisionWorker` (capture-perception-overlay thread) | `PerceptionEngine`, `VisionWorker` | capture, perception/*, scheduler, config |
| `msbot/scheduler.py` | Decides which detectors run on which tick | `LookScheduler` | — |
| `msbot/overlay.py`, `ui/game_overlay.py`, `ui/overlay_hud.py` | Display-only overlay on the game | — | observation |

### 3.3 Perception (`msbot/perception/`)
| File | Responsibility | Deps |
|---|---|---|
| `character.py` | Character head template match (colour TM_CCOEFF_NORMED or gray CCORR) | matching, config |
| `name_tag.py` | Name-tag confirmation of character identity | matching |
| `monsters.py` | Monster template detection | matching, native_match |
| `monster_bar.py` | Monster HP-bar detection | — |
| `matching.py` | Shared template-matching primitives | — |
| `minimap.py` | Minimap rectangle and yellow player marker | — |
| `vitals.py` | HP/MP percentage by colour-column votes | config |
| `verification.py` | Lie Detector recognition (recognises only, never interacts) | — |
| `map_learn.py`, `auto_template.py` | Learning/auto-creating templates | matching |
| `stats.py` | Status-bar EXP/level reader, `ExpTracker` | — |
| `native_match.py` | `ctypes` binding for `rb8_norm2.dll` (opt-in, fallback to OpenCV) | native/ |

### 3.4 Maps and geometry
| File | Responsibility | Main symbols |
|---|---|---|
| `msbot/maplib.py` | Map packs; `identify` map from screen; map↔monster association | `identify` |
| `msbot/map_names.py`, `map_titles.py`, `title_check.py` | Map names, title images, title verification | — |
| `msbot/map_settings.py`, `map_facts.py` | Per-map settings and static facts | — |
| `msbot/map_import.py`, `wz_map.py` | Importing map data (WZ-derived) | — |
| `msbot/library.py` | Map library access | — |
| `msbot/geometry.py` | Platform/rope geometry layer, registration of minimap to geometry (art correlation, tie-breaking candidates) | `GeometryLayer`, `register`, `art_corr`, `art_candidates` |
| `msbot/geometry_catalog.py` | Catalog of verified geometries | `Catalog` |
| `msbot/patrol_area.py` | Restricted Patrol Area data model | — |
| Data dirs | `msbot/geometry_catalog/`, `msbot/maps/`, `msbot/library/`, `msbot/lab_titles/`, `msbot/assets/` (incl. `assets/keys`) | — |

### 3.5 Configuration, profiles, calibration, keys
| File | Responsibility | Main symbols |
|---|---|---|
| `msbot/config.py` | JSON profile store | `ConfigStore`, `Profile`, `CharacterConfig`, `MonsterConfig`, `MinimapConfig`, `VitalsConfig` |
| `msbot/character_profile.py`, `character_keys.py`, `combat_config.py`, `combat_profile.py` | Character/key bindings and combat settings | — |
| `msbot/settings_model.py` | Settings data model | — |
| `msbot/calibration_backup.py` | Calibration backup/restore | — |
| `msbot/calibration_flow.py`, `monster_flow.py`, `calib/fight.py` | Calibration wizards' logic (character, monster, fight) | — |
| `msbot/key_scan.py` | Keyboard-mapping Level-2 import: offline image matching, no OCR | — |
| `msbot/readiness.py` | Smart Patrol readiness checks | — |
| `msbot/session_history.py`, `dashboard_stats.py`, `run_notices.py` | JSON-lines session history; dashboard figures; run notices | — |
| `msbot/notify.py` | ntfy phone notifications and alarm | — |
| `msbot/confirmations.py` | Confirmation prompts | — |

### 3.5b Farm loop and input (`msbot/farm/`)
| File | Responsibility | Main symbols |
|---|---|---|
| `input.py` | **The only module that sends input.** Win32 keyboard, input engine, leases, conflicting-key refusal, emergency stop, window pinning | `Win32Keyboard`, `InputEngine`, `EmergencyStop`, `InputOwner`, `PinnedGame` |
| `loop.py` | Farm loop thread | `FarmLoop` |
| `planner.py` | Single-platform walk/attack decisions | `Planner`, `Decision` |
| `ground.py` | Ground tracking | `GroundTracker` |
| `config.py` | Farm configuration | — |
| `release_guard.py` | Separate process: releases keys if host dies | — |
| `lab_verification.py` | Lab window verification | — |
| `recorder.py` | Farm-run recorder (dev/lab only) | — |

### 3.6 Smart Patrol (`msbot/smart_patrol/`)
| File | Responsibility |
|---|---|
| `controller.py` | Core decision logic: localisation use, navigator, per-platform planner, intents, start-up/recovery episodes, jumps, rope alignment |
| `executor.py` | `Executor`, `SessionLimits`, `SmartPatrolSession`: turns intents into guarded input |
| `app_run.py` / `app_config.py` / `assembly.py` | `SmartPatrolRun` (application run), `RunRequest`, single session assembly |
| `localize.py` | `Localizer`, `RegistrationOffset` (minimap → world position) |
| `navigator.py`, `geograph.py`, `world.py`, `route.py` | Platform graph and routing (`geograph.py` is a frozen copy) |
| `jumps.py`, `jump_attack.py`, `skill.py` | Jump-up legs; jump attacks; skill use |
| `rope_screen.py` | Screen-based rope/ladder detection (frozen criteria) |
| `policy.py` | Per-tick `Snapshot` and the action permission table `permit` |
| `occlusion.py`, `located.py` | Occlusion manager and "located, not recognised" walking (OFF by default) |
| `response.py`, `sightings.py` | Action-result tracking; monster sightings → goals |
| `area.py`, `map_data.py`, `monster_source.py`, `profile.py` | Restricted area use, map data, monster feed, marker profile |
| `session_keys.py`, `session_checks.py` | Keys a configuration may press; post-run checks |
| `live.py`, `actions.py` | Dry-run session; mock sink |

### 3.7 R-B8 diagnostics and native
| File | Responsibility |
|---|---|
| `rb8/catalog.py`, `rb8/diagnostics.py` | Read-only monster-recognition diagnostics on a background thread; optional native pre-pass |
| `rb8/FROZEN_BASELINE.md`, `rb8/README.md`, `rb8/tests/` | Frozen baseline notes and tests |
| `msbot/native/rb8_norm2.c` | C normalisation matching OpenCV TM_CCOEFF_NORMED bit-for-bit |
| `msbot/native/test_native.c`, `build.cmd`, `BINARY.json`, `rb8_norm2.dll`, `README.md` | ASan test driver; build; SHA-256 pin; binary; docs |

### 3.8 UI (Python side, `msbot/ui/`)
| File | Responsibility | Status |
|---|---|---|
| `shell/host.py` | QWebEngine host, bridge I/O, V8 heap cap, local page only | Active |
| `shell/session.py`, `facade.py`, `account_gate.py`, `presenter.py`, `status_view.py` | Map session flow; `AppFacade`; account gating; presenters | Active |
| `command_bridge.py` | Allow-listed command dispatch | Active |
| `status_service.py`, `page_data.py`, `run_words.py`, `log_parse.py`, `map_preview.py`, `settings_binding.py`, `qt_requests.py`, `prompts.py` | Snapshot/page data, wording, log parsing, previews, bindings | Active |
| `calibration_commands.py`, `onboarding_commands.py`, `keys_commands.py`, `combat_commands.py`, `patrol_area_commands.py`, `dashboard_commands.py`, `update_commands.py` | Command handlers per React screen | Active |
| `farm_panel.py` | Hosts farm loop/Smart Patrol and the release guard | Active |
| `app_resources.py`, `rb8_prepare.py` | App CPU/RAM; off-thread R-B8 preparation | Active |
| `main_window.py`, `map_chooser.py`, `calibration.py`, `monster_wizard.py`, `widgets.py`, `react_preview.py` | Qt developer window and Qt wizards | Legacy |
| `modern/*` (13 files) | QFluentWidgets developer window; excluded from customer builds | Legacy |

### 3.9 Account and update
| File | Responsibility |
|---|---|
| `msbot/account/service.py`, `firebase.py`, `transport.py`, `store.py`, `entitlement.py`, `config.py`, `commands.py` | Sign-in, Firebase REST, urllib transport, DPAPI-stored refresh token only, pure `entitled`, commands. 60-minute trial + admin role. |
| `firebase/` | `firestore.rules`, `firebase.json`, `.firebaserc`, emulator package, README |
| `msbot/update/manifest.py`, `signature.py`, `keys.py`, `source.py`, `github.py`, `updater.py`, `apply.py`, `cleanup.py`, `migration.py`, `startup.py`, `errors.py` | Signed manifest, ECDSA verification, trusted keys, GitHub Releases source (only network module), download/apply/rollback, cleanup, version selection at startup |

### 3.10 React/TypeScript (`webui/`)
| Path | Responsibility |
|---|---|
| `webui/package.json`, `tsconfig*.json`, `vite*.config.ts`, `index.html` | Build config. Dev-only entries: `design-system.html`, `keyboard-mapping-preview.html`, `update-preview.html` |
| `webui/src/main.tsx`, `App.tsx` | Bootstrap; 3 phases × 3 layouts |
| `webui/src/bridge/{client,core,contract,hooks,prompts,toasts,types,index}.ts` | Bridge hub, channels, payload validation, prompt queue, toasts |
| `webui/src/screens/` | `account/`, `alerts`, `calibration/`, `chooser`, `dashboard/`, `diagnostics`, `farming/`, `history/`, `keyboard`, `logs`, `maps`, `mini`, `monsters`, `onboarding/`, `patrol-area/`, `settings`, `update/` |
| `webui/src/features/keyboard-mapping/` | Keyboard Mapping UI (board, item picker, editor, action bar) |
| `webui/src/components/` | Shared components; `ui/` design-system primitives |
| `webui/src/design-system/` | Tokens, CSS, breakpoints; `showcase/` dev only |
| `webui/src/lib/`, `styles/` | Helpers, branding, CSS |
| `webui/public/onboarding/*.png` | Onboarding example images (from `tools/onboarding_examples.py`) |
| `webui/scripts/check-bundle.mjs`, `third-party-notices.mjs` | Bundle guard (no preview/mock text); licence notices |
| `webui/tests/*.test.ts` | Node `--test` suite |

### 3.11 Packaging (`release_build/`)
`build.py` (PyInstaller + Inno Setup, developer-run), `bundle_manifest.py` (runtime asset list), `msbot.spec`, `installer.iss`, `msbot_entry.py`, `launcher.py`, `licenses.py`, `lgpl_sources.py`, `decisions.py` (owner-recorded release gates), `package_update.py`, `release_key.py`, `PUBLISHING.md`, `notices/` (terms, LGPL/GPL texts, source offer).

### 3.12 Tools (`tools/`, developer/lab only)
* **Lab automation:** `lab_batch.py`, `lab_grant.py`, `lab_video.py`, `lab_warp.py`, `lab_notify.py`, `lab_title.py`, `smart_patrol_session.py`, `observe_movement.py`, `observe_top_entry.py`, `jump_probe.py`, `movement_test.py`, `live_check.py`, `botview.py`.
* **Benchmarks/replay:** `bench_monsters.py`, `bench_offline.py`, `replay_planner.py`, `ui_benchmark.py`.
* **Map/pack builders:** `make_map_pack.py`, `build_draft_packs.py`, `draft_*.py`, `link_packs.py`, `map_import.py`, `map_names.py`, `map_coverage.py`, `geometry_catalog.py`, `phase2_build_library.py`, `add_cosmic_lab_templates.py`, `calibration_backup.py`.
* **Keyboard mapping data:** `km_catalog_export.py`, `km_cut_scan_data.py`, `km_save_frame.py`, `km_scan_eval.py`.
* **Screenshots/stand-ins:** `standin_game.py`, `overlay_standin_test.py`, `modern_*.py`, `share_screenshots.py`, `draft_screenshots.py`, `onboarding_examples.py`.

### 3.13 Other
* Launchers: `run*.cmd` (developer/lab). Customer path is `run_modern.cmd` / installed EXE.
* `.claude/` (`settings.json`, `hooks/guard.py`, `agents/`, `skills/`): AI-assistant workflow guard; not product code.
* Docs: `ARCHITECTURE.md`, `MASTER_PLAN.md`, `HANDOVER_UI_PHASE.md`, `AGENTS.md` (Smart Patrol decision history), `docs/phase2/PHASE2_STATUS.md`, `docs/keyboard-mapping/{SPEC,PROGRESS}.md`.
* `tests/` (Python, `unittest`) and `tests/fixtures/`.

---

## 4. Functional map

| # | Subsystem | Technology | Files |
|---|---|---|---|
| 1 | Screen capture | Win32 GDI via ctypes | `msbot/capture.py`, `client.py` |
| 2 | Computer vision | OpenCV/NumPy template matching | `msbot/perception/*`, `engine.py`, `scheduler.py` |
| 3 | Character recognition | Head template + name tag | `perception/character.py`, `name_tag.py`, `config.py` |
| 4 | Monster recognition | Templates + HP bars; R-B8 diagnostics | `perception/monsters.py`, `monster_bar.py`, `rb8/*`, `monster_flow.py` |
| 5 | Minimap | Rect + marker | `perception/minimap.py`, `geometry.py`, `smart_patrol/localize.py` |
| 6 | Map recognition | Title/minimap identification | `maplib.py`, `map_titles.py`, `title_check.py`, `map_names.py`, `perception/map_learn.py` |
| 7 | HP/MP | Colour-column votes | `perception/vitals.py`, `config.py` |
| 8 | Calibration Wizard | Python flow + React screens | `calibration_flow.py`, `monster_flow.py`, `ui/calibration_commands.py`, `ui/onboarding_commands.py`, `webui/src/screens/calibration/`, `onboarding/` |
| 9 | Keyboard Mapping/Import | Offline image matching | `character_keys.py`, `key_scan.py`, `ui/keys_commands.py`, `webui/src/features/keyboard-mapping/`, `msbot/assets/keys` |
| 10 | Navigation/decisions | Farm planner; Smart Patrol controller | `farm/planner.py`, `smart_patrol/*` |
| 11 | Windows integration | ctypes: GDI, SendInput, mutex, DPAPI, CNG | `capture.py`, `farm/input.py`, `single_instance.py`, `account/store.py`, `update/signature.py` |
| 12 | Native C/DLL | C, ctypes | `msbot/native/*`, `perception/native_match.py` — optional, off by default (`Diagnostics(native=True)`); never runs alongside the OpenCV path; recoverable failure disables it, a fault raises `NativeFault` |
| 13 | Threads | `threading.Thread` | `engine.VisionWorker`, `farm/loop.py`, `farm/input.py`, `farm/release_guard.py`, `smart_patrol/app_run.py`, `rb8/diagnostics.py`, `notify.py`, `monster_flow.py`, `ui/command_bridge.py`, `ui/rb8_prepare.py`, `ui/update_commands.py`, `ui/dashboard_commands.py`, `ui/keys_commands.py`, `account/commands.py` |
| 14 | Connect/Start/Stop/Shutdown | Qt + workers | `ui/shell/session.py`, `ui/farm_panel.py`, `modern_app.py`, `farm/release_guard.py` |
| 15 | App state | Immutable snapshots pushed to page | `ui/status_service.py`, `ui/shell/status_view.py`, `webui/src/bridge/hooks.ts` |
| 16 | Config/profile storage | JSON in per-user data root | `config.py`, `map_settings.py`, `release.py`, `migrate.py`, `calibration_backup.py`, `session_history.py` |
| 17 | Cosmic/Classic | One core, client variant | `client.py`, `release.py`; Classic is offline/read-only in testing |
| 18 | React ↔ Python | Console-line commands, `__msbotPush` | see §1.3 |
| 19 | Dashboard/statistics | Python stats + React | `dashboard_stats.py`, `perception/stats.py`, `ui/dashboard_commands.py`, `webui/src/screens/dashboard/`, `history/` |
| 20 | Licensing/Auto Update | Firebase entitlement; signed GitHub releases | `msbot/account/*`, `firebase/*`, `msbot/update/*`, `ui/update_commands.py`, `webui/src/screens/account/`, `update/` |
| 21 | EXE packaging | PyInstaller + Inno Setup | `release_build/*` |

**Safety mechanisms (keep intact):** F12 emergency stop, input leases and key-conflict refusal, foreground/window pinning, out-of-process key-release guard, Lie Detector alert (never interacts), account entitlement for game input, customer builds never writing screen images.

---

## 5. Current project status

* **Version/branch:** 0.1.7, `owner/personal-dev-017`. Tags include `v017-rc1`.
* **Implemented (in source):** capture/perception pipeline; farm loop; Smart Patrol navigation (ropes, ladders, jump-up, drops, recovery, start-up calibration); combat/potion handling (HP potions; MP potions off); React UI (account, chooser, dashboard, farming, history, alerts, monsters, keyboard mapping, patrol area, settings, update); calibration/onboarding; account gate; signed update core; release/installer build scripts.
* **Optional/off by default:** native pre-pass; Smart Patrol `located_walk` (occlusion manager).
* **Incomplete / open** (from `AGENTS.md`; live-validation claims belong to that file): character occlusion behind foreground vegetation (P-10, critical); rope alignment and close-pair rope identity (P-11); side-jump failures (P-7); drop-down decision (D-1); monsters hidden by vegetation/bridges (P-1) and routes ignoring monsters (P-2); floor-piece start calibration and falls on tiny platforms (accepted limitations). Smart Patrol was validated live only in a private Cosmic lab; Classic is not live-tested. Verify Restricted Patrol Area runtime use in `smart_patrol/area.py` (older docstrings in `patrol_area.py` say it was not read at run time).
* **Distribution gates:** game images/map data rights and licensing are owner decisions (`release_build/decisions.py`); React is the only customer UI.
* **Tests:** `tests/` (~250 Python files, `unittest`), `tests/fixtures/`, `rb8/tests/`, `webui/tests/*.test.ts`. Many tests need recordings/lab videos that are untracked and skip when absent. A historical baseline recorded in `AGENTS.md` was about 1,620 tests with a handful of failures; later commits fixed some test debt — re-run to get current numbers.

## 6. Development and build

```powershell
# Python tests (targeted; never enable real OS input)
$env:MSBOT_OS_INPUT_TEST = '0'
.\.venv-ui\Scripts\python.exe -m unittest tests.test_smart_patrol

# Run from source (customer UI)
.\run_modern.cmd

# Frontend
cd webui; npm install; npm run dev        # dev server
npm run typecheck; npm test               # checks
npm run build                             # outputs to msbot/ui/web/ (generated)
```
* Use the existing `.venv-ui` (do not recreate it).
* Native DLL rebuild: `msbot/native/build.cmd` (the DLL is pinned by SHA-256 in `BINARY.json`).
* EXE: `release_build/build.py` (PyInstaller + Inno Setup; developer-run; see `release_build/PUBLISHING.md`). Not run for this document.
* Environment: running from source is the *development/lab* configuration; a frozen build or `MSBOT_RELEASE=1` is *customer*. `MSBOT_LAB` is the only input switch; `MSBOT_DIAGNOSTIC_RECORDING=0` disables dev recordings.
