"""A tiny extension module for tests/react_shell_probe.py (the React shell's extension loading): "fixt.*" commands in
any phase, ctx.later in both forms, and a generic farm_start_blocked() check. No game, no input."""
ANY_PHASE = True


class Fixture:
    def __init__(self, ctx):
        self.ctx, self.block, self.n = ctx, None, 0

    def farm_start_blocked(self):
        return self.block

    def ping(self, a):
        return "pong" if self.ctx.controller is None else "pong (map open)"

    def set_block(self, a):
        self.block = "close the fixture screen first" if a.get("on") is True else None
        return "blocked" if self.block else "free"

    def later(self, a):
        self.ctx.later(lambda: self._push("now"))
        self.ctx.later(50, lambda: self._push("later"))
        self.ctx.later(lambda: 1 / 0)                       # logged by the shell, never raised into Qt
        return "scheduled"

    def _push(self, what):
        self.n += 1
        self.ctx.push("fixt", {"what": what, "n": self.n})


def handlers(ctx):
    f = Fixture(ctx)
    return {"fixt.ping": f.ping, "fixt.block": f.set_block, "fixt.later": f.later}
