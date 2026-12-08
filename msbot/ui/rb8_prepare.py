"""0.1.3-perf1 S1 (user decision D-4, 2026-12-08): the NEXT Smart Patrol input run's R-B8 Diagnostics prepared OFF
the UI thread - its catalog load and, native on, the native self-test - so the Start does not do them on the UI thread.

No Qt here (the farm panel owns the wait). What is prepared is EXACTLY what the start chain built inline before:
FarmPanel.rb8_factory(native) (the same catalog and cache folders, FarmPanel._rb8_dirs; native resolved as
app_config.resolve does), then its own load(). Nothing else: no capture, no key, no map profile, no recognition thread.

- One preparation at a time per process, one prepared instance, handed to ONE run (take). After a run ends the panel
  asks for a fresh one (ensure: idempotent, never blocks, never raises).
- take(dirs, native) hands the instance over only when it was prepared for exactly these folders and this native
  setting, its catalog is loaded and no native fault was seen. Otherwise (still preparing, failed, none, another
  setting) it returns None and the start chain loads inline, exactly as before (logged). The start chain re-checks a
  handed instance with its UNCHANGED checks (load() again - idempotent -, the native fault, the catalog).
- A native fault while preparing (Diagnostics.fatal, or a NativeFault raised): the factory's on_fatal has latched it
  at once, as before, and on_fault latches it again (the start chain did the same after load); the instance is
  dropped, never used.
- A failed preparation is logged and dropped; the next Start loads inline (fail-closed: its own checks refuse a run
  without a loaded catalog, as before).
- Fix round L-1 (lead finding, 2026-12-08): close() when the window closes (FarmPanel.shutdown, before the window's own
  stop): ensure() refuses from then on - the stop chain that runs at close no longer starts a catalog load or the native
  self-test during shutdown -, the prepared instance is released, a running preparation's result is dropped when it
  ends. join(timeout) is the bounded wait for a running one (logged when it is still running). A native fault that a
  running preparation sees during or after close still latches (on_fault): never dropped, never cleared."""
import logging
import threading

log = logging.getLogger("msbot.ui")


def _key(dirs, native):
    return tuple(str(p) for p in dirs), bool(native)


class Preparation:
    def __init__(self, on_fault=None):
        """on_fault(reason): called (preparation thread) for a native fault seen while preparing (the panel's latch)."""
        self.on_fault = on_fault
        self._lock = threading.Lock()
        self._key = None                # (dirs, native) being prepared, or of the prepared instance
        self._thread = None
        self._ready = None              # the prepared Diagnostics (loaded, no native fault)
        self.failed = None              # why the last preparation failed (diagnostic), None after a success
        self.closed = False             # L-1: the window closed - nothing is prepared or handed over any more

    def busy(self):
        """True while a preparation runs."""
        with self._lock:
            return self._thread is not None

    def ready(self, dirs, native):
        """The prepared instance for (dirs, native) WITHOUT handing it over (read-only use: readiness), else None."""
        with self._lock:
            return self._ready if self._ready is not None and self._key == _key(dirs, native) else None

    def ensure(self, factory, dirs, native):
        """Prepare (dirs, native) in the background unless an instance for it is prepared, or a preparation runs. A
        prepared instance for another setting is dropped first. Never blocks, never raises."""
        k = _key(dirs, native)
        try:
            with self._lock:
                if self.closed:                        # L-1: never a preparation once the window closes
                    log.info("R-B8 preparation not started: the window is closing")
                    return
                if self._thread is not None:           # one at a time; its result is checked at take()
                    return
                if self._ready is not None:
                    if self._key == k:
                        return
                    log.info("R-B8 preparation: the prepared instance is for another setting (%s) - dropped", self._key)
                    self._ready = None
                self._key = k
                th = self._thread = threading.Thread(target=self._run, args=(factory, k), name="rb8-prepare",
                                                     daemon=True)
            th.start()
            log.info("R-B8 preparation started (native %s)", k[1])
        except Exception:                              # never in the way: the Start then loads inline, as before
            log.exception("R-B8 preparation could not start")
            with self._lock:
                self._thread = None

    def take(self, dirs, native):
        """The prepared instance for (dirs, native), handed over ONCE (the run owns it from now on), or None: the
        caller loads inline, as before. A prepared instance for another setting is dropped."""
        k = _key(dirs, native)
        with self._lock:
            d, why = None, None
            if self.closed:
                why = "the window is closing"
            elif self._thread is not None:
                why = "still preparing"
            elif self._ready is None:
                why = f"preparation failed ({self.failed})" if self.failed else "nothing prepared"
            elif self._key != k:
                why = "prepared for another setting"; self._ready = None
            else:
                d, self._ready = self._ready, None
        if d is None:
            log.info("R-B8 for this run loaded inline (%s)", why)
        else:
            log.info("R-B8 for this run: the prepared instance (native %s)", k[1])
        return d

    def _run(self, factory, k):
        d, why = None, None
        try:
            d = factory(k[1])
            loaded = d.load()
            fatal = getattr(d, "fatal", None)
            if fatal:
                why = f"native fault: {fatal}"
                self._fault(fatal)
            elif loaded is None:
                why = getattr(d, "error", None) or "R-B8 catalog unavailable"
        except Exception as e:
            from ..perception.native_match import NativeFault
            if isinstance(e, NativeFault):
                self._fault(e)
            why = f"{type(e).__name__}: {e}"
        with self._lock:
            self._thread = None
            if why is None and self._key == k and not self.closed:
                self._ready, self.failed = d, None
            else:
                if why is None:
                    why = "the window closed: the result is dropped" if self.closed else "superseded"
                self._ready, self.failed = None, why
        if why is None:
            log.info("R-B8 preparation done (native %s)", k[1])
        elif self.closed:
            log.info("R-B8 preparation ended after the window closed (%s): nothing is kept", why)
        else:
            log.warning("R-B8 preparation failed (%s): the next Start loads it inline", why)

    def close(self):
        """L-1: the window is closing. From now on ensure() starts nothing and take() hands nothing over; the prepared
        instance is released (it was never started: no thread, no capture); a running preparation's result is dropped
        when it ends (its native fault still latches). Never blocks (join is the bounded wait). Idempotent."""
        with self._lock:
            first = not self.closed
            self.closed = True
            d, self._ready = self._ready, None
            running = self._thread is not None
        if first:
            log.info("R-B8 preparation closed (%s)", "the prepared instance released" if d is not None else
                     "a preparation still running: its result is dropped" if running else "nothing prepared")

    def join(self, timeout):
        """Wait at most `timeout` s for a running preparation. True when none runs any more; False (logged) when it
        still runs - a daemon thread, its result dropped after close()."""
        with self._lock:
            th = self._thread
        if th is None or th is threading.current_thread():
            return True
        th.join(timeout)
        if th.is_alive():
            log.warning("R-B8 preparation still running after %.1f s at close: not waited for longer (its result is "
                        "dropped)", timeout)
            return False
        return True

    def _fault(self, reason):
        if self.on_fault is not None:
            try:
                self.on_fault(str(reason))
            except Exception:
                log.exception("R-B8 preparation: the fault latch failed")
