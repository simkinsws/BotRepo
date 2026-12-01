"""Static minimap art (StaticArt) and find_marker's art-aware rules (live HHG II session 2, 2026-12-01: the player
marker merged with a marker-coloured hay bale -> AMBIGUOUS for good). Synthetic minimaps with a known true marker
centre, plus real HHG II minimap crops (tests/fixtures/real/hhg2_marker_art). Requirements under test:
  - a stationary player marker is never learned as map art;
  - a marker overlapping learned art is placed within MAX_ERR or gets no position - never at a merged (biased)
    centroid. MAX_ERR = 0.75 px: the precision of the unchanged whole-dot rule, which takes any 5-7 px dot as the
    marker (a 5-px remnant of a 6-px diamond is 0.5-0.7 px off); recordings measured <= 0.60 px;
  - genuinely ambiguous markers stay AMBIGUOUS;
  - without learned art the results are unchanged."""
import json
import unittest
from pathlib import Path

import cv2
import numpy as np

from msbot.config import MinimapConfig
from msbot.observation import Status
from msbot.perception.minimap import MARKER_NEAR_R, StaticArt, find_marker

CFG = MinimapConfig()
RECT = (10, 10, 210, 150)                       # minimap content rect in the frame (local 200 x 140)
BG, MARK, PALE, ART = (70, 45, 30), (2, 233, 238), (136, 255, 255), (40, 190, 220)
RING = ("..##..", ".####.", "##oo##", "##oo##", ".####.", "..##..")     # the Cosmic marker (measured 2026-11-26)
DISC = ("..##..", ".####.", "######", "######", ".####.", "..##..")     # the Classic marker
BALE = ("####..", "######", ".#####", "..####", "..####", "...###", "....##", ".....#")  # 6x8, like HHG II's bale
PIECE = ("###", "###", "##.")                                           # a small bale piece (below marker size)
FPS = 30.0
MAX_ERR = 0.75


def paint(f, x, y, rows, colours):
    for j, row in enumerate(rows):
        for i, ch in enumerate(row):
            if ch in colours:
                f[RECT[1] + y + j, RECT[0] + x + i] = colours[ch]


def frame(marker=None, art=(), rows=RING, extra=()):
    """marker: top-left (local) of the 6x6 marker, drawn OVER the art like the game; art: [(x, y, rows)];
    extra: top-left of further marker-like dots."""
    f = np.full((170, 230, 3), BG, np.uint8)
    for x, y, r in art:
        paint(f, x, y, r, {"#": ART})
    for x, y in extra:
        paint(f, x, y, rows, {"#": MARK, "o": PALE})
    if marker is not None:
        paint(f, marker[0], marker[1], rows, {"#": MARK, "o": PALE})
    return f


def truth(marker):
    return marker[0] + 2.5, marker[1] + 2.5                              # centroid of the 6x6 marker


def dist(p, q):
    return ((p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2) ** 0.5


class Engine:
    """Engine._minimap's marker step: find_marker with the 1 s continuity hint, then StaticArt.update."""

    def __init__(self, style="cosmic", use_art=True):
        self.art, self.last, self.style, self.use_art, self.t = StaticArt(), None, style, use_art, 0.0

    def step(self, f):
        near = self.last[0] if self.last is not None and self.t - self.last[1] <= 1.0 else None
        if self.use_art:
            pos, st, det = find_marker(f, RECT, CFG, near, self.style, art=self.art)
            self.art.update(f, RECT, CFG, pos, self.t)
        else:
            pos, st, det = find_marker(f, RECT, CFG, near, self.style)
        if pos is not None:
            self.last = (pos, self.t)
        self.t += 1.0 / FPS
        return pos, st, det


BALE_AT, PIECE_AT = (110, 57), (104, 61)
SCENE_ART = ((BALE_AT[0], BALE_AT[1], BALE), (PIECE_AT[0], PIECE_AT[1], PIECE))


def walk(eng, x0, x1, y, seconds, art=SCENE_ART):
    """the marker walks from x0 to x1 (integer pixels) in `seconds`; yields (marker, result) per frame."""
    n = int(seconds * FPS)
    for k in range(n + 1):
        m = (int(round(x0 + (x1 - x0) * k / n)), y)
        yield m, eng.step(frame(m, art))


class TestLearning(unittest.TestCase):
    def test_stationary_player_is_never_learned_as_art(self):
        eng = Engine()
        for _ in range(int(10 * FPS)):                                   # 10 s standing still, a bale 70 px away
            pos, st, _ = eng.step(frame((40, 60), SCENE_ART))
            self.assertEqual(st, Status.OK)
            self.assertLessEqual(dist(pos, truth((40, 60))), MAX_ERR)
        self.assertEqual(eng.art.art, [])                                # nothing is learned while the player stands

    def test_identity_flip_never_learns_the_real_stationary_player(self):
        # The ACCEPTED marker alternates between two dots 40 px apart (identity not established) while the real
        # player stands still elsewhere: without a continuous accepted path nothing may be learned - in particular
        # not the stationary player.
        art = StaticArt(); a, b, player = (40, 30), (40, 70), (150, 100)
        f = frame(None, (), extra=(a, b, player))
        for k in range(int(8 * FPS)):
            art.update(f, RECT, CFG, truth(a if k % 2 else b), k / FPS)
        self.assertEqual(art.art, [])

    def test_walking_marker_learns_static_art_only(self):
        eng = Engine()
        for m, (pos, st, _) in walk(eng, 20, 80, 60, 5.0):              # 12 px/s, the bale >= 24 px away
            self.assertEqual(st, Status.OK)
            self.assertLessEqual(dist(pos, truth(m)), MAX_ERR)
        cs = sorted(tuple(round(v) for v in a["c"]) for a in eng.art.art)
        self.assertEqual(len(cs), 2, cs)                                 # the bale and the small piece
        self.assertTrue(all(dist(c, truth((80, 60))) >= 2 * MARKER_NEAR_R for c in cs), cs)


class TestOverlap(unittest.TestCase):
    def setUp(self):
        self.eng = Engine()
        list(walk(self.eng, 20, 80, 60, 5.0))                            # learn the art first (see above)
        self.assertEqual(len(self.eng.art.art), 2)

    def test_walking_into_art_gives_true_position_or_ambiguous(self):
        worst = 0.0
        for m, (pos, st, det) in walk(self.eng, 80, 112, 60, 3.0):      # into the piece, then onto the bale
            if m[0] <= 98:                                               # not overlapping art (98: touching it)
                self.assertEqual(st, Status.OK, (m, det))                # -> still followed, at its true position
            if pos is None:
                self.assertEqual(st, Status.AMBIGUOUS, det)
                continue
            worst = max(worst, dist(pos, truth(m)))
        self.assertLessEqual(worst, MAX_ERR)                                 # never a merged / biased position

    def test_old_rule_would_return_the_merged_centroid(self):
        # Documents the failure mode the art rule removes: the same frames without art give biased positions.
        old, worst = Engine(use_art=False), 0.0
        list(walk(old, 20, 80, 60, 5.0))
        for m, (pos, st, _) in walk(old, 80, 112, 60, 3.0):
            if pos is not None:
                worst = max(worst, dist(pos, truth(m)))
        self.assertGreater(worst, 1.0)

    def test_stationary_marker_touching_art_holds_its_true_position(self):
        # the HHG II stall: the player stands for 10 s with its marker merged into map art (touching, whole)
        stand = (98, 60)                                                  # touches the small piece
        list(walk(self.eng, 80, stand[0], 60, 1.5))
        before = sorted(a["c"] for a in self.eng.art.art)
        for _ in range(int(10 * FPS)):
            pos, st, det = self.eng.step(frame(stand, SCENE_ART))
            self.assertEqual(st, Status.OK, det)
            self.assertLessEqual(dist(pos, truth(stand)), MAX_ERR)
        self.assertEqual(sorted(a["c"] for a in self.eng.art.art), before)          # nothing new learned
        self.assertTrue(all(dist(a["c"], truth(stand)) > 3 for a in self.eng.art.art))  # not the player

    def test_stationary_marker_partly_hidden_by_art_is_ambiguous_not_biased(self):
        # standing with part of the marker on art for 10 s: never a position beyond MAX_ERR (here the strict rule
        # may give none at all - the cost of correctness over detection rate); the player is never learned as art
        stand = (101, 60)                                                 # covers most of the piece
        list(walk(self.eng, 80, stand[0], 60, 1.5))
        before = sorted(a["c"] for a in self.eng.art.art)
        for _ in range(int(10 * FPS)):
            pos, st, det = self.eng.step(frame(stand, SCENE_ART))
            self.assertTrue(pos is None or dist(pos, truth(stand)) <= MAX_ERR, (pos, det))
        self.assertEqual(sorted(a["c"] for a in self.eng.art.art), before)          # nothing new learned

    def test_marker_cut_on_both_sides_is_ambiguous(self):
        art = ((96, 57, BALE), (104, 57, BALE))                           # bales left and right of the marker
        eng = Engine()
        list(walk(eng, 20, 70, 60, 5.0, art=art))
        list(walk(eng, 70, 98, 58, 1.5, art=art))
        pos, st, det = eng.step(frame((100, 58), art))                    # covered on both sides
        self.assertIsNone(pos, det)                                        # the unchanged rule's status is kept
        self.assertIn(st, (Status.AMBIGUOUS, Status.NOT_FOUND))


class TestAmbiguousAndUnchanged(unittest.TestCase):
    def test_two_markers_without_hint_stay_ambiguous(self):
        eng = Engine()
        list(walk(eng, 20, 80, 60, 5.0))                                  # art learned elsewhere
        f = frame(None, SCENE_ART, extra=((30, 100), (160, 20)))
        pos, st, _ = find_marker(f, RECT, CFG, None, "cosmic", art=eng.art)
        self.assertIsNone(pos); self.assertEqual(st, Status.AMBIGUOUS)

    def test_two_dots_within_the_continuity_radius_stay_ambiguous(self):
        eng = Engine()
        list(walk(eng, 20, 80, 60, 5.0))
        f = frame((80, 60), SCENE_ART, extra=((80, 68),))                 # a second dot 8 px below
        pos, st, _ = find_marker(f, RECT, CFG, truth((80, 64)), "cosmic", art=eng.art)
        self.assertIsNone(pos); self.assertEqual(st, Status.AMBIGUOUS)

    def test_classic_tie_breaker_never_returns_learned_art(self):
        # Classic style: with the real marker merged into a bale, the 'round dot' tie-breaker may pick a dot-shaped
        # art blob (HHG II session 2 offline: x 133.7 = the bale). Learned art must never be returned as the marker.
        dot_art = ("..##..", ".####.", "######", "######", ".####.", "..##..")
        art = SCENE_ART + ((160, 100, dot_art), (30, 110, dot_art))
        eng = Engine(style="classic")
        list(walk(eng, 20, 80, 60, 5.0, art=art))
        eng.last = None                                                    # no continuity hint
        f = frame((107, 58), art, rows=DISC)
        pos, st, det = find_marker(f, RECT, CFG, None, "classic", art=eng.art)
        old = find_marker(f, RECT, CFG, None, "classic")
        self.assertTrue(pos is None or dist(pos, truth((107, 58))) <= MAX_ERR, (pos, det, old))

    def test_without_learned_art_results_are_unchanged(self):
        rng = np.random.default_rng(3); empty = StaticArt()
        for _ in range(40):
            m = (int(rng.integers(5, 185)), int(rng.integers(5, 125)))
            extra = [(int(rng.integers(5, 185)), int(rng.integers(5, 125))) for _ in range(int(rng.integers(0, 3)))]
            f = frame(m, SCENE_ART, extra=extra)
            for near in (None, truth(m)):
                for style in ("cosmic", "classic"):
                    self.assertEqual(find_marker(f, RECT, CFG, near, style, art=empty), find_marker(f, RECT, CFG, near, style))

    def test_art_far_from_the_marker_changes_nothing(self):
        eng = Engine()
        list(walk(eng, 20, 80, 60, 5.0))
        for x in range(20, 80, 3):
            f = frame((x, 60), SCENE_ART)
            near = truth((x, 60))
            self.assertEqual(find_marker(f, RECT, CFG, near, "cosmic", art=eng.art), find_marker(f, RECT, CFG, near, "cosmic"))

    def test_art_is_dropped_when_it_disappears_or_the_minimap_changes(self):
        eng = Engine()
        list(walk(eng, 20, 80, 60, 5.0))
        art = eng.art
        for k in range(int(FPS)):                                          # the bale is gone (minimap scrolled)
            art.update(frame((80, 60), ()), RECT, CFG, truth((80, 60)), eng.t + k / FPS)
        self.assertEqual(art.art, [])
        list(walk(eng, 20, 80, 60, 5.0))
        art.update(frame((80, 60), SCENE_ART), (11, 10, 211, 150), CFG, None, eng.t)   # another rectangle
        self.assertEqual(art.art, [])


D = Path(__file__).parent / "fixtures" / "real" / "hhg2_marker_art"


@unittest.skipUnless((D / "capture.json").exists(), "HHG II marker-art fixture missing")
class TestRealHHG2(unittest.TestCase):
    """Real minimap crops of the live HHG II session-2 stall, with the art mask the engine path had learned by then.
    reference = an NCC template match of the marker's own appearance (independent of the colour mask)."""

    def test_real_stall_frames(self):
        with open(D / "capture.json", encoding="utf-8") as fh:
            captures = json.load(fh)
        for c in captures:
            img = cv2.imread(str(D / f"{c['name']}.png")); h, w = img.shape[:2]
            art = StaticArt(); art.rect = (0, 0, w, h)
            art.art = [dict(c=(0.0, 0.0), pix=cv2.imread(str(D / f"{c['name']}_art.png"), cv2.IMREAD_GRAYSCALE) > 0, seen=0.0)]
            pos, st, det = find_marker(img, (0, 0, w, h), CFG, c["near"], "cosmic", art=art)
            with self.subTest(frame=c["name"], result=(pos, det), reference=c["reference"]):
                if c["expect"] == "ambiguous":
                    self.assertTrue(pos is None or dist(pos, c["reference"]) <= MAX_ERR)
                else:
                    self.assertEqual(st, Status.OK)
                    self.assertLessEqual(dist(pos, c["reference"]), MAX_ERR)
                old = find_marker(img, (0, 0, w, h), CFG, c["near"], "cosmic")[0]
                if c.get("old_biased"):
                    self.assertGreater(dist(old, c["reference"]), 1.0)  # what the unchanged rule returned


if __name__ == "__main__":
    unittest.main()
