"""Cosmic-lab read-only integration (2026-11-26): lab-only library entries and the species-agnostic merge."""
import os
import unittest
from unittest import mock

from msbot import library, maplib
from msbot.observation import MonsterObs
from msbot.perception.monsters import merge_species

LAB_IDS = {"zombie_rec_a", "zombie_rec_b", "pig_face_0", "pig_face_1"}


def obs(name, x, feet, conf=0.9, w=14):
    return MonsterObs(name=name, x=float(x), feet_y=float(feet), box=(int(x - w / 2), int(feet - 20), int(x + w / 2), int(feet)),
                      confidence=conf, facing="left")


class TestLabOnlyEntries(unittest.TestCase):
    def test_lab_entries_load_and_are_flagged(self):
        lib = library.load_library()
        self.assertEqual({k for k, t in lib.items() if t.lab_only}, LAB_IDS)
        self.assertEqual(lib["pig_face_0"].settings["group"], "pig")
        self.assertEqual(lib["zombie_rec_b"].settings["feet_offset"], 58)

    def test_classic_unknown_map_is_unchanged(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("MSBOT_LAB", None)
            names = {m.name for m in maplib.unknown_pack().monsters}
        self.assertEqual(len(names), 15)
        self.assertFalse(names & LAB_IDS)

    def test_cosmic_lab_unknown_map_gets_the_lab_entries(self):
        with mock.patch.dict(os.environ, {"MSBOT_LAB": "1"}):
            names = {m.name for m in maplib.unknown_pack().monsters}
        self.assertEqual(len(names), 19)
        self.assertTrue(LAB_IDS <= names)

    def test_known_packs_never_contain_lab_entries(self):
        for p in maplib.load_packs():
            self.assertFalse({m.name for m in p.monsters} & LAB_IDS, p.id)


class TestMergeSpecies(unittest.TestCase):
    def test_look_alikes_on_one_monster_become_one_generic_monster(self):
        out = merge_species([obs("green_mushroom", 100, 300, 0.99), obs("horny_mushroom", 108, 305, 0.95)])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].name, "monster")
        self.assertEqual(out[0].x, 100.0)                       # best score kept
        self.assertEqual(out[0].box, (93, 280, 115, 305))       # union box

    def test_distant_monsters_stay_separate(self):
        out = merge_species([obs("pig", 100, 300), obs("pig", 160, 300), obs("zombie_rec", 100, 360)])
        self.assertEqual(len(out), 3)
        self.assertTrue(all(o.name == "monster" for o in out))

    def test_empty(self):
        self.assertEqual(merge_species([]), [])



class TestMonsterStats(unittest.TestCase):
    """Diagnostics only: MONSTER_STATS counts searches / boxes / looks searched and found (before the generic merge)."""

    def test_counts_and_reset(self):
        from types import SimpleNamespace as NS
        from msbot.engine import PerceptionEngine, format_monster_stats
        eng = PerceptionEngine.__new__(PerceptionEngine)
        from msbot.engine import _new_mon_stats
        eng.mon_stats = _new_mon_stats()
        searched = NS(monsters=(NS(name="pig_face_0", group="pig", enabled=True), NS(name="pig_face_1", group="pig", enabled=True),
                                NS(name="slime", group=None, enabled=True)))
        eng._count_monsters(searched, [obs("pig", 100, 300), obs("pig", 200, 300)])
        eng._count_monsters(searched, [])
        s = eng.take_monster_stats()
        self.assertEqual((s["searches"], s["with_monster"], s["boxes"]), (2, 1, 2))
        self.assertEqual(s["searched"], {"pig": 4, "slime": 2})
        self.assertEqual(s["found"], {"pig": 2})
        self.assertEqual(eng.take_monster_stats()["searches"], 0)          # reset after take
        line = format_monster_stats(s, 100, 5.0)
        self.assertIn("searches 2 (1 with >=1 monster), boxes 2", line)
        self.assertIn("found [pig:2]", line)


class TestDiagRecorder(unittest.TestCase):
    def test_off_by_default_and_records_frame_plus_detections_when_enabled(self):
        import json, shutil, tempfile
        from pathlib import Path
        import numpy as np
        from msbot.diag_record import DiagRecorder, ENV
        from msbot.capture import CaptureStatus, Frame
        from msbot.observation import Observation, Status
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(ENV, None)
            self.assertIsNone(DiagRecorder.from_env())
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        with mock.patch.dict(os.environ, {ENV: str(d)}):
            rec = DiagRecorder.from_env()
        fr = Frame(image=np.zeros((60, 80, 3), np.uint8), status=CaptureStatus.OK, detail="", t=rec.t0 + 1.0, frame_id=1)
        o = Observation(frame_id=1, t=fr.t, capture=CaptureStatus.OK, monsters=(obs("monster", 40, 50),),
                        monsters_status=Status.OK, monsters_fresh=True)
        rec.write(fr, o); rec.close()
        lines = [json.loads(l) for l in (d / "session.jsonl").read_text().splitlines()]
        self.assertEqual(lines[0], {"session_start": rec.session})
        row = lines[1]
        self.assertEqual(row["frame"], f"s{rec.session}_000000.jpg"); self.assertTrue((d / "frames" / row["frame"]).exists())
        self.assertEqual(row["monsters"][0][0], "monster"); self.assertTrue(row["fresh"]); self.assertEqual(row["session"], rec.session)

    def test_a_recording_is_bounded(self):
        """Development / lab: unlimited, as before; MSBOT_DIAG_RECORD_MAX sets a limit, so a forgotten recording cannot
        fill the disk. Release configuration: the variable is ignored - an environment variable is not the user's
        consent - and nothing is recorded."""
        import shutil, tempfile
        from pathlib import Path
        import numpy as np
        from msbot import release
        from msbot.diag_record import DiagRecorder, ENV, MAX_ENV
        from msbot.capture import CaptureStatus, Frame
        from msbot.observation import Observation, Status
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        with mock.patch.dict(os.environ, {ENV: str(d / "a")}):
            os.environ.pop(MAX_ENV, None); os.environ.pop(release.RELEASE_ENV, None)
            lab = DiagRecorder.from_env(); self.assertIsNone(lab.max_frames); lab.close()
        with mock.patch.dict(os.environ, {ENV: str(d / "r"), MAX_ENV: "3", release.RELEASE_ENV: "1"}):
            with self.assertLogs("msbot.diag", "WARNING") as ignored:
                self.assertIsNone(DiagRecorder.from_env())
            self.assertIn("ignored in the release configuration", ignored.output[0])
            self.assertFalse((d / "r").exists())                                 # not even the folder
        with mock.patch.dict(os.environ, {ENV: str(d / "b"), MAX_ENV: "3"}):
            rec = DiagRecorder.from_env()
        self.assertEqual(rec.max_frames, 3)
        with self.assertLogs("msbot.diag", "WARNING") as logs:
            for i in range(7):
                fr = Frame(image=np.zeros((60, 80, 3), np.uint8), status=CaptureStatus.OK, detail="", t=rec.t0 + i, frame_id=i)
                rec.write(fr, Observation(frame_id=i, t=fr.t, capture=CaptureStatus.OK, monsters_status=Status.OK))
        self.assertEqual(len(list((d / "b" / "frames").glob("*.jpg"))), 3)      # not 7
        self.assertEqual(len(logs.output), 1); self.assertIn("limit of 3 frames", logs.output[0])
        self.assertEqual(len((d / "b" / "session.jsonl").read_text().splitlines()), 4)   # the start line + 3 rows

    def test_a_second_session_in_the_same_folder_never_overwrites_the_first(self):
        import json, shutil, tempfile
        from pathlib import Path
        import numpy as np
        from msbot.diag_record import DiagRecorder
        from msbot.capture import CaptureStatus, Frame
        from msbot.observation import Observation, Status
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        names = []
        for value in (10, 200):                                   # two Start -> Stop sessions, same second
            rec = DiagRecorder(d)
            fr = Frame(image=np.full((60, 80, 3), value, np.uint8), status=CaptureStatus.OK, detail="", t=rec.t0, frame_id=1)
            rec.write(fr, Observation(frame_id=1, t=fr.t, capture=CaptureStatus.OK, monsters_status=Status.OK))
            rec.close(); names.append(f"s{rec.session}_000000.jpg")
        self.assertNotEqual(names[0], names[1])
        import cv2
        self.assertEqual(int(cv2.imread(str(d / "frames" / names[0]))[0, 0, 0]), 10)     # first session intact
        self.assertEqual(int(cv2.imread(str(d / "frames" / names[1]))[0, 0, 0]), 200)
        rows = [json.loads(l) for l in (d / "session.jsonl").read_text().splitlines()]
        self.assertEqual(sum("session_start" in r for r in rows), 2)


if __name__ == "__main__":
    unittest.main()


class TestTitleContinues(unittest.TestCase):
    """Generic 'complete title' check (2026-11-26): a longer map name with the same start (HHG II vs HHG I, Ant Tunnel
    II/III vs I) must not be recognised as the shorter one - independent of how the title template was cropped."""

    def _frame(self, t):
        import numpy as np
        f = np.full((200, 430, 3), (204, 180, 150), np.uint8)      # light title-bar colour
        f[45:45 + t.shape[0], 48:48 + t.shape[1]] = t
        return f

    def _with_extra_letter(self, f, t):
        tc = maplib._white_cols(t); h = t.shape[0]
        letters = [i for i in range(len(tc)) if maplib.TITLE_MIN_PX <= tc[i] < h - 1]
        L = letters[-1]; s = L
        while s > 0 and tc[s - 1] >= maplib.TITLE_MIN_PX:
            s -= 1
        g = f[45:45 + h, 48 + s - 1:48 + L + 2].copy()                  # the last letter glyph ('I') + outline
        f = f.copy(); f[45:45 + h, 48 + L + 2:48 + L + 2 + g.shape[1]] = g
        return f

    def test_lab_and_classic_titles_complete_vs_longer(self):
        import cv2
        for path in (maplib.LAB_TITLES / "henesys_hunting_ground_1.png",            # with padding + border inside
                     maplib.MAPS_DIR / "henesys_hunting_ground_1" / "title.png"):    # Classic, no padding
            t = cv2.imread(str(path))
            f = self._frame(t)
            self.assertFalse(maplib._title_continues(f, 48, 45, t), path)
            self.assertTrue(maplib._title_continues(self._with_extra_letter(f, t), 48, 45, t), path)

    def test_window_border_after_the_title_is_not_text(self):
        import cv2
        t = cv2.imread(str(maplib.MAPS_DIR / "henesys_hunting_ground_1" / "title.png"))
        f = self._frame(t)
        f[30:80, 48 + t.shape[1] + 2] = 255                            # full-height bright window border
        self.assertFalse(maplib._title_continues(f, 48, 45, t))

    def test_identify_scores_a_longer_title_zero(self):
        import cv2
        pack = mock.Mock(id="hhg1"); pack.title = cv2.imread(str(maplib.MAPS_DIR / "henesys_hunting_ground_1" / "title.png"))
        f = self._frame(pack.title)
        self.assertGreaterEqual(maplib.identify(f, [pack])[0][0], maplib.TITLE_MIN)
        self.assertEqual(maplib.identify(self._with_extra_letter(f, pack.title), [pack])[0][0], 0.0)
        self.assertIsNone(maplib.recognised(self._with_extra_letter(f, pack.title), [pack]))
