"""End-to-end integration on RECORDED lab video with a RECORDING keyboard (2026-12-02) - OFFLINE, real time.

The harness is tests/integration_rehearsal.py: real perception, map registration, the reference marker, the
production R-B8 thread, and the Smart Patrol session in its combat + potion configuration on the real InputEngine.
Nothing is ever sent; the lab session tool is not imported; no game, no grant.

Short runs here (the five-minute rehearsals are run by hand and reported in the context folder):
- the whole chain runs together and every key that reaches the keyboard respects the safety rules;
- a movement-only session never attacks and needs no monster picture;
- each injected failure ends in the designed stop, with its blocker record and ONE notice, every key released and
  nothing sent afterwards. The two 30 s perception-stall limits are shortened to 3 s here; the map limit (6 s) and
  the immediate stops are the real ones.
Skipped where the lab recordings, the lab profile or the R-B8 catalog are not available (they are outside Git)."""
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from msbot.perception import native_match as NM
from msbot.smart_patrol.executor import SessionLimits
from rb8.diagnostics import DEFAULT_CATALOG
from tests import integration_rehearsal as R

VIDEO = R.VIDEOS / R.RECORDINGS[R.FSOE][0]
CATALOG = Path(os.environ.get("RB8_CATALOG", DEFAULT_CATALOG))
HAVE = VIDEO.exists() and CATALOG.exists() and (R.ROOT / "data_lab" / "profiles").exists()
SHORT = SessionLimits(max_seconds=1e9, max_climb_attempts=None, no_move_s=1e9, no_progress_s=1e9,
                      perception_stall_s=3.0)


@unittest.skipUnless(HAVE, "lab recording, lab profile or R-B8 catalog not available")
class _Rehearsal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cache = Path(tempfile.mkdtemp(prefix="rehearsal_cache_"))     # one catalog cache for the class

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.cache, True)

    def run_it(self, seconds, **kw):
        return R.run(R.FSOE, seconds, cache_dir=self.cache, start_s=20.0, **kw)

    def clean(self, res):
        self.assertEqual(res["violations"], {}, res["stop_list"])
        self.assertEqual((res["keys_down_at_end"], res["held_at_end"], res["threads"]["left_after"]), ([], [], []))
        self.assertFalse(res["rb8_thread_alive_after_stop"])
        self.assertFalse(any(s["reason"].startswith("error:") for s in res["stop_list"]), res["stop_list"])


class TestChain(_Rehearsal):
    def test_the_whole_chain_runs_together_on_a_recording(self):
        res = self.run_it(14.0)
        self.clean(res); self.assertTrue(res["clean"], res)
        self.assertGreaterEqual(res["ticks"], 80)                                   # the 10 Hz loop kept running
        seen = res["seen_share"]                                                     # perception -> localization
        for part in ("character", "hp", "mp", "minimap", "registered"):
            self.assertGreaterEqual(seen[part], 0.9, (part, seen))
        self.assertGreaterEqual(seen["on a platform"], 0.5, seen)
        self.assertGreaterEqual(res["ms"]["detection"]["n"], 15)                     # the R-B8 thread delivered ...
        self.assertLess(res["picture_unusable_share"], 0.5)                          # ... pictures decisions could use
        self.assertTrue(set(res["states"]) & {"APPROACH", "ATTACK", "WAIT", "SEARCH"}, res["states"])   # farm planner
        self.assertEqual(res["native"]["state"], "not requested")                    # the default path: original OpenCV

    def test_a_movement_only_session_never_attacks_and_needs_no_monster_picture(self):
        res = self.run_it(8.0, combat=False, potions=False)
        self.clean(res)
        self.assertNotIn("ctrl", res["key_downs"]); self.assertNotIn("ATTACK", res["states"])
        self.assertFalse(any("monster" in s["reason"] for s in res["stop_list"]))


class TestFailures(_Rehearsal):
    def scenario(self, name, seconds, **kw):
        res = self.run_it(seconds, scenario=name, event_at=4.0, after_stop_s=2.0, limits=SHORT, **kw)
        r = res["scenario_result"]
        self.clean(res)
        self.assertTrue(r["ok"], (r, res["stop_list"]))
        self.assertEqual(r["key_downs_after_the_stop"], 0)
        return res, r

    def test_monster_recognition_stops_delivering(self):
        res, r = self.scenario("rb8_stall", 16.0)
        self.assertEqual(r["blocker_component"], "monster recognition"); self.assertEqual(r["notices_for_this_stop"], 1)
        self.assertGreaterEqual(r["seconds_from_injection_to_stop"], 3.0)            # never before the limit

    def test_the_capture_stops_delivering_frames(self):
        res, r = self.scenario("capture_stall", 16.0)
        self.assertEqual(r["blocker_component"], "capture")
        self.assertIn("stale observation: paused, keys released", " ".join(res["sent"]))   # paused first, then the stop

    def test_the_minimap_is_covered(self):
        res, r = self.scenario("minimap_covered", 18.0)
        self.assertEqual(r["blocker_component"], "map registration")
        self.assertGreaterEqual(r["seconds_from_injection_to_stop"], 5.5)

    def test_the_geometry_of_another_map(self):
        res, r = self.scenario("wrong_map", 12.0)
        self.assertEqual(r["blocker_component"], "map registration")
        self.assertEqual(res["key_downs"], {})                                       # not one key before the stop

    def test_the_emergency_stop(self):
        res, r = self.scenario("estop", 10.0)
        self.assertLessEqual(r["seconds_from_injection_to_stop"], 0.5)
        if r["keys_held_at_emergency_stop"]:
            self.assertLess(r["estop_release_ms"], 10.0)                             # the project's existing limit

    @unittest.skipUnless(NM.DLL.exists(), "native binary not available")
    def test_a_fault_inside_the_native_pre_pass(self):
        res, r = self.scenario("native_fault", 12.0)
        self.assertEqual(res["native"]["state"], "fault")
        self.assertLessEqual(r["seconds_from_injection_to_stop"], 3.0)
        self.assertFalse(NM._instance is not None and NM._instance.state == NM.FAULT)   # the process-wide one: untouched


if __name__ == "__main__":
    unittest.main()
