"""A tiny extension module for tests/react_shell_probe.py (the React shell's extension loading): "fixt.*" commands in
any phase, ctx.later in both forms, and a generic farm_start_blocked() check; and the fake account service every test
that builds a real React shell installs (install_fake_account). No game, no input, no network."""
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


class FakeAccountService:
    """The service msbot.account.commands.AccountCommands drives, for a test that builds a real React shell: no
    network, no stored login, no token file. Install it with install_fake_account() BEFORE the shell is created, so a
    developer login stored in the checkout never makes a test contact the account server."""

    def __init__(self):
        self.state, self.generation = "signed_out", 0
        self.new = self.running = (False, "signed out")

    @property
    def signed_in(self):
        return self.state != "signed_out"

    def restore(self):
        return False

    def sync_due(self):
        return False

    def entitled(self, running=False):
        return self.running if running else self.new

    def snapshot(self):
        return {"state": self.state, "entitled": self.new[0], "reason": self.new[1], "resend_in_s": 0,
                "reset_in_s": 0}

    def set(self, state, new, running=None):
        self.state, self.new, self.running = state, new, new if running is None else running

    def sign_out(self):
        self.set("signed_out", (False, "signed out"))


def install_fake_account():
    """Replace msbot.account.commands.default_service (the production service) with a FakeAccountService."""
    from msbot.account import commands
    svc = FakeAccountService()
    commands.default_service = lambda *a, **k: svc
    return svc
