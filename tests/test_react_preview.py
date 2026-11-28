"""Read-only React preview (proof of concept): opt-in only; it shows what the read-only StatusService publishes; the page
has no channel back; stale data and the window lifecycle reach the page. Offline: synthetic scene, no game, no input."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from tests.test_modern_ui import HAVE  # noqa: E402
from msbot.ui import react_preview as RP  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


class TestOptIn(unittest.TestCase):
    def test_off_by_default_and_web_engine_never_loaded(self):
        env = {k: v for k, v in os.environ.items() if k != RP.ENV}
        code = ("import sys; import msbot.modern_app, msbot.ui.modern.window; from msbot.ui import react_preview as r; "
                "print(r.prepare(), r.build_dir(), any(m.startswith('PySide6.QtWebEngine') for m in sys.modules))")
        r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.stdout.strip().splitlines()[-1], "False None False", r.stderr[-2000:])

    def test_page_heap_cap_only_when_opted_in(self):
        base = {k: v for k, v in os.environ.items() if k not in (RP.ENV, "QTWEBENGINE_CHROMIUM_FLAGS")}
        code = "import os; from msbot.ui import react_preview as r; r.prepare(); print(os.environ.get('QTWEBENGINE_CHROMIUM_FLAGS'))"
        off = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=base, capture_output=True, text=True, timeout=120)
        on = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=dict(base, **{RP.ENV: tempfile.gettempdir()}),
                            capture_output=True, text=True, timeout=120)
        self.assertEqual(off.stdout.strip().splitlines()[-1], "None")
        self.assertIn(f"--max-old-space-size={RP.JS_HEAP_MB}", on.stdout)

    def test_log_lines_are_parsed(self):
        self.assertEqual(RP.parse_log("18:38:27 WARNING msbot.farm: HP 38% - close"), ["18:38:27", "WARNING", "HP 38% - close"])
        self.assertEqual(RP.parse_log("odd line"), ["", "INFO", "odd line"])

    def test_js_payload_is_the_published_ascii_json(self):
        import json as J
        text = J.dumps({"a": "x y</script>", "b": [1, None]}, ensure_ascii=True)
        js = RP.to_js(text)
        self.assertTrue(js.isascii())
        self.assertEqual(json.loads(js[js.index("(") + 1:-1]), {"a": "x y</script>", "b": [1, None]})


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
        self.assertIn("READ-ONLY", p["title"]); self.assertIn("no bot controls", p["title"])
        self.assertLess(p["tick_ms_p95"], 25.0)                                # main-thread cost per push
        self.assertTrue(p["closed_with_window"])
        self.assertTrue(p["seq_increasing"]); self.assertEqual(p["schema"], 1); self.assertEqual(p["fresh_first"], "live")
        self.assertEqual(p["fresh_frozen"], "stale"); self.assertEqual(p["fresh_after"], "live")   # stale data reaches the page
        self.assertEqual(p["subs_after_preview_close"], 0); self.assertFalse(p["timer_after_preview_close"])
        self.assertGreater(p["got_after_reopen"], 0)
        self.assertTrue(p["service_closed_with_window"]); self.assertTrue(p["loaded_after_refused_navigation"])
        self.assertEqual(p["map_messages"], 1)
        self.assertEqual(p["pages"], "alerts,diagnostics,farming,logs,maps,monsters,settings")   # the other screens' data arrives
        # from the page's own script: allowed / not allowed / malformed; injected code (no page source): rejected
        self.assertEqual(json.loads(p["replies"]), [[1, "ui.show", True], [2, "input.key", False], [None, None, False],
                                                    [None, None, False]])
        self.assertEqual(p["shown_page"], ["logs"]); self.assertTrue(p["farm_loop_after_commands"])
        self.assertIn('"reason"', p["map_ref"])


@unittest.skipUnless(HAVE, "QFluentWidgets not installed")
class TestPrimary(unittest.TestCase):
    def test_react_primary_window_lifecycle(self):
        """R1: React is the main window; the Qt window is the hidden fallback (user close = hide); a programmatic
        close (Change map) and closing React end the session as before."""
        r = subprocess.run([sys.executable, "-m", "tests.react_primary_probe"], cwd=ROOT, capture_output=True, text=True,
                           timeout=180)
        line = [x for x in r.stdout.splitlines() if x.startswith("PROBE ")]
        self.assertTrue(line, r.stdout[-1500:] + r.stderr[-3000:])
        p = json.loads(line[-1][6:])
        for k in ("qt_hidden_at_start", "react_visible", "primary", "quit_on_close", "qt_shown_by_command",
                  "user_close_only_hides", "programmatic_close_closes_both", "closing_react_stops_capture"):
            self.assertTrue(p[k], (k, p))
        self.assertIn("Walk modes: developer window only", p["title"])

    def test_not_primary_without_the_flag(self):
        env = {k: v for k, v in os.environ.items() if k not in (RP.ENV, RP.PRIMARY_ENV)}
        code = "from msbot.ui import react_preview as r; import os; print(r.primary())"
        out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=dict(env, MSBOT_REACT_PRIMARY="1"),
                             capture_output=True, text=True, timeout=60).stdout.strip().splitlines()[-1]
        self.assertEqual(out, "False")                                      # primary only together with the preview


if __name__ == "__main__":
    unittest.main()
