# Smart Patrol project instructions

## Resume and preserve the project

Read the current request, then `START_HERE.md`, `SESSION_RESUME.md`, `HANDOFF.md`, `SESSION_LOCK.json` and `ROADMAP.md` in `C:/GIT/MAPLE_BOT_CONTEXT`. For movement work read `RECOVERY_WIP.md`, `STAGE2_PLAN.md`, `STAGE2_PREP_REPORT.md`, `STAGE3_CHECKLIST.md`, `INDEPENDENT_MOVEMENT_REVIEW.md` and `STAGE2_DESCENT_ACCEPTANCE.md` in that context directory's `poc_readiness` folder.

Verify branch, HEAD, recent history and working tree against the latest checkpoint. Follow the context directory's advisory lock procedure. Continue Smart Patrol on `smart-patrol-v1` unless the user directs otherwise. Preserve unrelated files, recordings, local changes, historical reports and evaluation results. Stage named paths and commit completed changes in reviewable units. Merges, resets and discarding work require separate authorization.

## Development priorities and scope

Prioritize a stable, measurable movement POC in the authorized private Cosmic lab. Reuse the existing perception engine, geometry, planner, input safeguards and fake-keyboard harness. Partial coverage is acceptable. Keep general recovery and supervised validation policies explicit. Score an accepted climb against the world's actual destination at the decision tick. Record local abandonment, a safety stop and successful travel as separate outcomes.

The current development scope is offline. Use existing recordings or synthetic frames and fake keyboards. A dry launcher can still capture a live window by default, so inject a replay source when exercising the session tool. Keep real OS input tests disabled. Live sessions, new gameplay recordings, external game services and combat are outside this authorization. Preserve the foreground check, input leases, emergency stop, health, freshness, position and session guards. Future scope changes require explicit user direction.

Keep physical grab tolerance independent of controller settings. Pixel repeatability, a detector hit and an accepted mock landing each answer different questions. Retain negative cases for occlusion, stale registration and unexpected landings. Avoid map-specific exceptions, threshold relaxation, research restarts, UI work and model training.

## Offline verification

Use the repository's `.venv-ui` Python. Exercise the normal entry points with the focused suite.

```powershell
$env:MSBOT_OS_INPUT_TEST = '0'
.\.venv-ui\Scripts\python.exe -m unittest tests.test_smart_patrol tests.test_smart_patrol_live tests.test_smart_patrol_stage2 tests.test_smart_patrol_tool
```

For a recordings-and-mocks regression, use full discovery and explicitly skip the live desktop-capture test.

```powershell
$env:MSBOT_OS_INPUT_TEST = '0'
@'
import sys
import unittest
from tests.test_stabilization import TestGdiCapture
unittest.skip("Recorded frames and mocks only")(TestGdiCapture)
suite = unittest.defaultTestLoader.discover("tests", top_level_dir=".")
result = unittest.TextTestRunner(verbosity=2).run(suite)
sys.exit(not result.wasSuccessful())
'@ | .\.venv-ui\Scripts\python.exe -
```

## Continuity

Update HANDOFF, SESSION_RESUME, SESSION_LOCK, ROADMAP, RECOVERY_WIP and affected Stage 2 or assessment reports at milestones and handoff. Keep the latest status first and preserve historical evidence. Follow the shared documentation workflow for PROJECT_STATE and CHANGELOG. The shared context is outside the application Git repository. Record commit hashes, exact test results and skips, artifact paths, known limitations, authorization boundaries and the next decision. Finish with a readiness verdict for the specific validation proposed and release or pause the advisory lock.
