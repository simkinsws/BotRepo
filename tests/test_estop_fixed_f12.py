"""S4 fixed F12 (owner decision B1, 2026-12-10): the emergency stop hotkey is ALWAYS F12 (msbot.farm.input.ESTOP_VK);
farm.json's estop_vk no longer drives it. Proposal C1 + C2 and its independent review (SAFE WITH CHANGES, m1-m4, n2,
n3, n5): C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/poc_out/overnight_2026-12-10/ESTOP_VK_CORRECTION_PROPOSAL.md and
ESTOP_VK_PROPOSAL_REVIEW.md.

OFFLINE ONLY: temporary data folders, offscreen Qt, the existing fakes of tests/test_farm_guard (Walk),
tests/test_rb8_prepare (the R-B8 wait) and tests/test_f13_app_wiring (Smart Patrol). The F12 poller in these tests reads
a fake key state, never the OS's; no key is ever sent.

- T1  load_farm: every stored value loads as F12 with the edges, keys, potions and map scale kept; ONE warning for a
      differing value (the value for an int, only the type otherwise); a bad value + an invalid potion setting runs the
      potion fallback (m4); the value never reaches either FarmConfig construction.
- T2  validate() refuses anything but the int 0x7B; a save after a bad load writes "estop_vk": 123 as an int (n5);
      copy_base_profile and maplib.build_profile never carry a bad value.
- T3  (m3) a bad value written as RAW JSON into the file the window loads: Walk, the R-B8 wait and Smart Patrol all
      poll 0x7B. C1 alone (a bad value put in memory): the wait polls 0x7B; Walk and Smart Patrol are refused at the
      validate step with no poller started.
- T4  start_hotkey() and start_hotkey(ESTOP_VK) poll 0x7B (user32's GetAsyncKeyState faked for this module only).
- T5  (m1, m2) source scan of msbot/ and tools/: no estop_vk read outside msbot/farm/config.py except the two by-name
      copy lists; exactly 5 start_hotkey calls, each passing exactly ESTOP_VK imported from msbot.farm.input."""
import ast
import ctypes
import json
import os
import shutil
import tempfile
import time
import types
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from msbot import map_settings as MS  # noqa: E402
from msbot import maplib  # noqa: E402
from msbot.config import ConfigStore, copy_base_profile  # noqa: E402
from msbot.farm import config as CFG  # noqa: E402
from msbot.farm import input as inp  # noqa: E402
from msbot.farm.config import FarmConfig, load_farm, save_farm  # noqa: E402
from msbot.farm.input import EmergencyStop  # noqa: E402
from tests import synthetic as S  # noqa: E402
from tests import test_f13_app_wiring as F13  # noqa: E402
from tests import test_farm_guard as FG  # noqa: E402
from tests import test_farm_ui as FUI  # noqa: E402
from tests import test_rb8_prepare as RP  # noqa: E402
from tests.test_ui import pump  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
F12 = 0x7B                     # the expected vk, written out: these tests also run on the code before the fix (base proof)
BAD = 0x41                                                # 'A': a key the player uses
REFUSED = "always F12"                                     # validate()'s refusal text (a part of it)
EDGES = dict(left_bound=10.0, right_bound=50.0, left_bound_y=30.0, right_bound_y=30.0)
KEEP = dict(EDGES, key_attack="z", hp_potion_key="delete", hp_potion_pct=55.0, mp_potion_key="end", mp_potion_pct=25.0,
            screen_px_per_minimap_px=15.5, scale_samples=9)


def write_raw(path, data):
    """The file as another program (or a hand edit) would leave it: raw JSON, never through save_farm."""
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def stored(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def record_f12(es, calls=None):
    """es.start_hotkey replaced by a recorder of the vk each caller passes. The REAL poller is started on a fake key
    state (never the OS's), so the harnesses' f12_on() / stop_hotkey work as before. calls: a harness's call list."""
    vks = []

    def start(vk="(no vk passed)"):
        vks.append(vk)
        if calls is not None:
            calls.append("F12.start")
        EmergencyStop.start_hotkey(es, vk, is_pressed=lambda: False)
    es.start_hotkey = start
    return vks


def estop_warnings(logs):
    return [r.getMessage() for r in logs.records if "emergency stop key" in r.getMessage()]


class _Dir(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.d, True)


class TestT1Load(_Dir):
    def load(self, value):
        data = dict(KEEP) if value is ... else dict(KEEP, estop_vk=value)
        write_raw(self.d / "farm.json", data)
        return load_farm(self.d)

    def assert_kept(self, c, potions=True):
        self.assertEqual((c.left_bound, c.right_bound, c.left_bound_y, c.right_bound_y), (10.0, 50.0, 30.0, 30.0))
        self.assertEqual((c.key_attack, c.screen_px_per_minimap_px, c.scale_samples), ("z", 15.5, 9))
        if potions:
            self.assertEqual((c.hp_potion_key, c.hp_potion_pct, c.mp_potion_key, c.mp_potion_pct),
                             ("delete", 55.0, "end", 25.0))

    def test_absent_and_f12_load_as_f12_without_a_warning(self):
        for value in (..., F12):
            with self.subTest(value=value), self.assertNoLogs("msbot.farm", "WARNING"):
                c = self.load(value)
                self.assertEqual(c.estop_vk, F12); self.assertIs(type(c.estop_vk), int)
                self.assert_kept(c)
        self.assertEqual(FarmConfig().estop_vk, F12)
        self.assertEqual(load_farm(self.d / "no such folder").estop_vk, F12)

    def test_every_other_stored_value_loads_as_f12_with_one_warning(self):
        ints = (0, -1, 300, 2 ** 40, 0x11, BAD)
        others = (None, "F12", 1.5, True, "0x7B", 123.0, [123], {"vk": 123})
        for value in ints + others:
            with self.subTest(value=value), self.assertLogs("msbot.farm", "WARNING") as logs:
                c = self.load(value)
                self.assertEqual(c.estop_vk, F12); self.assertIs(type(c.estop_vk), int)
                self.assert_kept(c)
            warned = estop_warnings(logs)
            self.assertEqual(len(warned), 1, logs.output)
            self.assertEqual(len(logs.records), 1, logs.output)          # nothing else: no fallback, no defaults
            self.assertIn("always F12", warned[0])
            if type(value) is int:                                        # n3: the value itself for an int
                self.assertIn(f" {value} is ignored", warned[0])
            else:                                                         # ... only the type otherwise
                self.assertIn(f"of type {type(value).__name__} is ignored", warned[0])
                if isinstance(value, str):
                    self.assertNotIn(value, warned[0].replace("always F12", ""))

    def test_a_bad_value_and_an_invalid_potion_setting_run_the_potion_fallback(self):
        """m4: the potion fallback runs (potions off), edges and keys kept, F12, and the log shows the potion error -
        never 'unreadable; using defaults'. The value reaches neither FarmConfig construction."""
        seen = []

        class Spy(FarmConfig):
            def __init__(self, **kw):
                seen.append(dict(kw)); super().__init__(**kw)
        write_raw(self.d / "farm.json", dict(KEEP, hp_potion_pct=10.0, estop_vk=BAD))   # 10 % <= the 30 % HP stop
        with mock.patch.object(CFG, "FarmConfig", Spy), self.assertLogs("msbot.farm", "WARNING") as logs:
            c = load_farm(self.d)
        self.assertEqual(c.estop_vk, F12)
        self.assert_kept(c, potions=False)
        self.assertEqual((c.hp_potion_key, c.mp_potion_key), ("", ""))                # potions off
        text = "\n".join(logs.output)
        self.assertIn("potion settings invalid", text); self.assertNotIn("unreadable", text)
        self.assertEqual(len(estop_warnings(logs)), 1, text)
        self.assertEqual(len(seen), 2, seen)                                           # both constructions ran ...
        self.assertTrue(all("estop_vk" not in kw for kw in seen), seen)                 # ... without the value

    def test_a_bad_value_alone_reaches_no_construction(self):
        seen = []

        class Spy(FarmConfig):
            def __init__(self, **kw):
                seen.append(dict(kw)); super().__init__(**kw)
        write_raw(self.d / "farm.json", dict(KEEP, estop_vk=BAD))
        with mock.patch.object(CFG, "FarmConfig", Spy), self.assertLogs("msbot.farm", "WARNING"):
            c = load_farm(self.d)
        self.assertEqual(c.estop_vk, F12); self.assert_kept(c)
        self.assertEqual(len(seen), 1); self.assertNotIn("estop_vk", seen[0])


class TestT2ValidateSaveCopy(_Dir):
    def test_validate_refuses_anything_but_the_int_f12(self):
        self.assertEqual(FarmConfig(estop_vk=F12).validate().estop_vk, F12)
        for value in (BAD, "0x7B", True, 123.0, None, 0):
            with self.subTest(value=value), self.assertRaises(ValueError) as e:
                FarmConfig(estop_vk=value).validate()
            self.assertIn(REFUSED, str(e.exception))

    def test_save_farm_refuses_a_bad_value_and_writes_nothing(self):
        with self.assertRaises(ValueError):
            save_farm(self.d, FarmConfig(estop_vk=BAD))
        self.assertFalse((self.d / "farm.json").exists())

    def test_a_save_after_a_bad_load_writes_f12_as_an_int(self):
        """n5: the format stays (0.1.4 reads it on a rollback): "estop_vk": 123, an int."""
        write_raw(self.d / "farm.json", dict(KEEP, estop_vk=BAD))
        with self.assertLogs("msbot.farm", "WARNING"):
            save_farm(self.d, load_farm(self.d))
        raw = stored(self.d / "farm.json")
        self.assertIn("estop_vk", raw)
        self.assertEqual(raw["estop_vk"], 123); self.assertIs(type(raw["estop_vk"]), int)
        self.assertEqual((raw["key_attack"], raw["left_bound"], raw["hp_potion_key"]), ("z", 10.0, "delete"))

    def test_copy_base_profile_never_carries_a_bad_value(self):
        st = ConfigStore(self.d); src = S.profile(name="src"); st.save_profile(src)
        write_raw(st.profiles_dir / "src" / "farm.json", dict(KEEP, estop_vk=BAD))
        with self.assertLogs("msbot.farm", "WARNING"):
            copy_base_profile(st, src, "copy")
        raw = stored(st.profiles_dir / "copy" / "farm.json")
        self.assertEqual(raw["key_attack"], "z")                                      # the copy happened
        self.assertEqual(raw["estop_vk"], 123); self.assertIs(type(raw["estop_vk"]), int)

    def test_a_new_map_set_up_never_carries_a_bad_value(self):
        st = ConfigStore(self.d / "data_lab")
        st.save_profile(S.profile(name="mine", monsters=()), character_time=1.0)
        write_raw(st.profiles_dir / "mine" / "farm.json", dict(KEEP, estop_vk=BAD))
        pack = next(p for p in maplib.load_packs() if p.id == "henesys_hunting_ground_1")
        with self.assertLogs("msbot.farm", "WARNING"):
            maplib.build_profile(st, pack)
        raw = stored(st.profiles_dir / pack.id / "farm.json")
        self.assertEqual(raw["key_attack"], "z")                                      # the user's keys were copied
        self.assertEqual(raw["estop_vk"], 123); self.assertIs(type(raw["estop_vk"]), int)


class TestT3WalkStart(FUI._Base):
    """Walk (movement only) through tests/test_farm_guard's harness."""
    ready = FG.TestApplicationGuard.ready

    def test_a_bad_value_in_the_loaded_file_still_polls_f12(self):
        write_raw(self.store.profiles_dir / "test" / "farm.json", {"estop_vk": BAD})   # the file the window loads
        w = self.ready()
        es = w.farm.estop; self.addCleanup(es.stop_hotkey)
        vks = record_f12(es)
        with mock.patch(FG.KEYBOARD):
            w.farm.start_farm()
            self.assertEqual(vks, [F12])
            self.assertTrue(w.farm.loop.snapshot().running, self.warned.call_args)
            self.assertEqual(w.farm.cfg.estop_vk, F12)
            w.stop()

    def test_c1_alone_a_bad_value_in_memory_is_refused_before_any_poller(self):
        w = self.ready()
        es = w.farm.estop; self.addCleanup(es.stop_hotkey)
        vks = record_f12(es)
        w.farm.cfg = replace(w.farm.cfg, estop_vk=BAD)
        with mock.patch(FG.KEYBOARD) as kb:
            w.farm.start_farm()
            kb.assert_not_called()
        self.assertIn(REFUSED, self.warned.call_args[0][0])
        self.assertEqual(vks, []); self.assertIsNone(es._poller)
        self.assertIsNone(w.farm.loop); self.assertEqual(self.guards, []); self.assertIsNone(w.farm.guard)


class TestT3WaitStart(RP._Prep):
    """The R-B8 wait (tests/test_rb8_prepare's harness), then the Smart Patrol start it leads to."""

    def test_a_bad_value_in_the_loaded_file_still_polls_f12(self):
        write_raw(self.store.profiles_dir / "test" / "farm.json", {"estop_vk": BAD})   # the file the window loads
        w, f = self.prepared(gate=self.gate)
        vks = record_f12(f.estop, self.calls)
        f.start_farm()
        self.assertIsNotNone(f._rb8_wait)
        self.assertEqual(vks, [F12])                                                   # the wait watches F12
        self.gate.set()
        self.assertTrue(pump(lambda: self.runs and self.runs[-1].snapshot().running, 5), self.calls)
        self.assertEqual(vks, [F12, F12])                                              # then the run's own start
        f.stop_farm()

    def test_c1_alone_the_wait_polls_f12_and_the_start_is_refused_at_validate(self):
        w, f = self.prepared(gate=self.gate)
        vks = record_f12(f.estop, self.calls)
        f.cfg = replace(f.cfg, estop_vk=BAD)
        f.start_farm()
        self.assertIsNotNone(f._rb8_wait)
        self.assertEqual(vks, [F12])
        self.gate.set()
        self.assertTrue(pump(lambda: f._rb8_wait is None and self.warned.called, 5), self.calls)
        self.assertIn(REFUSED, self.warned.call_args[0][0])
        self.assertEqual(vks, [F12])                                                   # no second poller
        self.assertEqual(self.runs, []); self.nothing_built()


class TestT3SmartPatrolStart(F13._Panel):
    """Smart Patrol with input (tests/test_f13_app_wiring's harness)."""

    def test_a_bad_value_in_the_maps_settings_file_still_polls_f12(self):
        w = self.make()
        f = MS.folder(self.store, F13.FSOE) / "farm.json"
        write_raw(f, dict(stored(f), estop_vk=BAD))                                    # the map's own settings file
        w.use_map_settings(F13.FSOE, linked=False)                                     # ... the file the window loads
        vks = record_f12(w.farm.estop, self.calls)
        run = self.started()
        self.assertEqual(vks, [F12])
        self.assertEqual(w.farm.cfg.estop_vk, F12)
        self.assertIs(w.farm.loop, run)
        w.farm.stop_farm()

    def test_c1_alone_a_bad_value_in_memory_is_refused_before_anything(self):
        w = self.make()
        vks = record_f12(w.farm.estop, self.calls)
        w.farm.cfg = replace(w.farm.cfg, estop_vk=BAD)
        self.calls.clear()
        w.farm.start_farm()
        self.assertIn(REFUSED, self.warned.call_args[0][0])
        self.assertEqual(vks, []); self.assertEqual(self.calls, [])                    # before the lab verification
        self.assertEqual(self.runs, []); self.nothing_built()


class TestT4Poller(unittest.TestCase):
    def polled(self, *args):
        """The vks GetAsyncKeyState is asked for, through a fake user32 seen by msbot.farm.input only."""
        asked, real = [], ctypes.WinDLL

        def gaks(vk):
            asked.append(vk); return 0

        def windll(name, *a, **k):
            if str(name).lower().startswith("user32"):
                return types.SimpleNamespace(GetAsyncKeyState=gaks)
            return real(name, *a, **k)
        fake = types.SimpleNamespace(**{k: getattr(ctypes, k) for k in dir(ctypes) if not k.startswith("__")})
        fake.WinDLL = windll
        es = EmergencyStop()
        with mock.patch.object(inp, "ctypes", fake):
            es.start_hotkey(*args)
        self.addCleanup(es.stop_hotkey)
        end = time.monotonic() + 2.0
        while len(asked) < 3 and time.monotonic() < end:
            time.sleep(0.01)
        es.stop_hotkey(); es._poller.join(1.0)
        self.assertFalse(es._poller.is_alive())
        return asked

    def test_the_default_and_the_constant_poll_f12(self):
        self.assertEqual(inp.ESTOP_VK, F12)
        for args in ((), (inp.ESTOP_VK,)):
            with self.subTest(args=args):
                asked = self.polled(*args)
                self.assertGreaterEqual(len(asked), 3); self.assertEqual(set(asked), {0x7B})

    def test_the_signature_default_is_the_constant(self):
        import inspect
        self.assertIs(inspect.signature(EmergencyStop.start_hotkey).parameters["vk"].default, inp.ESTOP_VK)


class TestT5SourceScan(unittest.TestCase):
    """m1 / m2: a source scan of msbot/ and tools/ (every .py file)."""
    COPY_LISTS = {"msbot/config.py", "msbot/maplib.py"}           # by-name copies of the (always-F12) loaded value

    @staticmethod
    def sources():
        for top in ("msbot", "tools"):
            for p in sorted((ROOT / top).rglob("*.py")):
                if "__pycache__" not in p.parts:
                    yield p.relative_to(ROOT).as_posix(), ast.parse(p.read_text(encoding="utf-8"), str(p))

    def test_nothing_reads_estop_vk_outside_the_farm_config(self):
        attr, names = [], []
        for rel, tree in self.sources():
            if rel == "msbot/farm/config.py":                              # the field, validate() and load_farm's drop
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Attribute) and node.attr == "estop_vk":
                    attr.append(f"{rel}:{node.lineno}")
                if isinstance(node, ast.Constant) and node.value == "estop_vk":
                    names.append(rel)
        self.assertEqual(attr, [])
        self.assertEqual(sorted(set(names)), sorted(self.COPY_LISTS))       # the two copy lists, nothing else
        self.assertEqual(len(names), 2, names)

    def test_every_start_hotkey_call_passes_exactly_the_constant(self):
        calls, imports = [], {}
        for rel, tree in self.sources():
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                        and node.func.attr == "start_hotkey":
                    ok = (len(node.args) == 1 and not node.keywords and isinstance(node.args[0], ast.Name)
                          and node.args[0].id == "ESTOP_VK")
                    calls.append((f"{rel}:{node.lineno}", ok))
                if isinstance(node, ast.ImportFrom) and any(a.name == "ESTOP_VK" for a in node.names):
                    a = next(a for a in node.names if a.name == "ESTOP_VK")
                    imports.setdefault(rel, set()).add((node.module, node.level, a.asname))
        self.assertEqual(len(calls), 5, calls)
        self.assertEqual([c for c, ok in calls if not ok], [], calls)
        for rel in {c.split(":")[0] for c, _ in calls}:                   # the name IS the constant of farm.input
            self.assertEqual(len(imports.get(rel, ())), 1, (rel, imports.get(rel)))
            module, level, asname = next(iter(imports[rel]))
            self.assertIsNone(asname)
            self.assertTrue((level == 0 and module == "msbot.farm.input") or (level == 2 and module == "farm.input"),
                            (rel, module, level))
        self.assertEqual(sorted({c.split(":")[0] for c, _ in calls}),
                         ["msbot/ui/farm_panel.py", "tools/movement_test.py", "tools/smart_patrol_session.py"])


if __name__ == "__main__":
    unittest.main()
