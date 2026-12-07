"""The account phase of the React shell (V1, 2026-12-07). Plain Python (no Qt), so it is tested without a window.

The React shell requires the account in every configuration, development included. The lab tools (session tool,
lab batch) do not use the shell and are unaffected. `account` is the AccountCommands object of msbot.account.commands
(the handlers' __self__): .entitled(running) -> (allowed, reason) and .listeners (fn(payload) on the UI thread after
every change of the "account" channel).

- The gate starts CLOSED (the shell's phase "account"). It opens only when entitled(running=False) allows a NEW
  session; the shell then shows the chooser, or the open map.
- The account state becoming "signed_out" closes it again: stop(reason) is requested (the shell's normal stop, keys
  released; never the emergency stop) and the shell returns to "account".
- tick(farming) while a farm runs: when entitled(running=True) refuses, stop(reason) ONCE (latched until the farm is
  seen stopped). The open map stays shown; a new start needs the gate open and entitled(running=False).
- farm_blocked(): why a farm start is refused now, or None. FAIL CLOSED: without the account extension the gate never
  opens and every start is refused ("account check unavailable"); an account check that raises refuses."""
import logging

log = logging.getLogger("msbot.ui.shell")

UNAVAILABLE = "account check unavailable"


class AccountGate:
    def __init__(self, account, on_change, stop):
        """on_change(): the gate opened or closed (the shell sets its phase). stop(reason): the shell's normal stop."""
        self.account, self.on_change, self.stop = account, on_change, stop
        self.open = False
        self.state = None                        # the account channel's last state ("signed_out", "trial", ...)
        self.stopped = None                      # the reason of the account stop of the current run (latch)
        if account is None:
            log.error("React shell: %s - the account extension did not register; farming stays refused", UNAVAILABLE)
        else:
            account.listeners.append(self.on_account)

    def close(self):
        """The shell closes: no more account events reach it."""
        if self.account is not None:
            try:
                self.account.listeners.remove(self.on_account)
            except ValueError:
                pass

    def entitled(self, running=False):
        """(allowed, reason) from the account; fails closed."""
        if self.account is None:
            return False, UNAVAILABLE
        try:
            ok, why = self.account.entitled(running=running)
        except Exception:
            log.exception("React shell: account check failed")
            return False, "account state unknown"
        return ok is True, str(why or ("allowed" if ok is True else "not allowed"))

    def note(self):
        """What the account phase shows when the account extension is missing (else None)."""
        return UNAVAILABLE if self.account is None else None

    def farm_blocked(self):
        if self.account is None:
            return UNAVAILABLE
        if not self.open:
            return "sign in first"
        ok, why = self.entitled(running=False)
        return None if ok else why

    def on_account(self, payload):
        """The account's listener: every change of the account channel."""
        state = payload.get("state") if isinstance(payload, dict) else None
        prev, self.state = self.state, state
        if state == "signed_out" and prev != "signed_out":
            self._stop("signed out")
        self.update()

    def update(self):
        """Open the gate when a new session is allowed; close it when signed out."""
        if self.account is None:
            return
        if self.open and self.state == "signed_out":
            self.open = False
            log.info("React shell: signed out - back to the account screens")
            self.on_change()
        elif not self.open and self.state != "signed_out" and self.entitled(running=False)[0]:
            self.open, self.stopped = True, None
            log.info("React shell: account allowed - leaving the account screens")
            self.on_change()

    def tick(self, farming):
        """Every shell tick while a map is open: the running session's entitlement."""
        if not farming:
            self.stopped = None
            return
        if self.stopped is not None:
            return
        ok, why = self.entitled(running=True)
        if not ok:
            self._stop(why)

    def _stop(self, why):
        if self.stopped is not None:
            return
        self.stopped = why
        log.warning("React shell: account - %s: normal farm stop", why)
        try:
            self.stop(why)
        except Exception:
            log.exception("React shell: the account stop failed")
