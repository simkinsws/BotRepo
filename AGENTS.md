# Smart Patrol project instructions

## Resume and preserve the project

Read the current request, then `START_HERE.md`, `SESSION_RESUME.md`, `HANDOFF.md`, `SESSION_LOCK.json` and `ROADMAP.md` in `C:/GIT/MAPLE_BOT_CONTEXT`. For movement work read `RECOVERY_WIP.md`, `STAGE2_PLAN.md`, `STAGE2_PREP_REPORT.md`, `STAGE3_CHECKLIST.md`, `INDEPENDENT_MOVEMENT_REVIEW.md` and `STAGE2_DESCENT_ACCEPTANCE.md` in that context directory's `poc_readiness` folder.

Verify branch, HEAD, recent history and working tree against the latest checkpoint. Follow the context directory's advisory lock procedure. Continue Smart Patrol on `smart-patrol-v1` unless the user directs otherwise. Preserve unrelated files, recordings, local changes, historical reports and evaluation results. Stage named paths and commit completed changes in reviewable units. Merges, resets and discarding work require separate authorization.

## Development priorities and scope

Prioritize a stable, measurable movement POC in the authorized private Cosmic lab. Reuse the existing perception engine, geometry, planner, input safeguards and fake-keyboard harness. Partial coverage is acceptable. Keep general recovery and supervised validation policies explicit. Score an accepted climb against the world's actual destination at the decision tick. Record local abandonment, a safety stop and successful travel as separate outcomes.

Current authorization covers offline work and one supervised, read-only observation of the Mushroom Garden top rope entrance in the private Cosmic client. The operator positions the character. Use only game-client pixels and existing perception for that observation. Keep automated keyboard input disabled. For offline tests inject recordings or synthetic frames and fake keyboards. Keep real OS input tests disabled. Preserve foreground, lease, emergency-stop, health, freshness, position and session guards. New maps, input-enabled sessions and combat require separate user direction.

Final-POC requirement (user, 2026-11-30): ordinary knock-backs and falls onto a known platform must be recovered (re-plan from the landing platform, recovery mode), not a permanent stop; Stage 2 validation mode keeps latching for supervised acceptance. Real evidence: Mushroom Garden run 1 (tests/test_smart_patrol_knockback.py) and Ant Tunnel I (tests/test_smart_patrol_knockback_at1.py). Keep physical grab tolerance independent of controller settings. Pixel repeatability, a detector hit and an accepted mock landing each answer different questions. Retain negative cases for occlusion, stale registration and unexpected landings. Avoid map-specific exceptions, threshold relaxation, research restarts, UI work and model training.

## Mandatory product principles (D66, 2026-11-30, user): WE ARE NOT AIMING FOR PERFECTION

- We do not require 100% rope or ladder recognition.
- We do not require 100% successful movement attempts.
- We do not require access to every platform.
- We do not require detection of every monster in every frame.
- Occasional recognition failures, missed climbs and ordinary disturbances are acceptable.
- Meaningful platform coverage, generalization and recovery are essential.
- Manual per-map calibration and predefined routes are unacceptable as product requirements.
- Do not pursue marginal improvements once a capability is sufficiently functional for the POC.
- Do not confuse passing regression tests with demonstrated product functionality.
- Do not spend hours solving theoretical problems that do not meaningfully affect functionality.
- Distinguish genuine safety failures from ordinary recoverable functional failures.

The primary objective is a functional, sufficiently reliable, generic POC in the authorized private Cosmic lab. Preserve the existing architecture unless evidence demonstrates a fundamental problem. Rope and ladder navigation has already received considerable investment: no endless optimization cycles.

## Core requirement: autonomous recovery (D68, 2026-11-30, user; extends D64 and D66)

AUTONOMOUS RECOVERY IS A CORE POC REQUIREMENT, NOT AN OPTIONAL FUTURE IMPROVEMENT. Normal gameplay is not an exact science: human players also miss ropes, fall from platforms, get knocked back and end up in unexpected positions.

The product must tolerate ordinary disturbances, reassess its current state and keep functioning without operator intervention. This covers:
- falling onto another platform;
- monster knock-back;
- missing a rope or ladder;
- unexpected positioning;
- temporary recognition or localization ambiguity;
- unsuccessful movement attempts;
- blocked routes and repetitive traversal.

Rules:
- These events are NOT genuine safety failures and must not automatically be treated as such.
- Keep emergency stops and every genuine safety mechanism unchanged.
- Keep strict milestone validation distinct from normal product recovery.
- Never count an unverified transition as successful.
- Measure overall session functionality, not the perfection of every action. Do not require 100% success, perfect recognition or complete map coverage.
- Scope: recorded for the upcoming recovery milestone (D62 priority 4). Do not widen the current implementation to cover every recovery scenario now.
- Known gaps to address then:
  - pausing on an unplanned known rope until the watchdog;
  - repetitive traversal while a leg cools down;
  - calibration requires a start >= 3 minimap px from a rope;
  - validation-mode latches on knock-backs at arrival;
  - strict mode stops when a rope passes another platform's height (mock, Henesys Hunting Ground I; seen after 032c069);
  - more abandons in the mock after 032c069 (55 -> 70): the bot keeps trying instead of pausing. Documented, not fixed.

## Expected product behaviour (D70, 2026-11-30, user; PERMANENT requirement; refines D64, D66 and D68)

We are building a functional product, not a perfect navigation simulator or an academic research project. Ordinary gameplay events are NOT critical failures and must not terminate the session:
- Falling from a platform: recognize the new position and continue.
- Missing a rope or ladder: continue operating on the current platform, or reconsider the route later.
- Monster knock-back: reassess the position and continue.
- Brief character or monster recognition failures: tolerate the temporary uncertainty and recover.
- A failed navigation attempt: choose another available action rather than terminating the session.
- Partial map coverage: perfectly acceptable. We do not care whether every rope, ladder or platform is traversed.

Rules:
- Future integrated behaviour prioritizes continuous productive activity over perfect navigation. That includes combat, once its milestone is separately approved for the private Cosmic lab.
- Keep the genuine safety mechanisms intact: emergency stop, focus protection and input release.
- Keep strict validation available for isolated technical tests, but its acceptance criteria are NOT the definition of successful product behaviour.
- Prefer simple, reliable recovery and continued operation over complicated validation mechanisms. Do not overengineer.
- Goal: a working, stable POC.
- This requirement does not by itself expand the current implementation scope.

## Development methodology (D69, 2026-11-30, user; mandatory for every session and coding agent)

1. **Incremental development, one milestone at a time.**
   - Work on one clearly defined functional milestone at a time.
   - Before implementing, define its scope, acceptance criteria and stopping criteria.
   - Preserve successful functionality.
   - Create clear Git checkpoints (commits, tags) after meaningful functional milestones.
   - Keep changes small, understandable and reversible.
   - Do not modify several complex subsystems at once.
   - If a fix starts a chain of regressions, stop and reassess the approach instead of adding conditions.
   - Do not start the next milestone without sufficient evidence of functionality for the current one.
2. **Risk-based testing.** Do not run the whole regression after every minor change.

   | Change | Verification |
   |---|---|
   | Documentation, wording, simple logging | basic verification only |
   | Small isolated change | targeted tests |
   | Localization, calibration, navigation or interconnected logic | the relevant regression |
   | Complex architecture, input infrastructure, safety-critical | broader regression |
   | Milestone completion | appropriate verification and a stable checkpoint |

   - When a simulation regression appears, first decide whether it reflects a real product problem, an existing latent issue or a simulator limitation, before changing production code.
   - Passing hundreds of tests is not a substitute for demonstrated functionality.
   - Rule (user, 2026-12-01), for every session and agent:
     - Never run the full regression after every prompt or minor change. Run the targeted tests of the components the change affects.
     - Reserve the full regression for significant core changes, integration checkpoints and milestone completion.
     - Prioritize practical validation over repeated regression runs.
   - **MANDATORY testing efficiency rule (user, 2026-12-03; permanent, every session and agent):**
     - Small changes require small, directly relevant tests.
     - Test only the modified functionality and its genuinely affected dependencies.
     - Do NOT automatically run every Smart Patrol test module merely because Smart Patrol was modified.
     - Reuse valid test evidence from unchanged components.
     - Complete implementation, independent review and review fixes BEFORE running broader validation.
     - Any substantial expansion of the test scope requires a specific technical justification, stated before the run.
     - Full regression is reserved for significant cross-component changes, justified risks and release acceptance.
     - Never compromise safety or verification requirements for speed.
     - Never restart a running test suite just to measure its duration or answer a progress question. Check the existing process and its output instead. If duplicate test processes are running, stop only the redundant one.
     - Reason: the N1 targeted run (356 tests, about 16 minutes) was far broader than the change needed; development cycles must be substantially more efficient.
3. **Functionality over perfection (D66).**
   - 100% success is not the goal. Occasional missed ropes, ladders and monsters, unreached platforms, unsuccessful attempts, minor inaccuracies and delays are acceptable when they do not prevent meaningful functionality.
   - Once a capability is sufficiently reliable for the POC, stop optimizing it and move on.
   - No marginal improvements, unnecessary threshold tuning or theoretical edge cases without demonstrated functional impact.
4. **Autonomous recovery (D68).**
   - Ordinary disturbances are recoverable events, not automatic reasons to end a session.
   - Measure overall session functionality.
   - Keep genuine safety guarantees and emergency controls.
   - Never count an unverified transition as successful.
   - Strict milestone validation and product recovery serve different purposes; strict validation alone cannot demonstrate product reliability.
5. **Generalization.**
   - A generic system, not an Ant Tunnel I solution.
   - None of these, ever: manual per-map calibration, predefined routes, required start positions as a final product limitation, map-specific detection heuristics or thresholds.
   - Meaningful coverage is sufficient.
   - Validate on existing evidence and on appropriately chosen different maps; do not keep optimizing one test map.
6. **Operator availability.**
   - Ask for a bounded grant (notify first); operator presence is needed only for the items under "What still needs the user" (D73).
   - While available, prefer short supervised observations that give meaningful evidence.
   - While away, use the existing recordings: offline analysis, replay and regression.
   - Request new recordings only for a specific missing observation that blocks a meaningful decision.
   - No game input outside D73 (grant-bounded, recorded, remotely stoppable lab batches).

7. **Reuse existing capabilities.** Before implementing a feature, check whether the project already has an equivalent.
   - Recorded gap: map identification already exists (`msbot/maplib.identify`, `msbot/title_check`, `msbot/map_titles`, the start-up identity in `maps_app`), with map-to-monster association. Smart Patrol's supervised tool still needs a manual `--map` id.
   - Do not implement or redesign map recognition now; review the existing integration at roadmap step 6.
8. **Ordered roadmap.** Not an authorization to implement all steps now:
   1. Complete and checkpoint the height-calibration fix. DONE: 032c069, tag `m2-height-fix-offline`, offline-verified only.
   2. Validate rope and ladder navigation generalization on The Forest South of Ellinia. DONE (user-accepted functional milestone D71, run 6): tag `m3g-fsoe-functional-navigation` = 95cb6a4. Plan was `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/M3_FSOE_GENERALIZATION_PLAN.md`.
   3. Startup localization from arbitrary positions, including near ropes. NEXT:
      - first, a supervised PRODUCT-mode generalization test from a start position the OPERATOR chooses, with unchanged code (no recommendation, no preparation for a specific position);
      - then arbitrary-start support, including starts near ropes and ladders.
   4. Validate and address autonomous recovery from ordinary disturbances. Status:
      - the freezes did not recur in run 6;
      - UNVERIFIED LIVE: the climb-failure abandon path (240dfb3) and the bounded step back (113ecf1).
   5. Repetitive traversal and blocked-route navigation, including one-way falls into areas without verified links (run 7: the FSoE ground is a dead end).
   6. ELEVATED ROPE JUMP-AND-GRAB (D72; must not be forgotten): ropes and ladders whose bottom is above the reach of 'up'. The existing `jump_grab` prototype is OFF by default (live 0/5 at Ant Tunnel I rope 5 in O3).
   7. ADDITIONAL PLATFORM TRANSITIONS (D72; must not be forgotten): planned, verified transitions beyond ropes and ladders. These are intentional drop-down through a platform, jumps across gaps and up to nearby higher platforms, and controlled walk-off drops. None is ever counted as successful without verification.
   8. Review the integration with the existing automatic map recognition.
   9. Evaluate integrated system functionality in the authorized private lab (separate approval).
   10. Validate overall stability.
   11. Only then: dashboard, UI, packaging and non-blocking performance work.
   - Superseded for V1 by the approved V1 roadmap (2026-12-06): D0 / M6 / V4 / M7 / V5 / M8 / M9 (V6) in
     `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/V1_PRIORITIZATION_PROPOSAL.md`, section 0.

## Execution efficiency (user, 2026-12-06; PERMANENT, every session, agent and approved milestone)

Objective: practical V1 completion, a functional and stable product, with maximum useful progress and minimum wasted
time. Not theoretical perfection, not an endless research exercise.

- **Non-negotiable:** quality, correctness, stability and safety. Efficiency never overrides safety boundaries,
  authorization, required validation, evidence quality or a mandatory V1 requirement.
- **Fix and verify material blockers.** Do not prioritize speculative optimization or theoretical perfection.
- **Reuse:** existing evidence, documentation, recordings, test results and proven results.
  - Do not repeat completed investigations, validations, research, reviews or tests without a meaningful reason.
  - Do not reopen accepted or resolved issues without new material evidence.
  - Do not investigate non-blocking edge cases unless the user asks.
- **Limitations:** accept reasonable non-blocking limitations, subject to the user's acceptance and the existing
  mandatory criteria.
- **Product judgment:** where practical product judgment is needed, ask the user for observations from the authorized
  lab instead of automatically opening another investigation.
- **Work packages:** group small related tasks into cohesive packages.
  - Parallelize independent authorized tasks where safe and practical.
  - Respect real dependencies and avoid conflicting code changes.
  - Prefer the simplest sufficient approach.
- **Tests and approvals:**
  - consolidate tests and approval cycles where appropriate;
  - targeted tests for isolated changes;
  - full regression at integration and release gates;
  - no unnecessary intermediate checkpoints or approval cycles.
- **Approved scope:** once a milestone is approved, complete its authorized scope without unnecessary interruptions.
  Escalate only material blockers, safety concerns or decisions that genuinely need the user.
- **Documents:** reports concise, practical and decision-oriented. Never several documents with substantially the same
  content: update the existing one. Preserve important evidence and project history.

## Unattended grant-bounded lab testing (D73, 2026-12-02, user; clarifies D69.6)

In the authorized private Cosmic lab, an input-enabled test counts as **supervised** when ALL of these hold:
1. It runs as an agent-started `tools.lab_batch` under a valid lab grant that the user approved for that test's purpose (remote approval is fine). The grant states the maps and bounds, and `--input` / `--warp` only if the user's approval covers them.
2. It runs with `--video` and `--notify`, and its evidence (report, logs, video or GIFs) is delivered for the user's review.
3. Every existing protection stays in force: the gates, the remote stop (STOP / revoke), and the batch's stop on any safety or abnormal end.

Live watching is not required. The user supervises by approving the bounded grant, receiving notifications, being able to stop remotely at any time, and reviewing the recorded evidence. Milestone acceptance stays with the user, on that evidence.

Limits (capabilities updated 2026-12-03, everything else unchanged):
- **Classic:** never a target of automated testing.
- **Inputs:** movement, jumps, drops and GM warps, under any input grant.
  - **Combat (attacks), HP potions and the native R-B8 pre-pass** were approved by the user on 2026-12-03 for the private Cosmic lab (D58 decided for the lab). Each still needs its OWN flag in the run's grant (`--combat`, `--potions`, `--native`).
  - A movement grant never covers them. MP potions stay off.
- **Grant discipline:**
  - one grant per stated purpose;
  - notify the user's phone BEFORE each grant prompt;
  - no session outside a valid grant;
  - no retries beyond the grant's bounds;
  - an expired or revoked grant ends everything.
- **The agent never:**
  - writes the grant or video files directly;
  - changes the guard, settings, environment variables or Windows security;
  - starts the game client or the bot application;
  - controls the desktop;
  - types into the user's terminal.
- **Stop rules (D69):** two live failures of the same capability → stop and report. Any blocker → stop, notify, wait.

What still needs the user:
- Approving each grant, merge and video deletion (remote).
- Keeping the PC on and unlocked with the Cosmic client running and logged in, with no other use of that desktop during an approved window.
- Starting the client, logging in, reconnecting after a crash, solving a Lie Detector.
- Reviewing the evidence and accepting milestones.

Proposal and rationale: `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/D73_UNATTENDED_LAB_TESTING_PROPOSAL.md`.

## Delivery priorities (D62, 2026-11-30, user; Claude and Codex)

Milestone-oriented product delivery on the current architecture (checkpoint c47b99e; D61 approved, the BRBXP / technology comparison is closed). Priorities, strictly in order:
1. Rope navigation.
2. The measured ladder gaps.
3. Connected-platform coverage.
4. Disturbance recovery.
5. Integrated behaviour.
6. Long-term stability.

M1 (Ant Tunnel I rope 5) PASSED; current milestone M2: ladders (priority 2), see the M2 bullet below. O1 (2026-11-30, watch-only) measured that rope entries from below do not need stationary pixel alignment: 5/6 natural jump-grabs without taps, and taps move 10-30 px against an 8 px window. Natural movement approved as the direction (D63; F3 = observed climb + confirmed arrival). Recovery over perfection (D64): misses, failed climbs, knock-backs and unexpected platform changes are normal recoverable events in product (recovery) mode; strict validation mode is only for milestone acceptance. The isolated walk-through prototype (poc_readiness/natural_entry_prototype.py, up legs only, down unchanged) is safe in the mock but the mock cannot show its benefit; it is NOT READY on offline evidence and READY as the O2 candidate (C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/NATURAL_ENTRY_READINESS.md). O2 is unauthorized. Acceptance criteria, evidence and required observations are in `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/M1_ROPE5_ACCEPTANCE.md`.
- Deferred: Dashboard, UI, optional features and non-blocking performance work.
- Do not start architecture investigations, broad simulation campaigns or technology comparisons.
- No production change without a demonstrated need. No change of physics assumptions or acceptance thresholds to make tests pass.
- Stop rule: after two focused cycles without measurable progress, stop and reassess with the user instead of adding patches.
- Success means demonstrated functionality, not the number of tests, commits or lines.

## Mandatory product requirement: concurrent actions (D65, 2026-11-30, user)

Movement, jumping, skills and HP/MP recovery must be able to act at the same time when they do not conflict. The current single-key hold of the input layer is incompatible with the product and must be replaced, keeping every guarantee: emergency stop, watchdog, input ownership, refusal of conflicting actions (left+right, up+down; fail-closed) and reliable release of all keys on stop.
- Offline prototype and 15 focused tests: `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/concurrent_input_prototype.py`, `test_concurrent_input_prototype.py`.
- Measured live defect: with the watchdog running, a pulse (jump, tap) is released after about 30 ms because the pulse key has no lease.
- Changing the live input layer needs user authorization.
- Distinguish bounded test-session limits (the climb cap) from product behaviour.
- Never count ambiguous localization (stacked ropes) as a successful transition.
- Report: `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/CONCURRENT_ACTIONS_REPORT.md`.
- IMPLEMENTED in M1-prep (d1cb7c3 input layer, 4b616b0 controller; reversible via tag `checkpoint-pre-m1-prep`): `InputEngine.hold_set`, pulse leases, compound executor actions, the natural walk-through up entry (down legs unchanged), the stacked-rope ambiguity rule, and `SessionLimits(max_climb_attempts=None)` for product behaviour (the supervised tool keeps 10). E-stop release is <= 0.46 ms, the same as before.
- Recovery milestone item: on an unplanned known rope outside climb mode the controller pauses until the no-progress watchdog.
- O2 EXECUTED 2026-11-30 (user-authorized, supervised): rope 5 climbed 3/3 in the real game by natural walking jump-grab; the stacked-rope rule held live; run 3 reached 3->4->7->6. M1 PASSED (operator-confirmed 3/3; run 3 ended by a monster knock-back) (C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/M1_ROPE5_ACCEPTANCE.md). Demonstrated blocker for priority 2: a ladder grabbed at its bottom before 'reached' reads as standing, so the leg is abandoned as 'blocked'.
- M2 (priority 2, ladders), offline 2026-11-30, checkpoint tag `m1-passed` = 486693c. Report: `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/M2_LADDER_REPORT.md`.
  - Root cause, replayed from O2 runs 1-2: the detector returns one ladder rail, 16-19 px off centre. The anchor learned it, up was released, and the character hung at the bottom while reading PLATFORM.
  - Fix in `controller._travel_up` (b56ca5e): a walking stall at the leg's rope after up was held = hanging, so climb. Conditions: up-only entry, within ROPE_X, once per leg. Test: `tests/test_smart_patrol_ladder.py`.
  - Not adopted: a ladder-centre detector rule (it moved real rope hits). The rope detector stays frozen.
  - Recorded, not changed: the rail target / anchor bias, and the top-entry ladder miss (rung overhangs break rail continuity; no live descent yet).
  - O3 EXECUTED (user-authorized, supervised; evidence `poc_out/o3_run*`):
    - F12 PASSED (operator-confirmed).
    - Ladder up 1/1 via the hanging rule (about 2 s slower than a direct climb).
    - Ladder down 0/3 (top entry not seen).
    - Rope 2: up 8/8, down 7/7.
    - Rope 5: jump-grab 0/5 (it jumps at the rope at full walking speed); descent 0/1 (coarse/screen tap oscillation).
  - O4 (manual, read-only): down grabs only near the centre. Ladder: yes at +7.5 px, no at +14.5 px. Rope: yes at -1.7 px, no at +7 px. A rail is outside the ladder's window.
  - Descent fix (d93ffcc), tested by `tests/test_smart_patrol_descent.py`:
    - `rope_screen.ladder_top_hit` returns the ladder centre, only when the frozen rope criteria find nothing;
    - down legs keep asking the screen once the rope was seen.
    - A live ladder descent is still unverified, so M2 is NOT complete.
  - Open blockers, documented:
    - jump-grab timing;
    - descent tap size;
    - repetitive traversal while another route is blocked;
    - calibration needs a start >= 3 minimap px from a rope.
  - Descent re-run (user-authorized, `poc_out/o3_descent_session_20261130-140801`): ladder descent 0/1.
    - A vertical structure about 40 px right of the ladder centre passed the frozen rope criteria first, so the ladder rule never ran.
    - Down was pressed twice at that structure (no grab), then the leg was abandoned. Live ladder descents: 0/4.
  - Self-review: `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/GENERALIZATION_REVIEW.md`. Verdict: keep the architecture.
    - Stop adding Ant Tunnel I recognition heuristics. Treat screen hits as hints, and enter by game feedback with bounded retries (a descent probe; standing jump-grab).
    - Validate on a second map next (read-only first; new maps need user direction).
    - `ladder_top_hit` is a candidate for removal.
  - O5 (read-only, The Forest South of Ellinia, `poc_out/movement_100040000_20261130_142419`, `o5_fsoe_analysis.json`):
    - Up-while-walking 4/4.
    - Down-grab windows match Ant Tunnel I (one ladder sprite).
    - Top entry: rope 6/6, ladder 0/5 (the neighbouring rope or tree-bark pairs).
    - The coarse estimate is ~+1 minimap px right on both maps (29/29 climbs).
    - Proposed, not implemented: per-session climb-offset self-calibration, a narrow screen window, removal of `ladder_top_hit`.
  - Calibration evaluation + change (ff08460; offline only; `poc_readiness/climb_offset_eval.py`, top of GENERALIZATION_REVIEW.md):
    - The climb offset is consistent within a map but differs between maps, so it is learned per session.
    - Down legs use the corrected estimate and a +-1 minimap px window; the ladder rule is removed; one closer retry after a failed down press.
    - Ropes 12/12, ladders 10/12 on held-out frames; mock 117 -> 234 climbs, 0 wrong. Full regression 775 = base.
    - Validation mode may descend from the calibrated estimate without a screen hit. APPROVED by the user (D67), on two conditions:
      - a successful transition still requires observed climbing and confirmed platform arrival (the "unverified arrival" latch in `Controller.tick`);
      - every genuine safety guarantee stays unchanged.
    - Live: unverified.
  - M2-V run 1 (user-authorized; `poc_out/m2v_run1_session_20261130-151324`):
    - The rope-5 descent alignment worked (down at +0 px).
    - Then a validation latch: the first frame on the rope read ladder 3, which is stacked at the leg's START platform.
    - Fix 37023d3: the M1 stacked-rope ambiguity rule now applies to both junctions. Test: `tests/test_smart_patrol_stacked_start.py`, with the M2-V replay and 4 real O1 descents.
    - Mock 32/32 identical; full regression 779 = base.
  - M2-V run 2 (user-authorized; `poc_out/m2v_run2_session_20261130-153513`). Operator CONFIRMED that the ladder-1 descent ended on the bottom platform: the first bot ladder descent.
    - Rope 5 down accepted; the climb offset was learned.
    - Knock-back recovered autonomously.
    - Ladder 1 down from the calibrated estimate, without visual recognition.
    - The bot's own acceptance failed: the knock-back had corrupted the marker height (4.16 -> 2.62).
    - Fix 032c069 (tag `m2-height-fix-offline`), OFFLINE-verified only: the established height is protected, and standing still on the current platform is recognized. Tests: `tests/test_smart_patrol_height.py`; full regression 784 = base.
  - M3-G run 1 (user-authorized; `poc_out/m3g_run1_session_20261130-161148`): blocked before any climb.
    - At the rope bridge's left end, the registration confidence dipped to 0.75-0.79 with the offset unchanged; the pause froze the session (116 frames).
    - Fix 02e8657 (tag `m3g-registration-continuity-offline`), OFFLINE-verified: bounded registration continuity (same offset, score >= 0.70, at most 5 s since the last genuine confirmation; carried frames do not refine the height).
    - Test: `tests/test_smart_patrol_registration_continuity.py`. Targeted regression 136 OK.
  - M3-G run 2 (user-authorized; `poc_out/m3g_run2_session_20261130-162159`):
    - The run-1 stall is gone (registration dips carried over live).
    - Ladder UP 14 -> 8 accepted (natural entry, observed climbing, arrival); climb offset learned -1.35, with no map-specific change.
    - New stall: standing still at platform 8's far left end, the uncorrected coarse x fell 0.6 px beyond the platform's stored end, so the bot read 'between surfaces' and paused with no keys until F12. Ladder down not reached.
    - Fix ab53f16 (tag `m3g-edge-recovery-offline`), OFFLINE-verified: bounded edge recovery (D68, `Controller._edge_recovery`). All of these are required:
      - the reading is 'between surfaces', with the registration confirmed or carried;
      - the character stands still in both axes;
      - the position is beyond the stored end of the platform last read;
      - patrol mode;
      - that reading is at most CARRY_S old.
    - Effect: the end is recorded as a physical edge at the last on-platform position and the bot steps back. 'Registration not confirmed' still pauses.
    - The learned climb offset is NOT applied globally (still descent-only).
    - Test: `tests/test_smart_patrol_edge_recovery.py` (run-2 replay, negatives, Ant Tunnel I jump-grab near-miss). Targeted regression 144 OK (1 expected failure, the known top-entry case; = previous 136 + 8 new; poc_out/edge_targeted_regression.log). Mock (ladder_hang_mock_check, 8 maps x 2 seeds x strict/product): 32/32 runs identical to the last baseline (253 accepted, 0 wrong, 70 abandoned, 0 keys while paused; poc_out/ladder_hang_mock_edge.json).
  - M3-G run 3 (user-authorized; `poc_out/m3g_run3_session_20261130-165012`; code ab53f16 unchanged):
    - Ladder UP climbed again (observed climbing; climb offset -1.3/-1.35 again). The operator saw the character on platform 8.
    - A 2-frame (0.3 s) character-detection gap at the ladder top reached `interrupt_observation()`, which also clears the observed-climb evidence (`climb_advanced`, a strict Stage 2 rule since 9e02fea). The correct arrival then read as unverified, so validation latched.
    - The replay reproduces it exactly. Counterfactual (analysis only): keeping the evidence across the gap accepts 14 -> 8.
    - Recorded frequency: 1 gap inside 33 climbs (16 sessions); at this ladder top, 1 of 2 arrivals.
    - Not a safety failure and not a product-mode issue. The edge recovery was NOT exercised (it never reached the platform-8 scan), so it is still unverified live.
    - The plan's 3-run budget is used. Options: re-run unchanged, or a focused offline change (a short gap keeps the climb evidence).
  - Fix 89d6253 (tag `m3g-climb-gap-offline`), OFFLINE-verified: `interrupt_observation(keep_s)`. The observed-climb evidence survives a missed character only if the next localized frame comes within the executor's existing `SessionLimits.stale_s` (0.8 s).
    - Keys are still released on the missing frame, and the arrival checks are unchanged.
    - Test: `tests/test_smart_patrol_climb_gap.py`. Targeted regression 150 OK.
    - 18 recorded sessions: only run 3's three arrival frames change.
  - Operator runs 3b/3c (`poc_out/m3g_run3b_operator_session_20261130-165109`, `m3g_run3c_operator_session_20261130-165138`): both paused for good on the rope bridge at x 75.5, before any climb. Deterministic. Cause chain:
    1. The start marker read 1 px higher, so the height calibrated to 5.65 instead of 4.65.
    2. The 032c069 height protection keeps that wrong start value.
    3. The lower bridge then falls outside BAND, so it reads 'between surfaces'.
    4. The 'standing still' rule would explain the position, but its rope check is x-only: rope 1, about 44 px higher, blocks it.
    5. A pause without action is permanent.
    - NOT fixed: calibration and recognition logic were outside the approved scope.
  - D70 step (user-approved; OFFLINE-verified; tag `d70-product-mode-offline` = 19c5263), three separate commits:
    - f3cc611: the supervised tool runs in PRODUCT (recovery) mode by default; `--validate` is an optional strict test mode. Each accepted climb is logged `verified` true or false; an unverified climb is never counted as a success. Safety guards unchanged.
    - a069052: provisional start height. A start calibrated at one standing spot is confirmed by 3 other positions (median, re-established if > 0.5 px off) before the 032c069 protection applies. Runs 3b/3c: 5.65 -> 4.68.
    - 19c5263: the standing rule's rope guard uses the height-aware `Localizer.near_rope` (the localizer's own rope-end test).
    - Runs 3b/3c replays now continue past the bridge.
    - 18 sessions: change 2 alters only the three 5.65-start sessions; change 3 alters two frames of O3 run A.
    - Targeted regression 162 OK; mock 32/32 identical.
  - NEXT RECOVERY ITEM (documented here; since implemented, see "Unified recovery" below): in product mode three climb failures still latch:
    - the climb timeout;
    - 'stuck on rope: no progress while climbing';
    - the wrong rope.
    - Under D70, abandon the leg through the existing mechanism and continue; keep the latch in `--validate`.
    - Prefer one generic 'no permanent pause' behaviour over more special cases.
  - M3-G run 4, first supervised PRODUCT-mode run (user-authorized; `poc_out/m3g_run4_product_session_20261130-193829`; code 19c5263 unchanged). Ended by F12 at 62 s:
    - Good start (height 4.65), so the provisional-start correction was not exercised. The bridge was scanned both ways with no stall. One missing-character frame was recovered.
    - Ladder/rope 2 UP 14 -> 8 accepted, verified=True; climb offset -1.35 again.
    - At platform 8's far left end: the known genuine registration mismatch (dy -54) released the keys, then the character fell to the ground. `displaced, re-planning from platform 0` worked live (D70: a fall recognized, then continued). The run-2 edge stall did not recur; edge recovery is still unverified live.
    - NEW FREEZE (38.99-62.1 s): standing on the ground at x ~164, the registration's vertical offset flipped (1,-52) -> (1,-53) with score 0.62-0.77 (< 0.80). The last confirmation at that offset was 14 s earlier, so no carry-over. It stood still with no keys until F12.
    - Not a safety failure: no key was sent while paused, and F12 worked.
    - This is the documented "a pause without action is permanent" class. NOT fixed; report first.
  - Unified recovery (user-approved plan with clarifications; OFFLINE-verified; tag `recovery-unified-offline` = 113ecf1). Plan: `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/RECOVERY_UNIFIED_PLAN.md`.
    - 240dfb3: the three product-mode climb latches (timeout, no progress, wrong rope) abandon the leg through the existing mechanism; `--validate` still latches. A rope abandoned twice in product mode is avoided for the rest of the session (superseded by the M1b completion, c471dc1: each abandon since the rope's last verified climb doubles its cooldown, up to 480 s).
    - 113ecf1: ONE bounded step back per navigation-pause episode (`Controller._step_back`, state RECOVER, event 'step back'). Trigger: 1 s of pause on fresh frames with the raw marker still in both axes. Two forms:
      - on a known rope within CARRY_S of an abandoned climb: the reverse of that climb;
      - otherwise only within CARRY_S of a genuine platform confirmation, with the marker on that floor: the reverse of the bot's own walk (at most 1 s). The spot becomes the scan's turn point.
    - Never on a low-confidence match alone, stale or missing observations, an unknown rope or direction, `--validate` or start-up.
    - Tests: `tests/test_smart_patrol_recovery_unified.py`. Targeted regression 178 OK (1 expected failure). Mock: strict runs identical, product 0 wrong. 19 recorded sessions: only the intended product replays change.
    - The physical effect is unverified live.
  - Explanation of arbitrary starts (no implementation): `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/ARBITRARY_START_EXPLANATION.md`.
  - M3-G run 5, supervised PRODUCT-mode validation (user-authorized; `poc_out/m3g_run5_product_session_20261130-204916`; code 113ecf1 unchanged). Ended by F12 at 69 s:
    - Verified climb 14 -> 8. The fall from platform 8's left end was recovered (`displaced`, second time live).
    - The STEP BACK fired live for the first time, exactly as designed: one 1 s step left at x ~165, keys released.
    - It still froze 27 s until F12: 'registration not confirmed' at ground x 155-165.
    - Root cause (measured; run 4, the dry-run start and run 5): a vertical registration ambiguity on the FSoE ground. Tracking confirms (1,-52) up to x ~161.5. Once lost, the full search returns (1,-53) at 0.72-0.76 even where -52 had just confirmed, so moving back cannot restore the localization.
    - A dry-run start at that spot was refused by the start-up gate (no keys).
    - Recovery milestone NOT practically validated. No fix implemented (report first).
    - Proposed (not implemented): a focused registration change, which the freeze rule allows now that a measured downstream failure points at it. When the confirmed offset is lost, re-check it and its +-1 px neighbours with the existing floor check before the full search. Verify offline on recorded minimap frames first.
  - User direction: once the recovery milestone is practically validated, arbitrary-start support (including starts near ropes and ladders) is the next priority (roadmap step 3).
  - Registration correction, offline evaluation (user-authorized; NO code change; `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/REGISTRATION_DY_EVALUATION.md`). REFUTED:
    - The physics reference (constant marker height) shows dy -53 is correct on the FSoE ground. The -52 confirmed during the run-4/5 ground walks was a false confirmation. The freeze is the correct -53 scoring 0.72-0.76.
    - On 318 recorded FSoE frames (bridge / rope area; there are no ground frames), the confirmation score is highest at the wrong -52 in 318/318. The art correlation picks -53 in 318/318.
    - Re-checking candidates with that score would favour the wrong row, so it was not implemented.
    - Generic candidate, not implemented: choose dy by the existing art correlation (as x). Ground-region confirmation rates are unknown.
  - Read-only FSoE ground observation done (user-approved; `poc_out/movement_100040000_20261130_210127`). Findings in `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/REGISTRATION_METRIC_FINDINGS.md`; NOTHING implemented:
    - The minimap window does not scroll on the ground. The art correlation picks dy -53 in 383/383 FSoE frames. The confidence metric (floor_on_edge) rejects it at x 160-164 (0/28).
    - Two reasons: a relative 85th-percentile threshold on a translucent minimap (background raised it 110 -> 123; score 0.85 -> 0.73, alignment unchanged), and a one-row bias toward the first grass row.
    - The cyan overlay (GeometryLayer) and Smart Patrol (RegistrationOffset) use different searches over the same primitives. On FSoE the overlay cannot reach -53.
    - Art separates right from wrong maps: peak margin 0.25-0.36 vs <= 0.057. Same dy as today on Ant Tunnel I (586/589); one row higher on Mushroom Garden.
  - Art-peak registration for the navigation engine (user-approved; OFFLINE-verified; tag `registration-art-offline` = 9d6a0ad). Overlay (GeometryLayer) deferred and unchanged.
    - `RegistrationOffset` takes the colour-art peak within +-1 x / +-2 y of the edge-search candidate.
    - It confirms by the peak's margin over its 4 neighbours, `ART_MARGIN_OK` 0.15 (PROVISIONAL).
    - The localizer contract is unchanged.
    - 1,503 recorded frames (Ant Tunnel I, Mushroom Garden, FSoE):
      - confirmed 1,390 -> 1,503;
      - Ant Tunnel I unchanged;
      - Mushroom Garden one row higher, constant;
      - FSoE always (1,-53);
      - localization agrees on 1,314/1,315 (the one difference matches the live log); 28 frames newly localized, none lost;
      - wrong maps never confirmed;
      - cost 4-9 ms static, ~51-57 ms scrolling Ant Tunnel I, ~7 ms FSoE.
    - Targeted regression 178 OK; `TestForestGround` fails on the old code. Live: unverified.
  - M3-G run 6, supervised PRODUCT-mode run with the art-peak registration (user-authorized; `poc_out/m3g_run6_product_session_20261130-213947`; code 9d6a0ad unchanged).
    - 118 s of continuous navigation, ended by the supervised TEST cap 'climb attempt limit 10' (not a freeze, latch or safety stop).
    - 7 accepted ladder climbs (rope 2), all verified: 4 up, and the first live FSoE ladder descents (3/3; two after one closer retry).
    - Registration: 1,158/1,158 frames confirmed at one offset (1,-53).
    - Platform 8 was scanned to its far left end repeatedly without the old mismatch or a fall.
    - The ground freeze spot was not visited. A read-only observation before the run confirmed it at 1.0.
    - Abandon and step-back paths were not exercised live. Coverage: platforms 14 <-> 8 only (repetitive traversal, roadmap step 5).
  - WZ geometry comparison for 100040000 (read-only; `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/WZ_GEOMETRY_COMPARISON_100040000.md`): geometry accurate. The ladder flag `l` and the prev/next links are lost in conversion. Do not change the geometry before the user reviews it.
  - D71 (user): run 6 accepted as the functional navigation milestone on this map. Tag `m3g-fsoe-functional-navigation` = 95cb6a4.
    - Do not optimize or modify navigation, registration, calibration or geometry based on it.
    - The unexercised recovery paths stay marked UNVERIFIED LIVE.
  - Run 7, supervised PRODUCT-mode generalization test from an OPERATOR-CHOSEN start (user-authorized; code 9d6a0ad unchanged; `poc_out/run7_operator_start_session_20261130-215319`). Full 180 s, no freeze:
    - Started on upper-left platform 2 with the minimap scrolled (dy -35). Calibrated in 2 s; 0 unconfirmed registration frames all run.
    - 4 falls in 32 s at the open right ends of upper platforms (2 -> 5 -> 21 -> 38 -> ground). Each time the patrol turned left, the character kept moving 2-7 px the old way, then fell. All 4 landings recovered (`displaced`).
    - Then 148 s of ground patrol end to end, with 7 passes through the former freeze spot, all localized. The run-4/5 ground freeze is resolved live.
    - No rope or ladder used.
    - GENUINE LIMITATIONS (documented, not fixed):
      - L1: turn overshoot at open platform ends causes falls (4 of 6; run 6 turns 0-1 px; cause not established).
      - L2: falls are one-way. A platform without verified links (the FSoE ground) is a dead end, so coverage collapses there (roadmap step 5).
    - The abandon and step-back paths are still UNVERIFIED LIVE.
  - D72 (user): falling at 4 of 6 open platform-end turns is not acceptable as normal navigation. Prevent systematic, navigation-caused falls (zero falls not required); preserve recovery and registration.
    - Investigation (`C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/PLATFORM_END_OVERSHOOT.md`; read-only) ruled out key switching, a marker/geometry offset at the ends, and registration.
    - Measured cause: the patrol turns at a FIXED 3 px before the end (`FarmConfig.edge_lookahead_px`). The travel after the turn decision grows with walking speed: 0-1 px at 7-9 px/s (all earlier sessions), 2-3 px at 11.1-11.7 px/s (run 7).
    - Proposed, NOT implemented: a speed-aware margin in the Smart Patrol controller only, `max(edge_lookahead_px, speed x ~0.35 s)`. It is unchanged at <= 8.6 px/s. The farm planner and Classic stay unchanged.
  - D72 addendum (user): the Assassin's Haste buff was active in run 7. This is the likely explanation of the faster walking, not yet a confirmed root cause.
    - REQUIREMENT: support different movement speeds (buffs, classes, equipment). Never assume a fixed speed.
    - No Haste-specific or map-specific logic.
    - Other possibly speed-dependent assumptions are recorded, not changed: alignment taps, the walk-through grab.
  - Speed-aware patrol turn margin (user-approved; OFFLINE-verified; tag `turn-margin-offline` = 9443ce8).
    - Margin = `max(edge_lookahead_px 3, measured walking speed x turn_stop_s 0.35 s)`, set in the controller's per-platform planner config. The farm planner, Classic, rope alignment and grabbing are unchanged.
    - Speed comes only from valid walking frames (`Controller._track_speed`): same confirmed platform, unchanged horizontal offset, plain walk, motion in the walk direction. Falls, jumps and knock-backs end a run. Logged as `walk_speed`.
    - Run-7 replay: the platform 2 / 5 / 21 fall turns come one frame earlier (3.1-3.7 px before the end, live 1.7-2.5). The platform-38 turn is unchanged at 2.8 px.
    - Run 6 is identical; of 23 recorded sessions only run 7 changes. Mock: 3 minor differences (sim 10 px/s), 0 wrong.
    - Tests: `tests/test_smart_patrol_turn_margin.py`. Targeted regression 186 OK. Live: unverified.
  - Run 8, supervised PRODUCT-mode run WITH HASTE from operator-chosen starts (user-authorized; code 9443ce8 unchanged; `poc_out/run8_haste_session_20261130-222218` and `run8_start1_calibration_session_20261130-222151`):
    - Start 1: no localization in 8.9 s. The marker read 1.1 px beyond platform 15's stored left end, so there is no floor within the 1-10 px calibration range. GENUINE START-UP LIMITATION at platform edges (roadmap step 3).
    - Start 2 (tiny platform 18), 64 s until the operator's F12. 2 falls on the 8 px platforms 18 and 19:
      - a one-frame marker jump at 10 px/s;
      - a low speed estimate because each short walk starts from rest.
      Both falls were recovered.
    - On long platform 5: ~55 s of patrol, 10 turns at both ends, 0 FALLS (run 7, same platform, fell at its first right-end turn).
    - 0 registration failures. No rope or ladder used. The abandon and step-back paths are still UNVERIFIED LIVE.
  - Speed-aware turns ACCEPTED (user): tag `m3-speed-aware-turns-accepted` = 12676fd (code 9443ce8).
    - ACCEPTED LIMITATION, not to be pursued: turns on very short (~8 px) platforms can still fall.
    - DOCUMENTED, not investigated: in run 8 platform 5's available rope (rope 0 to platform 2) was not used.
  - NEXT PRIORITY (user): arbitrary-position start-up, including starts near platform edges, ropes and ladders.
    - Proposal, NOT implemented: `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/STARTUP_PROPOSAL.md`.
    - Four failure kinds: edge, next to a rope, on a rope, floor piece at the marker's height.
    - Fix: one bounded start-up step to a spot where the unchanged calibration works. It is limited to 3 steps; on a known rope it climbs down.
  - Start-up step IMPLEMENTED (user-approved; OFFLINE-verified; tag `startup-step-offline` = 9f70901; `Controller._startup_step`).
    - Trigger: 2 s without a calibration sample, with the registration confirmed and the marker still. At most 3 steps; never in `--validate`.
    - Climb down a known rope ONLY when nothing is within the calibration range below (no-movement alone is not evidence). Otherwise walk toward the nearest spot where the unchanged calibration rule samples.
    - 25 recorded sessions: every open-ground start unchanged; only the two failed starts get a step.
    - 988 recorded positions as starts: 0 climbs where the character stood.
    - Mock: the two stuck starts now navigate.
    - Targeted regression 194 OK. Review GIFs: `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/poc_out/gifs_startup/`.
    - Physical effect: unverified live.
  - Offline checkpoint ACCEPTED (user): tag `startup-step-accepted-offline` = ec94c3f.
    - Do NOT pursue the remaining start-up edge cases before practical validation: dense rope clusters, small overlapping floor pieces, hanging low on a rope.
    - Known limitations are listed at the top of `C:/GIT/MAPLE_BOT_CONTEXT/HANDOFF.md`.
    - Provide labelled review GIFs (real vs simulated, lightweight) for meaningful milestones (user). Script: `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/startup_gifs.py`.
  - Supervised PRODUCT-mode start tests, 2026-12-01 (user-authorized, operator-chosen; code 61a2d64; evidence `poc_out/run9_*`, `run10a_*`, `run10b_*`, `run10c_*`):
    - Next to a rope (run 9, 60 s): PASS. Calibrated after one start-up step, then patrolled without a freeze.
      - The walk overshot a ~1.6 px calibratable window on tiny platform 15 and fell onto the bridge (recovered). ACCEPTED (user) as a known limitation.
    - Platform edge (run 10a, 30 s): PASS. Calibrated directly; rope 0 descended (verified).
    - Hanging on ladder 2 / rope 3 (runs 10b/10c): FAIL 0/2. On these short ropes the floor below lay inside the calibration range, so the walk branch ran; left/right do nothing on a rope, so it stayed paused (safe). The user did NOT accept this as a permanent limitation.
    - Do not investigate platform-end falls again (user).
  - Hanging-start descent attempt IMPLEMENTED (user-approved; OFFLINE-verified; tag `hanging-start-offline`). Proposal: `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/HANGING_START_PROPOSAL.md`.
    - ONE bounded 'down' attempt per session. It is allowed only after a start-up walk on a verified rope's ROPE reading ended without ANY movement.
    - The key stays held only while the map position moves down. A downward response confirms a response to the attempt, not that the character was hanging; no movement alone establishes nothing.
    - Mock: hanging starts calibrated 27 -> 145 of 159, standing starts unchanged (214/224). Replays: only 10b/10c (and the open-loop O3 run B2 artefact) change. Targeted regression 199 OK.
    - Review GIF: `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/poc_out/gifs_hanging_start/`. Physical effect: UNVERIFIED LIVE.
  - Next: supervised ladder and rope hanging starts (operator-chosen; needs authorization). Stop rule: two live failures -> stop and reassess. Branch `test-isolation-fixes` (b259984) stays unmerged until the start-up milestone is validated.
  - Lab automation INTEGRATED 2026-12-01 (user-approved; e4433d5 + 53f8265): `tools/lab_batch.py`, `tools/lab_grant.py`, `tools/lab_video.py`, `.claude/` (guard hook, settings, roles, milestone-cycle skill). Runbook: `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/LAB_AUTOMATION_RUNBOOK.md`.
    - Agent-started input needs a lab grant written only through the canonical command that Claude Code asks the user to approve; the batch `STOP` file is the remote emergency stop.
  - First agent-run lab input test, 2026-12-01 (user-approved; 60 s, movement only, FSoE): PASS (`C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/FIRST_AGENT_INPUT_TEST_REPORT.md`).
    - Started hanging on ladder 2: the descent attempt got a downward response and calibrated; active at 8.75 s. First live validation of the hanging start (rope starts still unvalidated live).
    - 3 verified climbs, 0 falls; automatic stop at 60 s; key release verified; continuous MP4.
    - Any further input session needs new user approval.
  - Autonomous development and validation cycle, 2026-12-01 (one user-approved grant: 5 movement-only sessions <= 120 s; 3 used). Report: `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/AUTONOMOUS_CYCLE_REPORT.md`.
    - Remote stop during real movement: PASS (STOP file -> "stop request" in 0.05 s, no key held).
    - Reproducible bug, seen live twice (sessions 2-3): standing on the FSoE ground under floor piece 9, the start-up calibration took the nearer piece (1.2-1.6 px) as the floor, so the patrol stayed inside the piece's 8 px all session. Offline: 27 of 1,071 recorded starts.
    - Fix cycle 1 STOPPED by the D69 stop rule (chain of conditions; the review found a blocker for the hanging start). Preserved on branch `wip-ambiguous-start-cycle1` (4359948), NOT integrated. smart-patrol-v1 code unchanged.
    - Next: the user chooses fix cycle 2: walk-probe past the piece end with a margin plus a time-based Localizer fallback (recommended), or accept as a known limitation.
  - Final fix cycle (option A, user-approved), 2026-12-01: STOPPED on new regressions (report `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/FINAL_FIX_CYCLE_REPORT.md`).
    - Version: a ±1.5 px ambiguity margin plus a 60-frame strict window. Offline: wrong-platform starts 27 -> 12, hanging start preserved, targeted 214 OK.
    - The review found systematic start-up walk-offs (HHG I 74/570, HHG II 61/547, FSoE 78/1444; against D72), a remaining permanent-pause path and new wrong heights.
    - Preserved on `wip-ambiguous-start-cycle2` (ae3fee2); not integrated; no game input.
    - Proposed: keep the floor-piece start-up calibration as a documented limitation; revisit it at roadmap step 7, where verified controlled walk-off drops can serve as the probe.
  - ACCEPTED LIMITATION (user, 2026-12-01): the floor-piece start-up calibration. Standing on a floor under a small piece, with both inside the calibration range, the start can calibrate on the piece and confine the patrol to it (about 2.5 % of recorded starts). No further fix cycles for it now. The milestone is CLOSED; the unused lab grant was revoked (12:27).
  - STEP 0 jump measurement, 2026-12-01 (user-approved; agent-run, two one-session grants; tools/jump_probe.py behind `--probe jumps`; report `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/STEP0_JUMP_MEASUREMENT_REPORT.md`).
    - FSoE: J = 79 screen px = 4.94 minimap px (sprite; 16 screen px per minimap px); the marker shows 5 px at 30 FPS but 4-5 at the live rate. Airtime about 0.55-0.6 s. A walking jump travels at walking speed.
    - Live airborne detection 15/17: a miss releases the walk key mid-jump (existing guard, kept).
    - Margin corrected: J_use = J - measurement (0.2 sprite / 1.0 marker) - 0.5 landing, gate on J_use (4.24 >= the FSoE escape's 3.1).
    - T1 localization dependency: jump legs only after the height has been confirmed at a locally unambiguous spot.
    - Recommendation: T1 offline (rev 3). Awaiting the user's approval; T1 not started.
  - T1 jump-up IMPLEMENTED (user-approved minimal offline implementation; checkpoint 632c75a, tag `t1-jump-up-offline`; report `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/T1_JUMP_UP_REPORT.md`).
    - What: verified jump-up legs from platforms WITHOUT an accessible rope leg toward the nearest platform WITH one (msbot/smart_patrol/jumps.py). Physics fixed from Step 0 (79 world px / map scale), no per-session calibration.
    - Guards: a trusted-height gate (the floor-piece limitation never jumps), settled-landing verification, 2 failures -> the edge is avoided.
    - Tests: test_smart_patrol_jumps 9 OK; targeted 225 OK; replays 30/32 identical (the 2 on rope-less platforms); mock 32/32 identical.
    - Independent review: 2 blockers fixed; re-check found no blocker. FSoE ground escape 0 -> 9 -> 13 -> 14 in the model.
    - LIVE VALIDATION PASS, 2026-12-01 (user-approved; agent-run, 1 of 2 granted sessions; report `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/T1_LIVE_VALIDATION_REPORT.md`; evidence `poc_out/t1_live/`).
      - FSoE ground -> 9 -> 13 -> 14 by 3 verified jumps, all first try; take-offs within 0.2 px of the computed points.
      - Then rope navigation resumed: 14 -> 8 verified.
      - 0 unverified transitions, no safety stop, keys released.
      - First live exercise of the product-mode climb abandon (wrong rope 3 vs 2) and the bounded step back on a rope: both worked.

## Mandatory product requirements: CPU-only recognition and single-EXE distribution (user, 2026-12-02)

- **CPU-only.** No GPU acceleration and no dedicated-GPU requirement. Recognition must run efficiently on mainstream x64 consumer CPUs of roughly the last five years, including laptops without dedicated graphics.
- **Distribution.** The eventual Windows installer is ONE EXE that installs everything. Customers never install Python, OpenCV, NumPy, Visual Studio, compilers, runtime libraries or DLL files by hand. Account for this in every design; packaging itself is not a milestone yet.
- **Recognition invariants.** Full-frame recognition, every reference image, image quality and the recognition thresholds stay unchanged. No ROI, no reference removal, no recognition redesign.
- **Closed (do not reopen without the user):** the R-B8 optimisation, alternative-architecture and standalone research milestones. Forgotten Hollow is deferred.
- **Not approved:** a CPU budget, any change to freshness semantics, any acceptable discovery delay. Laptop performance is unmeasured.

Character independence (user, 2026-12-03; MANDATORY V1 product requirement, not a character-specific fix):
- Recognition and its fixes (P-10 first) stay character-independent and compatible with each customer's own calibration (head, name tag).
- Never hardcode the lab character: not its name ('Admin'), appearance, colours, equipment or any other character-specific visual feature. Values learned per session from the customer's calibration are allowed.
- Validate generalization assumptions offline in the authorized lab before claiming them. Every appearance threshold measured so far (L1, L1b) comes from ONE character.
- Preserve every safety mechanism; never treat uncertain identity as confirmed recognition.

V1 resource and privacy requirements (user, 2026-12-02; simplified by the user's decision of 2026-12-07):
- Normal operation processes frames in RAM. No unbounded accumulation of frames in RAM. Bounded log storage; temporary files cleaned up.
- **Two configurations, one rule (`msbot/release.py`, `may_write_screen_images()`):**
  - **Development / lab** = a checkout run from source (every launcher, tool and test today). The authorized recording and diagnostic capabilities and the lab's mandatory evidence stay exactly as they are. **Never remove, disable or limit them.** `MSBOT_DIAGNOSTIC_RECORDING=0` switches the recordings off for one run.
  - **Customer / release** = a frozen (installed) build, or `MSBOT_RELEASE=1` to exercise it from source. **Customer builds never write screen recordings, frames or automatic diagnostic screenshots to disk**, by any source: no setting, saved file or environment variable can change that, and `MSBOT_RELEASE=0` does not turn a frozen build into a development one.
    - Every writer refuses at its own write point: the start-up-check snapshot, the farm-run recorder, the Lie Detector screenshot (the alert itself still happens), the R-B8 session recorder and its evidence frames, the every-frame recorder. `diagnostic_recording` is False and cannot be switched on. Tests: `tests/test_release_no_screen_images.py`.
    - **Allowed as local settings:** templates the user calibrates and saves explicitly (character head, name tag, monster). Map-title handling (Classic and Cosmic) is unchanged.
    - **Dropped from V1 (user, 2026-12-07):** the consent control (F-03), recording retention (F-04) and the release recording budget and bounds. The R2 consent service (`msbot/consent.py`) and the `USER_CONSENT` token are removed.
  - The installer must be a frozen build, so it gets the release configuration by construction.
- This rule never touches safety mechanisms, gates, authorization or the lab tools' evidence.
- Distribution concerns, documented and not acted on: the modern UI uses PySide6-Fluent-Widgets (GPLv3 for non-commercial use, commercial licence sold by its author); developer-specific paths. Both are listed in the safety and privacy report.
- **Final V1 licensing decisions (user, 2026-12-07):**
  - React is the ONLY customer-facing UI. The Classic Qt interface and QFluentWidgets are removed from the customer distribution.
  - No paid commercial library licences. Qt stays under the LGPL, with our own source closed: licence notices, the availability of the corresponding library source and draft end-user terms are prepared (`release_build/decisions.py`, `release_build/notices/`).
  - Game images and map data are OWNER-MANAGED release decisions. Never claim the rights are verified, and do no research into them. Their gates refuse only a distributable build, never internal builds or tests.
  - Every external distribution gate stays until rights and licensing are resolved.
- Reports: `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/APP_RESOURCE_LIFECYCLE_REVIEW.md`, `APP_SAFETY_PRIVACY_REPORT.md`.

Native pre-pass component (branch `rb8-native-normalisation`; docs `msbot/native/README.md`):
- What: `msbot/perception/native_match.py` + the tested binary `msbot/native/rb8_norm2.dll` (pinned by SHA-256). Same bits as OpenCV; measured offline 1.7-1.9x faster per detection on the lab desktop.
- **Mutually exclusive execution (user, CRITICAL):** native is the preferred path when available and compatible; the original OpenCV match is a fallback ONLY. Never both: no shadow run, no continuous or periodic comparison, no duplicate processing of a frame. Allowed: the one-time start-up self-test and isolated offline equivalence tests.
- **Failures:** a recoverable native failure disables the native path for the rest of the process and the original runs. An unrecoverable one (a fault inside native code) is NEVER treated as safe to continue: `NativeFault`, recognition stops.
- **Status:** integrated, OFF by default (`Diagnostics(native=True)` / `detect_monsters(native=...)` opt-in). `NATIVE_LIVE_APPROVED` is True since 2026-12-03 (the user's approval for the first integrated lab validation). A live session uses it only when the run's grant carries `--native`.
  - If the native path falls back (disabled or unavailable), the run is NOT a successful native validation; report it as a degradation.
- **Host wiring (2026-12-02):** the session tool and the batch runner have `--rb8-native` (needs `--rb8-log`, off by default). On the REAL game window two things are needed: the constant (changed only by a reviewed commit) and the run's native authorization. A native fault in R-B8 stops the session safely (keys released, exit code 5) and stops a batch.
- **Key-release guard (`msbot/farm/release_guard.py`, 2026-12-02):** every input session of the session tool starts a separate guard process BEFORE it may send a key. If the session process ends without reporting a clean stop (crash, kill, fail-fast), the guard sends key-up for the session's keys through the same ungated primitive the batch supervisor uses. It never presses a key. No guard, no input; a lost guard stops the session. Do not weaken or bypass it.
  - **The application's farm loop starts the same guard** (`FarmPanel.start_farm`, Walk only and Walk + attack) with the keys of its farm configuration. A start without a guard is refused; a lost guard stops the loop. The guard goes only after the loop has stopped and released its keys. OFFLINE-verified only (mocked keyboard; the real guard process in record-only mode).
  - UI tests use a fake guard (`tests/test_farm_ui.FakeGuard`). No test may arm a real guard: it would send real key-ups if the test process died.
  - Not covered: a guard killed together with its host ("End process tree", a job object). The key then stays down until its next key-up. The application's input layer releases only keys it pressed itself; changing that needs the user's decision.
  - The guard's real key-up has never run (record-only offline).
- Still open for the native path: a run on a second machine. Live validation happens under its own grant flag (`--native`).
- Reports: `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/RB8_FAILURE_CONTAINMENT_REPORT.md`, `RB8_NATIVE_INTEGRATION_REPORT.md`, `RB8_NATIVE_READINESS_REVIEW.md`, `RB8_NATIVE_ROBUSTNESS_REPORT.md`.

## End-to-end integration rehearsal (2026-12-02; OFFLINE only)

- **Harness:** `tests/integration_rehearsal.py`. A recorded lab video is played in real time through the production perception, registration and marker code and the production R-B8 thread, into the Smart Patrol session in its combat + potion configuration, on the real InputEngine with a keyboard that only records.
  - It does not import the lab session tool, opens no game window and needs no grant: it cannot send input.
  - Open loop: the recorded character does not follow the keys. It shows that the components run together and obey the safety rules, not that navigation or combat succeed.
  - Run: `.venv-ui\Scripts\python.exe -m tests.integration_rehearsal --map <id> --seconds 300 --out <result.json>`; `--scenario <name>` injects one failure; `--video <mp4>` replays a given recording.
  - Tests: `tests/test_integration_rehearsal.py` (8; skipped without the lab recordings and the R-B8 catalog).
- **Result (offline, lab desktop):** three 300 s rehearsals (FSoE, HHG II, HHG II with the native path) with 0 safety-rule violations and clean shutdowns; six injected failures ended in the designed stop with the real limits.
- **Verdict (report below):** READY for ONE five-minute integrated lab validation on FSoE in this form:
  1. live, 300 s: the existing session tool with movement input and `--rb8-log` (a normal D73 movement grant; no new capability);
  2. offline: that session's video replayed through the harness for the simulated combat and potion decisions.
- **NOT ready (as of 2026-12-02):** combat or potions executed live, and HHG II on the approved recognition path. Superseded on 2026-12-03: combat, HP potions and the native path were approved for the lab, each per run through its grant flag.
- **Acceptance criteria are PROPOSED, not approved** (report section 6): stability, registration and character coverage, R-B8 picture age (p95 <= 750 ms, <= 5 % over 800 ms: unchanged), tick period (p95 <= 200 ms, <= 1 % over 350 ms: replaces the 150 ms criterion that failed as written), CPU and RAM bounds for the lab desktop only. No CPU budget is approved.
  - Evaluator for a recorded session folder: `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/e2e/e2e_evaluate.py`.
- **Recordings rule:** never name the lab video manifest or a lab grant file in any command, even to read it (the guard blocks it). Take video lengths from the MP4 files and a batch's map from its session summaries.
- **Session lifecycle fix:** a tick after `SmartPatrolSession.stop()` reports "stopped" instead of raising from the closed log.
- Report: `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/E2E_INTEGRATION_READINESS_REPORT.md`.
- **Accepted by the user (2026-12-03)** at a6921f0, within its offline scope. **Do not repeat the movement-only validations or the open-loop rehearsals** unless they address a specific unresolved requirement.
- **Provisional lab regression criteria (user):** tick period p95 <= 200 ms, <= 1 % of ticks over 350 ms, process CPU <= 4.5 cores on the lab desktop. They are NOT product performance targets.
- **Combat sessions follow the farm loop's D47 rule** (2026-12-03, d9d208b): a foreground frame without an HP reading releases every key and pauses; the 1 s HP-unreadable stop is unchanged. Movement-only sessions are unchanged (decision D6 open).
- **Path assessment (2026-12-03):** `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/E2E_PATH_ASSESSMENT.md`.
  - The integrated logic is ready for a first closed-loop lab validation. The closed-loop combat matrix at d9d208b gave 0 stops and 0 unsafe bursts in 20 runs.
  - The remaining blockers are lab tooling, gated by decisions:
    - T1 combat in the session tool (D58);
    - T2 release lists from the effective configuration;
    - T3 potion settings;
    - T4 combat checks in the evaluator;
    - grant capabilities for combat and potions (A3).
  - Shortest path: decisions D1 to D5, then ONE offline "C2 lab wiring" milestone (all default off), then ONE live FSoE block (input + combat, optionally potions, 2 x 300 s). HHG II follows only after `NATIVE_LIVE_APPROVED`.
  - Accepted by the user (2026-12-03) at ef879ca, within its offline scope.
- **Lab tooling prepared (2026-12-03, OFFLINE; report `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/E2E_LAB_TOOLING_REPORT.md`):**
  - **`--combat` / `--potions` in the session tool** (as prepared at b342106, when they were locked on the real game window). Superseded on 2026-12-03:
    - the constants are True (the user's approval);
    - live use needs the run's grant flags (see "Explicit capability authorization" below);
    - the batch passes the options on.
  - **One key list:** `msbot/smart_patrol/session_keys.py` gives the keys a configuration can press, the consistency checks and the release list.
    - `tools/lab_batch.bot_keys()` (supervisor AND guard) comes from it.
    - A feature with inconsistent keys, keys the guard would not release, or no R-B8 (combat) is turned off: fail closed.
  - **Per-component profile in every session's `summary.json` (`profile`):** `msbot/stage_profile.py`, measurement only, about 3.6 µs per measured call.
    - Hooks (default None): `PerceptionEngine.profiler`, `SmartPatrolSession.profiler`, R-B8 `Diagnostics.profiler`.
  - **Session checks after a run:** `msbot/smart_patrol/session_checks.py`, rules K1–K3 and platform coverage.
    - The evaluator `poc_readiness/e2e/e2e_evaluate.py` uses them and adds the component table and the video recorder's own cost (`tools/lab_video.py` now prints it).
  - **Platform coverage during combat is an OPEN validation item** (closed-loop mock: 0 level changes on 2 of 5 maps).
  - **Remaining for the end-to-end validation: authorization only** (A1–A7 in the report).
  - Accepted by the user (2026-12-03) at b342106.
- **Explicit capability authorization (2026-12-03, OFFLINE; report `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/E2E_FINAL_PREPARATION_REPORT.md`):**
  - **Capabilities beyond movement:** combat, potions and the native R-B8 pre-pass.
  - **Live, each needs BOTH approvals, independently:**
    1. its `*_LIVE_APPROVED` constant in the session tool, set only by a reviewed commit (all three True since 2026-12-03: the user's approval for the private Cosmic lab);
    2. the user's explicit authorization of THAT capability:
       - the lab grant's own flag for it (grant tool `--combat` / `--potions` / `--native`; combat and potions also need `--input`);
       - or the operator-confirmed batch whose typed question named it (the operator record keeps exactly those);
       - or, in the operator's own console session, the typed YES to a question that names it.
  - **A movement permission never implies a capability:** neither an input grant nor a YES to "movement only".
  - **The batch:**
    - refuses an agent batch whose grant does not cover every requested capability (`--combat`, `--potions`, `--rb8-native`);
    - re-checks each capability every second;
    - passes the options on to every session.
  - **Sessions in a batch re-check each capability in use every second.** If the authorization is withdrawn, the session ends with "lab authorization ended (<capability>: ...)" and every key released.
  - **Combat and potions also need game input really granted.** Combat is refused when the map's saved attack key differs from the key the session would press.
  - **Nothing is filled in:** `session_keys.configuration_report(store, map)` reports what is configured, missing or still to confirm. Every session records it in `summary.json` (`features.configuration`).
  - **Never name the grant tool in an interpreter command** other than the canonical grant command (the guard blocks it). Edit it with the Edit tool and verify it only through `python -m unittest tests.<module>`. Never put the grant file names in any Bash command text, commit messages included.
- SUPERSEDED by the correction below: **First integrated live validation (2026-12-03, FSoE, code d29542f; report `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/E2E_FIRST_INTEGRATED_VALIDATION_REPORT.md`):** 2 of 2 sessions of 300 s with movement, combat (Ctrl), HP potions (Delete at 50 %) and the native pre-pass, under one user-approved grant with warp.
  - Every measurable provisional lab criterion passed; 14 / 15 verified transitions, 0 unverified; 1 kill per session confirmed by the game's EXP message; native active for the whole session, no fallback; clean shutdown.
  - HP potions UNVERIFIED live (HP never below 91.4 %). Open: low combat engagement (5-7 bursts per 300 s), platform coverage during combat.
- **Correction (2026-12-03): technical integration demonstrated; the core product is NOT accepted (user, D74).** Reports: `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/E2E_INDEPENDENT_REVIEW_2026-12-03.md` and `PRODUCT_EFFECTIVENESS_PROPOSAL.md`.
  - Verified: 2 × 300 s with movement, combat (Ctrl), HP potions configured (Delete at 50 %) and the native pre-pass. Every technical lab criterion passed; 0 unverified transitions; native active with no fallback; clean shutdown.
  - Product result: 4 kills in 10 minutes (3 + 1 by the EXP counter; first reported as 1 + 1). 75 % of the time walking with no target; fighting 3.5 % and 1.8 %. The route ignores monsters: most recognised monsters stood on platforms the bot never visited.
  - UNRESOLVED PRODUCT ISSUE: Dark Stumps behind rope-bridge netting were not recognised (about 18 of 19 on 16 inspected frames). Not accepted as a limitation; tracked until resolved.
  - The criteria measured integration, not farming. K4 (≥ 10 bursts) was proposed but never evaluated, and both sessions miss it. Engineering validation is not product acceptance. HP potions are untested live.
- **Product effectiveness proposal, revision 3 (`C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/PRODUCT_EFFECTIVENESS_PROPOSAL.md`).**
  - Plan: F0 (measurement) first, then F1 (monster-directed patrol over today's executable transitions, with a way-back guard; an INTERMEDIATE milestone).
  - F0 was approved by the user on 2026-12-03. User decisions:
    - HHG II is the second lab validation map.
    - The human reference run is optional and never blocks progress.
    - HP potion validation is a MANDATORY outstanding requirement before final product acceptance.
    - Monitor the double-tap side effect.
    - Loot pickup is deferred.
    - Strict validation mode is preserved.
    - Continue on the current base branch (`rb8-native-normalisation`) without merging or pushing.
    - ARCHIVE older lab recordings, never delete them.
    - Every numerical productivity threshold is PROVISIONAL and never substitutes for actual product acceptance.
    - No new simulator and no unnecessary infrastructure.
  - Open product issues P-1 to P-6 (proposal section 2):
    - P-1: the rope-bridge recognition blind spot;
    - P-2: monsters ignored during TRAVEL, JUMP and CLIMB;
    - P-3: FSoE platforms 21 and 5 have no way back;
    - P-4: HP potions;
    - P-5: the double-tap skill;
    - P-6: loot.
  - F0 and B0 accepted by the user (2026-12-03) as measurement and baseline milestones, NOT as product acceptance.
    - B0 report: `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/F0_B0_BASELINE_REPORT.md`.
    - Decisions:
      - the final navigation standard is NOT lowered; the B0 rates (finished legs verified 73 % FSoE, 50 % HHG II) are comparative baselines only;
      - HHG II has the same HP potion configuration as FSoE;
      - P-7 failed transitions (HHG II jump 8 -> 2, 0 of 2; FSoE jump 9 -> 13, wrong rope 3) stay an unresolved issue;
      - P-8 B0 timing regression documented with its uncertainty; no performance work.
  - F1 implemented (offline). `msbot/smart_patrol/sightings.py` plus controller hooks, switch `SmartPatrolConfig.monster_goals`: on in product mode, never in `--validate`, movement-only or without recovery. Report `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/F1_MONSTER_GOALS_REPORT.md`.
    - What it does: an idle bot (no target on its platform for 3 s) goes to a platform where it recently recognised monsters. It uses only today's executable transitions (T1 rule kept, goal-jump margin 0.3 px) and only where today's fallback machinery leads back.
    - Known limit: on HHG II no guarded route leaves the ground. The only jump up has rise 4.1, above the goal margin; its next jump failed live (P-7); the rope needs a jump-grab (roadmap 6).
    - Accepted by the user (2026-12-03) as an OFFLINE engineering milestone (tag `f1-monster-goals-offline` = e98bb12), not product acceptance. HHG II validation deferred.
    - B1 live block (FSoE, 2 × 300 s, code e98bb12 unchanged; report `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/F1_B1_FSOE_VALIDATION_REPORT.md`):
      - session 1: +1,800 EXP (14 kills; B0 +100) through the goal route 0 → 24 → 26 (6/6 jumps verified); fighting 18 %;
      - session 2: +0 EXP. The reachable platforms were empty; the remaining monsters stood only on 21 / 5 (P-3).
      - The reachable farming capacity ran out after ~2.5 min and did not return within ~7.5 min; respawn behaviour not established.
      - Failures: N-c missed by 0.13 pt, T1 / T2 timing (P-8), walk-pasts, 5 displacements (all recovered). HP potions still untested live (P-4).
  - N1, monster-goal jumps from platforms that have a rope (user-approved 2026-12-03; tag `n1-rope-jumps-offline` = df8334a; report `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/N1_ROPE_PLATFORM_JUMPS_REPORT.md`).
    - What: switch `SmartPatrolConfig.rope_jumps`, only where monster goals are on. Jump edges from rope platforms within the goal margin become goal transitions; the T1 escape keeps its rule. The drop filter counts them, so the drops leading down from the newly reached platforms are kept (`drop_edges_base` = the set without N1, used by the frozen F0 measure).
    - Review fix (the N1 excursion): the ordinary patrol takes N1's drops only after a goal route's verified transition leaves `n1_home`, until it stands in `n1_home` again; elsewhere it chooses exactly as without N1. Goals count N1's drops only where the patrol will take them.
    - Offline: review + re-review, no blocker; targeted 356 OK (+ the reviewer's 44); decision identity: N1 off = F1 checkpoint byte-identical.
    - Live FSoE block (2 × 300 s):
      - EXP +2,900 / +2,040 (B1 +1,800 / +0); the jump 8 → 5 2/2, first try;
      - the upper platforms were farmed; session 1 earned until its end, but session 2 gained NO EXP in its last 95 s (P-2, P-1);
      - the new way-back drops never ran: return-path validation is UNRESOLVED;
      - HP potion restoration demonstrated live once (P-4 not closed); the redundant second potion is open issue P-9.
    - ACCEPTED by the user (2026-12-03) as an engineering milestone, NOT final product acceptance (D74 addendum 3; tag `n1-accepted-engineering`). Outstanding product issues are never closed on modelled reachability or technical test results alone.
  - P-7 side-jump failures (2026-12-03): J1 (standing side jumps, switch `stand_side_jumps`, OFF) and J1b (frame-age projection, removed) were REJECTED live. P-7 stays UNRESOLVED; evidence kept (`C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/poc_out/j1/`).
  - J2, standing jump-grab for ropes / ladders out of reach of 'up' (switch `stand_jump_grab`, OFF by default; `--stand-jump-grab` on the session tool / lab batch; tag `j2-stand-jump-grab` = 2072dd0). ACCEPTED by the user (D76) as an engineering milestone on HHG II evidence: 5/5 verified climbs on 4 ropes. FSoE did NOT exercise it. No cross-map claim, not product acceptance. The walking jump-grab (`jump_grab`) is unchanged. Lab video cap 6 GB (15 GB free unchanged).
    - Main limits seen: P-2 (routes walk past monsters on bridges), P-1 (bridge blind spot), falls. Monkey Swamp I is approved as the preferred FUTURE generalization map (107000401; Lupins in the lab server's data; not in the 8-map geometry catalog yet). Not integrated.
  - Product evaluation: `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/e2e/PRODUCT_EVALUATION_PROCEDURE.md`. The evaluator reports the product section FIRST, then the technical criteria. Opportunities (O-1 same-surface episodes, O-2 unanswered contacts) are judged by a blind frames-only reviewer, so missed recognition counts against the product. EXP comes from the game's counter in the recording.
  - Monkey Swamp I (2026-12-03; `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/MS1_INTEGRATED_VALIDATION_REPORT.md`, corrected after the review): session 1 product failure (warp platform 7 dead end; dead-end exits aaf40af / e723f2f, switch `exit_drops`); session 2 ended by the 120 s watchdog after a 117 s silent pause with valid sensing (the localizer read ROPE 0.9 px past platform 13's end; the natural entry pre-empted J2; the character never grabbed the vine).
  - Architectural review ACCEPTED by the user (2026-12-03; `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/ARCHITECTURE_REVIEW_2026-12-03.md`): no rewrite. Step 1 recovery, Step 2 state estimate, Step 3 transition graph, in that order. Do not start Step 2 or 3 without the user.
  - Step 1 (OFFLINE engineering milestone; 1cdf115 + review fixes, tag `step1-probe-offline`; `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/STEP1_RECOVERY_READINESS.md`):
    - Product mode, valid sensing, marker still 2 s, no other handler: a bounded probe cycle replaces the silent pause (`Controller._probe`). Walk toward the nearest explained spot, then the other way, then 'down' only if neither walk moved; never 'up' or a jump.
    - 3 cycles, then LATCHED "recovery exhausted (functional stop, not a safety stop)". The batch still stops and notifies, labelled "functional stop".
    - Invalid sensing never sends a key; `--validate` is unchanged.
    - Session checks `session_checks.recovery`: P1 silent pause > 6 s on valid sensing, P2 climbing without a cause, episode outcomes recovered / stopped / unresolved x valid / invalid.
    - A functional stop is safe termination, NOT success.
    - Live (one granted Monkey Swamp I session, batch 20261203-212958): Step 1 NOT EXERCISED, with 0 probes. The session ended at 102.8 s by the existing 'character lost' stop: after a knock-back onto the swamp ground the tall foreground grass hides the player. That is invalid sensing, and the stop was correct.
      - NEW open product issue P-10, UNRESOLVED: the character-recognition blind spot behind foreground vegetation (the MS1 ground grass), the same class as P-1. Documented in `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/PRODUCT_EFFECTIVENESS_PROPOSAL.md` section 2. The `character lost` safety stop stays UNCHANGED: never weaken it to work around P-10.
      - EXP +770 (sessions 1 / 2: +0). The dead-end exit 7 -> 9 was verified live for the first time.
    - User decision (2026-12-03): Step 1 is preserved as an OFFLINE engineering milestone, its live effect marked NOT EXERCISED. Do not repeat the same live validation at this stage. Proceed with Step 2 (offline). Step 3 and unrelated improvements stay out of scope.
  - Step 2, a stance that needs evidence (OFFLINE engineering milestone; commit 7e9d582, tag `step2-stance-offline`; report `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/STEP2_STANCE_REPORT.md`). Product mode only; `--validate` unchanged.
    - `Controller.stance`:
      - standing on p (a confirmed platform);
      - hanging on r: cause AND response (the bot's own up / down + observed climbing on the leg's rope);
      - unknown: at the start, and after a gap or invalid sensing within `CAUSE_S` 1.5 s of a cause.
    - While standing with no cause (patrol, travel, a jump leg's approach; never a climb, after a jump press or in a walk-off), a ROPE or unexplained reading on valid sensing is held as that platform when its floor explains the marker (`Localizer.stand_fit`: BAND 1.5, `END_TOL` 1.5 beyond the ends).
    - Replaced: the natural entry is refused while 'standing here' with no cause; the standing rule's `near_rope` guard is bypassed where the stance holds.
    - Not done: the one x frame (it would move accepted take-off / turn / alignment points at once), the stacked-rope and ladder hanging rules, calibration `near_rope`.
    - Evidence:
      - sizing table, 9 catalog maps: standing read as rope 0-0.45 % -> 0-0.05 %, unexplained 0.9-2.4 % -> 0.08-0.23 %;
      - decision identity, 76 recorded sessions: strict 65 / 65 identical; product 64 / 76, the 12 differences in the ambiguous zone (MS1 s2: no false natural entry);
      - one independent review: no blocker; M1 / M2 fixed;
      - targeted 15 modules, 156 OK.
    - Live: NOT VALIDATED. The proposed check (review: MS1 + one unseen map, first 300 s) awaits the user's map, MS1 and storage decisions (report section 8).
    - Combined Step 1 + 2 live check, 2026-12-03 (user-approved; MS1 + Ant Tunnel IV 105050300, unseen; code 7e9d582 unchanged; report `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/STEP2_LIVE_VALIDATION_REPORT.md`): Steps 1 and 2 NOT EXERCISED (0 probes, 0 stance holds). No regression observed: 0 climbs without a cause, 0 unverified transitions, caused climbs went through.
      - MS1: 16 s, 'character lost' after the bot's own descent to the ground (P-10; stop unchanged).
      - Ant Tunnel IV: 300 s, technical criteria pass; rope 0 up abandoned twice (screen alignment alternating between two hits ~36 px apart; J2 never pressed), so coverage stayed at platforms 0 / 1.
      - EXP (game counter in the videos): Ant Tunnel IV +2,870, all in the first ~100 s and none in the last ~200 s; MS1 +0.
      - Repeated movement without meaningful progress did NOT activate Step 1 (Ant Tunnel IV: two ~7 s alignment oscillations, then ~120 s on platform 0 without EXP). Step 1 triggers only on a valid-sensing pause with the marker still. Nothing yet answers an unproductive session as a whole (roadmap step 5 class).
    - User decision (2026-12-03): Steps 1 and 2 stay COMPLETED OFFLINE ENGINEERING MILESTONES; their live acceptance is still OPEN. Do not repeat the same live sessions. Do not start Step 3 yet.
  - P-10 is a DEMONSTRATED PRODUCT BLOCKER (user, 2026-12-03): foreground vegetation ended both MS1 validation sessions. It is the current priority.
    - Offline investigation (no code change; `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/P10_OCCLUSION_INVESTIGATION.md`): on the MS1 swamp ground 78 of 112 replayed ticks miss the character (elsewhere on MS1 19 of 5,513). Registration, marker and HP stayed valid.
    - Every recognition step refuses correctly: head about 0.48 visible, name tag hidden by grass and once by the skill-bar HUD.
    - A head-share rule cannot confirm identity: non-head spots inside the tracking radius reach 0.44-0.61 on 4 maps (L1b is safe only through the name tag). Appearance thresholds are also character-dependent (one lab character).
    - The only character-independent, occlusion-proof source is the game's minimap player marker. Using it (option (b), "located, not recognized", movement only, inside the existing bounds) CHANGES the character-loss mechanism, so it needs the user's explicit decision. Not implemented.
    - Never weaken the character-loss stop, extend its timeout or treat uncertain identity as confirmed recognition (user).
    - Option (b) + Last Known Good Position, OFFLINE evaluation (user-requested; no code change; report section 7):
      - LOCATED is kept strictly apart from RECOGNIZED. Defined offline as: marker found, registration >= 0.80, HP
        readable, <= 5 s since a recognition, every marker step within 3 / 8 px.
      - It covers all 4 recorded P-10-class stops on 100 % of their ticks. Never without a prior recognition.
      - 0 false marker readings in 76,976 ticks (74 sessions, 5 maps). It fails safe on a missing or discontinuous
        marker.
      - LKGP is a search anchor (91-100 % inside the existing local window), NOT a position or identity.
      - Open: world continuity on scrolling minimaps (offset logging); other players' markers (no lab data); the
        user's decision whether LOCATED may permit bounded movement.
    - Option (b) IMPLEMENTED OFFLINE (user-approved 2026-12-03; tag `p10-located-offline` = 09f60a2; report
      `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/P10_LOCATED_IMPLEMENTATION.md`):
      - Switch `SmartPatrolConfig.located_walk` / `--located-walk`, OFF by default, product mode only;
        `msbot/smart_patrol/located.py`.
      - A LOCATED tick (no recognition; game in front; unique marker; registration >= 0.80; HP > 0; an unbroken run
        from a CONFIRMED recognition; world continuity <= 3 / 8 px per tick, <= 0.8 s) may only WALK along the
        marker-confirmed platform in patrol (FARM).
      - Anything else ends the run until the next recognition: a pause, a fall, another platform. Located ticks
        never refine the calibration, and never send attack, potion, climb, jump or tap keys.
      - The 3 s 'character lost' stop is UNCHANGED (same tick on and off). `PARTIAL_MAX_S` 5 s is a recognition
        rule, not a stop; LOCATED adds no timer.
      - Climbs are NOT covered (review blocker B1: with the key released, a character frozen about 1 px above the
        floor reads 'settled'). A descent into cover still stops. Only option seen, NOT implemented, user
        decision: keep the climb key held on located climb ticks.
      - Evidence: 22 + 2 tests OK; targeted 166 OK (4 skipped). Stop B replay: located walks. Stop A: unchanged.
      - One review: B1 / M1 / M2 fixed; re-check found no blocker.
      - Live: NOT validated. READY for ONE grant-bounded MS1 check with `--located-walk`; it needs the user's
        approval naming the switch. Not requested.
      - ACCEPTED by the user (2026-12-04) as a PARTIAL OFFLINE ENGINEERING MILESTONE.
      - First MS1 validation attempt (grant: 1 session; batch_20261204-001402): NOT EXERCISED. The start gate
        refused input: registration 0/6 at the spawn point, offset (-28, -10), score 0.0. DRY RUN, no key, LOCATED
        0, EXP +0. Report: `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/P10_LIVE_VALIDATION_REPORT.md`.
        - The recorded video registers correctly offline. The live failure is intermittent at that spawn (also
          2026-12-03 22:33).
        - ROOT CAUSE ESTABLISHED (read-only, 2026-12-04; `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/REGISTRATION_SPAWN_TIE_DIAGNOSTIC.md`):
          `RegistrationOffset`'s full search chooses on the edge correlation alone, and at the spawn it ties.
          - True region 0.1769, competing region (-27, -8) 0.1766; gap 0.000-0.002 over 306 frames.
          - The art-peak confirmation checks only the winner. The competing side gives exactly the live (-28, -10) with
            score 0.0.
          - The live, warp verify and replay paths run the same code. On the same frames all give (1, 1).
          - Proposed, NOT implemented: in the full search only, run the unchanged art-peak confirmation on each coarse
            top-3 region's winner and keep the highest margin. No threshold change; wrong maps must still never confirm.
        - FIX IMPLEMENTED OFFLINE (user-approved 2026-12-04; tag `registration-tie-offline` = 2961a56). Live: NOT validated.
          - `geometry.register(regions=True)` lists the 3 best DISTINCT coarse regions; the default output is unchanged.
          - `RegistrationOffset`, full search only: when the edge winner's art peak is < CARRY_MIN_FE, the other regions
            get the same art_x step and art-peak confirmation. An alternative is used only if all confirmed
            alternatives name one offset.
          - No threshold, gate or guard change.
          - Evidence (`poc_out/registration_tie/`):
            - the live state from the real search is fixed: 6 / 6 gate frames;
            - wrong maps: 976 searches, 0 confirmed, 0 changed;
            - own map: 94 -> 95 of 110, 0 regressions;
            - cost +7 ms, or +50-62 ms when unconfirmed.
          - Tests: `tests.test_registration_tie` 10 OK; targeted 75 / 76. The 1 failure is pre-existing
            (`test_geometry_layer.TestData` expects 8 catalog maps; the catalog has 9).
          - One review: no blocker; findings fixed.
          - NOT fixed at 2961a56: on 15 MS1 recorded frames the true region ranks below the 3 regions (13th-34th).
          - READY for ONE supervised MS1 `--located-walk` attempt. It needs a new grant (not requested).
        - SECOND FAILURE MODE FIXED OFFLINE (user, 2026-12-04: "critical infrastructure issue", no live session yet;
          tag `registration-art-coarse-offline` = dc3b7ab). Live: NOT validated.
          - `geometry.art_corr_map`: the existing `art_corr` for every offset (numpy FFT; equal to 1e-5; NaN where
            `art_corr` is None; cache = the latest crop shape).
          - `geometry.art_candidates`: the 3 best distinct art peaks, with MIN_OVERLAP.
          - `RegistrationOffset`'s full search: only when the edge winner is < CARRY_MIN_FE and no edge region
            confirms, these candidates go through the unchanged art-peak confirmation and the one-offset rule.
          - No threshold, tracking, vote, gate or guard change.
          - Evidence (`poc_out/registration_tie/*_r3`, `fixtures/`):
            - the 15 frames: 15 / 15 at (1, 1);
            - own map: 94 -> 110 of 110, 0 changes where already confirmed;
            - wrong maps: 976 searches, 0 confirmed, 0 changed, highest candidate 0.565;
            - noisy spawn: 60 / 60.
          - Cost: an unconfirmed full search takes 288-304 ms (tie fix 216-225, original 172-196). Unchanged when the
            winner confirms.
          - One review: no blocker; findings fixed or measured.
          - `TestRegistrationGateOnRecordedStarts` was skipped: its 2026-12-02 videos are archived.
          - READY for ONE supervised MS1 `--located-walk` attempt. It needs a new grant (not requested).
          - Not verified: live, laptop timing, held-out MS1 frames.
        - Both registration fixes were ACCEPTED by the user (2026-12-04) as completed OFFLINE engineering milestones.
      - Second MS1 validation (grant: 1 session, input / warp / combat / potions / native; batch_20261204-011308; code
        dc3b7ab unchanged; report `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/P10_LIVE_VALIDATION_REPORT.md`, top).
        - Registration PASS live:
          - the start gate passed 6 / 6 at the spawn that had failed;
          - 1,090 / 1,090 ticks confirmed;
          - one pass of an intermittent failure: evidence, not proof.
        - LOCATED EXERCISED live:
          - 57 ticks in 37 episodes, walk keys only;
          - every one was reacquired by sight (episodes <= 0.48 s, <= 3 minimap px).
        - Ended at 132 s by 'character lost':
          - in TRAVEL (rope 5 screen alignment), the character stood in the swamp grass for 3 s;
          - LOCATED refused by design (FARM only);
          - the unchanged stop fired, and the keys were released.
        - P-10 stays UNRESOLVED.
        - EXP +0: 57 bursts with hits, no kill. 13 HP potions consumed (in-game count 329 -> 316).
        - Technical FAIL: S1, P2 (3.5 %), T1 (tick p95 218 ms).
        - Not exercised: Step 1 probe, step back, start-up step, edge recovery, long LOCATED walks.
      - Centralized Occlusion Recovery Manager (ORM), OFFLINE evaluation (user direction 2026-12-04: P-10 is a
        system-wide occlusion problem; do not investigate combat; no code change). Report:
        `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/P10_OCCLUSION_RECOVERY_MANAGER.md`.
        - Inventory: 74 live sessions, 188 unrecognized episodes; 177 end within 0.5 s.
        - The >= 3 s episodes are patrol 3, TRAVEL 1 and CLIMB 1, plus one start-up without any recognition (stays a
          stop).
        - Fit: one central owner in the executor of three things:
          - the per-tick character state (RECOGNIZED / LOCATED / MISSING);
          - one authorization table;
          - one recovery ladder: walk, held while the marker moves; then the other way; then 'down' only if no walk
            moved. Never 'up', a jump, an attack or a potion while not RECOGNIZED.
        - It reuses LocatedTrack, `_located_walk`, the Step 1 probe rungs, `_abandon` / `_climb_failed` /
          `_displaced` and the engine's search anchor. It replaces the FARM-only `located_ready` gate and the scattered
          `_located` branches.
        - The intent is suspended during an occlusion. After a RECOGNIZED reacquisition the controller reassesses: a leg
          the ORM interrupted is abandoned, and nothing reached while hidden is verified.
        - The 3 s 'character lost' stop is unchanged.
        - Open loop, it acts within the 3 s in all four recorded stops (MS1 TRAVEL, CLIMB, SEARCH; FSoE). Reacquisition
          is unproven offline.
        - Proposed: ONE offline milestone (one switch, OFF by default), then one MS1 grant.
      - ORM IMPLEMENTED OFFLINE (user-approved 2026-12-04; commit b3a7e3f, tag `p10-orm-offline`; report
        `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/P10_ORM_IMPLEMENTATION.md`). Live: NOT validated.
        - `msbot/smart_patrol/occlusion.py` (OcclusionManager), the same switch `located_walk` / `--located-walk`
          (OFF by default, product only).
        - Patrol: the located walk. In travel / climb / jump legs, no key until the marker is still for 5 ticks AND
          START_S 0.8 s have passed since the last recognition. Then:
          - walk A (<= RUNG_S 0.7 s, held only while the marker moves in x, turn margin, ends at a fall or knock-back);
          - walk B, the other way;
          - 'down' only if neither walk moved.
          - Never up, jump, tap, attack or potion.
        - After a rung acted, the first recognition reassesses (`Controller.after_occlusion`): the leg is given up
          through the existing paths, no climb evidence survives, another platform = displaced, never verified.
          Gaps without a rung resume unchanged.
        - The 3 s stop (from the first unrecognized tick) and every other safety mechanism are unchanged.
        - Evidence:
          - tests occlusion + located 43 OK; tool + lab batch 79 OK (4 archived-video skips);
          - recorded-session identity (`poc_readiness/p10/orm_identity.py`, 36 sessions): off 36 / 36 identical; on
            33 / 36, the other 3 diverge only at or after a rung;
          - MS1 A / C replays: rungs from +0.94 s, 'down' at +2.09 s, stop moment unchanged.
        - One review: no blocker or major; m1-m3 and m7 fixed, m4-m6 documented.
        - Known, documented: two reassessed occlusions on one rope (abandon twice) or one jump edge (`jump_tries` 2)
          avoid it for the session. For ropes this is superseded by the M1b completion (c471dc1): the cooldown
          doubles, up to 480 s. Jump edges are unchanged.
        - READY for ONE grant-bounded MS1 session with `--located-walk` (the approval must name the switch). Not
          requested.
      - ORM live validation, MS1 (user-approved; grant: 1 session, input / warp / combat / potions / native;
        batch_20261204-064300; code b3a7e3f unchanged; report `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/P10_LIVE_VALIDATION_REPORT.md`,
        top): NOT EXERCISED; P-10 NOT resolved.
        - The character started HANGING on rope 5. The start-up descent got a downward response (the first live rope
          hanging start), then landed in the swamp grass before the calibration finished.
        - 29 ticks / 3.11 s unrecognized with a valid, still marker. ORM: 0 LOCATED, 0 rungs; it refused with 'no
          platform yet' (by design).
        - The unchanged 'character lost' stop came at 6.3 s, with the keys released.
        - New structural class: start-up occlusion (no calibrated height, so no platform to bound a walk).
        - User (2026-12-04):
          - the ORM remains UNVALIDATED;
          - the start-up occlusion is a legitimate UNRESOLVED product blocker, tracked as case P-10c (P-10 open
            cases in `PRODUCT_EFFECTIVENESS_PROPOSAL.md`; P-10a FARM, P-10b ORM navigation);
          - no code or safety change on this inconclusive run;
          - verify the initial conditions before any further session, and avoid repeated invalid attempts.
        - Preparation deviation (the agent's omission): every earlier MS1 session was preceded by a VERIFIED GM warp
          (`python -m tools.lab_warp 107000401`, needs the grant's warp flag), which starts it standing and recognized at
          the spawn. This run had none.
        - Before any MS1 session, check initial conditions C1-C6 (report, top):
          - start standing at the spawn;
          - a new grant with warp;
          - no batch without a VERIFIED warp;
          - the validity rule declared in advance.
          READY to request; not requested.
      - ORM live validation 2, MS1 (user-approved grant: 1 session, input / warp / combat / potions / native;
        batch_20261204-070255; code b3a7e3f unchanged; report `P10_LIVE_VALIDATION_REPORT.md`, top): VALID start, NOT
        FULLY EXERCISED.
        - The warp was VERIFIED 6 / 8, after the user fixed the keyboard layout (the first try was refused before any
          key). The start was on upper platform 7; C6 valid.
        - Only brief gaps (14 episodes, <= 0.31 s, 1.36 % of ticks), all reacquired by sight. LOCATED walk-only;
          0 ORM rungs. Brief gaps resumed their state.
        - The swamp ground was never reached. 0 level changes.
        - Ended at 138.8 s by the unchanged HP < 30 % safety stop. A monster-goal drop leg (JUMP) walked ~2 s to its
          take-off under hits (HP 58 -> 29.5 %). The executor sends no potion in JUMP (20 / 20 'dry run'). Not
          investigated; tracking is the user's decision.
        - NO continuous video: the 7.5 GB retention cap. New condition C7: the video must be recordable.
        - P-10 NOT resolved; P-10b live unvalidated; P-10c open. D69: two MS1 ORM sessions without exercising the ORM,
          so no further attempt without the user.
      - Controlled ORM scenario PREPARED (user order 2026-12-04; `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/P10_ORM_CONTROLLED_SCENARIO.md`;
        not authorized):
        - every recorded MS1 episode >= 0.8 s was on the swamp ground (platform 0) or a climb down to it;
        - start standing and recognized on the ground in the open: operator placement (A) or a verified warp (B, at
          most 2);
        - a ~20 s DRY check (no key) verifies the start, HP and video; then ONE 300 s input session. The video is
          mandatory (STOP at once on 'no video');
        - grant: 3 sessions, <= 300 s, <= 8 min, naming `--located-walk`.
      - Storage (2026-12-04): the user approved `lab_video --mark j2-validation approved`. The next batch prunes one J2
        video, so a 300 s video fits the 7.5 GiB cap. Failure and unreviewed videos are kept.
  - P-12 (CRITICAL product blocker, user 2026-12-04): no HP potion during a jump leg's walk to its take-off. It ended
    MS1 batch_20261204-070255 by the HP < 30 % stop.
    - Root cause: the H1 potion gate (d188364) excluded the whole JUMP mode, not only the airborne phase.
    - FIXED OFFLINE (tag `p12-jump-potions-offline` = 5cc31a1; report `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/P12_JUMP_POTION_ROOT_CAUSE.md`):
      `Controller.before_take_off()` allows potions in a jump leg's approach on its start platform. Never from the
      press on, never in the side-jump run-up. Walk-offs count until the fall shows.
    - One review: no blocker. Potion tests 22 OK. Live UNVALIDATED.
  - Integrated system validation, MS1 (user-approved; grant used 3 / 3, then revoked; batch_20261204-074140; code
    374f462 unchanged; report `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/INTEGRATED_VALIDATION_MS1_2026-12-04.md`):
    FAIL at start-up.
    - Start VALID under the user's revised scope (any valid, recognized standing start): standing beside vine 10 (a
      new warp spawn, the same on both warps), recognized, HP 100 %, registration 100 %, video working.
    - Chain: the localizer read ROPE, so no calibration. 3 start-up steps overshot a ~1 px window. The Step 1 probe
      followed with 2 cycles; its rung C 'down' ran on a false "neither walk moved" and climbed the vine 14 px down
      into the swamp grass. The ORM refused (no platform: P-10c). The unchanged 3 s 'character lost' stop came at
      27.4 s, keys released.
    - Defect recorded, NOT fixed (user: no implementation before the architecture review): `_continue_probe` evaluates
      `done` before the movement update, so movement first seen on a rung's ending tick is dropped (plus marker lag).
    - NOT exercised: P-10b, P-12, combat (monsters seen, no platform), navigation. P-10c reproduced live a second time.
      EXP 0.
    - Technical: FAIL S1 / S3 / P2 / T1 (p95 209 ms). Native active; clean shutdown.
  - Architecture-review handoff (2026-12-04): `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/ARCHITECTURE_REVIEW_HANDOFF_2026-12-04.md`.
    - Contents: code map, the executor guard chain, the recovery dispatch, 11 interaction findings (A1-A11), blockers,
      questions.
    - NEXT (user): the independent system-level architecture review. No implementation before it.
  - Architecture decision review (2026-12-04; READ-ONLY, no code change):
    `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/ARCHITECTURE_DECISION_2026-12-04.md`. AWAITING the user's decision.
    - Recommendation: option B, incremental consolidation behind four interfaces. Rule: replace, do not add. No
      controller rewrite; no more local patches to start-up, recovery or permissions.
      - Response: one tracker of an action's result, fed every tick, judged when settled.
      - A stance that exists before a platform ("standing, surface not yet known"), set by a walk response.
      - One recovery episode (one ladder, budget and outcome) in place of the seven recovery owners.
      - A per-tick snapshot (identity, sensing validity) and one action-policy table. Hard safety stays independent.
    - Evidence (`poc_readiness/arch_decision/`):
      - the probe defect is local (controller.py:1450-1464) and NOT the root cause;
      - replay counterfactual on 074140: sampling without the rope exclusion after the first walk response gives the
        height at 5.10 s and PLATFORM 13 on 129 / 129 later ticks;
      - the existing mock hides the failure (12 / 12); with one tick of marker or key delay today's code never
        calibrates and presses 'down' for a standing character.
    - Roadmap (offline milestones, none started): M1 start-up readiness (specified, report section 8), M2 one
      recovery owner, M3 snapshot and action policy, M4 navigation on the estimate (P-11; needs the user's go-ahead),
      M5 session progress. Live checkpoints V1 (after M1), V2 (after M2 + M3), V3 (after M4 + M5).
    - Correction: the vine climbed down in batch_20261204-074140 is rope 11 (platform 13 to the ground), not rope 10.
  - M1 start-up readiness (option B approved by the user, 2026-12-04; OFFLINE; branch `ms/m1-startup-readiness`, final
    07a21ff, base tag `checkpoint-pre-m1-startup` = 9a5e922; NOT integrated, NOT tagged; report
    `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/M1_STARTUP_READINESS_REPORT.md`):
    - What: `msbot/smart_patrol/response.py` (one action-result tracker); the stance `('stand', None)`; ONE recovery
      episode `Controller._recover` for start-up and the Step 1 probe; `profile.product()`; `session_checks.startup`.
      6 methods, 14 attributes and `startup_steps` removed; controller.py 1,934 lines.
    - Results (SIMULATED / replay):
      - C1, C3, C4, C5, C6 (cycle 2: no blocker) and C7 PASS;
      - C2 NOT FULLY MET: 0 level changes before activation; active <= 15 s 99.5 % / 98.6 % at (0, 0) / (1, 1)
        (base 97.8 % / 85.0 %); 105050000 at (1, 1) 92.5 % < 95 % (provisional).
    - TWO MEASURED M1 DEFECTS, NOT FIXED, both base conditions lost in the merge:
      - R-geo 'down' repeated in every cycle (platform ends beside a rope; up to 3 vertical keys from a standing start,
        then the functional stop);
      - the base's 2 s no-sample wait checked only when the episode opens.
    - D69: the stop rule is reached (cycle 1 review blocker; cycle 2 measured defects). AWAITING the user:
      - A (recommended): one bounded fix cycle restoring both base conditions;
      - B: accept as a partial offline milestone;
      - C: another direction.
    - No M2, no live session, no grant. Live: NOT validated. V1 not ready before the decision.
    - M1 COMPLETION (user: option A, 2026-12-04; stop rule relaxed for the two defects; OFFLINE; final bb67e9b, tag
      `m1-startup-readiness-offline`; NOT integrated; report section 0 of the same file, the consolidated report):
      - Root causes:
        1. R-geo repeated, and its premise was invalid at a quantized platform end (missing floor evidence is no proof
           of hanging). Removed (0be6f2e); every 'down' before the first platform follows R-walk.
        2. The sample wait was checked only at the episode's opening, and it missed the tick the stance is set. Fixed
           with one sample rule, `Localizer.samples_here`, for `locate` and the start-up wait (0be6f2e, 02c429b).
        3. The stance judge read floors at the pixel centre only. Fixed with one pixel rule,
           `Localizer.floors_in_pixel`, for `floors_at_height` and the judge (bb67e9b).
      - Results (SIMULATED / REPLAY only):
        - C1-C7 PASS;
        - C2 100 % on every map at both delays;
        - 0 vertical keys from standing starts (base 167 runs);
        - hanging low 195 / 195 and high 40 / 40;
        - 0 per-start regressions vs base and 07a21ff;
        - strict replays identical;
        - no calibration regression.
      - Targeted (9 modules): 160 OK. Three reviews: blocker F1 fixed.
      - AWAITING the user:
        - acceptance;
        - F2, one 'down' per episode before the first platform (keep: recommended);
        - a pre-existing wrong calibration at a stored end over a lower floor (2 / 2,954 simulated runs; document and
          observe at V1: recommended);
        - V1 (not requested).
      - Live: NOT validated. No M2.
      - ACCEPTED by the user (2026-12-04) as an OFFLINE engineering milestone, NOT live-validated. Decisions:
        - keep the single-descent restriction (F2 option a); do not widen permissions;
        - the wrong-platform calibration at a stored end and the interrupted-descent regression (F2 scenario) stay
          EXPLICITLY OPEN: neither resolved nor deferred as noncritical;
        - next: V1, ONE supervised integrated MS1 session (<= 300 s, full integrated configuration, continuous
          video), after a lab grant. A confirmed wrong platform is a correctness failure even if start-up reports
          success. No implementation changes, retries, broad sweeps or M2 during V1.
      - V1 DONE (2026-12-04; grant 2 sessions used and revoked; one VERIFIED warp; batch_20261204-164543; code bb67e9b
        unchanged; report `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/V1_M1_LIVE_VALIDATION.md`):
        - M1 start-up PASS LIVE at one start. A standing start on the vine-side log read ROPE; ONE bounded walk led to
          platform 13 (correct by frame) at 4.8 s, height 3.55 px, with 0 vertical keys and 0 level changes. 074140's
          exact spot is still SIMULATED only.
        - The integrated session FAILED as product behaviour: EXP +0, 0 attacks, 0 verified transitions, the
          'character lost' stop at 142.7 s.
        - First incorrect decision: P-11-class rope alignment at vine 10 (1.2 px from the log's end) tapped the
          character off the log at 12.2 s.
        - On the ground:
          - the ORM was EXERCISED LIVE for the first time (3 episodes; legs abandoned and ropes avoided, as designed);
          - LOCATED 165 ticks;
          - 6 HP potions restored HP;
          - Jr. Neckis in the grass were never recognized (0 boxes in 130 s; new live evidence, class P-1 / P-10);
          - a J2 miss at vine 11, then hidden: the stop.
        - Tick p95 206 ms. Open: P-11, P-10 (a, b, c), the ground-monster gap, P-9, P-12, the two M1 open issues.
        - Awaiting the user. No M2.
      - Post-V1 direction (user, 2026-12-04):
        - M1 is accepted as an offline engineering milestone with ONE successful live start-up. Keep the checkpoint
          and every M1 uncertainty.
        - Character occlusion remains CRITICAL: behave safely and consistently when observations are partly obstructed.
        - Monster recognition through DENSE FOREGROUND VEGETATION (the MS1 swamp grass) is a DOCUMENTED LIMITATION,
          not a current priority. No YOLO training, dataset collection or detector tuning for it. This is NOT an
          acceptance of poor recognition under normal visibility, and it does not cover the hidden character (P-10).
        - Constraints: no live session or input, no safety change, no map-specific workaround, no detector training,
          no broad sweeps; REPLACE, DO NOT ADD; D75.
      - Post-V1 sequencing recommendation (OFFLINE, read-only, no code change;
        `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/POST_V1_SEQUENCING_RECOMMENDATION.md`). AWAITING the user's review;
        no implementation before it.
        - The 12.2 s fall: two target estimates took turns, 5 reversals in 3.5 s.
          - The coarse geometry placed vine 10 at marker 104.6; the screen hit placed it at about 103.3 (the known
            ~1.3 px coarse bias).
          - The anchor that reconciles them came late (11.07 s).
          - `_travel` bounds no alignment step by the platform end (CODE).
          - Class F22 + F21a; general navigation correctness, not occlusion or map-specific.
        - The fall led onto the swamp ground. Every way up there is a J2 vine in the grass, and 4 such legs were chosen.
          - The ORM recovered 3 of 4 episodes: the first live P-10b evidence.
          - The 4th ended at the unchanged stop.
          - Missing owners: session progress (M5) and approach-in-cover (M2/M3). Fixing the alignment removes this
            entry into the trap, not the trap.
        - Proposed order:
          1. A0, a bounded analysis of the 4 recorded alignment cases.
          2. M1b, rope alignment on one held target with a platform-end bound (M4's alignment slice, pulled forward).
          3. Optional V1b.
          4. M2.
          5. M3.
          6. V2.
          7. The rest of M4.
          8. M5.
          9. V3.
        - Decisions requested: the order; applying the learned x bias to the platform end in the alignment; V1b.
      - M1b APPROVED (user, 2026-12-04): the revised order with M1b before M2; the same engineering discipline as M1.
        Branch `ms/m1b-rope-alignment`, base tag `checkpoint-pre-m1b` = f3867ee (the M1 tag stays).
        - A0 and M1b approved. Proceed with the refactor only if the evidence supports the architecture; escalate if
          it contradicts it, the scope changes materially, or more authorization is needed.
        - The platform-end offset correction is CONDITIONALLY approved: first establish whether the assumption is
          supported by the evidence. Never promote an inferred offset into an established fact.
        - V1b approved in principle after offline acceptance, subject to a separate lab authorization.
        - P-1 stays open. No detector training or dataset collection for heavily obscured monsters.
        - Product requirements: navigation stays INDEPENDENT of monster detection; the absence of detected monsters
          must not, by itself, prevent normal navigation in the lab. Character occlusion stays a CRITICAL unresolved
          issue: preventing unnecessary falls does not resolve it; keep its priority in M2 and M3. No Monkey
          Swamp-specific workarounds.
        - Sequence: root cause, decisive focused tests, architectural correction, targeted verification, independent
          review, critical findings resolved, final acceptance measurements. No stop merely at an arbitrary cycle
          limit while a critical defect remains; no blind tuning, unnecessary research or redundant measurement.
        - No live session, no safety-permission change, no M2, no detector training. No live claim from simulation.
          One consolidated M1b acceptance report with the remaining uncertainties and preserved M1 behaviour.
      - M1b COMPLETE OFFLINE (2026-12-04; tag `m1b-rope-alignment-offline` = 4a03ede; NOT integrated, NOT pushed;
        report `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/M1B_ROPE_ALIGNMENT_REPORT.md`, section 0). READY for the
        user's acceptance; NOT live-validated.
        - Root causes:
          1. two targets with no end bound (A0, V1);
          2. acting on measurements taken while the character moves: presses, the learned target and strict
             validation (MEASURED: 16 of 51 live descent presses taken while moving missed).
        - What: `Controller._line_up` / `_press` / `_at_rest` replace the stationary part of `_travel`.
          - ONE held target: climb calibration > anchor > provisional median of hits taken at rest > prior.
          - The fine phase, the target learning and strict validation's screen check act only from rest.
          - Platform-end bound: a walk needs `_turn_margin()`, else it becomes a tap; a tap at rest needs walk
            speed x `TAP_REACH_S` 0.15 s (PROVISIONAL), else the existing abandon.
          - Removed: `_down_seen`, `_jg_move_t`, `_jump_grab`, the `look` rule. `rope_screen` unchanged.
        - The platform-end offset was NOT adopted. Evidence supports a uniform bias but does not establish its size
          at an end. The bound measures the end from the rope, so a uniform bias cancels (report 1.4).
        - Results (SIMULATED / REPLAY):
          - V1 class: FELL 60 / 120 -> 0;
          - catalog 7,808 runs: FELL 365 -> 0, MISS 3,072 -> 259;
          - decoy oscillation abandons 45 -> 0;
          - lag 2: FELL 649 -> 1;
          - strict: FELL 89 -> 0;
          - 88 sessions differ only in stationary alignment (M1b sends no key there);
          - the M1 start-up set is identical at 2,954 starts;
          - mock: 0 wrong;
          - targeted 16 modules: 201 OK (1 expected failure, the known top-entry case);
          - review: no blocker / major.
        - Residuals named in report 0.6:
          - R1: a look-alike first hit is held (4 decoy falls / 732);
          - R2: more end-bound abandons;
          - R3: closer-retry 2-cycle;
          - R4: the time cost of the waits; TRAVEL waits are not counted by P1;
          - R6: no end bound for natural up entries;
          - R8: the frozen J2 window is narrower than the prior's uncertainty (M4 candidate).
        - P-10 stays CRITICAL and is untouched.
        - Next: the user's acceptance; V1b needs its own grant (not requested). No M2.
      - Clarification before acceptance (user, 2026-12-04): four questions, answered from existing evidence only (no
        sweep, no implementation, no live session). Report section 0.8. The verdict is revised: fall prevention is
        shown OFFLINE; functional correctness is NOT yet demonstrated.
        - Q1: a 2-tick-old reading is INSIDE the live envelope as a tail (1.5 % of integrated-session ticks). The
          "beyond the envelope" sentence is withdrawn.
        - Q2: the decoy falls are an OPEN rope-identity correctness issue. End-bound abandons are failed attempts,
          most of them at 11.5 px/s, on an unmeasured tap-reach assumption.
        - Q3: the J2 window is a measurable limitation until M4. Every live J2 press had a calibration or an at-rest
          anchor.
        - Q4: of the 221 -> 201 accepted climbs, -11 is throughput, -6 one strict run, and -3 a STRANDING (closer-retry
          cycle, rope avoided for the session, 220 s on one platform).
        - Open:
          - F-A: a systematic abandon becomes session-long avoidance, which can strand the bot;
          - F-B: the slow-tick tail.
        - V1b success rule (user): a bounded abandon is NEVER evidence of successful rope traversal. Only a verified
          transition counts.
        - Awaiting the user's decision: one bounded F-A cycle, or acceptance with F-A / F-B open.
      - M1b COMPLETION cycle (user, 2026-12-04: "offline acceptance is NOT approved yet"; F-A and F-B at root cause,
        the Haste assumption, the decoy regression against base; OFFLINE; tag `m1b-completion-offline` = c471dc1; NOT
        integrated, NOT pushed; report `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/M1B_ROPE_ALIGNMENT_REPORT.md`, section
        0.9, verdict 0.1).
        - Commits: e663bde (tests first, 11 red on 4a03ede), b83380f (fixes), 44920ca / 87d5972 / c471dc1 (review
          fixes; three rounds, no open finding).
        - F-A root causes:
          1. the closer-retry rule was unreachable with whole-step taps;
          2. a stale press offset;
          3. 240dfb3's session-long rope avoidance.
        - F-A fix (replaces):
          - retry from any spot nearer the centre than the miss, or across it (`d * f < f * f`);
          - signed `_down_d`;
          - product mode: each abandon since the rope's last VERIFIED climb doubles its cooldown, capped at 480 s
            (`ROPE_COOLDOWN_MAX_X` 8, PROVISIONAL); a verified climb clears it; strict keeps 60 s.
        - F-B, MEASURED: TRAVEL decision interval p50 0.10 s, p99 0.26, max 0.65; the frame age equals its processing
          time (synchronous loop); the marker trails the sprite by 0.02-0.04 s.
          - Fix: a walk toward an end needs v x (the frame's real age + `NEXT_TICK_S` 0.24 + `WALK_STOP_S` 0.125) +
            `MARKER_LAG_S` 0.04 on marker ticks; otherwise a tap from rest.
        - Decoy cover `_nearer_structure`:
          - before calibration, the frozen detector is asked once more beside the held hit;
          - an identity-admitted structure nearer the end shrinks the room; the result is kept per side for coarse
            ticks;
          - unchecked ticks wait at most `travel_stuck_s`;
          - never steers or learns.
        - Results (SIMULATED / REPLAY):
          - mock session avoidances 11 (base) -> 0; the stranded run 0 -> 3 climbs (base 3); the strict cycle
            1 -> 7 (base 7); no base-climbed rope lost;
          - t024 falls 336 -> 0 (base 580); lag2 1 -> 0; measured live timing 0 falls, -23 grabs (28 of 34 at Haste
            11.5 px/s);
          - decoy grid falls 35 / 4 -> 0, but abandons 15 -> 70 and 13 legs that grabbed in base grab in no cell before
            calibration;
          - sweep 7,295 grab / 0 fall; strict 3,454 / 0;
          - M1 start-up identical at 2,954 starts;
          - replays 155 / 157 identical (the 2 intended);
          - targeted 220 OK, 1 expected failure.
        - ESCALATED, the user's decisions:
          - the decoy identity trade-off: (a) keep the cover, recommended; (b) remove it; (c) a new target-switch rule.
            A full fix needs rope identity (the frozen detector / `rope_identity`);
          - jump edges (`jump_blocked`) still avoided for the session (same class, not changed);
          - the Haste tap reach: SUGGESTIVE evidence (walk-start t0 0.224 vs 0.191 s) of an unchanged acceleration,
            NOT established. A lab measurement is specified (>= 20 from-rest taps per direction with and without
            Haste, FSoE, rope-relative on screen; a movement grant, NOT requested).
        - Trade-off: ORM-interrupted rope abandons are retried after 60-480 s, so cover is re-entered more often.
          P-10 stays CRITICAL; the 'character lost' stop is unchanged.
        - Live: NOT validated. No M2, no live session, no grant.
        - ACCEPTED by the user (2026-12-04) as an OFFLINE engineering milestone (c471dc1). Not live or product
          acceptance. Decisions:
          - Decoy / rope identity:
            - option (a): keep the current platform-end protection;
            - the rope-identity limitation stays explicitly OPEN under M4;
            - no detector change and no new target-switching heuristic now;
            - an abandoned traversal is never a successful one.
          - Jump-edge permanence: a MANDATORY OPEN requirement for M4, coordinated with M2. A temporary traversal
            failure must not permanently remove a reachable route. Do not extend M1b for it.
          - Haste: the focused movement-only measurement is APPROVED for the lab, under the normal grant procedure:
            - the same character, normal and Haste;
            - actual measurements reported apart from assumptions;
            - no constant tuned to improve simulated results.
        - V1b (user, 2026-12-04): ONE supervised integrated MS1 session (<= 300 s) on c471dc1, under its own grant.
          - Start: a VERIFIED warp, then the V1 start confirmed (platform 13, the vine-side log by vines 10 / 11), with
            the map, the character and the position checked before activation.
          - Continuous video and logs; every safety mechanism unchanged; Classic offline.
          - Evaluation keeps these apart: verified traversals, missed attempts, abandoned attempts, unplanned falls,
            recovery outcomes, time without meaningful progress. Fall prevention alone is NOT functional correctness.
          - Occasional misses are acceptable. Systematic failures, persistent loops, newly unreachable routes and
            prolonged loss of progress are not.
          - No M2 / M3 / M4, no merge or push, no new broad offline investigation. A missing prerequisite or grant:
            stop and request it.
        - V1b DONE (2026-12-04; batch_20261204-224418; code c471dc1 unchanged; report
          `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/V1B_M1B_LIVE_VALIDATION.md`): FAIL as functional behaviour.
          - Start: two warps spawned on platform 7, so the operator placed the character on the log.
          - Result: 0 verified traversals in 276 s; EXP +0; the unchanged 'character lost' stop.
          - First 22 s, character recognized on every tick, so NOT occlusion:
            - vine 11 down, 2 presses, both missed. CONFIRMED by replaying the frozen detector on the real frames: the
              top entry cannot see a vine hanging under the log (25 of 49 rows). The bare prior was ~1.3 px biased,
              and the F-A retry went across it, away from the vine.
            - vine 10 J2, 1 press from rest, NO FALL (V1 fell here). The miss is a HYPOTHESIS (the screen readings of
              this curved vine spread ~25 px). The end bound then allowed no retry.
            - a PLANNED T2 drop-through to the swamp ground (both ropes cooling down -> "nothing unvisited"). The way
              back is modelled only: three J2 vines in the grass.
          - Ground phase: P-10. 0 / 6 legs reached a press.
          - Offline vs lab (CONFIRMED from `tests/m1b_align_harness.py`):
            - the harness draws ropes as perfect bars at their true x;
            - an assumed 0.5 px grab tolerance;
            - per-leg scoring, so it could not fail on this.
          - Recommended, NOT started:
            1. a read-only real-rope sensing / grab-tolerance census from existing recordings;
            2. acceptance criteria that can fail;
            3. M4-class decisions (feedback-based entry, a demonstrated way back).
          - The Haste measurement is POSTPONED (user); the tap probe sits on branch `ms/haste-tap-probe`, not
            integrated.
          - The user presses Shift by hand; never automate skill activation.
        - Rope-entry census (user-approved, READ-ONLY, 2026-12-04; the user ACCEPTED the V1b FAIL verdict; M1 / M1b
          improvements preserved; report `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/ROPE_ENTRY_CENSUS.md`):
          - Scope: 109 recorded sessions, 161 rope-leg visits; 34 presses replayed on native MP4 frames.
          - MEASURED:
            - straight ropes with a screen reading: 32 / 32 presses grabbed;
            - walk-through up entries: 53 / 1;
            - presses without a usable reading: ladder descents 15 / 14 (reading share 0.09), straight ropes 3 / 4,
              vine 11 under the log 1 / 3;
            - ambiguous vine readings 3 / 4 (corrected in M1c Phase A: 2 / 4 plus 1 not on the rope);
            - MS1: 6 of 7 sessions with 0 verified rope climbs.
          - H.264 limit: replays of DESCENTS under-detect; up-leg replays match the live log within ~1 px. The saved
            400x300 session frames are not evidence.
          - Verdict: NOT vine-specific. A point target with no uncertainty, missing or ambiguous readings taken as
            exact, and no learning from a miss. The tap step (median 11 px) is about 2x the down-grab half-window
            (WITHDRAWN in M1c Phase A: a pooled value; the from-standstill tap step is unmeasured).
          - D-1, the Drop Down decision: a SEPARATE UNRESOLVED architectural issue (M4 / M5). P-10 stays CRITICAL.
          - PROPOSED, NOT approved: M1c "rope entry under uncertainty".
            - Phase A: an empirical harness that must reproduce the recorded outcomes first.
            - Phase B: controller only, behind a switch; replay identity where a stable reading or a calibration
              exists.
            - Criteria C0-C5.
            - The user decides the search start point.
          - M1c Phase A DONE (user-approved, Phase A ONLY; 2026-12-05; OFFLINE, no production change; report
            `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/M1C_PHASE_A_REPORT.md`; scripts `poc_readiness/m1c/`):
            - Gate C0 NOT met, so stopped and reported.
              - Almost every recorded descent press was made IN MOTION by the pre-M1b code, so no model reproduces
                them. No model was tuned to fit.
              - M1b's offline GRAB rates are SIMULATED, not evidence; its fall results rest on measured timing.
            - Taps reconciled: the census "median 11 px from rest" pooled momentum taps. A tap from a true standstill
              is UNMEASURED (3 samples). The census claim is withdrawn.
            - CONFIRMED (independently re-checked; corrections applied):
              - one sub-pixel coarse bias per map is CONSISTENT with every real climb on 5 maps (FSoE -1.00 +- 0.10,
                HHG II -0.95 +- 0.05, MS1 [-1.4, -0.9)), from few distinct rope positions;
              - "curved vine 10 deviates" is WITHDRAWN: its only "climb" never moved;
              - the census "ambiguous vine readings 3 / 4" is corrected to 2 / 4 plus 1 not on the rope;
              - without a reading, the median calibration can carry a whole-pixel error to another rope (code +
                arithmetic, unobserved);
              - calibrated ladder descents depend on the approach side (27-29 presses, pre-M1b, after a tap);
              - other-side retries 10 on / 2 missed / 1 unclear (confounded with direction);
              - the at-rest rule cannot prove rest within one marker pixel (V1b).
            - A vs B: B starts 0.13-0.15 px off, A ~1 px. Recommended: A + feedback search by default; B only as an
              optional prior behind its own switch (the user's no-global-bias rule).
            - Protection: identity only for the demonstrated paths (stable reading, J2 with a reading, walk-through up
              entries, M1 start-up). Calibrated / no-reading entries change under non-regression and live acceptance.
            - PROPOSED, NOT approved: M1c-B "rope entry from evidence" (one switch, OFF):
              - B1 sub-pixel calibration by interval intersection;
              - B2 other-side then neighbour-cell retry, at most 3 presses per visit, inside the end bound;
              - optional B3 reading stability;
              - acceptance A1-A5, with A5 live (FSoE + MS1) under a separate grant.
            - D-1 and P-10 stay mandatory open issues. No Phase B, grant or M2 started.
          - M1c "evidence first" (user, 2026-12-05): the Phase A report is accepted, and gate C0 was not met. M1c-B is
            NOT approved; B1, B2 and B3 wait for measurement results and review.
            - Option B (the cross-map prior) is EXCLUDED from the current scope, with no switch.
            - Preserved: the frozen detector; the demonstrated straight-rope, ladder and walk-through functionality.
              No map-specific exceptions.
            - None of these: M1c-B implementation, broad sweeps, blind tuning, detector change or training, Haste,
              M2, merge or push.
            - Evidence integrity (user): a controller state or a log message such as "climbing" never establishes a
              traversal on its own. Success needs observed movement plus arrival evidence. Measured facts,
              assumptions, hypotheses and unresolved questions are kept apart.
            - Movement audit DONE (read-only; plan 2.1), with classifier v2 after an independent check.
              - Files: `poc_readiness/m1c/movement_outcome.py` (the success rule `traversal()` is inside this hashed
                file), `m1c/outcome_audit.py`, `m1c/test_vectors_v2.py` (17 / 17 pre-registered). Output:
                `poc_out/m1c/v2/`.
              - Data: 86 sessions, 147 presses, 96 accepted climbs.
              - 95 of 96 accepted climbs are physically evidenced traversals: a keyed climb run on the leg's rope, no
                fall, and a stable arrival on the destination floor by the geometry. That includes all 67 with
                verified=True. The other one is a knock-back the controller marked verified=False. No fall was
                counted.
              - Common mode: 16 of the 95 moved only through the registration offset, the input the controller also
                reads. Only video confirms those.
              - The reason-string rule (census, Phase A) inflated 17 of 147 presses:
                - 9 FSoE ladder-2 walk-through presses = 6 physical grabs of rope 3 (a wrong rope; rope identity, M4);
                - the removed walking jump-grab;
                - MS1 vines;
                - 2 down presses.
              - The Phase A tables are unchanged. The census is corrected.
            - Independent audit check: NEEDS FIXES. Blocker B-1: the success rule lived in unhashed code, with no fall
              check, and judged arrival by the localizer's label. All findings are fixed or pre-registered (plan
              10.2). Re-check: READY, no blocker or major; minor fixes applied (attempt rules
              with pre-registered vectors A1-A10, the leg-outcome mapping, the video reviewer's fixed answers; every
              traversal needs the video check).
            - Focused lab measurement PLAN, PROPOSED, NOT authorized:
              `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/M1C_MEASUREMENT_PLAN.md`.
              - FSoE at normal speed (no Haste); the c471dc1 controller unchanged; continuous video.
              - Part A, 1 x 300 s: the existing tap probe (branch `ms/haste-tap-probe`, 7016a09 + e5957b8) at the warp
                spawn.
                - The camera is clamped there (MEASURED).
                - The probe's tap-safe rule fails on FSoE's sloped rope platforms.
              - Part B, 2 x 300 s: product movement-only sessions.
              - Pre-registered rules, with hashes in the plan:
                - integrity: success = `traversal()` + a blind video check; one category per physical attempt;
                - validity and classification;
                - the B1 / B2 / B3 decision rules: INSUFFICIENT first, then JUSTIFIED / NOT justified now / REJECTED /
                  pending.
                - The extraction code must reproduce attempt vectors A1-A10, gets an independent check, and is hashed
                  before the grant request.
              - Independent probe review: READY WITH FIXES, no blocker. Its major findings are handled by procedure and
                analysis, with no code change:
                - the watchdog end after the probe is done;
                - the facing shift;
                - the ladder-rail reference.
              - Needs the user:
                - the plan;
                - the measurement branch `ms/m1c-measurement`: 31c4db8 + the two cherry-picks, tools / tests only;
                - one grant: FSoE, 3 sessions, <= 300 s, 11 min, `--input --warp`.
              - Readiness: the plan is READY for approval; the lab block is NOT ready until the extraction code is
                checked and hashed.
            - M1c measurement DONE (user-approved plan, branch and grants, 2026-12-05; code c471dc1 unchanged; report
              `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/M1C_MEASUREMENT_REPORT.md`):
              - Extraction FINAL (hashed): `measure_extract.py` 7ef247fb, tests 76 / 76. Session 2's blind video check
                is PENDING; nothing in it counts as verified until merged.
              - Lab:
                - the first Part A was INVALID (no video: the cap was full; the lead's omission of C7);
                - the guard blocked an archive move; the user authorized pruning of 3 f0-b0-baseline / f1-b1-fsoe videos
                  instead;
                - Part A (batch_20261205-132612) and Part B (batch_20261205-133146, 2 x 300 s): VALID;
                - the grant was revoked.
              - B1, B2 and B3 are all INSUFFICIENT (none justified, none rejected). The FSoE route used only the
                ladder-2 / rope-3 close pair (9 / 9 presses). B2 had 2 at-rest presses without a reading (needs 8),
                both grabbed. The spawn lies outside the static-camera zone, so Q1 / Q2 / Q6 have no screen measures.
              - Verified traversals: 3 (session 1); one UNCLEAR; session 2's 4 claims PENDING. One wrong-rope grab
                (rope 3 for ladder 2) was abandoned and re-planned: close-pair rope identity stays OPEN (M4).
              - Bottom platform: ~60 % of ticks on the FSoE ground in a 5-platform loop. Largely expected for
                movement-only (no monster goals), and also the known progress gap (M5). OPEN.
              - Recommended, awaiting the user: no change from this measurement; do not repeat it on FSoE; continue
                with M2.
            - M1c, D-1 and P-10 remain unresolved functional requirements.
            - M1c CLOSED as INSUFFICIENT (user, 2026-12-05: option 1). No production change justified; B1 / B2 / B3 not
              implemented; no repeat measurement. Session 2's blind video check is merged (5 of 8 verified, 3 unclear,
              0 contradicted; report section 10).
  - M2 "one recovery owner" (user, 2026-12-05; per ARCHITECTURE_DECISION_2026-12-04.md; OFFLINE; branch
    `ms/m2-recovery-owner`, head d04cf2f, 11 commits from `checkpoint-pre-m2` = c2c7957; NOT tagged, integrated or
    pushed; report `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/M2_RECOVERY_OWNER.md`, section 0).
    - What: M1's recovery episode (`Controller._recover`) now also owns the step back, the edge recovery (M2.1) and the
      occlusion ladder on LOCATED ticks (M2.2, `_hidden`): one episode, one budget, one Response judgement, one
      reassessment. `_edge_recovery`, `_step_back`, `_step`, `_stepped` and the ORM's own ladder state are gone.
    - Measurement (M2.3): `episode` / `stance` in the session log; `session_checks.recovery` (one outcome per episode)
      and `session_checks.invariants` (I1-I8, four named exceptions); the mock's `hidden` zones (SIMULATOR ASSUMPTION);
      S4 / S5 closed-loop scenarios (`tests/test_smart_patrol_m2_scenarios.py`); S9 smoke
      (`poc_readiness/m2/s9_smoke.py`).
    - Rule under I3 (lead's decision, reversible): no recovery 'down' (probe, start-up descent, LOCATED rung C) and no
      climb back while `_upright()` (standing evidence dated from the confirming run's FIRST frame, after the bot's
      last up / down / jump). Fewer keys only.
    - Results (OFFLINE): strict replays identical (174); product 166 / 174 (listed settle ticks); ORM off 32 / 36, on
      30 / 36, every session end identical; S4 / S5 7 / 7, 0 violations; S9 (9 maps x 2 seeds x 300 s, delay 1 + 1)
      0 violations, 0 wrong, identical to the base; 17 acceptance modules 328 tests, 2 PRE-EXISTING failures, 4
      skipped. controller + occlusion = 2,311 lines (the limit). Live: NOT validated.
    - OPEN (report 0.4, AWAITING the user): standing evidence near rope bottoms. Position readings cannot tell standing
      from hanging low; at d04cf2f the I3 rule is inactive on platforms reached by rope until the run breaks (base
      behaviour; review MAJOR). The reviewer's 3-frame definition risks a functional stop for a hanging character.
      Recommended: accept d04cf2f as M2 and move this to M3 (snapshot and action policy).
    - Future (user): an offline read-only Classic compatibility checkpoint after M3; an integrated one after M5.
    - ACCEPTED by the user (2026-12-05, option A) as the M2 OFFLINE checkpoint: tag `m2-recovery-owner-offline` =
      d04cf2f. CONDITION: the standing vs hanging evidence issue stays OPEN as a MAJOR finding and a MANDATORY M3
      requirement. Never downgrade it or claim it fixed; no patch cycle for it outside M3.
    - Before M3: VM2, a focused lab validation of the M2 checkpoint (PLAN, NOT authorized:
      `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/VM2_LAB_VALIDATION_PLAN.md`). FSoE + HHG II, 1 DRY + 2 x 300 s input
      each, production profile, pre-registered criteria and stops. The video storage needs a user action first. No
      session before the user's authorization.
    - VM2 DONE (user-approved plan and grant, 2026-12-05; 6 / 6 sessions, grant revoked; code d04cf2f; report
      `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/VM2_LAB_VALIDATION_REPORT.md`). No M2-attributed regression, but not a
      clean PASS as pre-registered.
      - Product: EXP FSoE +960 / +2,620, HHG II +8,350 / +7,200.
      - Safety (A): passed in all 4 input sessions.
      - Misses:
        - B4, FSoE session 1: P-7, the platform-9 fall, then 190 s without goals (M5);
        - B6, HHG II: tick p95 254 / 250 ms. 0 slow RECOVER ticks; OPEN P-8 class, not proven non-M2.
      - M2 live: 2 episodes recovered, both video-checked (the climb back; the start-up walk beside a rope).
      - NOT EXERCISED: the probe 'down' / upright rule (the OPEN MAJOR), the LOCATED rungs (P-10b stays UNVALIDATED),
        the step back, the edge recovery.
      - ACCEPTED by the user (2026-12-05) as completed WITH DOCUMENTED LIMITATIONS, not an unconditional PASS. The
        B6 timing observation is recorded for later profiling (no timing work now). No live claim for the unexercised
        paths.
  - M3 "snapshot and action policy" COMPLETE OFFLINE (user, 2026-12-05; branch `ms/m3-policy` from 7801565 = tag
    `checkpoint-pre-m3`; tag `m3-policy-offline` = d55b31d; NOT integrated, pushed or live-validated; report
    `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/M3_POLICY.md`, section 0). Awaiting the user's acceptance.
    - What: one per-tick `policy.Snapshot` (identity RECOGNIZED / LOCATED / MISSING, ONE sensing-validity definition,
      `policy.finalize`); the policy table `policy.permit` (rows walk / vertical / jump / tap / attack / potion; it only
      removes actions; every refusal is named, row key `refused`); M3.3 standing evidence: `_upright()` also accepts the
      bot's own plain walk that moved >= MOVED_PX at an unchanged height, held on SETTLE_N frames after the more forward
      of the run's first two readings (row key `walked`); S6 / S7 / S8 closed-loop scenarios; K6 attack fail-closed.
    - Results (OFFLINE): replay identity 182 / 182, ORM off / on 36 / 36, S9 identical to M2 final, S10 2,954 / 2,954
      starts identical to the base (100 % active <= 15 s, 0 level changes before activation), M3.3 gate (a) (the M2
      OPEN MAJOR) passes by simulator truth. Reviews: no blocker; MAJOR-1 and its re-check finding fixed (2e57620,
      d55b31d). controller 2,199 / executor 456 lines (the limits).
    - Open: residuals R-a / R-b; the new evidence never fired on a recorded session; P-10 CRITICAL (P-10b UNVALIDATED,
      P-10c DENY).
    - Classic marker profiles (user request): separated, no regression (540 / 540 Classic profile-frames identical;
      `poc_out/m3/classic/RESULT.md`).
    - Next: V2 (`C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/V2_LAB_VALIDATION_PLAN.md`, FSoE + HHG II; Monkey Swamp I is an
      exceptional scenario, not a V1 blocker). Needs the user's storage decision and a grant.
    - V2 DONE (2026-12-05; 6 / 6 sessions, grant revoked; code d55b31d; report
      `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/V2_LAB_VALIDATION_REPORT.md`). ACCEPTED by the user as completed WITH
      DOCUMENTED LIMITATIONS, NOT a clean PASS.
      - Safety: PASS. No M3-attributed regression.
      - FSoE B4 / B5 missed: P-7 plus the session-long jump-edge block stranded both sessions on the ground.
      - The M3 recovery decisions were NOT EXERCISED (report section 5).
  - M4 "navigation on the estimate" (OFFLINE engineering milestone; branch `ms/m4-navigation`, tag
    `m4-navigation-estimate-offline` = a5e5c63; NOT integrated, pushed or live-validated; plan / report
    `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/M4_PLAN.md`, `M4_REPORT.md`). ACCEPTED by the user (2026-12-06) with its
    documented limitations.
    - M4.1: a jump or drop edge that missed `jump_tries` times is held back 60 s, doubled per later miss up to 480 s;
      never removed for the session.
    - M4.2: product mode, a verified rope linking the same two platforms within 2 x ROPE_X (only FSoE ladder 2 / rope
      3) is the same transition. Arrival is still verified; no climb-offset sample from it.
    - M4.3: P-11's AT4 decision-level check is NOT demonstrated; P-11 stays OPEN.
    - Open: P-7, P-10 (CRITICAL), P-11, the residuals m6-m8, decoy identity, D-1 / M5, M1c, P-12 live, P-9, R-a / R-b,
      the V2 NOT EXERCISED paths.
    - Next: VM4, a focused FSoE lab validation (`C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/VM4_LAB_VALIDATION_PLAN.md`;
      1 DRY + 2 x 300 s, production profile; storage ready). NOT authorized: it needs the user's grant.
    - VM4 DONE (2026-12-06; batch_20261206-065621; code a5e5c63; grant used 3 / 3 and revoked; report
      `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/VM4_LAB_VALIDATION_REPORT.md`). Attempt 1 stopped at two unverified
      warps; the user checked the client and approved a new grant.
      - Safety: PASS.
      - M4.1 and M4.2: BOTH NOT EXERCISED (no edge missed twice; the ladder-2 leg grabbed ladder 2). Nothing in M4 is
        live-validated.
      - Product: EXP +2,020 / +2,140 (V2 +180 / +100), 30 verified level changes. NOT attributable to M4: the side jump
        9 -> 13 landed at its 2nd try (P-7 variance).
      - B6 missed in S2 (tick p95 248 ms). Video storage 9.69 of 10 GiB.
      - ACCEPTED by the user (2026-12-06) as completed with documented limitations. M4.1 / M4.2 are NOT live-validated.
  - M5 "session progress" (OFFLINE engineering milestone; branch `ms/m5-progress`, tag `m5-progress-offline` = c99f25f,
    production code 9e8865f; NOT integrated, pushed or live-validated; plan / report
    `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/M5_PLAN.md`, `M5_REPORT.md`). ACCEPTED by the user (2026-12-06) as an
    OFFLINE engineering milestone with its documented limitations; the residual A-21 stays open for the V1 assessment.
    - What: product mode with monster goals on only. After `STALL_S` 60 s (PROVISIONAL) without progress, an idle bot
      with no plannable monster goal takes a PROGRESS goal over the unchanged transitions and guards.
      - Progress means a sent attack burst, or standing on a platform not stood on for `NEW_W` 120 s.
      - A fight on the way ends the route.
      - Measure: `session_checks.progress`.
    - Results (OFFLINE):
      - closed-loop ground and rope-loop stalls leave by verified transitions (SIMULATED; base never);
      - replay identity: strict 100 %; product 7 / 194 differ, only at progress-goal ticks;
      - S9 18 / 18 identical to M4;
      - targeted 254 tests, 2 PRE-EXISTING failures;
      - one review: 3 MAJOR + 5 MINOR fixed; the re-check found no blocker.
    - Open:
      - P-2 measured, NOT implemented (OPEN);
      - residual A-21: a refused attack outside the gate path still counts as progress;
      - M4's identity had counted 9 unreadable replays as identical (helper fixed in c1d74cc).
    - V1 readiness inventory (read-only): `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/V1_READINESS_INVENTORY.md`. Do not
      implement any item before the user's prioritization after V3.
    - V3, the integrated M1-M5 lab assessment (user-approved plan, storage decision and grant; code c99f25f;
      report `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/V3_INTEGRATION_VALIDATION_REPORT.md`): EXECUTED and STOPPED after
      block B. Verdict FAIL by the pre-registered K1 rule; the user chose to stop. Block C (Ant Tunnel IV) not run;
      grant revoked.
      - Storage (user): video cap 15 GiB (ebb340f), free-disk floor 15 GiB unchanged.
      - FSoE (2 x 300 s), safety PASS:
        - EXP +2,580 / +3,340 (VM4 +2,020 / +2,140);
        - M4.1 VALIDATED LIVE (a)-(c); M4.2 VALIDATED LIVE (one event).
      - HHG II (2 x 300 s):
        - the DRY ended at HP 81.6 %; the user restored HP by hand; the input started at 100 % with no second DRY
          (user-approved);
        - EXP +7,800 / +8,030 (baseline).
      - K1 violation (HHG II S2): one burst on an in-reach HP bar (the planner's cached-scan path) while the R-B8 picture
        was 1,004 ms old (limit 800). OPEN, the user's decision; not investigated.
      - M1, M1b and M3 VALIDATED LIVE; M2, M5, P-12 and the ORM rungs NOT EXERCISED.
      - B6 tick p95 256-274 ms in all 4 sessions (above the earlier maxima).
      - K1 review (read-only, `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/K1_REVIEW_2026-12-06.md`; V3 verdict FAIL
        unchanged):
        - finding: a criterion / specification mismatch, not a demonstrated safety defect;
        - the burst used a current-frame HP bar in reach, under the planner's cached-list rule, which S6 delegates to;
        - K1 omits that rule, and its S7 test is frame-order based.
        - Recommended, NOT done: align the S6 text, K1, the rehearsal check and the unsafe-burst definition with the
          bar rule, with a capture-time S7 test; then re-score offline. The user decides.
        - User decision (2026-12-06): K1 is recorded as a specification and validation mismatch, not a demonstrated
          product defect; the V3 FAIL verdict is preserved.
        - Minimal offline correction APPROVED and IMPLEMENTED OFFLINE (b0e1c19, tag `k1-alignment-offline`, branch
          `ms/k1-alignment`; not merged or pushed; result: `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/K1_ALIGNMENT_PROPOSAL.md`,
          section 0). Checks, tests and the S6 / S7 docstring only; no runtime change.
          - `session_checks.burst_evidence`, one rule for K1 and the rehearsal:
            - case A: a usable fresh picture, captured after the previous burst;
            - case B: the planner's in-reach HP bar on a cached list, only when every item is logged and consistent.
          - Missing, unreadable, future-dated or contradictory evidence fails.
          - Re-score of 24 sessions: the 4 known bursts are case B, 0 new violations. One review: no blocker or major.
          - ACCEPTED by the user (2026-12-06) as an OFFLINE checkpoint, including the disclosed fixture corrections;
            NOT live-validated. Final run on the closing commit: the 5 targeted modules 184 OK, 14 skipped (archived
            recordings, every integration-rehearsal test among them).
          - Kept open (V1 inventory A-22): case B has no R-B8 picture-age bound (only the 30 s stall stop), and its
            frame age is not logged (the planner guarantees it; a test pins it). Skipped tests: E-12.
          - The V3 verdict stays FAIL.
      - V1 prioritization approved by the user as the next milestone (planning only; no implementation). Proposal
        delivered: `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/V1_PRIORITIZATION_PROPOSAL.md`.
        - Contents: Q1-Q8 answers, V3 findings, P0-P3 for every row, the roadmap D0 / M6 / V4 / M7 / V5 / M8 / M9,
          and the branch plan.
        - Auto Update is a MANDATORY V1 requirement (user, 2026-12-06), recorded as F-14.
      - Revision 2 ACCEPTED by the user (2026-12-06; proposal section 0). Decisions:
        - Q1-Q8 as recommended. P-1 / P-2 are reconsidered if they materially prevent the core acceptance criteria.
          Safety unchanged; Classic strictly offline / read-only; every mandatory V1 requirement kept.
        - Roadmap D0 / M6 / V4 / M7 / V5 / M8 / M9 (V6):
          - M8 includes F-15, the Dashboard and Mini Dashboard (HP / MP, cumulative session EXP, EXP/hour by elapsed
            time, levels gained, current EXP progress, optional Mesos and Mesos/hour), and E-13, profiling.
          - M9 includes F-14, Auto Update: notify, user-confirmed install, signature verification (not hash-only),
            settings / profiles / calibration kept, relaunch, temporary-file cleanup, rollback; accepted on the user's
            home laptop with a real V1.0.0 -> V1.0.1 update. Hosting is chosen at packaging.
        - FA1-FA6 thresholds ACCEPTED as proposed (section 0.3). NEVER lower them retrospectively to obtain a PASS.
        - E-06: the lab procedure is accepted. A batch stops only through its STOP file: never TaskStop, kill or
          close the session that runs a batch.
          - An ISOLATED verification of the real key-release mechanism (C-16) is REQUIRED before prolonged lab
            validation (V4).
          - No safety behaviour change is authorized.
      - D0 APPROVED with conditions (2026-12-06). Inventory: addendum 3 (88 open, 23 resolved).
        - **HARD PREREQUISITE: a VERIFIED off-machine backup before ANY git integration.**
          - Script: `C:/GIT/MAPLE_BOT_CONTEXT/backup/Backup-MapleBot.ps1`. The user runs it from a USB drive; the agent
            verifies the snapshot read-only.
          - Until then: no fast-forward, no cherry-pick, no deletion, no video markers.
        - After the verified backup:
          1. tag `checkpoint-pre-d0` = smart-patrol-v1 (d887e7e);
          2. fast-forward smart-patrol-v1 to ms/k1-alignment (`git merge --ff-only`);
          3. cherry-pick b259984 (test-only, option a), then its targeted tests;
          4. ONE full integration regression; record the existing failures and skips without starting fixes;
          5. video storage: NO deletion without the user's explicit consent.
             - CAUTION: an 'approved' marker (`lab_video --mark`) lets the next batch's prune DELETE those videos
               when room is needed (`tools/lab_video.prune`).
             - So a marker is applied only with that explicit consent, which is still to be asked (D0 report).
        - Preserve every historical branch, tag, recording and piece of evidence.
        - Not authorized: M6, live sessions, runtime changes.
      - **D0 CLOSED (2026-12-06).**
        - Backup: encrypted, in `G:\My Drive\MapleBot_Backup\snapshots\20261206-120940`, the ONLY Drive folder the
          agent may use.
          - Tool: `C:/GIT/MAPLE_BOT_CONTEXT/backup/maplebot_backup.py` (replaces the USB script).
          - CORE mode: 8 parts, 6.89 GiB, 39,809 files including every branch and tag. VERIFY PASS (every file's
            SHA-256).
          - The user confirmed 17 files in Drive. They also accepted the interim key limitation: the key has no
            passphrase and stays on this PC until their `protect-key`.
          - Not yet backed up: lab videos and the lab's guarded control files (the user's full run).
        - Git: tag `checkpoint-pre-d0` = d887e7e; smart-patrol-v1 fast-forwarded to a070ec5; b259984 cherry-picked as
          0f16f85. Targeted tests: `test_command_bridge` + `test_confirmations` 12 OK.
        - Full regression baseline at 0f16f85 (logs `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/poc_out/d0/`):
          - about 1,620 tests, 5 failures, 20 skips, 1 expected failure (the known top-entry case);
          - all 5 failures existed before D0 or depend on load:
            - `test_f1_monster_goals.TestSwitch`;
            - `test_smart_patrol_located.TestRecordedStops`;
            - `test_geometry_layer.TestData` and `test_map_title_wizard`, which expect 8 catalog maps (there are 9);
            - `test_smart_patrol_tool.TestRb8NativeLifecycle` native-failure test: it hits its 3 s limit under full
              load and passes alone.
          - The full-suite process exited (code 127) inside `test_modern_dialogs` after an overlay error 1400. The
            module passes alone (23 OK), so the cause is test order or the unattended desktop. The modules after it
            were run once to complete the baseline.
          - Skips: recordings, profile or catalog not available 13; archived 2026-12-02 videos 4; manual measurement
            1; real OS input 1; live desktop capture 1.
          - Nothing was fixed.
        - Video storage: 41 videos, 11.61 GiB of the 15 GiB cap. No marker and no deletion. The videos are NOT in the
          Drive backup yet.
      - **Parallel work package M6 / R1 / R5 / R4 / C-16 (user-approved 2026-12-06; OFFLINE; all from cd42d75; none
        integrated or pushed; no live session).** Summary: `C:/GIT/MAPLE_BOT_CONTEXT/HANDOFF.md` (top). No file is
        changed by more than one branch. The D0 test debt stays as recorded (user: not investigated).
        - M6 (`ms/m6-occlusion`, tag `m6-occlusion-offline` = e447bd2; `poc_readiness/M6_OCCLUSION_REPORT.md`):
          - P-10c: with `located_walk` on, a LOCATED tick before the first platform gets walk rungs A / B only (never
            'down' or another vertical key; it never confirms a platform);
          - N-1 closed with no change (release-on-hidden kept);
          - QA A1-A8 PASS, review Ready; known limitations m2 / m3.
          - Live NOT validated; the MS1 block (report section 4) needs a grant naming `--located-walk`.
          - P-10 stays CRITICAL.
        - R1 (`ms/r1-release-foundation`, tag `r1-release-foundation-offline` = 6c571df): per-user data root in
          release, migration, frozen-build resources. R1 owns the shared start-up / configuration files.
        - R5 (`ms/r5-stats-reader`, tag `r5-stats-reader-offline` = 5d97e57): status-bar EXP / level reader and
          session tracker.
          - Unknown on unreadable frames is acceptable (user).
          - An unaccountable stretch is excluded and the figures recover, labelled and never exact.
          - Residuals documented; D1-D3 open.
        - R4 (`ms/r4-update-core`, tag `r4-update-core-offline` = 324a270): signed-manifest update core. No trusted
          key yet; integration with R1 / R3 deferred.
        - C-16 (`ms/c16-key-release`, tag `c16-key-release-offline` = c300330): isolated real key-up test (PageDown,
          own window, unmodified guard). SAFE AND READY FOR THE OPERATOR RUN. The real run is the operator's, from
          their own console with the game closed; agents cannot enable real OS input.
        - Next (user): integration; the C-16 run before the M6 MS1 grant; R5 D1-D3, R4 hosting / key custody, R1
          decisions.
        - **INTEGRATED (user-approved, 2026-12-06), not pushed:** 7caba2b M6, 396ba5c R1, 5e51335 R4 core and
          fc5ae51 C-16. Targeted tests at fc5ae51: M6 set 218 (1 known D0 failure, 4 skipped); R1 / R4 / C-16 set
          227 OK (5 skipped). Classic B-09 offline re-check PASS. Evidence: `poc_out/integration_wp1/`.
      - **Next offline round (user-approved plan, 2026-12-06; none integrated; no live session, no input, no grant).**
        Summary: `C:/GIT/MAPLE_BOT_CONTEXT/HANDOFF.md` (top).
        - SUPERSEDED (user, 2026-12-07: customer builds never write screen images; `msbot/consent.py` removed on
          `ms/v1-no-customer-recording`). History only, nothing below is open: R2 consent foundation
          (`ms/r2-consent-foundation`, tag `r2-consent-foundation-offline` = 30c0be4;
          `poc_readiness/R2_CONSENT_FOUNDATION.md`):
          - `msbot/consent.py` is UI-framework-independent and is the only path that passes `release.USER_CONSENT`.
            No UI binds it yet, so a release build still cannot record.
          - Review READY.
          - MANDATORY before the M8 binding: withdrawing consent must stop a running R-B8 recording.
        - R3 release build foundation (`ms/r3-installer-build`, tag `r3-release-build-offline` = 2ce5633;
          `poc_readiness/R3_RELEASE_BUILD.md`, section 00):
          - the install layout contract (173d886), the bundle manifest, licence notices, the PyInstaller spec, the
            Inno Setup script, the launcher;
          - review READY;
          - no real build, because PyInstaller and Inno Setup are not installed (installing them needs the user's
            approval).
          - This is NOT release acceptance.
          - The user decides, before any distributable build, whether a frozen build may honour `MSBOT_LAB` (MAJOR-1:
            it is the only input switch).
        - R4 apply / rollback (`ms/r4-apply-rollback`, on 173d886, tag `r4-apply-rollback-offline` = b414dd2;
          `poc_readiness/R4_UPDATE_CORE.md`, top):
          - review READY after lead fixes;
          - not wired into the launcher or the application;
          - M2, m3, m4 and m6 are M9 wiring prerequisites.
        - R5 (`ms/r5-stats-reader`, 65ce3b3): NOT integrated, STOPPED at the stop rule
          (`poc_readiness/R5_STATS_READER.md`, section 0.00).
          - Two rare MATERIAL cases remain where a misread level shows an invented certain figure.
          - Proposed one-rule fix: a read level change must agree with the EXP. It awaits the user.
        - F-08 (user): the final UI is React. QFluentWidgets is needed only by the `msbot.modern_app` host. The licence
          decision is deferred to M8; dependency licence compliance stays mandatory before V1.
        - V4 + V5 consolidation (user-approved): REGISTERED before any test in `poc_readiness/V4_V5_PREREGISTRATION.md`.
          - FA1-FA6 are copied verbatim; the helper `e2e/long_session.py` was checked independently; the hashes are in
            Appendix B.
          - MATERIAL BLOCKER: the session tool, the batch and the grant tool cap a session at 300 s and a batch or
            grant at 60 min. Sessions of 30 minutes or more need the user's decision to raise these caps through a
            reviewed commit, with the guards unchanged.
  - P-11 (HIGH priority, separate from P-10): rope-alignment oscillation (Ant Tunnel IV rope 0, two screen hits; the O3 rope 5 class). V1 vine 10 (coarse vs screen, no end bound) is the second live case. Addressed OFFLINE by M1b (tags `m1b-rope-alignment-offline`, `m1b-completion-offline`). V1b: no oscillation fall at vine 10, but 0 verified traversals, so P-11 stays OPEN as a functional issue.

## Phone notifications (user, 2026-12-01; agent lab workflow)

Send only, through the user's EXISTING ntfy channel (`msbot/notify.py`; the topic is read from the bot's config and never printed, logged, committed or put on a command line). No remote commands: nothing subscribes to the channel or acts on replies.
- When (every session and agent, user 2026-12-01):
  1. BEFORE requesting the user's approval: notify first, then run the command that raises the permission prompt (a lab grant or its renewal, `lab_video --mark`, a merge).
  2. When the user's intervention is required.
  3. When a milestone is completed and its report is ready.
  4. When a blocker or safety stop requires attention.
- A test message (`test` kind) only when the user asks for one.
- How: `python -m tools.lab_notify approval|milestone|blocker "<short text>"`. Agent-started lab batches pass `--notify`, so `tools/lab_batch.py` sends a path-free blocker message by itself on an abnormal end (safety / unexpected stop, refused gate, killed or failed session, key release failure, authorization ended). The agent's or operator's STOP file and normal ends send nothing.
- No spam: one message per event. The same text is not repeated within 30 min, and at most 12 messages per hour are sent (raised from 6 by the user, 2026-12-01; the rest are logged as suppressed). No progress or routine messages. Log: `data_lab/lab_notify.log`.
- Messages: short plain text, no personal data, paths or channel name.

## Validation workflow (user preference D59, 2026-11-30; Claude and Codex)

Development cycle (user, 2026-11-30, after O2/O3):
1. Practical supervised validation.
2. Identify the actual functional blockers.
3. Analyse the recorded evidence.
4. Implement a focused fix.
5. Run targeted offline regression.
6. Validate practically again, subject to explicit authorization.

Avoid lengthy speculative investigations and simulation campaigns when direct observation can answer the question.

Product expectations:
- Functional progress over perfection; occasional misses are acceptable.
- Disturbances should be recoverable rather than ending the session.
- A slower climb is fine if it completes reliably.
- Do not fix minor inaccuracies unless they block function.
- Predefined start positions are acceptable for milestone validation only. The final navigation must generalize across start positions and maps without manual routes.

When the user is at the computer, prioritize short, supervised, read-only gameplay observations in the authorized private Cosmic lab.
- Plan 1-3 minute cycles: one short, simple instruction at a time.
- Use `.venv-ui\Scripts\python.exe -m tools.observe_movement <map_id> [seconds]`. It records only and has no input executor.
- Analyse the real recording before the next cycle.
- Prefer actual observations over unverified simulator assumptions. Label every claim as measured or assumed.
- Avoid 10-30 minute simulation cycles when a short observation can answer the question.
- Use offline analysis, recorded replays and regression tests when the user is away, or when they are the right tool (safety checks, regression, root-cause analysis of a recorded failure).
- Keep automated game inputs disabled unless the user separately authorizes an input-enabled session.
- Keep solutions generic across maps, ropes and ladders: no map-specific offsets or workarounds.
- Preserve existing functionality and every safety mechanism.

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

Update AGENTS.md when scope or the resume pointer changes. Update HANDOFF, SESSION_RESUME, SESSION_LOCK, ROADMAP, RECOVERY_WIP and affected Stage 2 or assessment reports after each meaningful milestone. Keep the latest status first and preserve historical evidence. Follow the shared documentation workflow for PROJECT_STATE and CHANGELOG. The shared context is outside the application Git repository. Record the objective, last completed milestone, current work and changed files, commit hashes, exact test results and skips, artifact paths, blockers, rejected approaches and the next action. Finish with a readiness verdict for the specific validation proposed and release or pause the advisory lock.

Resume the top-entrance observation from `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/STAGE2_TOP_ENTRY_OBSERVATION.md`. Check its status and evidence directory before sampling again. Runs 1 (top_entry_20261129_222229_131227) and 2 (top_entry_20261129_231440_133349) are analysed (top_entry_analysis.json in each folder): 2 of 6 eligible samples on the rope, NOT READY - the coarse centre inherits the registration x ambiguity; tests/test_smart_patrol_top_entry.py keeps run 2 as an expected failure. The top-entry detector was corrected offline in 807435f (rope_screen.top_entry_hit; re-score with C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/top_entry_rescore.py): 5 correct / 0 false positive / 1 missed on the saved stills. Stage 2 validation under ordinary disturbances was evaluated in the mock (C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/stage2_disturbance_eval.py, 8 maps x 3 seeds); 6d36354 holds the climb key at the leg's own rope end (marker quantization) instead of pausing into a climb timeout: timeouts 23 -> 0, 0 wrong acceptances. Open: attempt-limit stops depend on the unmeasured physical grab tolerance; height calibration mislocalises on 100040000 (safely latched). Diagnostic milestone 2026-11-30 (C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/STAGE2_BOTTLENECK_DIAGNOSTIC.md): the dominant real bottleneck is map registration (x confidently wrong by 1.7 px on Ant Tunnel I, never confirmed on The Forest South of Ellinia, 1-2 fps on large offsets); decision = keep the architecture, simplify registration. Next: an offline registration accuracy benchmark on existing climb anchors. Registration assessment 2026-11-30 (C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/REGISTRATION_ASSESSMENT.md): no dataset/version content mismatch on 3 Cosmic maps; x bias = edge-correlation ambiguity (~1 px) + constant marker/art convention (~1 px); DY range clips The Forest South of Ellinia; full re-registration 0.6-0.7 s per scroll step. RegistrationOffset corrected in 239a696 (art-based x, size-derived range, local scroll tracking; tests/test_registration_recorded.py); FROZEN after live read-only checks (Ant Tunnel I x error 1.7 -> 0.7 px, scrolling 1.75 -> 4.97 fps; The Forest South of Ellinia confirmed 0 % -> 78 %, 1.2 -> 3.7 fps); do not tune it further unless a measured downstream failure points at it. Real-replay check: 19/19 platform transitions explained by verified rope links or drops. Live DRY session (no key sent) found and fixed a movement-only HP-bar bug (d3d4edb); DRY mode cannot validate travel and climb execution (closed loop), so that needs an input-enabled supervised session under separate authorization. First input-enabled run (Ant Tunnel I, 2026-11-30, user-authorized): rope alignment failed because the residual +1.4 px registration x bias makes the coarse and screen alignment paths fight (reproduced: poc_readiness/alignment_bias_repro.py); widening the screen gate was rejected (wrong-rope risk). Offline analysis (C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/ALIGNMENT_ARCHITECTURE_NOTE.md): the coarse/screen hard switch is architecturally fragile (the gate equals the marker quantization step), so registration alone cannot fix it; the recommended next step is a screen-anchored coarse correction in the controller (no climb needed, registration stays frozen), pending user authorization. Approach B INTEGRATED in c47b99e (DECISIONS D60): controller.rope_identity + _learn_anchor; the coarse dx and the detector window are corrected by the identity-checked screen bias (tests/test_smart_patrol_anchor.py, incl. a replay of the real failed session). Mock with the live bias: climbs +1 px 20 -> 33, oscillation -> 0, 0 wrong. Open: the real grab tolerance is unmeasured (the mock now fails at the grab itself; do not tune the mock); next = one short supervised input run at Ant Tunnel I rope 5, which needs the user's authorization. Classical CV / metadata assessment 2026-11-30 (C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/CLASSICAL_CV_ASSESSMENT.md, pending user review): the stack has no ML; MapleTracker reference assets (read-only, C:/Users/Nir/AppData/Local/MapleTracker) use manual per-map routes and art-bound templates; the direction is unchanged. Measured ladder gaps of the rope detector (rail instead of centre; top entry missed) are deferred until a ladder leg is attempted. MONSTER_INDEX_TEST/Maps already holds geometry for 337 maps (the catalog's 8 are an identical subset). Do not depend on third-party install files. Read-only operator observation tool: tools/observe_movement.py <map_id> [seconds]. Further sampling or input-enabled sessions need new user direction. Once the operator is positioned, use `.venv-ui\Scripts\python.exe -m tools.observe_top_entry`. The bounded probe samples only the foreground private client, creates a new evidence directory per invocation, and has no input executor.
