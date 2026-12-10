"""Owner S2 fresh-user UX item 6 (2026-12-10; review fix): a temporary loss of the game's focus is told apart from a
map or calibration problem in the DISPLAYED readiness text, without changing the safety logic. The capture reads the
screen, and the game is "not in front" whenever any other window is (this app included) while the title check keeps
running, so a finding may be real: a title not seen / a minimap or marker not found keeps its reason EXACTLY and gets
NOT_IN_FRONT_NOTE appended; a verified other map ('wrong') is never relabelled. The DECISION - every item's status,
level and fix, start_ok and the blocking list - must be exactly what it is with the game in front.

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

    def test_the_original_reason_is_kept_and_only_a_qualifier_is_appended(self):
        title = "The minimap title of The Forest South of Ellinia (100040000) is not visible - open the minimap in the game (M)"
        found = "Minimap or marker not found on the latest picture - keep the minimap open in the game (M)"
        for kw, iid, old in ((dict(map_status="unseen"), "map", title),
                             (dict(o=dict(minimap=None, minimap_status=Status.NOT_FOUND)), "minimap", found),
                             (dict(o=dict(marker=None, marker_status=Status.AMBIGUOUS)), "minimap", found)):
            with self.subTest(kw):
                front, behind = self.pair(**kw)
                self.assertEqual(item(front, iid)["reason"], old)                # in front: exactly as before
                self.assertEqual(item(behind, iid)["reason"], old + RD.NOT_IN_FRONT_NOTE)
                self.assertEqual(item(behind, iid)["evidence"], item(front, iid)["evidence"])
        self.assertEqual(RD.NOT_IN_FRONT_NOTE, " (The game is not in front: if this window covers the minimap, return to "
                                               "the game to check again.)")
        front, behind = self.pair(map_status="unseen")
        self.assertEqual(RD.refusal(behind)[0], f"Smart Patrol cannot start: {title}{RD.NOT_IN_FRONT_NOTE} - open Setup > "
                                                "Map. No input is sent.")

    def test_a_verified_other_map_is_never_relabelled(self):
        front, behind = self.pair(map_status="wrong", shown_label="Henesys Hunting Ground I")
        want = "The game shows Henesys Hunting Ground I, not The Forest South of Ellinia (100040000)"
        self.assertEqual(item(front, "map")["reason"], want)
        self.assertEqual(item(behind, "map")["reason"], want)
        self.assertEqual(item(behind, "map")["evidence"], item(front, "map")["evidence"])
        self.assertEqual(RD.refusal(behind), RD.refusal(front))

    def test_findings_that_do_not_come_from_the_picture_keep_their_text(self):
        for kw, iid in ((dict(map_status="ok"), "map"),                            # ready: never replaced
                        (dict(map_status="off"), "map"),                           # no title to check
                        (dict(map_status="none"), "map"),                          # not confirmed yet
                        (dict(map_id=None, map_geometry=False, map_status="none", resolved=None), "map"),   # no data
                        (dict(map_status="unseen", o=dict(t=1000.0 - 5.0)), "map")):   # picture too old: not this
            with self.subTest(kw):
                front, behind = self.pair(**kw)
                self.assertEqual(item(behind, iid)["reason"], item(front, iid)["reason"])
                self.assertNotIn(RD.NOT_IN_FRONT_NOTE, item(behind, iid)["reason"])
        for name, (front, behind) in (("connection", self.pair()), ("hp_bar", self.pair())):
            self.assertEqual(item(behind, name)["reason"], item(front, name)["reason"])


if __name__ == "__main__":
    unittest.main()
