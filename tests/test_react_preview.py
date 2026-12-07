"""msbot/ui/react_preview.py is a compatibility shim since V1 (2026-12-07): the React shell (msbot/ui/shell/host.py) is
the customer window, the former opt-in preview and its "primary" mode are gone. The window itself is tested by
tests/test_react_shell.py (subprocess probe). Offline: no game, no input."""
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from msbot.ui import react_preview as RP
from msbot.ui.shell import host as H

ROOT = Path(__file__).resolve().parents[1]


class TestShim(unittest.TestCase):
    def test_the_old_names_are_the_shell_helpers(self):
        for name in ("ENV", "JS_HEAP_MB", "build_dir", "prepare", "to_js"):
            self.assertIs(getattr(RP, name), getattr(H, name), name)
        for gone in ("open_preview", "primary", "PRIMARY_ENV", "ReactPreview"):
            self.assertFalse(hasattr(RP, gone), gone)

    def test_importing_it_loads_no_web_engine_and_no_developer_interface(self):
        code = ("import sys; import msbot.ui.react_preview; print(any(m.startswith('PySide6.QtWebEngine') for m in "
                "sys.modules), any(m.startswith(('qfluentwidgets', 'msbot.ui.modern')) for m in sys.modules))")
        env = {k: v for k, v in os.environ.items() if k != RP.ENV}
        r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.stdout.strip().splitlines()[-1], "False False", r.stderr[-2000:])

    def test_log_lines_are_parsed(self):
        self.assertEqual(RP.parse_log("18:38:27 WARNING msbot.farm: HP 38% - close"), ["18:38:27", "WARNING", "HP 38% - close"])
        self.assertEqual(RP.parse_log("odd line"), ["", "INFO", "odd line"])

    def test_js_payload_is_the_published_ascii_json(self):
        text = json.dumps({"a": "x y</script>", "b": [1, None]}, ensure_ascii=True)
        js = RP.to_js(text)
        self.assertTrue(js.isascii())
        self.assertEqual(json.loads(js[js.index("(") + 1:-1]), {"a": "x y</script>", "b": [1, None]})


if __name__ == "__main__":
    unittest.main()
