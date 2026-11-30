"""Action interface for Smart Patrol - MOCK ONLY in stage 0 (no keyboard, no msbot.farm.input).

ActionSink.apply(intent) receives every Intent. MockActionSink records what WOULD be sent and enforces the executor
rules the real farm loop already guarantees, so tests can check them: PAUSED / LATCHED / WAIT -> release (nothing
held); latched -> nothing more is ever accepted until reset()."""


class ActionSink:
    def apply(self, intent):                     # pragma: no cover - interface
        raise NotImplementedError


class MockActionSink(ActionSink):
    def __init__(self):
        self.log = []; self.held = None; self.latched = False

    def apply(self, intent):
        if self.latched:
            self.log.append(("ignored", intent.state)); return None
        if intent.state in ("PAUSED", "LATCHED") or intent.action is None:
            if self.held:
                self.log.append(("release", self.held))
            self.held = None
            if intent.state == "LATCHED":
                self.latched = True
            return None
        known = {"left", "right", "up", "down", "jump_up", "jump"}
        self.held = intent.action if set(intent.action.split("+")) <= known else None      # compound actions (D65)
        self.log.append(("send", intent.action))
        return intent.action

    def reset(self):
        self.latched = False; self.held = None
