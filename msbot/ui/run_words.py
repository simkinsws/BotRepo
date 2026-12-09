"""The run's state words and the one stale rule, shared by Overlay V2 (msbot/ui/overlay_hud.py) and the Dashboard's
status model (msbot/ui/shell/status_view.py). Pure: no Qt, no widgets, no engine import.

Moved here unchanged from overlay_hud.py (Dashboard display honesty, T-1, 2026-12-09) so that both displays use ONE
table and ONE stale limit. Copying them would let the two drift, and importing overlay_hud would pull PySide6 into the
pure status model. overlay_hud imports every name below, so its behaviour is unchanged
(tests/test_run_words_identity.py)."""

STALE_S = 0.80            # the decision's own rule (SmartPatrolConfig.max_monster_age_s): exact, no hysteresis

# the run's states -> the HUD's words (D5) and icons. JUMP is a leg of travel; LATCHED is a functional stop.
STATE_WORD = {"ATTACK": "ATTACKING", "APPROACH": "CHASING", "WAIT": "WAITING", "SEARCH": "SEARCHING",
              "TRAVEL": "TRAVELING", "JUMP": "TRAVELING", "CLIMB": "CLIMBING", "RECOVER": "RECOVERING",
              "LOCATED": "HIDDEN", "PAUSED": "PAUSED", "LATCHED": "STOPPED", "STOPPED": "STOPPED",
              "-": "STARTING"}            # '-': the run's own state before its first decision
STATE_ICON = {"ATTACK": "swords", "APPROACH": "crosshair", "WAIT": "circle-dashed", "SEARCH": "scan-search",
              "TRAVEL": "footprints", "JUMP": "footprints", "CLIMB": "arrow-up-down", "RECOVER": "rotate-ccw",
              "LOCATED": "ghost", "PAUSED": "pause", "LATCHED": "octagon-x", "STOPPED": "octagon-x", "-": "play"}
OTHER_STATE = "ACTIVE"                    # a state this table does not know: shown neutrally, never as another state


def state_word(state):
    return STATE_WORD.get(state, OTHER_STATE)
