"""The React update screen's bridge commands (msbot/ui/update_commands.py; V1 Auto Update, F-14 / M9) - OFFLINE.

The update core runs UNCHANGED and for real: temporary install and data roots, a local file source, ephemeral CNG test
keys (tests.update_helpers; never written to disk). No network, no Qt (the timers and the thread are injected and run
by hand), no game, no input, no process started (the launcher's spawn is injected and only recorded). The real
%LOCALAPPDATA% and the real install are never used."""
import hashlib
import inspect
import json
import os
import sys
import tempfile
import unittest
import zipfile
from io import BytesIO
from pathlib import Path
from unittest import mock

from msbot import install_layout as L
from msbot.farm.input import EmergencyStop, InputEngine
from msbot.ui import update_commands as UC
from msbot.ui.command_bridge import Rejected
from msbot.update import keys as update_keys
from msbot.ui.shell.host import farm_block_reason
from msbot.update import startup as S
from msbot.update.github import GitHubReleasesSource
from msbot.update.manifest import Manifest, encode_manifest
from msbot.update.signature import CngEcdsaP256Verifier
from msbot.update.source import MANIFEST_NAME, LocalFileSource, NoUpdateSource
from msbot.update.updater import Updater

NAME = "MSFarmBot-1.0.1.zip"
PAYLOAD_KEYS = {"state", "current_version", "available_version", "notes", "size", "progress", "updated_from", "error"}


def package(exe=b"MZ new"):
    """A package as release_build.package_update writes one: APP_EXE and BUNDLE_DIR at the root, regular-file and
    folder modes (apply refuses an entry without a file type)."""
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in ((L.APP_EXE, exe), (L.BUNDLE_DIR + "/", b""),
                           (L.BUNDLE_DIR + "/data.bin", bytes(range(256)) * 4000)):     # ~1 MB: several progress steps
            info = zipfile.ZipInfo(name, date_time=(2026, 12, 7, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = ((0o40755 << 16) | 0x10) if name.endswith("/") else (0o100644 << 16)
            z.writestr(info, data)
    return buf.getvalue()


class Ctx:
    """ExtensionContext stand-in: the open map's controller and the pushes to the page."""

    def __init__(self, controller):
        self.controller, self.pushed = controller, []

    def push(self, channel, payload):
        json.dumps(payload)                                   # JSON-safe, as runJavaScript needs it
        self.pushed.append((channel, payload))


class Ticker:
    def __init__(self, callback):
        self.callback, self.running = callback, False

    def start(self, ms):
        self.running = True

    def stop(self):
        self.running = False


class Engine:
    """InputEngine's shape: `held` is a PROPERTY returning the set of keys held now (msbot.farm.input)."""
    def __init__(self, held=()):
        self.keys = set(held)

    @property
    def held(self):
        return set(self.keys)


class Recorder:
    """A keyboard that only records (never a real key)."""
    def __init__(self):
        self.events = []

    def down(self, key):
        self.events.append(("down", key))

    def up(self, key):
        self.events.append(("up", key))


class Loop:
    def __init__(self, running=False, held=()):
        self.running, self.engine = running, Engine(held)

    def snapshot(self):
        return type("Snap", (), {"running": self.running})()


class Guard:
    def __init__(self, alive):
        self._alive = alive

    def alive(self):
        return self._alive


class Farm:
    def __init__(self, loop=None, guard=None):
        self.loop, self.guard = loop, guard


class Controller:
    def __init__(self, farm=None):
        self.farm = farm if farm is not None else Farm()


@unittest.skipUnless(sys.platform == "win32", "Windows CNG and CreateFile (the update core)")
class UpdateCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.update_helpers import CngTestSigner
        cls.signer, cls.other = CngTestSigner(), CngTestSigner()
        cls.addClassCleanup(cls.signer.close)
        cls.addClassCleanup(cls.other.close)
        cls.trusted = (CngEcdsaP256Verifier(cls.signer.public_key),)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        t = Path(tmp.name).resolve()
        self.root, self.data = t / "Programs" / "MS Farm Bot", t / "MS Farm Bot"
        self.src, self.parent = t / "source", t / "staging"
        for d in (self.root / L.VERSIONS_DIR, self.data, self.src, self.parent):
            d.mkdir(parents=True)
        (self.data / "config.json").write_text('{"user": 1}')
        old = self.root / L.VERSIONS_DIR / "1.0.0"
        (old / L.BUNDLE_DIR).mkdir(parents=True)
        (old / L.APP_EXE).write_bytes(b"MZ old")
        (self.root / L.LAUNCHER_EXE).write_bytes(b"MZ launcher")
        L.write_state(self.root, L.InstallState("1.0.0"))
        self.controller = Controller()
        self.ctx = Ctx(self.controller)
        self.laters = []
        self.spawned = []

    # -------------------------------------------------------------- helpers
    def publish(self, version="1.0.1", min_version="1.0.0", data=None, signer=None, notes="What's new:\n- faster"):
        data = package() if data is None else data
        m = Manifest(version=version, min_version=min_version, package=NAME, size=len(data),
                     sha256=hashlib.sha256(data).hexdigest(), notes=notes)
        (self.src / MANIFEST_NAME).write_bytes(encode_manifest(m, (signer or self.signer).sign))
        (self.src / NAME).write_bytes(data)
        return data

    def factory(self, version, source, withheld):            # tests only: the test key and staging parent
        return Updater(version, source, self.trusted, self.parent, withheld=withheld)

    def build(self, **kw):
        args = dict(found=(self.root, "1.0.0"), data=self.data, source=LocalFileSource(self.src), trusted=True,
                    updater=self.factory, spawn=lambda cmd, cwd: self.spawned.append((list(cmd), Path(cwd))))
        args.update(kw)
        return UC.Build(**args)

    def updates(self, start=None, **kw):
        """The handlers; `start` runs a background job (default: at once, in this thread)."""
        h = UC.handlers(self.ctx, self.build(**kw), later=lambda fn, ms=0: self.laters.append(fn), ticker=Ticker,
                        start=start or (lambda fn: fn()))
        self.h = h
        self.u = h["update.check"].__self__
        return h

    def pump(self):
        """Run the UI-thread timers by hand until nothing is left."""
        for _ in range(50):
            if self.laters:
                self.laters.pop(0)()
            elif self.u.ticker.running:
                self.u.ticker.callback()
            else:
                return
        self.fail("the update commands did not settle")

    def last(self):
        channel, payload = self.ctx.pushed[-1]
        self.assertEqual(channel, "update")
        self.assertEqual(set(payload), PAYLOAD_KEYS)
        self.assertIn(payload["state"], UC.STATES)
        return payload

    def states(self):
        return [p["state"] for c, p in self.ctx.pushed if c == "update"]

    def state(self):
        s = L.read_state(self.root)
        return s.current, s.previous, s.pending

    def staging_left(self):
        return sorted(p.name for p in self.parent.iterdir())


class TestNotAvailable(UpdateCase):
    def test_a_run_from_source_reports_not_available_and_refuses_check_and_install(self):
        h = self.updates(found=None)
        h["update.state"]({})
        p = self.last()
        self.assertEqual((p["state"], p["error"]["code"]), ("idle", "unavailable"))
        self.assertIn("not available in this build", p["error"]["message"])
        self.assertIn("not an installed build", p["error"]["message"])
        with self.assertRaisesRegex(Rejected, "not available"):
            h["update.check"]({})
        with self.assertRaisesRegex(Rejected, "not available"):
            h["update.install"]({"version": "1.0.1"})
        with self.assertRaisesRegex(Rejected, "nothing to dismiss"):
            h["update.dismiss"]({})

    def test_no_trusted_key_no_source_no_data_folder(self):
        for kw, why in (({"trusted": False}, "signing key"), ({"source": None}, "update source"),
                        ({"source": NoUpdateSource()}, "update source"), ({"data": None}, "data folder")):
            with self.subTest(why=why):
                self.ctx.pushed.clear()
                h = self.updates(**kw)
                h["update.state"]({})
                self.assertEqual(self.last()["error"]["code"], "unavailable")
                self.assertIn(why, self.last()["error"]["message"])
                with self.assertRaises(Rejected):
                    h["update.check"]({})

    def test_a_run_from_source_has_no_update_source_and_uses_the_built_in_keys(self):
        b = UC.Build.current()                               # this checkout: a run from source
        self.assertIsNone(b.found)
        self.assertIsInstance(b.source, NoUpdateSource)      # nothing can be fetched from source
        self.assertEqual(b.trusted, bool(update_keys.TRUSTED_PUBLIC_KEYS))
        self.assertEqual(b.unavailable(), "this is not an installed build")
        self.assertIs(b.updater, UC.production_updater)
        self.assertIs(b.spawn, UC.spawn_detached)
        from tests.update_helpers import RELEASE_PUBLIC_KEY
        u = UC.production_updater("1.0.0", LocalFileSource(self.src), ())
        self.assertEqual([v.public_key for v in u.verifiers],          # the built-in key only: the owner's (0.1.2)
                         [bytes.fromhex(RELEASE_PUBLIC_KEY)])

    def test_an_installed_build_reads_github_releases_and_needs_the_built_in_key(self):
        """Build.current() of an installed build (running_install and the data root patched; nothing is fetched):
        the GitHub Releases source. With the built-in key (0.1.2) updates are available; with the key list empty
        (0.1.0, 0.1.1) they stay not available."""
        with mock.patch.object(L, "running_install", return_value=(self.root, "1.0.0")), \
                mock.patch.object(UC.release, "data_root", return_value=self.data):
            b = UC.Build.current()
            self.assertIsInstance(b.source, GitHubReleasesSource)
            self.assertEqual((b.found, b.data, b.version), ((self.root, "1.0.0"), self.data, "1.0.0"))
            self.assertTrue(b.trusted)
            self.assertIsNone(b.unavailable())                           # only the key list decides; no fetch here
            with mock.patch.object(update_keys, "TRUSTED_PUBLIC_KEYS", ()):
                empty = UC.Build.current()
                self.assertFalse(empty.trusted)
                self.assertEqual(empty.unavailable(), "no update signing key is built in")
        with mock.patch.object(L, "running_install", return_value=(self.root, "1.0.0")), \
                mock.patch.object(UC.release, "data_root", side_effect=RuntimeError("no profile")), \
                self.assertLogs("msbot.ui.update_commands", "WARNING"):
            self.assertIsNone(UC.Build.current().data)


class TestArguments(UpdateCase):
    def test_commands_without_arguments_refuse_any(self):
        h = self.updates()
        for name in ("update.state", "update.check", "update.dismiss"):
            with self.assertRaisesRegex(Rejected, "no arguments"):
                h[name]({"x": 1})

    def test_install_needs_exactly_a_valid_version_of_the_offer(self):
        self.publish()
        h = self.updates()
        for bad in ({}, {"version": 1}, {"version": None}, {"version": "1.0.1", "x": 1}, {"v": "1.0.1"}):
            with self.assertRaisesRegex(Rejected, "expected version"):
                h["update.install"](bad)
        for bad in ("1.0", "01.0.1", "1.0.1 ", "..", "1.0.1;"):
            with self.assertRaisesRegex(Rejected, "bad version"):
                h["update.install"]({"version": bad})
        with self.assertRaisesRegex(Rejected, "no update is offered"):
            h["update.install"]({"version": "1.0.1"})         # nothing checked yet
        h["update.check"]({}); self.pump()
        with self.assertRaisesRegex(Rejected, "changed"):
            h["update.install"]({"version": "1.0.2"})         # not the version the page showed
        self.assertEqual(self.state(), ("1.0.0", None, None))
        self.assertEqual(self.staging_left(), [])

    def test_handlers_are_the_five_update_commands(self):
        self.assertEqual(sorted(self.updates()),
                         ["update.check", "update.dismiss", "update.install", "update.ready", "update.state"])


class TestCheck(UpdateCase):
    def test_an_update_is_offered_with_its_version_and_notes(self):
        self.publish()
        h = self.updates()
        self.assertEqual(h["update.check"]({}), "checking for updates")
        self.pump()
        p = self.last()
        self.assertEqual((p["state"], p["current_version"], p["available_version"]), ("available", "1.0.0", "1.0.1"))
        self.assertEqual(p["notes"], "What's new:\n- faster")
        self.assertIsNone(p["error"])
        self.assertEqual(self.states()[:1], ["checking"])
        self.assertEqual(self.staging_left(), [])                 # a check downloads nothing
        self.assertFalse(self.u.ticker.running)

    def test_up_to_date_manual_required_and_a_withheld_version(self):
        self.publish(version="1.0.0")
        h = self.updates()
        h["update.check"]({}); self.pump()
        self.assertEqual(self.last()["state"], "up_to_date")
        self.publish(version="2.0.0", min_version="1.5.0")
        h["update.check"]({}); self.pump()
        p = self.last()
        self.assertEqual((p["state"], p["error"]["code"], p["available_version"]), ("failed", "manual_required", "2.0.0"))
        self.publish()
        S._record_failed(self.data, "1.0.1")                     # a rollback recorded it (A5): never offered again
        h2 = self.updates()
        h2["update.check"]({}); self.pump()
        self.assertEqual(self.last()["state"], "up_to_date")

    def test_a_manifest_signed_by_another_key_is_refused(self):
        self.publish(signer=self.other)
        h = self.updates()
        h["update.check"]({}); self.pump()
        p = self.last()
        self.assertEqual((p["state"], p["error"]["code"]), ("failed", "signature"))
        with self.assertRaisesRegex(Rejected, "no update is offered"):
            h["update.install"]({"version": "1.0.1"})

    def test_a_missing_manifest_is_a_failed_check_and_a_new_check_is_allowed(self):
        h = self.updates()
        h["update.check"]({}); self.pump()
        self.assertEqual((self.last()["state"], self.last()["error"]["code"]), ("failed", "manifest"))
        self.publish()
        h["update.check"]({}); self.pump()
        self.assertEqual(self.last()["state"], "available")

    def test_the_offer_carries_the_signed_size_byte_for_byte_and_only_while_it_exists(self):
        """UP-1 / U-1: "size" is the VERIFIED manifest's own size field (equal to the package's byte count), sent only
        with the offer the page shows; null before a check, while a new check runs, when up to date, for
        manual_required (no offer) and after a dismiss."""
        h = self.updates()
        h["update.state"]({})
        self.assertIsNone(self.last()["size"])                     # nothing checked yet
        data = self.publish()
        h["update.check"]({}); self.pump()
        p = self.last()
        self.assertEqual((p["state"], p["size"]), ("available", len(data)))
        self.assertIs(type(p["size"]), int)
        self.assertEqual(p["size"], self.u._offer.size)            # the signed field itself, nothing measured here
        self.ctx.pushed.clear()
        h["update.check"]({})                                       # a new check: the old offer's size is not shown
        self.assertEqual([(q["state"], q["size"]) for c, q in self.ctx.pushed][:1], [("checking", None)])
        self.pump()
        self.assertEqual(self.last()["size"], len(data))
        self.assertEqual(h["update.dismiss"]({}), "dismissed")
        self.assertEqual((self.last()["state"], self.last()["size"]), ("idle", None))
        self.publish(version="1.0.0")
        h["update.check"]({}); self.pump()
        self.assertEqual((self.last()["state"], self.last()["size"]), ("up_to_date", None))
        self.publish(version="2.0.0", min_version="1.5.0")
        h["update.check"]({}); self.pump()
        p = self.last()
        self.assertEqual((p["state"], p["error"]["code"], p["available_version"], p["size"]),
                         ("failed", "manual_required", "2.0.0", None))

    def test_a_size_never_comes_from_an_unverified_or_another_offer(self):
        data = self.publish()
        h = self.updates()
        h["update.check"]({}); self.pump()
        offer = self.u._offer
        for state in UC.SIZE_STATES:
            self.assertEqual(UC._offer_size(offer, "1.0.1", state), len(data))
        self.assertEqual(UC.SIZE_STATES, ("available", "downloading", "verifying", "installing"))
        for state in ("idle", "checking", "up_to_date", "ready", "failed"):    # never with these, offer or not
            self.assertIsNone(UC._offer_size(offer, "1.0.1", state), state)
        self.assertIsNone(UC._offer_size(offer, "1.0.2", "available"))  # not the version the page shows
        self.assertIsNone(UC._offer_size(offer, None, "available"))
        self.assertIsNone(UC._offer_size(None, "1.0.1", "available"))
        plain = Manifest(version="1.0.1", min_version="1.0.0", package=NAME, size=len(data),
                         sha256=hashlib.sha256(data).hexdigest(), notes="")
        self.assertIsNone(UC._offer_size(plain, "1.0.1", "available"))  # a hand-built (unverified) manifest: no size

    def test_busy_states_refuse_a_second_check_and_dismiss(self):
        self.publish()
        h = self.updates(); held = []
        self.u.start = held.append                               # the background job does not run yet
        h["update.check"]({})
        self.assertEqual(self.last()["state"], "checking")
        with self.assertRaisesRegex(Rejected, "busy"):
            h["update.check"]({})
        with self.assertRaisesRegex(Rejected, "running"):
            h["update.dismiss"]({})
        held[0](); self.pump()
        self.assertEqual(self.last()["state"], "available")
        self.assertEqual(h["update.dismiss"]({}), "dismissed")
        p = self.last()
        self.assertEqual((p["state"], p["available_version"], p["notes"]), ("idle", None, None))
        with self.assertRaisesRegex(Rejected, "no update is offered"):
            h["update.install"]({"version": "1.0.1"})        # a dismissed offer cannot be installed


class TestInstall(UpdateCase):
    def offered(self, **kw):
        data = self.publish(**kw)
        h = self.updates()
        h["update.check"]({}); self.pump()
        self.assertEqual(self.last()["state"], "available")
        return h, data

    def test_install_downloads_verifies_and_applies_through_the_core(self):
        h, data = self.offered()
        self.ctx.pushed.clear()
        self.assertEqual(h["update.install"]({"version": "1.0.1"}), "installing 1.0.1")
        self.pump()
        states = self.states()
        self.assertEqual(states[0], "downloading")
        self.assertEqual(states[-3:], ["verifying", "installing", "ready"])
        progress = [p["progress"] for c, p in self.ctx.pushed if p["state"] == "downloading"]
        self.assertTrue(all(0.0 <= x <= 1.0 for x in progress))
        # the signed size stays with the offer while it is downloaded, checked and installed; gone once installed
        self.assertEqual({p["size"] for c, p in self.ctx.pushed if p["state"] != "ready"}, {len(data)})
        self.assertIsNone(self.last()["size"])
        self.assertEqual(self.last()["error"], None)
        self.assertEqual(self.state(), ("1.0.1", "1.0.0", "1.0.1"))           # pending: the launcher proves it
        self.assertEqual((self.root / L.VERSIONS_DIR / "1.0.1" / L.APP_EXE).read_bytes(), b"MZ new")
        self.assertEqual((self.root / L.VERSIONS_DIR / "1.0.0" / L.APP_EXE).read_bytes(), b"MZ old")
        self.assertEqual((self.data / "config.json").read_text(), '{"user": 1}')
        self.assertEqual(self.staging_left(), [])                            # the staging folder is gone (A7)
        for name in ("update.check", "update.install", "update.dismiss"):     # installed: nothing more to do here
            with self.assertRaises(Rejected):
                h[name]({"version": "1.0.1"} if name == "update.install" else {})
        self.assertEqual(self.spawned, [([str(self.root / L.LAUNCHER_EXE), UC.AFTER_UPDATE, str(os.getpid())],
                                         self.root)])                  # the launcher restarts it once we have exited

    def test_install_is_refused_while_farming(self):
        h, _ = self.offered()
        for farm, why in ((Farm(Loop(running=True)), "loop running"), (Farm(Loop(held={"left"})), "a key held"),
                          (Farm(None, Guard(True)), "the guard alive")):
            with self.subTest(why=why):
                self.controller.farm = farm
                with self.assertRaisesRegex(Rejected, "stop farming first"):
                    h["update.install"]({"version": "1.0.1"})
        self.controller.farm = Farm(Loop(running=False), Guard(False))        # stopped, released, guard ended
        self.ctx.controller = None
        with self.assertRaisesRegex(Rejected, "cannot be read"):
            h["update.install"]({"version": "1.0.1"})
        self.assertEqual(self.last()["state"], "available")
        self.assertEqual(self.state(), ("1.0.0", None, None))
        self.assertEqual(self.staging_left(), [])

    def test_a_stopped_walk_only_loop_with_no_key_held_installs(self):
        """M-1: a stopped Walk-only / Walk + attack loop keeps its REAL InputEngine (FarmPanel.loop), whose `held` is a
        property returning a set. No key held: the install goes through; a key held: refused."""
        self.assertIsInstance(inspect.getattr_static(InputEngine, "held"), property)
        engine = InputEngine(Recorder(), lambda: True, EmergencyStop())
        self.addCleanup(engine.release_all)
        loop = Loop(running=False)
        loop.engine = engine
        h, _ = self.offered()
        self.controller.farm = Farm(loop, Guard(False))
        engine.hold("left", 30.0)
        self.assertEqual(engine.held, {"left"})
        with self.assertRaisesRegex(Rejected, "stop farming first"):
            h["update.install"]({"version": "1.0.1"})
        self.assertEqual(self.last()["state"], "available")
        engine.release_all()
        self.assertEqual(engine.held, set())
        self.assertEqual(h["update.install"]({"version": "1.0.1"}), "installing 1.0.1")
        self.pump()
        p = self.last()
        self.assertEqual((p["state"], p["error"]), ("ready", None))
        self.assertEqual(self.state(), ("1.0.1", "1.0.0", "1.0.1"))

    def test_held_keys_that_are_not_a_set_fail_closed(self):
        """Anything but a set of held keys (here a method, the old wrong shape) cannot prove the keys released."""
        class Odd:
            def held(self):
                return set()
        h, _ = self.offered()
        loop = Loop(running=False)
        loop.engine = Odd()
        self.controller.farm = Farm(loop, Guard(False))
        with self.assertRaisesRegex(Rejected, "cannot be read"):
            h["update.install"]({"version": "1.0.1"})
        self.assertEqual(self.state(), ("1.0.0", None, None))
        self.assertEqual(self.staging_left(), [])

    def test_farming_started_during_the_download_installs_nothing(self):
        h, _ = self.offered()
        h["update.install"]({"version": "1.0.1"})
        self.u.ticker.callback()                                  # the hand-over: "installing", apply queued
        self.assertEqual(self.last()["state"], "installing")
        self.controller.farm = Farm(Loop(running=True))           # the user started farming meanwhile
        self.pump()
        p = self.last()
        self.assertEqual((p["state"], p["error"]["code"]), ("failed", "farming"))
        self.assertIsNone(p["size"])                              # a failure after the confirmed install: no size
        self.assertEqual(self.state(), ("1.0.0", None, None))
        self.assertEqual(sorted(x.name for x in (self.root / L.VERSIONS_DIR).iterdir()), ["1.0.0"])
        self.assertEqual(self.staging_left(), [])
        self.assertEqual(self.spawned, [])                        # nothing installed: no restart

    def test_no_map_open_at_the_apply_step_installs_nothing(self):
        h, _ = self.offered()
        h["update.install"]({"version": "1.0.1"})
        self.ctx.controller = None                                # the map closed meanwhile: facts unknown
        self.pump()
        self.assertEqual((self.last()["state"], self.last()["error"]["code"]), ("failed", "farming"))
        # the message does not claim that farming started: the state could not be read (fail closed)
        self.assertIn("could not be read", self.last()["error"]["message"])
        self.assertIsNone(self.last()["size"])
        self.assertEqual(self.state(), ("1.0.0", None, None))
        self.assertEqual(self.staging_left(), [])

    def test_an_offer_that_changed_after_the_confirmation_is_not_staged(self):
        h, _ = self.offered()
        self.publish(version="1.0.2")                            # signed and newer, but NOT what the user confirmed
        h["update.install"]({"version": "1.0.1"})
        self.pump()
        p = self.last()
        self.assertEqual((p["state"], p["error"]["code"]), ("failed", "changed"))
        self.assertEqual((p["available_version"], p["size"]), ("1.0.1", None))   # the version stays; no size
        self.assertEqual(self.state(), ("1.0.0", None, None))
        self.assertEqual(self.staging_left(), [])

    def test_a_tampered_package_is_refused_by_the_core(self):
        h, data = self.offered()
        bad = bytearray(data); bad[len(bad) // 2] ^= 1
        (self.src / NAME).write_bytes(bytes(bad))                # same size, one bit
        h["update.install"]({"version": "1.0.1"})
        self.pump()
        p = self.last()
        self.assertEqual((p["state"], p["error"]["code"]), ("failed", "package"))
        self.assertIsNone(p["size"])                             # failed after the download: no size
        self.assertIn(len(data), {q["size"] for c, q in self.ctx.pushed if q["state"] == "downloading"})
        self.assertEqual(self.state(), ("1.0.0", None, None))
        self.assertEqual(self.staging_left(), [])

    def test_a_package_changed_on_disk_after_the_download_is_not_applied(self):
        h, _ = self.offered()
        h["update.install"]({"version": "1.0.1"})
        self.u.ticker.callback()                                 # handed over, apply queued
        staged = next(self.parent.iterdir())
        f = staged / NAME
        raw = bytearray(f.read_bytes()); raw[100] ^= 1
        f.write_bytes(bytes(raw))
        self.pump()
        self.assertEqual((self.last()["state"], self.last()["error"]["code"]), ("failed", "package"))
        self.assertEqual(self.state(), ("1.0.0", None, None))
        self.assertEqual(self.staging_left(), [])

    def test_an_unsettled_install_is_refused_by_apply(self):
        h, _ = self.offered()
        L.write_state(self.root, L.InstallState("1.0.0", None, "1.0.0"))      # pending: not proven to start
        h["update.install"]({"version": "1.0.1"})
        self.pump()
        p = self.last()
        self.assertEqual((p["state"], p["error"]["code"]), ("failed", "apply"))
        self.assertEqual(self.state(), ("1.0.0", None, "1.0.0"))
        self.assertEqual(self.staging_left(), [])
        self.assertEqual(self.spawned, [])

    def test_a_launcher_that_cannot_start_leaves_the_update_installed_and_says_so(self):
        def refuse(cmd, cwd):
            raise OSError("access denied")
        for case in ("missing", "refused"):
            with self.subTest(case=case):
                self.setUp()
                h, _ = self.offered()
                if case == "missing":
                    (self.root / L.LAUNCHER_EXE).unlink()
                else:
                    self.u.build.spawn = refuse
                h["update.install"]({"version": "1.0.1"})
                with self.assertLogs("msbot.ui.update_commands", "ERROR"):
                    self.pump()
                p = self.last()
                self.assertEqual((p["state"], p["error"]["code"]), ("ready", "relaunch"))
                self.assertIn("Start menu", p["error"]["message"])
                self.assertEqual(self.state(), ("1.0.1", "1.0.0", "1.0.1"))        # installed, pending its start
                self.assertEqual(self.spawned, [])

    def test_a_new_farm_start_is_blocked_from_the_download_until_the_app_closes(self):
        h, _ = self.offered()
        self.assertIsNone(self.u.farm_start_blocked())                            # an offer alone blocks nothing
        self.assertIsNone(farm_block_reason([self.u], None))
        seen = {}
        real = self.u._set

        def spy(**kw):
            real(**kw)
            seen[kw.get("state")] = self.u.farm_start_blocked()
        self.u._set = spy
        held = []
        self.u.start = held.append                                                # the download has not run yet
        h["update.install"]({"version": "1.0.1"})
        self.assertIn("downloaded", self.u.farm_start_blocked())
        self.assertEqual(farm_block_reason([self.u], None), self.u.farm_start_blocked())  # the shell's check
        held[0](); self.pump()
        self.assertIn("installing", seen)
        for state in ("verifying", "installing"):
            self.assertTrue(seen[state], state)
        self.assertEqual(self.last()["state"], "ready")
        self.assertIn("restarts", self.u.farm_start_blocked())
        for state in ("idle", "checking", "available", "failed", "up_to_date"):
            self.u._s["state"] = state
            self.assertIsNone(self.u.farm_start_blocked(), state)


class TestRolledBack(UpdateCase):
    def failed_folder(self, v="1.0.1"):
        d = self.root / L.VERSIONS_DIR / v
        (d / L.BUNDLE_DIR).mkdir(parents=True)
        (d / L.APP_EXE).write_bytes(b"MZ failed")

    def test_a_rolled_back_newer_version_is_reported_at_the_first_start_after_the_rollback(self):
        S._record_failed(self.data, "1.0.1")
        self.failed_folder()                                   # not yet removed: the first start since the rollback
        h = self.updates()
        h["update.state"]({})
        p = self.last()
        self.assertEqual((p["state"], p["error"]["code"]), ("failed", "rolled_back"))
        self.assertIn("1.0.1", p["error"]["message"])
        self.assertIn("went back to version 1.0.0", p["error"]["message"])
        self.assertIn("settings, profiles and calibration are kept", p["error"]["message"])
        self.assertEqual(h["update.dismiss"]({}), "dismissed")
        self.assertEqual(self.last()["state"], "idle")

    def test_readiness_removes_the_failed_folder_so_the_notice_shows_once(self):
        S._record_failed(self.data, "1.0.1")
        self.failed_folder()
        h = self.updates(ready=UC.application_ready)           # the real hook on the test install
        self.assertEqual(h["update.ready"]({}), "ready")
        self.pump()
        self.assertFalse((self.root / L.VERSIONS_DIR / "1.0.1").exists())
        self.assertEqual(S.failed_versions(self.data), {"1.0.1"})           # still withheld
        self.ctx.pushed.clear()
        self.updates()["update.state"]({})                     # the next start: no notice
        self.assertEqual((self.last()["state"], self.last()["error"]), ("idle", None))

    def test_an_older_failed_version_is_not_reported(self):
        S._record_failed(self.data, "0.9.0")
        self.failed_folder("0.9.0")
        self.updates()["update.state"]({})
        self.assertEqual((self.last()["state"], self.last()["error"]), ("idle", None))


class TestReady(UpdateCase):
    """update.ready: the application's readiness (msbot.update.startup, READINESS)."""

    def pending(self):
        """As right after an update to 1.0.1 and its relaunch: 1.0.1 runs, pending, 1.0.0 kept."""
        new = self.root / L.VERSIONS_DIR / "1.0.1"
        (new / L.BUNDLE_DIR).mkdir(parents=True)
        (new / L.APP_EXE).write_bytes(b"MZ new")
        L.write_state(self.root, L.InstallState("1.0.1", "1.0.0", "1.0.1"))
        self.assertEqual(S.choose_version(self.root, self.data, running=False).attempt, 1)

    def test_readiness_proves_the_pending_update_and_confirms_it(self):
        self.pending()
        h = self.updates(found=(self.root, "1.0.1"), ready=UC.application_ready)
        h["update.state"]({})
        self.assertEqual(self.last()["state"], "idle")
        self.assertEqual(self.state(), ("1.0.1", "1.0.0", "1.0.1"))     # nothing proven before readiness
        self.assertEqual(h["update.ready"]({}), "ready")
        self.pump()
        p = self.last()
        self.assertEqual((p["state"], p["current_version"], p["updated_from"]), ("updated", "1.0.1", "1.0.0"))
        self.assertEqual((p["available_version"], p["size"], p["error"]), (None, None, None))
        self.assertEqual(self.state(), ("1.0.1", "1.0.0", None))
        self.assertIsNone(S._start_record(self.data))
        self.assertEqual(h["update.ready"]({}), "readiness already reported")   # once per session
        self.assertIsNone(self.u.farm_start_blocked())
        self.assertEqual(h["update.dismiss"]({}), "dismissed")
        self.assertEqual((self.last()["state"], self.last()["updated_from"]), ("idle", None))

    def test_a_normal_start_records_quietly(self):
        calls = []
        h = self.updates(ready=lambda found, data: calls.append((found, data)) or S.AppReady(self.root, "1.0.0", True))
        h["update.ready"]({}); self.pump()
        self.assertEqual(calls, [((self.root, "1.0.0"), self.data)])
        self.assertEqual((self.last()["state"], self.last()["updated_from"]), ("idle", None))
        self.assertFalse(self.u.ticker.running)

    def test_readiness_that_is_not_recorded_claims_nothing(self):
        for result in (None, S.AppReady(self.root, "1.0.1", False, None)):
            with self.subTest(result=result):
                self.ctx.pushed.clear()
                h = self.updates(ready=lambda found, data: result)
                h["update.ready"]({}); self.pump()
                self.assertTrue(all(p["state"] != "updated" for c, p in self.ctx.pushed))

    def test_a_failing_hook_never_reaches_the_page_or_the_bot(self):
        def boom(found, data):
            raise RuntimeError("boom")
        h = self.updates(ready=boom)
        with self.assertLogs("msbot.ui.update_commands", "ERROR"):
            self.assertEqual(h["update.ready"]({}), "ready")
            self.pump()
        self.assertFalse(self.u.ticker.running)

    def test_a_run_from_source_records_nothing_and_takes_no_arguments(self):
        h = self.updates(found=None, ready=lambda *a: self.fail("no hook from source"))
        with self.assertRaisesRegex(Rejected, "no arguments"):
            h["update.ready"]({"x": 1})
        self.assertIn("not an installed build", h["update.ready"]({}))

    def test_the_confirmation_survives_the_page_s_first_check_in_the_real_order(self):
        """Review M-1, the real order: the page sends update.ready, asks for the state and checks once by itself
        (update.check from idle) while readiness still runs on its thread; then the UI timer runs. The check and an
        install are refused while readiness runs, and the check while "updated" shows; after Dismiss it is accepted."""
        self.pending()
        self.publish(version="1.0.2", min_version="1.0.0")    # an offer exists: an accepted check would replace it
        threads = []                                          # background jobs, run when this test says so
        h = self.updates(found=(self.root, "1.0.1"), ready=UC.application_ready, start=threads.append)
        self.assertEqual(h["update.ready"]({}), "ready")
        h["update.state"]({})
        self.assertEqual(self.last()["state"], "idle")
        with self.assertRaisesRegex(Rejected, "still recording its start"):
            h["update.check"]({})
        with self.assertRaisesRegex(Rejected, "still recording its start"):
            h["update.install"]({"version": "1.0.2"})
        self.assertEqual(len(threads), 1)                     # only readiness: no check started
        threads.pop(0)()
        self.pump()
        p = self.last()
        self.assertEqual((p["state"], p["updated_from"]), ("updated", "1.0.0"))
        self.assertEqual(self.state(), ("1.0.1", "1.0.0", None))
        with self.assertRaisesRegex(Rejected, "dismiss its confirmation first"):
            h["update.check"]({})                             # a retry while the confirmation shows
        self.assertEqual((self.last()["state"], threads), ("updated", []))
        self.assertEqual(h["update.dismiss"]({}), "dismissed")
        self.assertEqual(h["update.check"]({}), "checking for updates")
        threads.pop(0)()
        self.pump()
        self.assertEqual((self.last()["state"], self.last()["available_version"]), ("available", "1.0.2"))

    def test_without_the_refusal_the_check_would_replace_the_confirmation(self):
        """The M-1 race itself, shown on the same steps: a check accepted while readiness runs takes the state, and
        readiness then leaves it (it never replaces another notice)."""
        self.pending()
        threads = []
        h = self.updates(found=(self.root, "1.0.1"), ready=UC.application_ready, start=threads.append)
        h["update.ready"]({})
        with mock.patch.object(self.u, "_not_during_readiness"):
            self.assertEqual(h["update.check"]({}), "checking for updates")
        for fn in threads:
            fn()
        self.pump()
        self.assertNotIn("updated", self.states())
        self.assertEqual(self.state(), ("1.0.1", "1.0.0", None))   # readiness itself was recorded

    def test_the_confirmation_never_replaces_another_notice(self):
        """An update proved while another state shows (here: a rollback notice of an even newer version) keeps it."""
        h = self.updates(ready=lambda found, data: S.AppReady(self.root, "1.0.0", True, "0.9.0"))
        self.u._s.update(state="failed", error=UC._err("rolled_back", "x"))
        h["update.ready"]({}); self.pump()
        self.assertEqual(self.last()["state"], "failed")


if __name__ == "__main__":
    unittest.main()
