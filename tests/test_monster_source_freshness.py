"""I1 (2026-12-01): an R-B8 result without a capture time is never fresh (its age would otherwise be understated by the
detection time, 0.2-0.35 s in I0) - the S6 monster-age rule then fails closed."""
import unittest

from msbot.observation import MonsterObs
from msbot.smart_patrol.monster_source import from_rb8
from rb8.diagnostics import Result


def mon(x, feet=450.0, name="mock"):
    return MonsterObs(name, x, feet, (int(x) - 20, int(feet) - 40, int(x) + 20, int(feet)), 0.95, "left")


class TestRb8Freshness(unittest.TestCase):
    def test_rb8_result_without_capture_time_is_never_fresh(self):
        mv = from_rb8(Result(1, 100.0, "104040001", "ok", 3, (mon(420.0),), {}, 250.0, frame_t=None))
        self.assertGreater(mv.age(100.0), 1e6)                                    # S6 (0.8 s) can never pass
        self.assertAlmostEqual(from_rb8(Result(1, 100.0, "104040001", "ok", 3, (), {}, 250.0, frame_t=99.6)).age(100.0), 0.4)


if __name__ == "__main__":
    unittest.main()
