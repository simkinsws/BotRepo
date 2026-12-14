"""0.1.7 C2 (Classic technical compatibility, offline): Smart Patrol's "on screen" width for clearing sightings comes
from the picture's own width (sightings.screen_half_w); exactly the old constant (400.0) at the 800 px Cosmic window."""
import unittest


class TestScreenHalfWidth(unittest.TestCase):
    """C2: "on screen" from the picture's own width; exactly the old constant at the 800 px Cosmic window."""

    def test_800_is_exactly_the_constant(self):
        from msbot.smart_patrol import sightings as SG
        self.assertEqual(SG.SCREEN_HALF_W, 400.0)
        self.assertEqual(SG.screen_half_w((800, 600)), SG.SCREEN_HALF_W)
        self.assertEqual(SG.screen_half_w([800, 600]), 400.0)
        self.assertEqual(SG.screen_half_w((1366, 768)), 683.0)
        for bad in (None, (0, 0), ()):
            self.assertEqual(SG.screen_half_w(bad), 400.0, bad)



if __name__ == "__main__":
    unittest.main()
