"""T-1 (Dashboard display honesty, 2026-12-09): the run's state words, icons and the stale limit moved from
msbot/ui/overlay_hud.py into the pure msbot/ui/run_words.py, which the Dashboard's status model also imports.

Identity check for the accepted Overlay V2: the values below are copied from overlay_hud.py at 6c2a34f (before the
move). The overlay must use exactly these values and the very same objects as run_words, and its rendering inputs
(state_word, the icon set, freshness() / aged() at the stale limit) must be unchanged. Offline; no game, no input."""
import os
import subprocess
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from msbot.ui import run_words as RW  # noqa: E402

try:
    from msbot.ui import overlay_hud as V
    HAVE_QT = True
except ImportError:                                           # pragma: no cover - PySide6 missing
    HAVE_QT = False

# ---- overlay_hud.py at 6c2a34f, verbatim
STALE_S_6C2A34F = 0.80
STATE_WORD_6C2A34F = {"ATTACK": "ATTACKING", "APPROACH": "CHASING", "WAIT": "WAITING", "SEARCH": "SEARCHING",
                      "TRAVEL": "TRAVELING", "JUMP": "TRAVELING", "CLIMB": "CLIMBING", "RECOVER": "RECOVERING",
                      "LOCATED": "HIDDEN", "PAUSED": "PAUSED", "LATCHED": "STOPPED", "STOPPED": "STOPPED",
                      "-": "STARTING"}
STATE_ICON_6C2A34F = {"ATTACK": "swords", "APPROACH": "crosshair", "WAIT": "circle-dashed", "SEARCH": "scan-search",
                      "TRAVEL": "footprints", "JUMP": "footprints", "CLIMB": "arrow-up-down", "RECOVER": "rotate-ccw",
                      "LOCATED": "ghost", "PAUSED": "pause", "LATCHED": "octagon-x", "STOPPED": "octagon-x",
                      "-": "play"}
OTHER_STATE_6C2A34F = "ACTIVE"
OK_STATUS_6C2A34F = ("ok", "partial", "OK", "TOO_MANY")
ICONS_6C2A34F = sorted(set(STATE_ICON_6C2A34F.values()) | {"activity", "crosshair", "scan-search", "timer",
                                                           "circle-dashed", "heart", "droplet", "triangle-alert", "eye"})


class TestRunWords(unittest.TestCase):
    def test_values_are_the_overlays_values(self):
        self.assertEqual(RW.STALE_S, STALE_S_6C2A34F)
        self.assertEqual(RW.STATE_WORD, STATE_WORD_6C2A34F)
        self.assertEqual(RW.STATE_ICON, STATE_ICON_6C2A34F)
        self.assertEqual(RW.OTHER_STATE, OTHER_STATE_6C2A34F)
        for k, w in STATE_WORD_6C2A34F.items():
            self.assertEqual(RW.state_word(k), w)
        self.assertEqual(RW.state_word("SOMETHING_NEW"), OTHER_STATE_6C2A34F)

    def test_pure_no_qt(self):
        """run_words and the status model import without PySide6 (the reason for the move)."""
        root = Path(__file__).resolve().parents[1]
        code = ("import sys, msbot.ui.run_words, msbot.ui.shell.status_view; "
                "print('PySide6' in sys.modules)")
        out = subprocess.run([sys.executable, "-c", code], cwd=root, capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), "False")


@unittest.skipUnless(HAVE_QT, "PySide6 not installed")
class TestOverlayUnchanged(unittest.TestCase):
    def test_the_overlay_uses_the_shared_objects(self):
        self.assertIs(V.STATE_WORD, RW.STATE_WORD)
        self.assertIs(V.STATE_ICON, RW.STATE_ICON)
        self.assertIs(V.state_word, RW.state_word)
        self.assertEqual((V.STALE_S, V.OTHER_STATE), (STALE_S_6C2A34F, OTHER_STATE_6C2A34F))

    def test_the_overlays_other_values_and_icon_set_are_unchanged(self):
        self.assertEqual(V.ICONS, ICONS_6C2A34F)
        self.assertEqual(V.OK_STATUS, OK_STATUS_6C2A34F)
        self.assertEqual((V.FRESH_MAX_S, V.FRESH_BACK_S, V.FUTURE_TOL_S, V.NO_PICTURE_T), (0.60, 0.55, 0.05, -1e9))

    def test_rendering_inputs_at_the_stale_limit_are_unchanged(self):
        self.assertEqual(V.freshness(0.80, True), "delayed")                 # exactly the limit: not stale
        self.assertEqual(V.freshness(0.8001, True), "stale")
        self.assertEqual(V.freshness(0.30, True), "fresh")
        self.assertEqual(V.freshness(None, True), "unavailable")
        d = V.HudData(state="TRAVEL", target=("slime", 20), hp=50.0, mp=40.0, obs_t=10.0)
        self.assertIs(V.aged(d, 10.75), d)                                    # within the limit: unchanged
        old = V.aged(d, 10.85)
        self.assertEqual((old.target, old.hp, old.mp, old.old, old.state), (None, None, None, True, "TRAVEL"))
        self.assertEqual(V.state_word("JUMP"), "TRAVELING")
        self.assertEqual(V.state_word("SOMETHING_NEW"), "ACTIVE")


if __name__ == "__main__":
    unittest.main()
