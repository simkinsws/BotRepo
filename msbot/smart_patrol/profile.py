"""The ONE production profile of Smart Patrol (M1, C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/
ARCHITECTURE_DECISION_2026-12-04.md section 8 step 2): the configuration the session tool
(tools/smart_patrol_session.py) runs, built in one place, so that the closed-loop integration tests run exactly what the
lab runs (tests/test_smart_patrol_startup_ready.py). No new value: the session tool's former inline construction."""
from .controller import SmartPatrolConfig
from .executor import ExecConfig, SessionLimits


def product(*, combat, validate=False, jump_grab=False, stand_jump_grab=False, located_walk=False, seconds=None):
    """(SmartPatrolConfig, ExecConfig, SessionLimits) of one session. combat: the session's EFFECTIVE combat (after the
    session tool's own fail-closed checks); validate / jump_grab / stand_jump_grab / located_walk: its switches; seconds:
    the session length (None: SessionLimits' default). J2 (stand_jump_grab) needs the jump-grab legs, so it switches
    them on (as the session tool always did)."""
    cfg = SmartPatrolConfig(enabled=True, movement_only=not combat, jump_grab=jump_grab or stand_jump_grab,
                            stand_jump_grab=stand_jump_grab, validate_transitions=validate, located_walk=located_walk)
    lim = SessionLimits() if seconds is None else SessionLimits(max_seconds=seconds)
    return cfg, ExecConfig(allow_attack=combat), lim
