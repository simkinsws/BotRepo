"""H1 (2026-12-01): the farm loop's potion step, PORTED from the `potions` branch (tests/test_potions.py there;
its UI test is not ported - no UI change in H1). One tap of the chosen key when HP / MP drops below its level, checked
on later frames; off by default. FAKE keyboard only - no real key is ever pressed here."""
import glob
import json
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from msbot.farm.config import FarmConfig, load_farm, save_farm
from msbot.observation import Status, VitalObs
from tests.test_farm_input import CFG, at, ev, loop
from tests.test_farm_planner import mon

POT = replace(CFG, hp_potion_key="delete", hp_potion_pct=50.0, mp_potion_key="end", mp_potion_pct=20.0)


UNREAD = object()      # H1: an UNREADABLE bar (the base test observation has a readable 100 % HP since D47)


def frame(clk, hp=None, mp=None, dt=0.1, monsters=()):
    """Standing still with no monster around (so walking checks stay out of the way), unless monsters are given.
    hp=None: the base observation's readable 100 %; hp=UNREAD: the bar is not readable on this frame."""
    kw = dict(monsters=list(monsters), marker=(100.0, 60.0))
    if hp is UNREAD:
        kw.update(hp=None, hp_status=Status.NOT_FOUND)
    elif hp is not None:
        kw.update(hp=VitalObs(float(hp)), hp_status=Status.OK)
    if mp is not None:
        kw.update(mp=VitalObs(float(mp)))
    return at(clk, kw, dt)


def taps(kb, key):
    return ev(kb).count(("down", key))


class TestPotionLogic(unittest.TestCase):
    def test_off_by_default(self):
        self.assertEqual((FarmConfig().hp_potion_key, FarmConfig().mp_potion_key), ("", ""))
        fl, kb, *_ = loop()
        fl.tick(frame(fl.clock, hp=35, mp=5, monsters=[mon(900)]))
        self.assertTrue(fl.status.running)
        self.assertFalse([e for e in ev(kb) if e[1] not in ("left", "right")])   # no potion key, ever

    def test_drinks_once_then_waits_for_the_bar(self):
        fl, kb, es, clk, notes = loop(cfg=POT)
        fl.tick(frame(clk, hp=45))
        self.assertEqual(taps(kb, "delete"), 1); self.assertEqual(fl.status.hp_potions, 1)
        self.assertEqual(ev(kb)[-2:], [("down", "delete"), ("up", "delete")])   # released at once
        self.assertEqual(fl.engine.held, set())
        for _ in range(4):                                                    # no rise yet: still waiting
            fl.tick(frame(clk, hp=45))
        self.assertEqual(taps(kb, "delete"), 1); self.assertIn("waiting", fl.status.potion)
        fl.tick(frame(clk, hp=85, dt=0.5))                                    # refilled -> worked
        self.assertEqual(fl._pot_fails["hp"], 0)
        fl.tick(frame(clk, hp=44))                                            # low again -> next potion
        self.assertEqual(taps(kb, "delete"), 2); self.assertTrue(fl.status.running)

    def test_hp_potions_without_effect_stop_the_bot(self):
        fl, kb, es, clk, notes = loop(cfg=POT)
        for _ in range(40):
            fl.tick(frame(clk, hp=45, dt=0.3))
            if not fl.status.running:
                break
        self.assertFalse(fl.status.running)
        self.assertEqual(taps(kb, "delete"), 3)                               # potion_max_tries
        self.assertIn("out of potions or wrong key 'delete'", fl.status.stopped_reason)
        self.assertEqual(fl.engine.held, set()); self.assertTrue(notes)

    def test_mp_potions_without_effect_only_switch_mp_off(self):
        fl, kb, es, clk, notes = loop(cfg=POT)
        for _ in range(40):
            fl.tick(frame(clk, hp=90, mp=10, dt=0.3))
        self.assertTrue(fl.status.running)
        self.assertEqual(taps(kb, "end"), 3); self.assertIn("mp", fl._pot_off)
        self.assertEqual(len(notes), 1); self.assertIn("MP potions off", notes[0])

    def test_practice_mode_shows_but_never_presses(self):
        fl, kb, *_ = loop(mode="dry_run", cfg=POT)
        fl.tick(frame(fl.clock, hp=40, mp=10))
        self.assertEqual(kb.events, [])
        self.assertIn("would drink HP potion (delete)", fl.status.potion)
        fl.tick(frame(fl.clock, hp=90, mp=10))
        self.assertIn("would drink MP potion (end)", fl.status.potion); self.assertEqual(kb.events, [])

    def test_unreadable_bar_or_game_not_in_front_sends_nothing(self):
        fl, kb, es, clk, _ = loop(cfg=POT)
        fl.tick(frame(clk, hp=UNREAD))                                        # HP not read on this frame
        self.assertEqual(taps(kb, "delete"), 0)
        fl2, kb2, *_ = loop(cfg=POT, fg=False)
        fl2.tick(frame(fl2.clock, hp=40))
        self.assertEqual(kb2.events, []); self.assertIn("not in front", fl2.status.potion)

    def test_safety_stop_still_wins_below_its_level(self):
        fl, kb, es, clk, notes = loop(cfg=POT)
        fl.tick(frame(clk, hp=25))
        self.assertFalse(fl.status.running); self.assertIn("is below 30%", fl.status.stopped_reason)   # unchanged text
        self.assertEqual(taps(kb, "delete"), 0)

    def test_potion_while_walking_keeps_the_walk(self):
        fl, kb, es, clk, _ = loop(cfg=POT)
        fl.tick(frame(clk, hp=90, monsters=[mon(900)]))
        self.assertEqual(fl.engine.held, {"right"})
        fl.tick(frame(clk, hp=45, monsters=[mon(900)]))
        self.assertEqual(taps(kb, "delete"), 1); self.assertEqual(fl.engine.held, {"right"})

    def test_emergency_stop_blocks_potions(self):
        fl, kb, es, clk, _ = loop(cfg=POT)
        es.trigger("test")
        fl.tick(frame(clk, hp=40))
        self.assertEqual(taps(kb, "delete"), 0); self.assertFalse(fl.status.running)


class TestPotionEdgeCases(unittest.TestCase):
    def test_low_hp_and_mp_together_hp_first_one_key_per_frame(self):
        fl, kb, es, clk, _ = loop(cfg=POT)
        fl.tick(frame(clk, hp=40, mp=10))
        self.assertEqual((taps(kb, "delete"), taps(kb, "end")), (1, 0)); self.assertIn("MP potion next", fl.status.potion)
        fl.tick(frame(clk, hp=40, mp=10))
        self.assertEqual((taps(kb, "delete"), taps(kb, "end")), (1, 1))       # MP on the next frame, HP still pending
        fl2, kb2, *_ = loop(mode="dry_run", cfg=POT)
        fl2.tick(frame(fl2.clock, hp=40, mp=10))
        self.assertEqual(kb2.events, []); self.assertIn("would drink HP", fl2.status.potion)

    def test_no_potion_on_stale_frames_without_character_or_failed_capture(self):
        from msbot.observation import CaptureStatus
        from tests.test_farm_planner import obs
        for kw in (dict(t_age=1.0), dict(player=None), dict(capture=CaptureStatus.CAPTURE_FAILED)):
            fl, kb, es, clk, _ = loop(cfg=POT)
            clk.t += 0.1
            o = obs(t=clk.t - kw.pop("t_age", 0.01), monsters=[], marker=(100.0, 60.0), hp=VitalObs(40.0),
                    hp_status=Status.OK, **kw)
            fl.tick(o)
            self.assertEqual(taps(kb, "delete"), 0, kw)

    def test_unreadable_bar_while_waiting_is_not_counted_as_failure(self):
        # H1 adaptation: the branch predates D47 (foreground HP unreadable > 1 s latches a stop). A short gap (the drain
        # animation) keeps the potion waiting and is never counted; a long gap ends in the unchanged D47 safety stop.
        fl, kb, es, clk, _ = loop(cfg=POT)
        fl.tick(frame(clk, hp=40))
        for _ in range(8):                                                    # 0.8 s unreadable: paused, not counted
            fl.tick(frame(clk, hp=UNREAD))
        self.assertEqual((taps(kb, "delete"), fl._pot_fails["hp"]), (1, 0)); self.assertTrue(fl.status.running)
        for _ in range(9):                                                    # readable, no rise, past the 1.5 s check
            fl.tick(frame(clk, hp=40))
        self.assertEqual(fl._pot_fails["hp"], 1)
        fl2, kb2, es2, clk2, _ = loop(cfg=POT)
        fl2.tick(frame(clk2, hp=40))
        for _ in range(15):                                                   # 1.5 s unreadable: the D47 stop wins
            fl2.tick(frame(clk2, hp=UNREAD))
        self.assertFalse(fl2.status.running); self.assertIn("HP unreadable", fl2.status.stopped_reason)
        self.assertEqual((taps(kb2, "delete"), fl2._pot_fails["hp"]), (1, 0)); self.assertEqual(fl2.engine.held, set())

    def test_only_frames_captured_after_the_tap_count(self):
        from tests.test_farm_planner import obs
        fl, kb, es, clk, _ = loop(cfg=POT)
        fl.tick(frame(clk, hp=40)); sent_t = fl._pot["hp"][0]
        clk.t += 0.1
        fl.tick(obs(t=sent_t - 0.05, monsters=[], marker=(100.0, 60.0), hp=VitalObs(90.0), hp_status=Status.OK))
        self.assertIsNotNone(fl._pot["hp"])                                   # an older frame never proves a potion
        fl.tick(frame(clk, hp=70, dt=0.25))                                   # a later frame does - at once
        self.assertIsNone(fl._pot["hp"]); self.assertEqual(fl._pot_fails["hp"], 0)

    def test_emergency_stop_while_a_potion_is_pending_and_restart_clears_it(self):
        fl, kb, es, clk, notes = loop(cfg=POT)
        fl.tick(frame(clk, hp=40)); fl._pot_fails["hp"] = 2
        es.trigger("F12")
        n = len(kb.events)
        fl.tick(frame(clk, hp=40))
        self.assertFalse(fl.status.running); self.assertEqual(len(kb.events), n)   # nothing sent after the stop
        self.assertEqual(fl.engine.held, set())
        es.reset(); fl.start("dry_run"); fl.stop("test")
        self.assertEqual((fl._pot, fl._pot_fails), ({"hp": None, "mp": None}, {"hp": 0, "mp": 0}))

    def test_disconnect_character_gone_stops_without_potions(self):
        fl, kb, es, clk, notes = loop(cfg=POT)
        fl.tick(frame(clk, hp=90))
        from tests.test_farm_planner import obs
        for _ in range(40):                                                   # login screen / disconnected: no player
            clk.t += 0.1
            fl.tick(obs(t=clk.t - 0.01, player=None, monsters=[], marker=None, hp=None,
                        hp_status=Status.NOT_FOUND))                          # no HUD: HP not readable
            if not fl.status.running:
                break
        self.assertFalse(fl.status.running)                                   # the first existing guard to fire
        self.assertTrue(any(w in fl.status.stopped_reason for w in ("HP unreadable", "character not seen")),
                        fl.status.stopped_reason)                             # (D47 1 s before the 3 s lost check)
        self.assertEqual(taps(kb, "delete"), 0)


class TestPotionSettings(unittest.TestCase):
    def test_validation(self):
        for bad in (dict(hp_potion_key="delete", hp_potion_pct=30.0),        # not above the safety stop
                    dict(hp_potion_key="ctrl"),                              # the attack key
                    dict(hp_potion_key="left"),
                    dict(hp_potion_key="end", mp_potion_key="end"),
                    dict(mp_potion_key="f13"),
                    dict(mp_potion_key="end", mp_potion_pct=0.0)):
            with self.assertRaises(ValueError, msg=bad):
                replace(FarmConfig(), **bad).validate()
        replace(FarmConfig(), hp_potion_key="delete", mp_potion_key="end").validate()

    def test_saved_and_old_files_load_with_potions_off(self):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        save_farm(d, replace(FarmConfig(), hp_potion_key="home", hp_potion_pct=60.0))
        c = load_farm(d); self.assertEqual((c.hp_potion_key, c.hp_potion_pct, c.mp_potion_key), ("home", 60.0, ""))
        old = json.loads((d / "farm.json").read_text())
        for k in list(old):
            if "potion" in k:
                del old[k]
        (d / "farm.json").write_text(json.dumps(old))                        # a farm.json from before potions
        self.assertEqual(load_farm(d).hp_potion_key, "")

    def test_invalid_potion_values_in_the_file_keep_the_other_settings(self):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        save_farm(d, replace(FarmConfig(), left_bound=20.0, right_bound=80.0, key_attack="z"))
        j = json.loads((d / "farm.json").read_text()); j["hp_potion_key"] = "f13"; j["mp_potion_pct"] = 500
        (d / "farm.json").write_text(json.dumps(j))
        c = load_farm(d)
        self.assertEqual((c.left_bound, c.right_bound, c.key_attack), (20.0, 80.0, "z"))   # edges / keys kept
        self.assertEqual((c.hp_potion_key, c.mp_potion_pct), ("", 20.0))                   # potions off

    def test_new_map_takes_the_potion_keys_of_the_character(self):
        from msbot import maplib
        from msbot.config import ConfigStore
        from tests import synthetic as S
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        old = ConfigStore(d / "old"); p = S.profile(); old.save_profile(p)
        old.save_app({"active_profile": p.name})
        save_farm(old.profiles_dir / p.name, replace(FarmConfig(), hp_potion_key="home", hp_potion_pct=55.0))
        new = ConfigStore(d / "new"); pack = maplib.load_packs()[0]
        maplib.build_profile(new, pack, old_store=old)
        c = load_farm(new.profiles_dir / pack.id)
        self.assertEqual((c.hp_potion_key, c.hp_potion_pct), ("home", 55.0))

    def test_every_potion_key_can_be_sent(self):
        from msbot.farm.config import POTION_KEY_NAMES
        from msbot.farm.input import SCAN
        self.assertFalse(set(POTION_KEY_NAMES) - set(SCAN))
        # no two keys the BOT sends share a scan code. (H1: the bot's own keys only - tools/lab_warp.make_keyboard adds its
        # chat keys to the process-wide SCAN, which test_lab_warp does inside the shared test process.)
        from msbot.farm.config import KEY_NAMES
        ours = sorted(set(POTION_KEY_NAMES) | set(KEY_NAMES) | {"up", "down"})
        self.assertEqual(len({SCAN[k] for k in ours}), len(ours))


class TestPotionsOnRecordedHp(unittest.TestCase):
    """The HP the bot read in the recorded farm runs, replayed through the potion logic at the real timestamps."""
    def test_recorded_runs(self):
        runs = sorted(glob.glob("data/farm_runs/*/trace.jsonl"))
        if not runs:
            self.skipTest("recordings missing")
        cfg = replace(POT, potion_max_tries=99, min_hp_pct=1.0)
        total = 0
        for f in runs:
            seq = [(d["t"], d["hp"]) for d in map(json.loads, open(f)) if isinstance(d.get("hp"), (int, float))]
            fl, kb, es, clk, _ = loop(cfg=cfg)
            clk.t = seq[0][0] if seq else clk.t
            sent = []
            for t, hp in seq:
                clk.t = t + 0.01
                fl.tick(frame(clk, hp=hp, dt=0.0))
                if taps(kb, "delete") > len(sent):
                    sent.append((t, hp))
            for (t, hp) in sent:
                self.assertLess(hp, 50.0)                                     # only below the level
            for (a, ha), (b, _) in zip(sent, sent[1:]):                     # never a 2nd potion before the
                seen = [hp for t, hp in seq if a < t <= b]                       # 1st was judged: a rise or the
                self.assertTrue(b - a >= cfg.potion_check_s - 0.05 or max(seen) >= ha + cfg.potion_rise_pct)
            total += len(sent)
        self.assertGreater(total, 0)


if __name__ == "__main__":
    unittest.main()
