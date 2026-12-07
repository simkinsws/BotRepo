"""Bridge commands "account.*" and the "account" channel of the React account screens (V1, 2026-12-07).

handlers(ctx) -> {"account.<name>": fn}, fn(args: dict) -> detail str, for CommandBridge.extend("account", ...). The
handlers are bound methods of one AccountCommands (handler.__self__): the shell reads .service / .entitled() and adds
.listeners from it. ctx: .push(channel, payload) (msbot/ui/shell/host.py ExtensionContext).

Every handler checks its arguments strictly and raises Rejected for anything else (nothing is done then). A network
action replies at once ("signing in") and runs in a background thread; its result arrives on the "account" channel
(and success notices as "notify" toasts). One action at a time ("busy"); logout is immediate and drops the result of
an action still running.

Never in a reply, a push, a log line or an exception: the password (only the background call receives it). Replies and
log lines carry no email either.

Channel "account" (the full state on every change, and on account.state):
    {state: "signed_out" | "checking" | "offline" | "verify_email" | "no_trial" | "trial" | "expired" | "admin",
     email, verified, role: "admin" | null, trial: {remaining_s, expires_at} | null, offline,
     busy, action, error: {code, message} | null, resend_in_s, reset_in_s,
     entitled, reason}
  entitled / reason: may a NEW session start now (entitlement.py). remaining_s / expires_at: by the SERVER's time.
  state "checking" / "offline": no successful check yet in this login (running / failed). Afterwards the state is
  what the last successful check said, and the flag `offline` says the latest check failed (retried every minute).

Commands: state, sync, login {email, password}, register {email, password}, resend_verification,
check_verified, forgot_password {email}, start_trial, logout."""
import logging
import re
import threading

from ..ui.command_bridge import Rejected
from .firebase import AccountError
from .service import Superseded, message
from .transport import NetworkError

log = logging.getLogger("msbot.account.commands")

CHANNEL = "account"
TICK_MS = 1000
COMMANDS = ("state", "sync", "login", "register", "resend_verification", "check_verified", "forgot_password",
            "start_trial", "logout")
EMAIL_MAX = 254
PASSWORD_MAX = 128
PASSWORD_MIN_NEW = 8
_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s.]+$")
_DROPPED = object()


def _keys(a, required=()):
    if not isinstance(a, dict) or set(a) != set(required):
        raise Rejected("expected " + (", ".join(required) if required else "no arguments"))


def _email(v):
    v = v.strip() if isinstance(v, str) else None
    if not v or len(v) > EMAIL_MAX or not _EMAIL.match(v) or any(not c.isprintable() for c in v):
        raise Rejected(f"email: a valid address of at most {EMAIL_MAX} characters")
    return v


def _password(v, new):
    lo = PASSWORD_MIN_NEW if new else 1
    if not isinstance(v, str) or not lo <= len(v) <= PASSWORD_MAX or "\x00" in v or (new and not v.strip()):
        raise Rejected(f"password: {lo} to {PASSWORD_MAX} characters")    # never the value
    return v


def _thread(fn):
    threading.Thread(target=fn, daemon=True, name="account").start()


def _qt_post():
    """post(fn): runs fn on the Qt main thread, from any thread (a queued signal). Create it ON the main thread."""
    from PySide6.QtCore import QObject, Qt, Signal, Slot

    class _Poster(QObject):
        call = Signal(object)

        def __init__(self):
            super().__init__()
            self.call.connect(self._run, Qt.ConnectionType.QueuedConnection)

        @Slot(object)
        def _run(self, fn):
            fn()

        def __call__(self, fn):
            self.call.emit(fn)

    return _Poster()


def _qt_ticker(callback):
    from PySide6.QtCore import QTimer
    t = QTimer()
    t.timeout.connect(callback)
    return t


class AccountCommands:
    def __init__(self, ctx, service, spawn=None, post=None, ticker=None):
        """spawn(fn): run fn in the background (default: a daemon thread). post(fn): run fn on the UI thread (default:
        a queued Qt signal, so create this on the UI thread). ticker(callback): start(ms) / stop() (default: a QTimer;
        every TICK_MS: the countdown push and the periodic server check)."""
        self.ctx, self.service = ctx, service
        self.spawn = spawn or _thread
        self.post = post or _qt_post()
        self.busy = None                         # the running action's name
        self.error = None                        # {code, message} of the last action that failed
        self.listeners = []                      # fn(payload) after every change (UI thread)
        self._op = 0
        self._sent = self._prev_state = None
        self.service.restore()                   # a stored login: checked on the first tick
        self.ticker = (ticker or _qt_ticker)(self.tick)
        self.ticker.start(TICK_MS)

    # ------------------------------------------------------------ for the shell
    def entitled(self, running=False):
        return self.service.entitled(running)

    def farm_start_blocked(self):
        """Why a NEW farm start is refused (msbot.ui.shell.host.farm_block_reason), or None. A new start needs a fresh
        server check (running=False: no grace)."""
        ok, why = self.service.entitled(running=False)
        return None if ok else f"account: {why}"

    def payload(self):
        return dict(self.service.snapshot(), busy=self.busy is not None, action=self.busy, error=self.error)

    def push(self, force=False):
        p = self.payload()
        if not force and p == self._sent:
            return
        self._sent = p
        try:
            self.ctx.push(CHANNEL, p)
        except Exception:
            log.exception("account state could not be sent to the page")
        if self._prev_state == "trial" and p["state"] == "expired":
            self._notify("warning", "Free trial ended", "Your 60-minute free trial has ended.")
        self._prev_state = p["state"]
        for fn in list(self.listeners):
            try:
                fn(p)
            except Exception:
                log.exception("account listener failed")

    def tick(self):
        if self.busy is None and self.service.sync_due():
            try:
                self._begin("sync", lambda g: self.service.sync(gen=g))
            except Rejected:
                pass
        self.push()

    # ------------------------------------------------------------ plumbing
    def _notify(self, level, title, text):
        try:
            self.ctx.push("notify", {"level": level, "title": title, "text": text})
        except Exception:
            log.exception("account notice could not be sent to the page")

    def _begin(self, name, fn, done=None):
        if self.busy is not None:
            raise Rejected("busy - wait for the current account action")
        self._op += 1
        op, gen = self._op, self.service.generation       # bound to THIS login: a logout in between drops it
        self.busy, self.error = name, None

        def work():
            result, err = None, None
            try:
                result = fn(gen)
            except Superseded:
                err = _DROPPED
            except AccountError as e:
                err = e.code
            except NetworkError:
                err = "NETWORK"
            except Exception as e:               # never into the bot; never the exception text (it is not ours)
                log.warning("account: %s failed (%s)", name, type(e).__name__)
                err = "INTERNAL"
            try:
                self.post(lambda: self._finish(op, name, result, err, done))
            except Exception:
                log.exception("account: %s result could not be delivered", name)

        self.push()
        try:
            self.spawn(work)
        except Exception:
            if self._op == op:
                self.busy = None
                self.push()
            raise Rejected("could not start - try again")

    def _finish(self, op, name, result, err, done):
        if op != self._op:                       # logout, or a newer action: this result is not shown
            return
        self.busy = None
        if err is _DROPPED:
            pass
        elif err is not None:
            self.error = {"code": err, "message": message(err)}
            log.info("account: %s not done (%s)", name, err)
        else:
            log.info("account: %s done", name)
            if done is not None:
                try:
                    done(result)
                except Exception:
                    log.exception("account: %s follow-up failed", name)
        self.push()

    def _state(self):
        return self.service.snapshot()

    # ------------------------------------------------------------ commands
    def cmd_state(self, a):
        _keys(a)
        self.push(force=True)
        return "account state sent"

    def cmd_sync(self, a):
        _keys(a)
        if not self.service.signed_in:
            raise Rejected("not signed in")
        self._begin("sync", lambda g: self.service.sync(gen=g))
        return "checking the account"

    def cmd_login(self, a):
        _keys(a, ("email", "password"))
        email, password = _email(a["email"]), _password(a["password"], new=False)
        if self.service.signed_in:
            raise Rejected("already signed in - sign out first")
        svc = self.service
        self._begin("login", lambda g: svc.sign_in(email, password, gen=g))
        return "signing in"

    def cmd_register(self, a):
        _keys(a, ("email", "password"))
        email, password = _email(a["email"]), _password(a["password"], new=True)
        if self.service.signed_in:
            raise Rejected("already signed in - sign out first")
        svc = self.service
        self._begin("register", lambda g: svc.register(email, password, gen=g),
                    done=lambda _r: self._notify("success", "Account created",
                                                 "Check your inbox (and the spam folder) for the verification email."))
        return "creating the account"

    def cmd_resend_verification(self, a):
        _keys(a)
        s = self._state()
        if s["state"] != "verify_email":
            raise Rejected("there is no email address to verify")
        if s["resend_in_s"] > 0:
            raise Rejected(f"wait {s['resend_in_s']} s before sending another email")
        self._begin("resend_verification", lambda g: self.service.resend_verification(gen=g),
                    done=lambda _r: self._notify("success", "Verification email sent",
                                                 "Check your inbox (and the spam folder)."))
        return "sending the verification email"

    def cmd_check_verified(self, a):
        _keys(a)
        if not self.service.signed_in:
            raise Rejected("not signed in")

        def done(verified):
            if not verified:
                self.error = {"code": "NOT_VERIFIED", "message": message("NOT_VERIFIED")}
        self._begin("check_verified", lambda g: self.service.check_verified(gen=g), done=done)
        return "checking the verification"

    def cmd_forgot_password(self, a):
        _keys(a, ("email",))
        email = _email(a["email"])
        s = self._state()
        if s["state"] != "signed_out":
            raise Rejected("sign out first")
        if s["reset_in_s"] > 0:
            raise Rejected(f"wait {s['reset_in_s']} s before sending another email")
        svc = self.service
        self._begin("forgot_password", lambda g: svc.reset_password(email, gen=g),
                    done=lambda _r: self._notify("success", "Password reset",
                                                 "If an account exists for this email address, a reset link is on "
                                                 "its way. Check the inbox and the spam folder."))
        return "sending the password reset email"

    def cmd_start_trial(self, a):
        _keys(a)
        if self._state()["state"] != "no_trial":
            raise Rejected("the free trial cannot be started now")
        self._begin("start_trial", lambda g: self.service.start_trial(gen=g),
                    done=lambda _r: self._notify("success", "Free trial started",
                                                 "Your 60-minute free trial has started."))
        return "starting the free trial"

    def cmd_logout(self, a):
        _keys(a)
        if not self.service.signed_in:
            raise Rejected("not signed in")
        self.service.sign_out()
        self._op += 1                            # a running action's result is dropped
        self.busy, self.error = None, None
        self.push()
        return "signed out"


def default_service(env=None, frozen=None):
    """The production service (the local emulators in development when config.EMULATOR_ENV is set)."""
    from .. import release
    from . import config
    from .firebase import FirebaseAccount
    from .service import AccountService
    from .store import TokenStore
    from .transport import HttpTransport
    ep = config.endpoints(env, frozen)
    folder = release.data_root(env, frozen) / ("account-emulator" if ep.emulator else "account")
    return AccountService(FirebaseAccount(ep, HttpTransport(ep.origins)), TokenStore(folder))


def handlers(ctx, service=None, spawn=None, post=None, ticker=None):
    """The account.* commands for CommandBridge.extend. Call ON the UI thread (the default post / ticker are Qt)."""
    cmds = AccountCommands(ctx, service if service is not None else default_service(), spawn, post, ticker)
    return {f"account.{n}": getattr(cmds, f"cmd_{n}") for n in COMMANDS}
