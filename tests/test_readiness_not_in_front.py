"""Owner S2 fresh-user UX item 6 (2026-12-10): a temporary loss of the game's focus is told apart from a map or
calibration problem in the DISPLAYED readiness text, without changing the safety logic. The capture reads the screen,
so while another window is in front the map title / minimap can be hidden; the map and minimap items then say
"Game not in front - map check paused until you return to the game". The DECISION - every item's status, level and
fix, start_ok and the blocking list - must be exactly what it is with the game in front.

OFFLINE ONLY: synthetic profiles and observations (tests/test_readiness_013.py fixtures); no window, no input."""
import json
import unittest

from msbot import readiness as RD
from tests.test_readiness_013 import _Store, development, item, obs
from msbot.observation import Status

DECISION_KEYS = ("id", "level", "status", "fix", "requested", "approved", "effective")


def decision(rep):
    """What Start decides on: start_ok, the blocking list and every item without its texts (reason / evidence)."""
    return json.dumps({"start_ok": rep["start_ok"], "blocking": rep["blocking"],
                       "items": [{k: i.get(k) for k in DECISION_KEYS} for i in rep["items"]]}, sort_keys=True)


class TestNotInFront(_Store):
    def pair(self, **kw):
        """(report with the game in front, report with it not in front) for the same situation."""
        o = kw.pop("o", {})
        return (self.report(development(), obs=obs(foreground=True, **o), **kw),
                self.report(development(), obs=obs(foreground=False, **o), **kw))

    def test_the_blocking_decision_is_unchanged_in_both_cases(self):
        cases = {   # situation -> (start_ok, blocking) the decision had before this change, in front AND not in front
            "title not visible": (dict(map_status="unseen"), (False, ["map"])),
            "another map shown": (dict(map_status="wrong", shown_label="Henesys Hunting Ground I"), (False, ["map"])),
            "map not confirmed yet": (dict(map_status="none"), (True, [])),
            "minimap not found": (dict(o=dict(minimap=None, minimap_status=Status.NOT_FOUND)), (True, [])),
            "marker ambiguous": (dict(o=dict(marker=None, marker_status=Status.AMBIGUOUS)), (True, [])),
            "all ready": (dict(), (True, [])),
        }
        for name, (kw, want) in cases.items():
            with self.subTest(name):
                front, behind = self.pair(**kw)
                self.assertEqual((front["start_ok"], front["blocking"]), want)
                self.assertEqual((behind["start_ok"], behind["blocking"]), want)
                self.assertEqual(decision(behind), decision(front))
                self.assertEqual(RD.refusal(behind) and RD.refusal(behind)[1], RD.refusal(front) and RD.refusal(front)[1])

    def test_the_displayed_text_says_the_game_is_not_in_front(self):
        for kw, iid, old in ((dict(map_status="unseen"), "map", "The minimap title of"),
                             (dict(map_status="wrong", shown_label="Henesys Hunting Ground I"), "map", "The game shows"),
                             (dict(map_status="none"), "map", "the map is not confirmed yet"),
                             (dict(o=dict(minimap=None, minimap_status=Status.NOT_FOUND)), "minimap",
                              "Minimap or marker not found")):
            with self.subTest(kw):
                front, behind = self.pair(**kw)
                self.assertIn(old, item(front, iid)["reason"])                  # in front: exactly as before
                self.assertEqual(item(behind, iid)["reason"], RD.NOT_IN_FRONT)
                self.assertIn(item(front, iid)["evidence"], item(behind, iid)["evidence"])   # the finding is kept
                self.assertIn("the game is not in front", item(behind, iid)["evidence"])
        front, behind = self.pair(map_status="unseen")
        self.assertEqual(RD.refusal(behind)[0], "Smart Patrol cannot start: Game not in front - map check paused until "
                                                "you return to the game - open Setup > Map. No input is sent.")

    def test_findings_that_do_not_come_from_the_picture_keep_their_text(self):
        for kw, iid in ((dict(map_status="ok"), "map"),                            # ready: never replaced
                        (dict(map_status="off"), "map"),                           # no title to check
                        (dict(map_id=None, map_geometry=False, map_status="none", resolved=None), "map"),   # no data
                        (dict(map_status="unseen", o=dict(t=1000.0 - 5.0)), "map")):   # picture too old: not this
            with self.subTest(kw):
                front, behind = self.pair(**kw)
                self.assertEqual(item(behind, iid)["reason"], item(front, iid)["reason"])
                self.assertNotEqual(item(behind, iid)["reason"], RD.NOT_IN_FRONT)
        for name, (front, behind) in (("connection", self.pair()), ("hp_bar", self.pair())):
            self.assertEqual(item(behind, name)["reason"], item(front, name)["reason"])


if __name__ == "__main__":
    unittest.main()
