"""The consent service for diagnostic recording (msbot.consent, R2 foundation) - OFFLINE, no UI, no game, no input.

The configuration is chosen through the service's env / frozen parameters (never by changing the real environment).
Where the real SettingsModel must enforce the release rule itself, sys.frozen is patched for that block only."""
import dataclasses
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from msbot import consent, release
from msbot.consent import GIVEN, NOT_ASKED, REFUSED, WITHDRAWN, ConsentService, Disclosure
from msbot.settings_model import SettingsModel

ROOT = Path(__file__).resolve().parents[1]
RELEASE = {"frozen": True}                                  # an installed build: the release configuration
EVERY_RECORDING_VARIABLE = {release.RELEASE_ENV: "0", release.RECORDING_ENV: "1", "MSBOT_DIAG_RECORD": "x",
                            "MSBOT_RB8_EVIDENCE": "1", "MSBOT_SMART_PATROL_DRY": "1"}


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        self.t += 1.0
        return self.t


class _Base(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.d, True)
        self.local = self.d / "local"                       # stands in for %LOCALAPPDATA%
        self.env = {"LOCALAPPDATA": str(self.local)}
        self.root = release.user_folder(self.env) / "data_maps"
        self.settings = SettingsModel()                     # the bare default: off

    def service(self, settings=None, root=None, **kw):
        kw = {**RELEASE, "env": self.env, "clock": Clock(), **kw}
        return ConsentService(self.settings if settings is None else settings, self.root if root is None else root,
                              **kw)

    def put(self, rel, n):
        f = self.root / rel; f.parent.mkdir(parents=True, exist_ok=True); f.write_bytes(b"x" * n)

    def listing(self):
        return sorted((str(p.relative_to(self.d)), p.stat().st_size if p.is_file() else -1) for p in self.d.rglob("*"))


class TestRefusals(_Base):
    def test_anything_but_the_bool_true_is_a_refusal(self):
        import numpy as np
        for answer in (False, None, 0, 1, 1.0, "yes", "True", "", [True], (True,), {"yes": True}, object(), np.True_):
            s = self.service()
            with self.assertLogs("msbot.consent", "INFO") as logs:
                r = s.request(lambda d, a=answer: a)
            self.assertEqual((r.granted, r.reason), (False, "declined"), repr(answer))
            self.assertFalse(self.settings.diagnostic_recording, repr(answer))
            st = s.state(); self.assertEqual((st.status, st.recording, st.required), (REFUSED, False, True))
            self.assertEqual(len(logs.output), 1)

    def test_an_exception_in_the_question_is_a_refusal(self):
        s = self.service()

        def ask(d):
            raise RuntimeError(f"dialog failed at {self.root}")         # a message that would carry a path
        with self.assertLogs("msbot.consent", "INFO") as logs:
            r = s.request(ask)
        self.assertEqual((r.granted, r.reason), (False, "ask failed: RuntimeError"))
        self.assertFalse(self.settings.diagnostic_recording); self.assertEqual(s.state().status, REFUSED)
        self.assertNotIn(str(self.root), "\n".join(logs.output))

    def test_a_full_budget_refuses_without_asking_and_deletes_nothing(self):
        self.put("farm_runs/old/frames/000001.jpg", 5000)
        before = self.listing()
        ask = mock.Mock(return_value=True)
        s = self.service()
        with mock.patch.object(release, "RECORDING_BUDGET_BYTES", 4000):
            self.assertFalse(s.disclosure().room)
            r = s.request(ask)
        ask.assert_not_called()
        self.assertFalse(r.granted); self.assertTrue(r.reason.startswith("no room, not asked"))
        self.assertIn("remove old recordings", r.reason)
        self.assertFalse(self.settings.diagnostic_recording); self.assertEqual(s.state().status, REFUSED)
        self.assertEqual(self.listing(), before)                        # nothing written, nothing deleted

    def test_one_question_at_a_time(self):
        s = self.service(); inner = []
        r = s.request(lambda d: inner.append(s.request(lambda d2: True)) or False)
        self.assertEqual((inner[0].granted, inner[0].reason), (False, "a consent question is already open"))
        self.assertFalse(r.granted); self.assertFalse(self.settings.diagnostic_recording)


class TestConsent(_Base):
    def test_yes_passes_the_token_to_the_setting(self):
        calls = []

        class Spy:
            def get(self, name):
                return any(v for n, v, _ in calls if n == name)

            def set(self, name, value, source=None):
                calls.append((name, value, source))
        s = self.service(settings=Spy())
        with self.assertLogs("msbot.consent", "INFO") as logs:
            r = s.request(lambda d: True)
        self.assertEqual((r.granted, r.reason), (True, "given"))
        (name, value, source), = calls
        self.assertEqual((name, value), ("diagnostic_recording", True)); self.assertIs(source, release.USER_CONSENT)
        self.assertEqual(logs.output, ["INFO:msbot.consent:diagnostic recording consent given"])

    def test_yes_switches_recording_on_in_a_release_build(self):
        with mock.patch.object(sys, "frozen", True, create=True):      # the real settings model enforces release
            m = SettingsModel(diagnostic_recording=release.recording_default())
            self.assertFalse(m.diagnostic_recording)
            with self.assertRaises(PermissionError):
                m.set("diagnostic_recording", True)                     # not without the user's consent
            s = ConsentService(m, self.root, env=self.env, clock=Clock())
            self.assertTrue(s.disclosure().release)
            seen = []
            r = s.request(lambda d: seen.append(d) or True)
            self.assertTrue(r.granted); self.assertTrue(m.diagnostic_recording)
            self.assertIsInstance(seen[0], Disclosure)
            st = s.state()
            self.assertEqual((st.status, st.at, st.recording, st.required), (GIVEN, 101.0, True, True))
            self.assertEqual(s.request(mock.Mock(side_effect=AssertionError)).reason, "already on")   # not asked again

    def test_the_env_parameter_selects_the_release_configuration_too(self):
        s = self.service(env={**self.env, release.RELEASE_ENV: "1"}, frozen=False)
        self.assertTrue(s.disclosure().release); self.assertTrue(s.state().required)
        self.assertTrue(s.request(lambda d: True).granted); self.assertTrue(self.settings.diagnostic_recording)

    def test_withdraw(self):
        s = self.service(); s.request(lambda d: True)
        with self.assertLogs("msbot.consent", "INFO") as logs:
            self.assertTrue(s.withdraw())
        self.assertEqual(logs.output, ["INFO:msbot.consent:diagnostic recording consent withdrawn"])
        self.assertFalse(self.settings.diagnostic_recording)
        st = s.state(); self.assertEqual((st.status, st.recording), (WITHDRAWN, False))
        with self.assertNoLogs("msbot.consent", "INFO"):
            self.assertFalse(s.withdraw())                              # already off: no event
        self.assertTrue(s.request(lambda d: True).granted)               # the user may consent again
        self.assertEqual(s.state().status, GIVEN)

    def test_switched_off_elsewhere_is_reported_as_withdrawn(self):
        s = self.service(); s.request(lambda d: True)
        self.settings.set("diagnostic_recording", False)               # e.g. a widget bound to the setting
        with self.assertLogs("msbot.consent", "INFO") as logs:
            st = s.state()
        self.assertEqual((st.status, st.recording), (WITHDRAWN, False)); self.assertEqual(len(logs.output), 1)
        with self.assertNoLogs("msbot.consent", "INFO"):
            s.state()                                                   # one event, logged once

    def test_not_asked_at_first_and_consent_is_for_this_session_only(self):
        s = self.service()
        st = s.state(); self.assertEqual((st.status, st.at, st.reason, st.recording), (NOT_ASKED, None, "", False))
        before = self.listing()
        s.request(lambda d: True); s.state(); s.withdraw(); s.disclosure()
        self.assertEqual(self.listing(), before)                        # the service writes nothing to disk
        fresh = SettingsModel(diagnostic_recording=release.recording_default(self.env, frozen=True))
        self.assertFalse(fresh.diagnostic_recording)                    # the next start: off, not asked
        self.assertEqual(self.service(settings=fresh).state().status, NOT_ASKED)
        self.assertFalse(any(hasattr(SettingsModel, n) for n in ("save", "load", "to_json")))

    def test_no_environment_variable_gives_consent(self):
        env = {**self.env, **EVERY_RECORDING_VARIABLE}
        m = SettingsModel(diagnostic_recording=release.recording_default(env, frozen=True))
        s = self.service(settings=m, env=env)
        st = s.state(); self.assertEqual((st.status, st.recording, st.required), (NOT_ASKED, False, True))
        for value in sorted(set(EVERY_RECORDING_VARIABLE.values())):   # a variable's value as the answer is not a yes
            self.assertFalse(s.request(lambda d, v=value: v).granted)
        self.assertFalse(m.diagnostic_recording)

    def test_development_and_lab_need_no_question(self):
        m = SettingsModel(diagnostic_recording=release.recording_default({}, frozen=False))
        s = self.service(settings=m, env={}, frozen=False)
        self.assertTrue(m.diagnostic_recording); self.assertFalse(s.state().required)
        self.assertEqual(s.request(mock.Mock(side_effect=AssertionError)).reason, "already on")


class TestDisclosure(_Base):
    def test_values_equal_the_release_limits_and_budget(self):
        self.put("farm_runs/r/frames/a.jpg", 3000)
        d = self.service().disclosure()
        self.assertEqual(dict(d.limits), release.recording_limits({}, frozen=True))
        self.assertEqual(d.budget_bytes, release.RECORDING_BUDGET_BYTES)
        self.assertEqual((d.used_bytes, d.free_bytes), (3000, release.RECORDING_BUDGET_BYTES - 3000))
        self.assertEqual((d.room, d.room_detail), release.recording_room(self.root, self.env, frozen=True))
        self.assertEqual(d.folders, release.RECORDING_FOLDERS)
        self.assertEqual(d.location, "%LOCALAPPDATA%\\" + release.APP_DIR_NAME + "\\data_maps")
        text = d.text()
        for bound in release.RECORDING_LIMITS.values():
            self.assertIn(f"{bound:,}", text)
        for words in ("game window", "never saved", "never deletes", "To withdraw", "this program session only",
                      f"{release.RECORDING_BUDGET_BYTES / 2 ** 20:,.0f} MB", *release.RECORDING_FOLDERS):
            self.assertIn(words, text)

    def test_a_full_budget_is_stated(self):
        self.put("farm_runs/r/frames/a.jpg", 5000)
        with mock.patch.object(release, "RECORDING_BUDGET_BYTES", 4000):
            d = self.service().disclosure()
        self.assertEqual((d.room, d.free_bytes), (False, 0)); self.assertIn("No new recording can start now", d.text())

    def test_development_and_lab_have_no_limits_or_budget(self):
        d = self.service(env={}, frozen=False, root=release.SOURCE_ROOT / "data_maps").disclosure()
        self.assertEqual((d.release, d.limits, d.budget_bytes, d.free_bytes, d.room), (False, None, None, None, True))
        self.assertEqual(d.location, "<program folder>\\data_maps")
        self.assertIn("none (development / lab configuration)", d.text())

    def test_no_personal_data(self):
        for root in (self.root, self.d / "elsewhere"):
            d = self.service(root=root).disclosure()
            blob = repr(d) + d.text()
            for private in (str(self.d), str(self.local), str(Path.home())):
                self.assertNotIn(private, blob)
        self.assertEqual(d.location, "the program's data folder")
        with self.assertRaises(dataclasses.FrozenInstanceError):
            d.room = True


class TestTokenNotReachable(_Base):
    def reachable(self, obj, depth=3, seen=None):
        """Every object reachable from obj through attributes, dataclass fields and containers (not modules)."""
        seen = set() if seen is None else seen
        if id(obj) in seen or depth < 0 or type(obj).__name__ == "module":
            return
        seen.add(id(obj)); yield obj
        if isinstance(obj, dict):
            kids = list(obj.keys()) + list(obj.values())
        elif isinstance(obj, (list, tuple, set, frozenset)):
            kids = list(obj)
        else:
            kids = list(getattr(obj, "__dict__", {}).values())
            if dataclasses.is_dataclass(obj):
                kids += [getattr(obj, f.name) for f in dataclasses.fields(obj)]
        for k in kids:
            yield from self.reachable(k, depth - 1, seen)

    def test_the_service_never_carries_the_token(self):
        s = self.service(); asked = []
        results = [s.request(lambda *a, **k: asked.append((a, k)) or True), s.state(), s.withdraw(), s.state(),
                   s.disclosure()]
        for obj in (s, *results, *asked):
            self.assertFalse(any(o is release.USER_CONSENT for o in self.reachable(obj)), obj)
        self.assertEqual([type(a[0][0]) for a in asked], [Disclosure])  # the question gets the disclosure only
        self.assertEqual(asked[0][1], {})
        self.assertFalse(any(v is release.USER_CONSENT for v in vars(consent).values()))
        self.assertFalse(any(v is release.USER_CONSENT for v in vars(ConsentService).values()))


class TestNoUiImport(unittest.TestCase):
    def test_importing_the_consent_module_loads_no_ui_framework(self):
        code = ("import sys, msbot.consent; print(','.join(sorted(m for m in sys.modules if m.split('.')[0] in "
                "('PySide6', 'shiboken6', 'PyQt5', 'PyQt6', 'qfluentwidgets', 'tkinter'))))")
        out = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT), capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), "")


if __name__ == "__main__":
    unittest.main()
