---
name: milestone-cycle
description: The Smart Patrol development cycle with sp-developer, sp-qa and sp-reviewer subagents - one user-approved milestone, at most two unsuccessful cycles, reversible checkpoints and evidence, no integration into the working branch without the user's approval. Use when the user approves a milestone proposal for implementation.
---
# Milestone cycle (lead procedure)

Binding: AGENTS.md (D62, D66, D68, D69, D70, D72). The project guard (`.claude/hooks/guard.py`) blocks, for the
lead and every subagent: single live sessions / observations, game clients, piped confirmations, push and history
destruction, evidence deletion, the user's untracked files, the guard / settings / grant, Classic / MapleTracker
paths, desktop control and typing into the user's terminal; merges, lab batches and grants are the lead's only.
In code: game input only from the operator's interactive terminal or as a lab batch session; an agent-started batch
(DRY or input) only under the user's lab grant, which the lead writes only through the canonical command that
settings.json makes the harness ASK the user about. A guardrail, not a security boundary: the physical gates stay.

0. **Input**: a proposal the user approved: scope, acceptance criteria, stop criteria. Nothing else is in scope.
1. **Branch**: `git worktree add -b ms/<milestone> <scratch>/<milestone> smart-patrol-v1` (+ copy `data_lab` /
   `data_maps` for the recorded tests). Never commit to `smart-patrol-v1` in this procedure.
2. **Develop**: Agent `sp-developer` with the proposal, the worktree path and the files to read.
3. **Verify independently, in parallel**:
   - Agent `sp-qa`: the acceptance criteria + the commit hash (not the developer's report); checks by D69 risk.
   - Agent `sp-reviewer`: the commit range + the acceptance criteria (not the developer's report).
4. **Decide** (the lead reads the evidence files; a report is not proof):
   - both pass -> tag the branch commit `<milestone>-offline`, update the context docs (HANDOFF, SESSION_RESUME,
     PROJECT_STATE, CHANGELOG, SESSION_LOCK), send the user ONE report + the GIF, ask to integrate;
   - a blocking finding or a failed criterion -> that cycle was unsuccessful: back to step 2 with only those
     findings.
5. **Stop rule**: at most TWO unsuccessful cycles. Then stop, keep the branch, report what failed and why, and
   reassess with the user. No third patch, no threshold changes, no scope growth.
6. **Integration**: only after the user approves - the user's decision, never automatic.

Practical validation (live game) is never part of this cycle: it needs the user's separate authorization per
session or batch (`tools/smart_patrol_session.py` / `tools/lab_batch.py`, started by the operator).
Evidence: `C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/poc_out/<milestone>/`; GIFs always labelled REAL or SIMULATED.
