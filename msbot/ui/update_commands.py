"""Bridge commands of the React update screen (V1 Auto Update, F-14 / M9; 2026-12-07).

handlers(ctx) -> {"update.check", "update.state", "update.install", "update.dismiss", "update.ready"}: fn(args: dict) ->
detail str.
The React shell registers them with CommandBridge.extend (prefix "update"), as it registers
msbot.ui.calibration_commands, so the bridge's checks (local page, size, rate limit, JSON shape, a map open, no open
prompt) and its audit apply. Every handler checks its own arguments strictly and raises Rejected for anything else.

The update core (msbot.update) is used UNCHANGED, in the order its documentation gives (R4_UPDATE_CORE.md, the
"application's calls"; M9_UPDATE_WIRING.md):
  check    a background thread: Updater(version, source, withheld=failed_versions(data)).check(). The built-in keys
           only: no verifiers argument anywhere in this module (R4 section 6 item 10).
  install  only for the offer the page showed and the user confirmed there (update.install {version}). A background
           thread runs Updater.run(confirm); confirm(manifest) is exactly True only when the manifest read again is
           that same verified offer (the user never confirms an offer they were not shown). Then
           StagedPackage.verify() (the re-hash, A1). Then, on the UI thread and in ONE call (no Qt event in between,
           so no farm start can slip in): the quiescence facts read from the open map's farm panel, Quiesced(...)
           and apply_update(...) (A2, A4, A7: apply removes the staging folder).
  outcome  "ready" = installed and pending its first start (current.json names the new version as pending).
  ready    update.ready: the page sends it ONCE, when the current phase's screen has rendered with its data (the
           account screens and the map chooser: the app state; the main screen: a snapshot too; webui/src/screens/
           update/index.tsx). It is the application's READINESS (msbot.update.startup, READINESS): a background thread
           runs startup.on_application_ready(), which records the start (mark_started) - only then is a pending update
           proven; then the version folders other than the current and the previous one are removed
           (cleanup.prune_versions; after a rollback that is the failed version's folder). When that call proved a
           pending update, the page gets state "updated" (updated_from: the replaced version): the successful update
           confirmation. While readiness runs, update.check and update.install are refused (review M-1: a check would
           replace the confirmation, and an install must never run beside the folder clean-up); while "updated" shows,
           update.check is refused (the page checks by itself only from idle: after Dismiss).
  relaunch Right after apply, this module starts the install root's launcher (install_layout.LAUNCHER_EXE) detached
           with AFTER_UPDATE <this process id>; the page then closes the application through the normal close
           (app.quit) after a short countdown. The launcher waits, bounded, until this process has exited and the
           single-instance lock is free, then starts as usual: it counts the start of the pending version, watches it
           until it is ready, retries a failed start and rolls back when it keeps failing (startup.choose_version,
           release_build/launcher.watch_pending); the new version records its start at readiness (update.ready
           above). On its timeout the launcher starts nothing and asks the user to start the app. When the launcher
           cannot be started, "ready" carries error code "relaunch" and the page asks the user to start the app again.
           A rollback shows ONCE, at the first start of the version it went back to: a version newer than the running
           one in startup.failed_versions() whose folder is still installed (readiness then removes that folder; state
           "failed", code "rolled_back"). The launcher also says so in a message box.

Farming: update.install is REFUSED while the farm loop runs, its keys are held or its key-release guard lives ("stop
farming first"). This module never stops the bot itself: refusing leaves every stop decision with the user and the
farm panel's own stop, and nothing here acts on the bot. From the confirmed download until the application closes
(downloading, verifying, installing, ready) a NEW farm start is refused (farm_start_blocked, read by the shell's
farm_block_reason). If farming still runs at the apply step, or the farm state cannot be read then (no map open, an
error: fail closed), the staged package is removed and the page says so (state "failed", code "farming"); the
installed version is unchanged.

Source: an installed build reads the publisher's GitHub Releases (msbot.update.github.GitHubReleasesSource: https,
GitHub's hosts only; trust is the core's signature check, never the host). A run from source has NoUpdateSource.

Not available (state "idle", error code "unavailable"; check and install refused): a run from source (no installed
build: install_layout.running_install() is None), no update-signing key built in (keys.TRUSTED_PUBLIC_KEYS empty: the
core would refuse every manifest; true for 0.1.0 and 0.1.1, the owner's public key is built in from 0.1.2), no update source,
or no user data folder. Nothing is faked; no key is defined here.

Channel "update" (a full payload on every change, and on update.state):
  {state:             "idle" | "checking" | "available" | "downloading" | "verifying" | "ready" | "installing" |
                      "failed" | "up_to_date" | "updated",
   current_version:   the running version ("MAJOR.MINOR.PATCH"),
   available_version: the offered version, or null,
   notes:             the offer's release notes (plain text, signed with the manifest), or null,
   size:              the offer's exact package size in bytes, read from the VERIFIED manifest (the signed "size"),
                      while that offer is the available_version shown and the state is available, downloading,
                      verifying or installing; else null (idle, checking, up_to_date, ready, failed with any code -
                      also a failure after a confirmed install - and after a dismiss),
   progress:          0..1 while downloading, else null,
   updated_from:      with state "updated" only: the version this start replaced (the update just proved itself at
                      readiness); else null,
   error:             null or {code, message}; codes: unavailable, farming, signature, manifest, package, apply,
                      manual_required, changed, rolled_back, error; and, with state "ready", relaunch (installed, but
                      the launcher could not be started: the user starts the app)}
The worker threads never touch Qt or the page: they change the state under a lock, and a UI-thread timer pushes it."""
import logging
import os
import subprocess
import threading
from pathlib import Path

from .. import install_layout as L
from .. import release
from ..branding import PRODUCT_NAME
from ..update import keys as update_keys
from ..update.apply import Quiesced, apply_update
from ..update.errors import ApplyError, ManifestError, PackageError, SignatureError, UpdateError
from ..update.github import GitHubReleasesSource
from ..update.manifest import is_verified, parse_version
from ..update.source import NoUpdateSource, UpdateSource
from ..update.startup import failed_versions
from ..update.updater import AVAILABLE, MANUAL_REQUIRED, STAGED, Updater
from ..version import VERSION
from .command_bridge import Rejected

log = logging.getLogger("msbot.ui.update_commands")

CHANNEL = "update"
STATES = ("idle", "checking", "available", "downloading", "verifying", "ready", "installing", "failed", "up_to_date",
          "updated")
BUSY = ("checking", "downloading", "verifying", "installing", "ready")    # no new check, install or dismiss
POLL_MS = 200                        # the UI-thread timer that pushes a worker's progress
APPLY_DELAY_MS = 300                 # lets the page show "installing" before the UI thread is busy with apply
MESSAGE_MAX = 400
NOT_AVAILABLE = "updates are not available in this build"
# The page matches this refusal by its exact text (webui update/model.ts READINESS_RUNNING; a test pins both): a
# protocol token as well as a message, so it keeps the former product name (the 2026-12-14 rename is display only).
READINESS_RUNNING = "MS Farm Bot is still recording its start - try again in a moment"
COMMANDS = ("check", "state", "install", "dismiss", "ready")
AFTER_UPDATE = "--after-update"      # release_build.launcher.AFTER_UPDATE (release_build is never bundled: not imported)
FARM_BLOCKED = {"downloading": "an update is being downloaded - wait until it is installed",
                "verifying": "an update is being checked - wait until it is installed",
                "installing": "an update is being installed",
                "ready": f"an update was installed - {PRODUCT_NAME} restarts"}


def production_updater(version, source, withheld):
    """The production Updater: the keys built into the application only (no verifiers argument; R4 section 6 item 10,
    pinned by tests.test_update_flow.ProductionVerifiers)."""
    return Updater(version, source, withheld=withheld)


def application_ready(found, data):
    """The readiness hook (msbot.update.startup.on_application_ready) for this build; None from source."""
    from ..update.startup import on_application_ready
    return on_application_ready(found=found, data=data) if found else None


def spawn_detached(args, cwd):
    """Start the launcher as its own detached process (no console, no inherited handles). The launcher is another
    frozen program: PyInstaller resets its environment for it, as the launcher does for the application."""
    env = dict(os.environ)
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(list(args), cwd=str(cwd), env=env, close_fds=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags)


class Build:
    """What the update commands read from the running build. Production: Build.current(). Tests give a temporary
    install root and data root, a local file source, an updater factory with their own keys and a fake spawn."""

    def __init__(self, found=None, data=None, source=None, trusted=False, updater=production_updater,
                 spawn=spawn_detached, ready=application_ready):
        self.found = found          # (install root, running version), or None: a run from source
        self.data = data            # the user's data root (release.data_root()), or None
        self.source = source        # an msbot.update UpdateSource, or None / NoUpdateSource: none in this build
        self.trusted = bool(trusted)            # an update-signing key is built in
        self.updater = updater      # updater(version, source, withheld) -> Updater
        self.spawn = spawn          # spawn(args, cwd): starts the launcher after an install
        self.ready = ready          # ready(found, data) -> startup.AppReady or None: records the start (readiness)

    @classmethod
    def current(cls):
        """The running build: an installed build reads the publisher's GitHub Releases; a run from source has
        NoUpdateSource (nothing can be fetched)."""
        found = L.running_install()
        data, source = None, NoUpdateSource()
        if found:
            source = GitHubReleasesSource()
            try:
                data = release.data_root()
            except (OSError, RuntimeError) as e:
                log.warning("update: the user's data folder cannot be determined (%s)", e)
        return cls(found, data, source, bool(update_keys.TRUSTED_PUBLIC_KEYS))

    @property
    def version(self):
        return self.found[1] if self.found else VERSION

    def unavailable(self):
        """None when updates can work in this build, else the reason."""
        if not self.found:
            return "this is not an installed build"
        if not self.trusted:
            return "no update signing key is built in"
        if self.source is None or isinstance(self.source, NoUpdateSource):
            return "no update source is configured"
        if self.data is None:
            return "the user's data folder cannot be determined"
        return None


class _Counted(UpdateSource):
    """The build's source, counting the package bytes the core reads (the progress bar only). The bytes pass through
    unchanged: every check (size, SHA-256, bounds) stays the core's."""

    def __init__(self, source, on_read):
        self._source, self._on_read = source, on_read

    def read_manifest(self, limit):
        return self._source.read_manifest(limit)

    def open_package(self, name):
        return _CountedStream(self._source.open_package(name), self._on_read)


class _CountedStream:
    def __init__(self, stream, on_read):
        self._stream, self._on_read = stream, on_read

    def read(self, n=-1):
        chunk = self._stream.read(n)
        if chunk:
            self._on_read(len(chunk))
        return chunk

    def close(self):
        self._stream.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


def _err(code, message):
    return {"code": code, "message": str(message)[:MESSAGE_MAX]}


def _core_error(e):
    """The page's error for a refusal of the update core (the core's own reason in brackets)."""
    if isinstance(e, SignatureError):
        code, text = "signature", f"The update was refused: it is not signed by the {PRODUCT_NAME} update key"
    elif isinstance(e, ManifestError):
        code, text = "manifest", "The update information could not be read"
    elif isinstance(e, ApplyError):
        code, text = "apply", "The update could not be installed; the installed version is unchanged"
    elif isinstance(e, PackageError):
        code, text = "package", "The update package was refused; nothing was installed"
    else:
        code, text = "error", "The update failed; nothing was installed"
    return _err(code, f"{text} ({e}).")


SIZE_STATES = ("available", "downloading", "verifying", "installing")   # the offer is shown or being installed


def _offer_size(offer, shown, state):
    """The page's "size": the signed package size of the VERIFIED offer (the manifest's own "size" field, which the core
    checked and checks again against the download), only while that offer is the version the page shows AND the state
    is one of SIZE_STATES; else None (a failure, also after a confirmed install, never carries a size). Nothing is
    measured or estimated here."""
    if state not in SIZE_STATES or offer is None or not is_verified(offer) or shown != offer.version:
        return None
    return offer.size


def _no_args(a):
    if a:
        raise Rejected("this command takes no arguments")


def _qt_later(fn, ms=0):
    from PySide6.QtCore import QTimer
    QTimer.singleShot(ms, fn)


def _qt_ticker(callback):
    from PySide6.QtCore import QTimer
    t = QTimer()
    t.timeout.connect(callback)
    return t


def _thread(fn):
    threading.Thread(target=fn, name="update", daemon=True).start()


class Updates:
    """The update screen's session (one per shell). Commands and pushes run on the UI thread; check and download in a
    background thread (start); apply on the UI thread (later)."""

    def __init__(self, ctx, build=None, later=None, ticker=None, start=None):
        """later(fn, ms): fn on the UI thread after ms (default: a Qt timer). ticker(callback): an object with
        start(ms) / stop() calling callback on the UI thread (default: a Qt timer; made here, on the UI thread).
        start(fn): fn in a background thread."""
        self.ctx = ctx
        self.build = build if build is not None else Build.current()
        self.later = later or _qt_later
        self.ticker = (ticker or _qt_ticker)(self._poll)
        self.start = start or _thread
        self._lock = threading.Lock()
        self._s = {"state": "idle", "available_version": None, "notes": None, "progress": None, "error": None,
                   "updated_from": None}
        self._offer = None                  # the VerifiedManifest the page shows (update.check's result)
        self._job = False                   # a check, download or install runs
        self._handover = None               # a verified StagedPackage for the UI thread to install
        self._dirty = False
        self._read = 0
        self._ready = None                  # update.ready: None (not yet), "running" (recording), "done"
        reason = self.build.unavailable()
        if reason:
            self._s["error"] = _err("unavailable", f"Updates are not available in this build ({reason}).")
            log.info("update: not available in this build (%s)", reason)
        else:
            self._rolled_back()

    # ------------------------------------------------------------------ state
    def payload(self):
        with self._lock:
            s = dict(self._s)
            offer = self._offer
        return {"state": s["state"], "current_version": self.build.version,
                "available_version": s["available_version"], "notes": s["notes"],
                "size": _offer_size(offer, s["available_version"], s["state"]), "progress": s["progress"],
                "updated_from": s["updated_from"] if s["state"] == "updated" else None,
                "error": dict(s["error"]) if s["error"] else None}

    def _set(self, **kw):
        with self._lock:
            self._s.update(kw)
            self._dirty = True

    def _push(self):
        try:
            self.ctx.push(CHANNEL, self.payload())
        except Exception:
            log.exception("update state could not be sent to the page")

    def _rolled_back(self):
        """A version newer than the running one that a rollback recorded as failed (A5) and whose folder is still
        installed: the last update did not finish starting and the launcher went back to this version, and this is the
        first start since (readiness removes the failed folder: startup.mark_started -> cleanup.prune_versions). So the
        notice shows once, not on every start until a newer version exists; the failed version stays withheld."""
        try:
            current = parse_version(self.build.version)
            root = self.build.found[0]
            newer = [v for v in failed_versions(self.build.data)
                     if parse_version(v) > current and L.version_dir(root, v).is_dir()]
        except Exception as e:                                   # never into the shell's start
            log.warning("update: the failed-versions record could not be read (%s)", e)
            return
        if newer:
            v = max(newer, key=parse_version)
            self._s.update(state="failed", error=_err(
                "rolled_back", f"The update to version {v} did not finish starting, so {PRODUCT_NAME} went back to "
                               f"version {self.build.version}. Your settings, profiles and calibration are kept."))
            log.warning("update: %s was rolled back; running %s", v, self.build.version)

    def _poll(self):
        """UI thread: push what a worker changed; hand a verified package over to the install."""
        with self._lock:
            dirty, self._dirty = self._dirty, False
            staged, self._handover = self._handover, None
            running = self._job or self._ready == "running"
        if dirty:
            self._push()
        if staged is not None:
            self._set(state="installing", progress=None, error=None)
            self._push()
            self.later(lambda: self._install(staged), APPLY_DELAY_MS)
        elif not running:
            self.ticker.stop()

    def _begin(self, **kw):
        """Start a job (caller holds no lock): refused while one runs or the state is busy."""
        with self._lock:
            if self._job or self._s["state"] in BUSY:
                raise Rejected("busy - wait for the current update step")
            self._job = True
            self._s.update(kw)
            self._s["updated_from"] = None
            self._dirty = False
        self._push()
        self.ticker.start(POLL_MS)

    def _end(self, **kw):
        """A worker's or the install's last change."""
        with self._lock:
            self._s.update(kw)
            self._job = False
            self._dirty = True

    def farm_start_blocked(self):
        """Why a NEW farm start is refused (msbot.ui.shell.host.farm_block_reason), or None: from the confirmed
        download until the application closes."""
        with self._lock:
            state = self._s["state"]
        return FARM_BLOCKED.get(state)

    # ------------------------------------------------------------------ the farm panel's facts (A2)
    def _facts(self):
        """(loop_stopped, keys_released, guard_ended) read now from the open map's farm panel; None when they cannot be
        read (no map open, or an error): fail closed."""
        c = self.ctx.controller
        f = getattr(c, "farm", None) if c is not None else None
        if f is None:
            return None
        try:
            loop = f.loop
            stopped = loop is None or loop.snapshot().running is False
            engine = getattr(loop, "engine", None) if loop is not None else None
            if engine is None:
                released = True
            else:
                held = engine.held  # InputEngine.held is a property: the keys held now
                if not isinstance(held, (set, frozenset)):
                    log.warning("update: the held keys could not be read (%s)", type(held).__name__)
                    return None
                released = not held
            guard = f.guard
            ended = guard is None or guard.alive() is False
        except Exception as e:
            log.warning("update: the farm state could not be read (%s)", e)
            return None
        return bool(stopped), bool(released), bool(ended)

    # ------------------------------------------------------------------ commands
    def update_state(self, a):
        _no_args(a)
        self._push()
        return self.payload()["state"]

    def _not_during_readiness(self):
        """Review M-1: no check and no install while readiness runs (module docstring, "ready")."""
        with self._lock:
            if self._ready == "running":
                raise Rejected(READINESS_RUNNING)

    def update_check(self, a):
        _no_args(a)
        if self.build.unavailable():
            raise Rejected(NOT_AVAILABLE)
        self._not_during_readiness()
        with self._lock:
            if self._s["state"] == "updated":
                raise Rejected("the update was just installed - dismiss its confirmation first")
        self._begin(state="checking", available_version=None, notes=None, progress=None, error=None)
        with self._lock:
            self._offer = None
        self.start(self._check)
        return "checking for updates"

    def update_install(self, a):
        if not isinstance(a, dict) or set(a) != {"version"} or not isinstance(a["version"], str):
            raise Rejected("expected version")
        try:
            parse_version(a["version"])
        except ValueError:
            raise Rejected("bad version") from None
        if self.build.unavailable():
            raise Rejected(NOT_AVAILABLE)
        self._not_during_readiness()
        facts = self._facts()
        if facts is None:
            raise Rejected("the bot's state cannot be read - open a map first")
        if not all(facts):
            raise Rejected("stop farming first - an update installs only while the bot is stopped")
        with self._lock:
            offer, state = self._offer, self._s["state"]
        if state != "available" or offer is None:
            raise Rejected("no update is offered - check for updates first")
        if a["version"] != offer.version:
            raise Rejected("the offered update changed - check again")
        self._begin(state="downloading", progress=0.0, error=None)
        self.start(lambda: self._download(offer))
        return f"installing {offer.version}"

    def update_dismiss(self, a):
        _no_args(a)
        with self._lock:
            state, error = self._s["state"], self._s["error"]
            if self._job or state in BUSY:
                raise Rejected("an update step is running")
            if state == "idle":
                raise Rejected("nothing to dismiss")
            self._offer = None
            self._s.update(state="idle", available_version=None, notes=None, progress=None, error=None,
                           updated_from=None)
        self._push()
        return "dismissed"

    def update_ready(self, a):
        """The page is ready (module docstring, "ready"): record this version's start once, off the UI thread."""
        _no_args(a)
        with self._lock:
            if self._ready is not None:
                return "readiness already reported"
            self._ready = "running"
        if not self.build.found:
            with self._lock:
                self._ready = "done"
            return "ready (not an installed build: nothing to record)"
        self.ticker.start(POLL_MS)
        self.start(self._mark_ready)
        return "ready"

    def _mark_ready(self):
        """Background: startup.on_application_ready (mark_started may wait for the state lock and removes old version
        folders). A pending update it proved becomes state "updated", only over an idle notice without an error."""
        try:
            r = self.build.ready(self.build.found, self.build.data)
        except Exception:                                            # never into the bot
            log.exception("update: the readiness hook failed")
            r = None
        with self._lock:
            self._ready = "done"
            self._dirty = True
            frm = getattr(r, "updated_from", None) if r is not None and getattr(r, "recorded", False) else None
            if frm and self._s["state"] == "idle" and not self._s["error"] and not self._job:
                self._s.update(state="updated", updated_from=frm)
        if frm:
            log.info("update: %s replaced %s and is ready", self.build.version, frm)

    # ------------------------------------------------------------------ background: check and download
    def _updater(self, source):
        return self.build.updater(self.build.version, source, failed_versions(self.build.data))

    def _check(self):
        try:
            result = self._updater(self.build.source).check()
            m = result.manifest
            if result.status == AVAILABLE:
                with self._lock:
                    self._offer = m
                self._end(state="available", available_version=m.version, notes=m.notes)
            elif result.status == MANUAL_REQUIRED:
                self._end(state="failed", available_version=m.version, notes=m.notes, error=_err(
                    "manual_required", f"Version {m.version} needs the full installer: this version is too old to "
                                       f"update directly."))
            else:
                self._end(state="up_to_date")
        except UpdateError as e:
            log.warning("update check refused: %s", e)
            self._end(state="failed", error=_core_error(e))
        except Exception as e:                                    # never into the bot
            log.exception("update check failed")
            self._end(state="failed", error=_core_error(e))

    def _progress(self, total):
        def read(n):
            with self._lock:
                self._read += n
                p = round(min(1.0, self._read / total), 3)
                if self._s["state"] == "downloading" and (p - (self._s["progress"] or 0.0) >= 0.01 or p == 1.0):
                    self._s["progress"] = p
                    self._dirty = True
        return read

    def _download(self, offer):
        staged = None
        try:
            with self._lock:
                self._read = 0
            source = _Counted(self.build.source, self._progress(offer.size))
            result = self._updater(source).run(lambda m: is_verified(m) and m == offer)
            if result.status != STAGED:
                log.warning("update %s not staged: the offer read again is not the confirmed one (%s)",
                            offer.version, result.status)
                self._end(state="failed", progress=None, error=_err(
                    "changed", "The update offer changed after you confirmed it; nothing was installed. Check again."))
                return
            staged = result.staged
            self._set(state="verifying", progress=None)
            if not staged.verify():
                staged.cleanup()
                self._end(state="failed", error=_err(
                    "package", "The downloaded update did not verify; nothing was installed."))
                return
            with self._lock:
                self._handover = staged                           # the UI thread installs it (_poll)
                self._dirty = True
        except UpdateError as e:
            log.warning("update download refused: %s", e)
            if staged is not None:
                staged.cleanup()
            self._end(state="failed", progress=None, error=_core_error(e))
        except Exception as e:
            log.exception("update download failed")
            if staged is not None:
                staged.cleanup()
            self._end(state="failed", progress=None, error=_core_error(e))

    # ------------------------------------------------------------------ UI thread: apply
    def _install(self, staged):
        """The quiescence facts, Quiesced(...) and apply_update(...) in ONE UI-thread call: no Qt event runs in
        between, so no farm start can slip in (A2)."""
        try:
            facts = self._facts()
            if facts is None or not all(facts):
                staged.cleanup()
                self._end(state="failed", error=_err(
                    "farming", "The update was not installed: farming was running, or the bot's state could not be "
                    "read, at the install step. Make sure farming is stopped and a map is open, then install again."))
                return
            if not staged.verify():
                staged.cleanup()
                self._end(state="failed", error=_err(
                    "package", "The downloaded update changed on disk; nothing was installed."))
                return
            loop_stopped, keys_released, guard_ended = facts
            proof = Quiesced(loop_stopped=loop_stopped, keys_released=keys_released, guard_ended=guard_ended)
            root = self.build.found[0]
            apply_update(staged, root, self.build.data, quiesced=proof)
        except UpdateError as e:
            log.error("update %s not installed: %s", staged.manifest.version, e)
            staged.cleanup()
            self._end(state="failed", error=_core_error(e))
        except Exception as e:
            log.exception("update install failed")
            staged.cleanup()
            self._end(state="failed", error=_core_error(e))
        else:
            log.info("update %s installed; pending its first start (the launcher starts it next)",
                     staged.manifest.version)
            with self._lock:
                self._offer = None
            self._end(state="ready", progress=None, error=self._relaunch(staged.manifest.version))
        finally:
            self._push()
            with self._lock:
                self._dirty = False
            self.ticker.stop()

    def _relaunch(self, version):
        """Start the install root's launcher with AFTER_UPDATE <this process id> (module docstring). None when it was
        started, else the page's "relaunch" error (the update stays installed; the user starts the app)."""
        exe = Path(self.build.found[0]) / L.LAUNCHER_EXE
        try:
            if not exe.is_file():
                raise FileNotFoundError(f"{L.LAUNCHER_EXE} is not in the install folder")
            self.build.spawn([str(exe), AFTER_UPDATE, str(os.getpid())], exe.parent)
        except Exception as e:
            log.error("update %s installed, but the launcher could not be started: %s", version, e)
            return _err("relaunch", f"Version {version} is installed, but {PRODUCT_NAME} could not restart by itself. "
                                    f"It closes now: start it again from the Start menu.")
        log.info("update: the launcher was started to restart MS Farm Bot when this process has exited")
        return None


def handlers(ctx, build=None, later=None, ticker=None, start=None):
    """The update.* commands for CommandBridge.extend (one Updates per shell; the handlers are its bound methods, so
    handler.__self__ is the Updates)."""
    u = Updates(ctx, build, later, ticker, start)
    return {f"update.{n}": getattr(u, f"update_{n}") for n in COMMANDS}
