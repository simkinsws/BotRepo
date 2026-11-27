"""Read-only React preview (proof of concept): opt-in only, one-way status bridge built from status.build, reads
never change the bot, the page has no channel back. Offline: synthetic scene, no game, no input."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from tests.test_modern_ui import HAVE  # noqa: E402
from msbot.ui import react_preview as RP  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]

if HAVE:
    from msbot.config import ConfigStore
    from msbot.ui.modern import status as ST
    from msbot.ui.modern.window import ModernWindow
    from tests import synthetic as S
    from tests.test_ui import Loop, pump


class TestOptIn(unittest.TestCase):
    def test_off_by_default_and_web_engine_never_loaded(self):
        env = {k: v for k, v in os.environ.items() if k != RP.ENV}
        code = ("import sys; import msbot.modern_app, msbot.ui.modern.window; from msbot.ui import react_preview as r; "
                "print(r.prepare(), r.build_dir(), any(m.startswith('PySide6.QtWebEngine') for m in sys.modules))")
        r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.stdout.strip().splitlines()[-1], "False None False", r.stderr[-2000:])

    def test_log_lines_are_parsed(self):
        self.assertEqual(RP.parse_log("18:38:27 WARNING msbot.farm: HP 38% - close"), ["18:38:27", "WARNING", "HP 38% - close"])
        self.assertEqual(RP.parse_log("odd line"), ["", "INFO", "odd line"])

    def test_js_payload_is_a_plain_literal(self):
        js = RP.to_js({"a": "x y</script>", "b": [1, None]})
        self.assertTrue(js.isascii())
        self.assertEqual(json.loads(js[js.index("(") + 1:-1]), {"a": "x y</script>", "b": [1, None]})


@unittest.skipUnless(HAVE, "QFluentWidgets not installed")
class TestSnapshot(unittest.TestCase):
    def setUp(self):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        st = ConfigStore(d); st.save_profile(S.profile())
        self.w = ModernWindow(st, source_factory=lambda: Loop(S.scene(char=(640, 400, "left")))); self.addCleanup(self.w.close)
        self.c = self.w.classic

    def test_snapshot_is_the_status_build_view(self):
        self.c.start(); pump(lambda: self.c.worker.latest() is not None, 5)
        s = RP.snapshot(self.w, 7)
        rt = lambda x: json.loads(json.dumps(x))                               # noqa: E731  (tuples become lists)
        self.assertEqual(rt(s["view"]), rt(asdict(self.w.dashboard.view())))   # exactly the existing model
        self.assertEqual([t["key"] for t in s["view"]["tiles"]], ["game", "character", "monsters", "hp", "map", "area"])
        self.assertEqual(s["seq"], 7); self.assertEqual(s["mode"], self.c.farm.mode.currentData())
        self.assertIsInstance(ST.build(True, None, None, None, None), ST.View)
        self.c.stop()

    def test_snapshot_never_changes_the_bot(self):
        c, f = self.c, self.c.farm
        c.start(); pump(lambda: c.worker.latest() is not None, 5)

        def boom(*a, **k):
            raise AssertionError("the preview called a command")
        state = lambda: (f.mode.currentIndex(), f.watching.isChecked(), f.estop.latched, f.loop, c.worker.running,  # noqa: E731
                         c.overlay_chk.isChecked(), f.cfg, c.profile.name)
        before = state()
        saved = {}
        for obj, names in ((f, ("start_farm", "stop_farm", "reset_estop", "set_bound", "clear_bounds", "save", "push")),
                           (f.estop, ("trigger", "reset", "start_hotkey", "stop_hotkey")),
                           (c, ("start", "stop", "save_profile", "set_overlay", "set_geometry", "calibrate"))):
            for n in names:
                saved[(obj, n)] = getattr(obj, n); setattr(obj, n, boom)
        try:
            for i in range(20):
                RP.snapshot(self.w, i)
        finally:
            for (obj, n), v in saved.items():
                setattr(obj, n, v)
        self.assertEqual(state(), before)
        c.stop()


@unittest.skipUnless(HAVE, "QFluentWidgets not installed")
class TestPage(unittest.TestCase):
    def test_page_receives_status_and_has_no_way_back(self):
        r = subprocess.run([sys.executable, "-m", "tests.react_preview_probe"], cwd=ROOT, capture_output=True, text=True,
                           timeout=180)
        line = [x for x in r.stdout.splitlines() if x.startswith("PROBE ")]
        self.assertTrue(line, r.stdout[-1500:] + r.stderr[-3000:])
        p = json.loads(line[-1][6:])
        self.assertTrue(p["opened"])
        self.assertGreaterEqual(p["got"], 3)                                   # ~4 per second
        self.assertEqual(p["last_headline"], p["py_headline"])
        self.assertFalse(p["web_channel"]); self.assertEqual(p["qt_object"], "undefined")
        self.assertEqual(p["window_open"], "null")
        self.assertTrue(p["url_unchanged"]); self.assertTrue(any("win.ini" in u for u in p["refused"]))
        self.assertIn("READ-ONLY", p["title"])
        self.assertLess(p["tick_ms_p95"], 25.0)                                # main-thread cost per push
        self.assertTrue(p["closed_with_window"])


if __name__ == "__main__":
    unittest.main()
