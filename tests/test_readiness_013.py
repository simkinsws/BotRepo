"""Release 0.1.3, package C1: the Smart Patrol readiness core (msbot.readiness), the Start gate in FarmPanel's start
chain and the feet / name dependency of the calibration (plan C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/
RELEASE_0_1_3_PLAN.md, section 0.3; root cause INSTALLED_0_1_2_RUNTIME_INVESTIGATION.md F1 / F2 / F5).

OFFLINE ONLY. Synthetic profiles shaped like the real ones (no user file or image is copied): the installed 0.1.2 one
(feet offset 0, name tag calibrated against it: name_dy 66) and the development one (feet 60). The Start gate runs
through the REAL MainWindow / FarmPanel start chain with the F-13 wiring fakes (tests/test_f13_app_wiring: a fake
window API, a recording keyboard mock, a fake key-release guard, fake lab verification, fake R-B8): nothing can reach
the OS."""
import json
import os
import shutil
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from msbot import character_keys as CK  # noqa: E402
from msbot import map_settings as MS  # noqa: E402
from msbot import readiness as RD  # noqa: E402
from msbot import release  # noqa: E402
from msbot.calibration_flow import CalibrationFlow  # noqa: E402
from msbot.config import ConfigStore, character_key, head_print  # noqa: E402
from msbot.farm import input as inp  # noqa: E402
from msbot.farm import lab_verification as LV  # noqa: E402
from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.farm.input import SCAN  # noqa: E402
from msbot.farm.loop import FarmLoop  # noqa: E402
from msbot.observation import CaptureStatus, MinimapObs, Observation, Status, VitalObs  # noqa: E402
from msbot.smart_patrol import app_config as AC  # noqa: E402
from msbot.smart_patrol import app_run as AR  # noqa: E402
from msbot.ui.farm_panel import FarmPanel  # noqa: E402
from tests import synthetic as S  # noqa: E402
from tests.test_f13_app_wiring import FSOE, HHG1, HHG2, InjectedLab, _Panel  # noqa: E402
from tests.test_lab_verification import expired, good  # noqa: E402
from tests.test_map_settings import saved_before_m1  # noqa: E402
from tests.test_name_tag import name_template, scene as name_scene  # noqa: E402
from tests.test_recording_consent import R, configuration  # noqa: E402

NOW = 1000.0
ACTIVE = {"state": "active", "reason": "loaded"}         # the native self-test passed (NativeNorm.status shape)
ITEM_KEYS = {"id", "label", "level", "status", "reason", "evidence", "fix"}
IDS = ["connection", "map", "minimap", "character_head", "character_feet", "character_name", "hp_bar", "mp_bar", "keys",
       "monster_data", "cap_combat", "cap_potions", "cap_native", "cap_stand_jump_grab", "cap_located_walk"]
FEET_REFUSAL = ("Smart Patrol cannot start: Character feet not calibrated - open Setup > Character feet. No input is "
                "sent.")


def installed():
    """Shaped like the installed 0.1.2 character profile: heads, HP / MP, the name tag calibrated while the feet offset
    was still 0 (name_dx 10, name_dy 66), feet offset 0."""
    p = S.profile().with_template(character_key("name"), name_template())
    return replace(p, character=replace(p.character, feet_offset=0, name_dx=10, name_dy=66))


def development():
    """Shaped like the development profiles: feet offset 60, name tag 11 px under the feet."""
    p = S.profile().with_template(character_key("name"), name_template())
    return replace(p, character=replace(p.character, feet_offset=60, name_dx=10, name_dy=11))


def obs(**over):
    """An observation of a usable foreground picture: minimap, marker, HP and MP read, and (INV-78) the rope position
    measured from the name tag in both facings (engine._body; tests/test_inv78_position.TestLiveRopePosition covers
    the other states)."""
    o = Observation(frame_id=1, t=NOW, capture=CaptureStatus.OK, frame_size=(1366, 768), foreground=True,
                    minimap=MinimapObs(S.MAP_RECT, "auto"), minimap_status=Status.OK, marker=(60.0, 90.0),
                    marker_status=Status.OK, hp=VitalObs(100.0), hp_status=Status.OK, mp=VitalObs(80.0),
                    mp_status=Status.OK, body_source="mirror")
    return replace(o, **over)


class _Store(unittest.TestCase):
    def setUp(self):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        self.store = ConfigStore(d)
        if AC.jump_live():                          # jump attacks run (constant + app authorization), so its
            p = mock.patch.object(AC, "jump_live", return_value=False)   # jump item would join every report;
            p.start(); self.addCleanup(p.stop)        # these tests are not about it (c3 covers it)

    def resolved(self, mid=FSOE, attack="ctrl", **req):
        """app_config.resolve on complete map settings (attack ctrl, HP potion delete at 50 %)."""
        saved_before_m1(self.store, mid, replace(FarmConfig(), key_attack=attack, hp_potion_key="delete",
                                                 hp_potion_pct=50.0))                    # a configured user's (M-1)
        return AC.resolve(self.store, mid, AC.RunRequest(**req), "ctrl", sorted(SCAN))

    def report(self, profile, **kw):
        args = dict(obs=obs(), connected=True, now=NOW, client={"label": "Cosmic"}, map_id=FSOE, map_geometry=True,
                    map_status="ok", map_label="The Forest South of Ellinia (100040000)")
        if "resolved" not in kw:
            args["resolved"] = self.resolved()
        args.update(kw)
        return RD.evaluate(profile, **args)


def item(rep, iid):
    return next(i for i in rep["items"] if i["id"] == iid)


NO_DATA = ("Smart Patrol cannot start: No monster data for this map: combat cannot work here - switch Combat off or "
           "choose another map. No input is sent.")
# monster id -> (maps, {frame: usable}); default: FSOE ok, HHG1 partial, HHG2 no usable reference
CATALOG = {"100": ([FSOE, HHG1], {"a": True, "b": False}), "200": ([HHG1], {"a": False}), "300": ([HHG2], {"a": False})}


def make_catalog(root, spec=CATALOG, built=True):
    """A synthetic R-B8 catalog folder (<monster id>/meta.json + RGBA sprites: opaque = a usable reference, fully
    transparent = none) and, when built, its cache written by the REAL rb8.catalog.Catalog.load. (src, cache)."""
    import cv2
    import numpy as np
    from rb8 import catalog as RC
    src, cache = Path(root) / "catalog", Path(root) / "cache"
    for mid, (maps, frames) in spec.items():
        d = src / mid; d.mkdir(parents=True)
        (d / "meta.json").write_text(json.dumps({"name": f"monster {mid}", "frames": list(frames), "maps": maps}),
                                     encoding="utf-8")
        for fr, usable in frames.items():
            a = np.zeros((24, 24, 4), np.uint8); a[..., :3] = (40, 120, 200); a[..., 3] = 255 if usable else 0
            cv2.imwrite(str(d / f"{fr}.png"), a)
    if built:
        RC.Catalog(src, cache).load()
    return src, cache


class TestContract(_Store):
    def test_shape_ids_levels_and_json(self):
        rep = self.report(development())
        self.assertEqual(set(rep), {"items", "start_ok", "blocking"})
        self.assertEqual([i["id"] for i in rep["items"]], IDS)
        for i in rep["items"]:
            extra = ({"requested", "approved", "effective"} if i["id"].startswith("cap_")
                     else {"advisory"} if i["id"] == "keys" else set())   # KM spec 4.3 item 3 (informational)
            self.assertEqual(set(i), ITEM_KEYS | extra, i)
            self.assertIn(i["level"], (RD.MANDATORY, RD.RECOMMENDED, RD.OPTIONAL))
            self.assertIn(i["status"], (RD.READY, RD.ACTION, RD.UNAVAILABLE, RD.NOT_VERIFIED))
            self.assertTrue(i["fix"] is None or i["fix"] in RD.STEPS, i)
            self.assertTrue(i["reason"] and i["evidence"], i)
        self.assertEqual(RD.STEPS, ("welcome", "connection", "map", "appearance", "feet", "name", "bars", "keys",
                                    "final"))
        json.loads(json.dumps(rep))                                       # JSON-able as it is
        levels = {i["id"]: i["level"] for i in rep["items"]}
        for iid in ("connection", "map", "minimap", "character_head", "character_feet", "hp_bar", "mp_bar", "keys"):
            self.assertEqual(levels[iid], RD.MANDATORY, iid)              # mp_bar: acceptance K-2 (review M-2)
        self.assertEqual(levels["character_name"], RD.MANDATORY)              # INV-78 (owner D-2, 2026-12-11)
        self.assertEqual(levels["monster_data"], RD.MANDATORY)            # combat is on by default
        self.assertEqual(levels["cap_combat"], RD.OPTIONAL)


class TestProfiles(_Store):
    def test_installed_profile_feet_zero_refuses_with_the_feet_reason(self):
        rep = self.report(installed())
        feet = item(rep, "character_feet")
        self.assertEqual((feet["status"], feet["fix"]), (RD.ACTION, "feet"))
        self.assertEqual(feet["evidence"], "feet offset 0 px; valid 4-150 px")
        self.assertFalse(rep["start_ok"]); self.assertEqual(rep["blocking"], ["character_feet"])
        self.assertEqual(RD.refusal(rep), (FEET_REFUSAL, "feet"))
        name = item(rep, "character_name")                                # its place depends on the feet: not judged
        self.assertEqual((name["status"], name["level"]), (RD.NOT_VERIFIED, RD.MANDATORY))   # INV-78 D-2
        self.assertIn("66 px below the head top", name["evidence"])

    def test_development_profile_feet_60_is_ready(self):
        rep = self.report(development())
        self.assertEqual(item(rep, "character_feet")["status"], RD.READY)
        self.assertEqual(item(rep, "character_name")["status"], RD.READY)
        self.assertTrue(rep["start_ok"], rep["blocking"]); self.assertEqual(rep["blocking"], [])
        self.assertIsNone(RD.refusal(rep))

    def test_feet_only_inside_the_existing_range(self):
        for off, ok in ((None, False), (0, False), (3, False), (4, True), (60, True), (150, True), (151, False),
                        (200, False), (-5, False)):
            with self.subTest(off):
                p = development()
                p = replace(p, character=replace(p.character, feet_offset=off))
                self.assertEqual(RD.feet_ok(p), ok)
                if off is not None:
                    self.assertEqual(item(self.report(p), "character_feet")["status"], RD.READY if ok else RD.ACTION)
        self.assertFalse(RD.feet_ok(None))

    def test_missing_head_template(self):
        p = development().without_template(character_key("right"))
        rep = self.report(p)
        head = item(rep, "character_head")
        self.assertEqual((head["status"], head["fix"]), (RD.ACTION, "appearance"))
        self.assertIn("facing right missing", head["reason"])
        self.assertEqual(rep["blocking"], ["character_head"])
        p = p.without_template(character_key("left"))                     # F2: no character at all
        rep = self.report(replace(p, character=replace(p.character, feet_offset=0)))
        self.assertEqual(rep["blocking"], ["character_head", "character_feet"])
        self.assertEqual(RD.refusal(rep)[0], "Smart Patrol cannot start: Character head not calibrated - open Setup > "
                                             "Character head (1 more item to fix in Setup). No input is sent.")

    def test_missing_hp_or_mp_region_blocks(self):
        p = development()
        rep = self.report(replace(p, vitals=replace(p.vitals, hp_rect=None)))
        hp = item(rep, "hp_bar")
        self.assertEqual((hp["status"], hp["level"], hp["fix"]), (RD.ACTION, RD.MANDATORY, "bars"))
        self.assertEqual(rep["blocking"], ["hp_bar"])
        self.assertIn("HP bar not calibrated - open Setup > HP and MP bars", RD.refusal(rep)[0])
        rep = self.report(replace(p, vitals=replace(p.vitals, mp_rect=None)))   # review M-2: acceptance K-2
        mp = item(rep, "mp_bar")
        self.assertEqual((mp["status"], mp["level"], mp["fix"]), (RD.ACTION, RD.MANDATORY, "bars"))
        self.assertEqual(rep["blocking"], ["mp_bar"])
        self.assertEqual(RD.refusal(rep), ("Smart Patrol cannot start: MP bar not calibrated - open Setup > HP and MP "
                                           "bars. No input is sent.", "bars"))
        rep = self.report(replace(p, vitals=replace(p.vitals, hp_rect=None, mp_rect=None)))
        self.assertEqual(rep["blocking"], ["hp_bar", "mp_bar"])
        # a temporarily unreadable MP bar (a calibrated region) never blocks: the same picture rule as HP
        for o in (obs(mp=None, mp_status=Status.EMPTY_OR_MISALIGNED, mp_detail="animating"), obs(t=NOW - 5.0), None):
            with self.subTest(o=o):
                rep = self.report(p, obs=o, connected=True)
                self.assertEqual(item(rep, "mp_bar")["status"], RD.NOT_VERIFIED); self.assertTrue(rep["start_ok"])
        rep = self.report(p, obs=obs(mp=None, mp_status=Status.OUT_OF_FRAME, mp_detail="does not fit 800x600"))
        self.assertEqual(rep["blocking"], ["mp_bar"])                     # a current picture: the region misfits

    def test_name_tag_is_mandatory_for_smart_patrol(self):
        """INV-78 (owner D-2, 2026-12-11; was 'recommended, never blocking'): rope entries take the character's
        position from the name tag, so a missing or misplaced name tag refuses Start with the name reason."""
        p = development().without_template(character_key("name"))
        rep = self.report(p)
        self.assertEqual((item(rep, "character_name")["status"], item(rep, "character_name")["fix"]), (RD.ACTION, "name"))
        self.assertFalse(rep["start_ok"]); self.assertEqual(rep["blocking"], ["character_name"])
        stale = replace(development(), character=replace(development().character, name_dy=71))   # feet re-set alone
        name = item(self.report(stale), "character_name")                 # (0.1.2): the name sits 60 px too low
        self.assertEqual((name["status"], name["fix"]), (RD.ACTION, "name"))
        self.assertFalse(self.report(stale)["start_ok"])

    def test_live_items_follow_the_latest_picture(self):
        p = development()
        rep = self.report(p, obs=None, connected=True)                    # capture running, no picture yet
        for iid in ("connection", "minimap", "hp_bar", "mp_bar"):
            self.assertEqual(item(rep, iid)["status"], RD.NOT_VERIFIED, iid)
        self.assertTrue(rep["start_ok"])                                  # not verified never blocks
        rep = self.report(p, obs=None, connected=False)
        self.assertEqual(rep["blocking"], ["connection"])
        old = self.report(p, obs=obs(t=NOW - 5.0))                        # older than the session's stale limit
        self.assertEqual(item(old, "hp_bar")["status"], RD.NOT_VERIFIED)
        self.assertIn("5.0 s old", item(old, "hp_bar")["evidence"])
        for cap in (CaptureStatus.WINDOW_MINIMIZED, CaptureStatus.WINDOW_NOT_FOUND):   # S1 checks the window at Start
            rep = self.report(p, obs=obs(capture=cap))                    # (a picture of it may predate its return)
            con = item(rep, "connection")
            self.assertEqual((con["status"], con["fix"], rep["start_ok"]), (RD.NOT_VERIFIED, "connection", True), cap)
            self.assertIn("MapleStory", con["reason"])
        rep = self.report(p, obs=obs(capture=CaptureStatus.WRONG_RESOLUTION))    # a current picture: wrong size
        self.assertEqual((item(rep, "connection")["status"], rep["blocking"]), (RD.ACTION, ["connection"]))
        rep = self.report(p, obs=obs(capture=CaptureStatus.WRONG_RESOLUTION, t=NOW - 5.0))
        self.assertEqual(item(rep, "connection")["status"], RD.NOT_VERIFIED); self.assertTrue(rep["start_ok"])
        rep = self.report(p, obs=obs(capture=CaptureStatus.EMPTY_FRAME))  # loading / covered: transient
        self.assertEqual(item(rep, "connection")["status"], RD.NOT_VERIFIED); self.assertTrue(rep["start_ok"])
        rep = self.report(p, obs=obs(foreground=False))                   # not in front: still connected
        self.assertEqual(item(rep, "connection")["status"], RD.READY)
        self.assertIn("not in front", item(rep, "connection")["evidence"])
        rep = self.report(p, obs=obs(hp=None, hp_status=Status.EMPTY_OR_MISALIGNED, hp_detail="HP bar is animating"))
        self.assertEqual(item(rep, "hp_bar")["status"], RD.NOT_VERIFIED); self.assertTrue(rep["start_ok"])
        rep = self.report(p, obs=obs(hp=None, hp_status=Status.OUT_OF_FRAME, hp_detail="does not fit 800x600"))
        self.assertEqual((item(rep, "hp_bar")["status"], rep["blocking"]), (RD.ACTION, ["hp_bar"]))
        rep = self.report(p, obs=obs(marker=None, marker_status=Status.AMBIGUOUS))   # transient (seen live)
        self.assertEqual(item(rep, "minimap")["status"], RD.NOT_VERIFIED); self.assertTrue(rep["start_ok"])
        q = replace(p, minimap=replace(p.minimap, mode="manual", manual_rect=None))
        self.assertEqual(self.report(q)["blocking"], ["minimap"])

    def test_map_rules(self):
        p = development()
        rep = self.report(p, map_id=None, map_geometry=False, map_status="none", resolved=None)
        self.assertEqual(rep["blocking"], ["map"])
        rep = self.report(p, map_status="wrong", shown_label="Henesys Hunting Ground I (104040000)")
        self.assertIn("The game shows Henesys Hunting Ground I", item(rep, "map")["reason"])
        self.assertEqual(rep["blocking"], ["map"])
        self.assertEqual(self.report(p, map_status="unseen")["blocking"], ["map"])
        self.assertTrue(self.report(p, map_status="unseen", obs=None)["start_ok"])   # as start_check_map: no frame
        # review minor 2: a window-state picture (minimized, empty, none, too old) never makes the map refuse
        for o in (obs(capture=CaptureStatus.WINDOW_MINIMIZED), obs(capture=CaptureStatus.EMPTY_FRAME), None,
                  obs(t=NOW - 5.0)):
            for st in ("wrong", "unseen"):
                with self.subTest(o=o, st=st):
                    rep = self.report(p, obs=o, connected=True, map_status=st, shown_label="Henesys Hunting Ground I")
                    m = item(rep, "map")
                    self.assertEqual((m["status"], m["fix"], rep["start_ok"]), (RD.NOT_VERIFIED, "map", True), m)
                    self.assertIn(f"map identity {st}", m["evidence"])
        off = self.report(p, map_status="off")                            # no title: the start gate confirms it
        self.assertEqual(item(off, "map")["status"], RD.NOT_VERIFIED); self.assertTrue(off["start_ok"])


class TestCapabilities(_Store):
    def test_combat_requested_but_feet_not_ready_is_not_effective_with_the_reason(self):
        rep = self.report(installed())
        c = item(rep, "cap_combat")
        self.assertEqual((c["requested"], c["approved"], c["effective"]), (True, True, False))
        self.assertEqual(c["status"], RD.ACTION)
        self.assertEqual(c["reason"], "On - NOT READY: Character feet not calibrated")
        self.assertEqual(c["fix"], "feet")
        self.assertEqual(item(rep, "cap_potions")["status"], RD.READY)    # potions need HP and keys only

    def test_rows_requested_approved_effective(self):
        rep = self.report(development(), native_test=ACTIVE)             # review M-3: native after its self-test
        for iid in ("cap_potions", "cap_native", "cap_stand_jump_grab", "cap_located_walk"):
            r = item(rep, iid)
            self.assertEqual((r["status"], r["requested"], r["approved"], r["effective"]), (RD.READY, True, True, True),
                             r)
        r = item(self.report(development()), "cap_native")                # before it: checked at Start, never ready
        self.assertEqual((r["status"], r["reason"], r["effective"]), (RD.NOT_VERIFIED, "On - checked at Start", None))
        c = item(rep, "cap_combat")                                       # R-B8 not loaded here: not verified
        self.assertEqual((c["status"], c["effective"]), (RD.NOT_VERIFIED, None))
        self.assertIn("Monster data", c["evidence"])
        res = self.resolved(combat=False, located_walk=False)
        rep = self.report(development(), resolved=res)
        for iid in ("cap_combat", "cap_located_walk"):
            r = item(rep, iid)
            self.assertEqual((r["status"], r["reason"], r["requested"], r["effective"]),
                             (RD.UNAVAILABLE, "Off (your setting)", False, False))
        self.assertEqual(item(rep, "monster_data")["level"], RD.OPTIONAL)
        with mock.patch.object(AC, "APP_STAND_JUMP_GRAB_APPROVED", False):
            r = item(self.report(development()), "cap_stand_jump_grab")
        self.assertEqual((r["status"], r["approved"], r["effective"]), (RD.UNAVAILABLE, False, False))
        self.assertIn("not approved", r["reason"])
        r = item(self.report(development(), native_fault="fault inside native code: test"), "cap_native")
        self.assertEqual((r["status"], r["effective"]), (RD.UNAVAILABLE, False))

    def test_monster_data_from_an_already_loaded_catalog(self):
        def rb8(status):
            return SimpleNamespace(cat=SimpleNamespace(references_for_map=lambda mid: (status, [{}] * 3 if status in
                                                                                         ("ok", "partial") else [])),
                                   error=None)
        rep = self.report(development(), rb8=rb8("ok"))
        self.assertEqual(item(rep, "monster_data")["status"], RD.READY)
        self.assertEqual((item(rep, "cap_combat")["status"], item(rep, "cap_combat")["effective"]), (RD.READY, True))
        rep = self.report(development(), rb8=rb8("unknown_map"))          # combat on a map without monster data
        self.assertEqual(rep["blocking"], ["monster_data"])
        self.assertIn("switch Combat off", item(rep, "monster_data")["reason"])
        self.assertEqual(item(rep, "cap_combat")["status"], RD.ACTION)
        rep = self.report(development(), rb8=rb8("unknown_map"), resolved=self.resolved(combat=False))
        self.assertEqual((item(rep, "monster_data")["status"], rep["start_ok"]), (RD.UNAVAILABLE, True))
        bad = SimpleNamespace(cat=None, error="catalog unavailable: test")
        self.assertEqual(self.report(development(), rb8=bad)["blocking"], ["monster_data"])

    def test_keys_follow_the_resolved_configuration(self):
        rep = self.report(development(), resolved=self.resolved(attack="x"))   # the map's saved key differs
        k = item(rep, "keys")
        self.assertEqual((k["status"], k["fix"]), (RD.ACTION, "keys"))
        self.assertIn("attack key", k["reason"])
        self.assertEqual(rep["blocking"], ["keys"])
        self.assertEqual(item(rep, "cap_combat")["status"], RD.ACTION)
        k = item(self.report(development()), "keys")
        self.assertEqual(k["status"], RD.READY)
        self.assertIn("F12 reserved for the emergency stop", k["evidence"])
        self.assertIn("HP potion 'delete' below 50 %", k["evidence"])
        self.assertEqual(item(self.report(development(), resolved=None), "keys")["status"], RD.NOT_VERIFIED)

    def test_f12_in_the_session_keys_is_refused(self):
        """Review minor 5: F12 is the emergency stop; a configuration that would press it blocks the Start."""
        res = self.resolved(combat=False)
        for k in ("f12", "F12"):
            with self.subTest(k=k):
                rep = self.report(development(), resolved=replace(res, session_keys=tuple(res.session_keys) + (k,)))
                keys = item(rep, "keys")
                self.assertEqual((keys["status"], keys["fix"]), (RD.ACTION, "keys"))
                self.assertEqual(keys["reason"], "F12 is reserved for the emergency stop")
                self.assertEqual(rep["blocking"], ["keys"])
                self.assertEqual(RD.refusal(rep), ("Smart Patrol cannot start: F12 is reserved for the emergency stop "
                                                   "- open Setup > Keys. No input is sent.", "keys"))


ADVISED = ("Your character was calibrated again{on}, after these keys were saved. If this is a different character, "
           "check the keys and Save. The previous keys are kept in the calibration backup.")   # spec 4.3 item 3
CALIBRATED_AT = 1765310400.0


def advised_text(at=CALIBRATED_AT):
    return ADVISED.format(on="" if at is None else f" on {time.strftime('%Y-%m-%d %H:%M', time.localtime(at))}")


def write_keys(root, calibration="fp-old", raw=None, **over):
    """A keys file as keys.save writes it (attack ctrl, HP delete at 50 %, the calibration stamp of its save)."""
    doc = dict(schema=1, rev=1, attack_key="ctrl", hp_potion_key="delete", hp_potion_pct=50.0, items={},
               layout="layout-test", catalog="catalog-test", calibration=calibration)
    doc.update(over)
    p = CK.keys_path(root); p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(json.dumps(doc).encode("utf-8") if raw is None else raw)
    return p


def write_calibration(root, fingerprint="fp-new", at=CALIBRATED_AT):
    """character.json as ConfigStore.save_profile writes it for the character calibrated now."""
    p = CK.keys_path(root).with_name("character.json"); p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"fingerprint": fingerprint, "calibrated": at}), encoding="utf-8")


def without_advisory(rep):
    return dict(rep, items=[dict(i, advisory=None) if i["id"] == "keys" else i for i in rep["items"]])


KEYS_UNCHECKED = RD.KEYS_UNCHECKED            # the Keys reason without a configuration (W1 G-K4: no per-map wording)


def as_unchecked(rep):
    """rep (JSON round trip) with review M3's Keys reason written back as the existing text wherever it appears: the
    capability rows quote the Keys reason in their evidence ("needs Keys: ..."), the existing composition."""
    return json.loads(json.dumps(rep).replace(RD.KEYS_UNREADABLE, KEYS_UNCHECKED))


class TestKeysAdvisory(_Store):
    """Keyboard Mapping spec 4.3 item 3 (D-6 (a); MINOR-11): the Keys item's recalibration advisory. One reading with
    keys.state (character_keys.stored_set). INFORMATIONAL: it never changes a status, start_ok, "blocking", the Start
    refusal or the onboarding wizard's first-run rule."""

    def advised(self, **kw):
        return self.report(development(), keys_root=self.store.root, **kw)

    def advisory(self, **kw):
        return item(self.advised(**kw), "keys")["advisory"]

    def page_says(self):
        """keys.state's own reading of the same folder (the page's banner)."""
        return CK.stored_set(self.store.root, CK.layout(), CK.catalog())["calibration_changed"]

    def test_differing_stamps_show_the_advisory_and_nothing_else_changes(self):
        write_keys(self.store.root); write_calibration(self.store.root)
        with mock.patch.object(CK, "stored_set", wraps=CK.stored_set) as read:
            rep = self.advised()
        read.assert_called_once_with(self.store.root, None, None)         # keys.state's reading, no second rule
        self.assertTrue(self.page_says())
        k = item(rep, "keys")
        self.assertEqual(k["advisory"], advised_text())
        self.assertEqual((k["status"], k["fix"], k["reason"]), (RD.READY, None, "Keys set"))
        self.assertEqual((rep["start_ok"], rep["blocking"], RD.refusal(rep)), (True, [], None))
        plain = self.report(development())                                # not checked: advisory None
        self.assertIsNone(item(plain, "keys")["advisory"])
        self.assertEqual(without_advisory(rep), plain)                    # every item, start_ok and blocking the same
        json.loads(json.dumps(rep))
        # a Keys item that blocks, or is not verified, stays exactly so: the advisory adds or removes no refusal
        for res in (self.resolved(attack="x"), None):
            with self.subTest(resolved=None if res is None else "refused"):
                rep, plain = self.advised(resolved=res), self.report(development(), resolved=res)
                self.assertEqual(item(rep, "keys")["advisory"], advised_text())
                self.assertEqual(without_advisory(rep), plain)
                self.assertEqual(RD.refusal(rep), RD.refusal(plain))
        write_calibration(self.store.root, at=None)                       # the time is unknown: no date
        self.assertEqual(self.advisory(), advised_text(None))

    def test_the_advisory_never_opens_the_wizard(self):
        from msbot.ui import onboarding_commands as OC
        write_keys(self.store.root); write_calibration(self.store.root)
        rep, plain = self.advised(), self.report(development())
        self.assertEqual(item(rep, "keys")["advisory"], advised_text())
        done = dict(OC.empty_record(), done=list(RD.STEPS), completed=True, completed_at=NOW)
        for rec in (OC.empty_record(), done):
            with self.subTest(completed=rec["completed"]):
                a = OC.build_state(dict(rep, scope="full"), rec, "main")
                b = OC.build_state(dict(plain, scope="full"), rec, "main")
                self.assertFalse(a["auto_open"])
                for k in ("auto_open", "steps", "start", "start_note", "can_finish", "finish_blocking", "finish_note"):
                    self.assertEqual(a[k], b[k], k)

    def test_equal_stamps_no_advisory(self):
        write_keys(self.store.root, calibration="fp-same"); write_calibration(self.store.root, fingerprint="fp-same")
        self.assertIsNone(self.advisory())
        self.assertFalse(self.page_says())

    def test_either_stamp_null_no_advisory(self):
        cases = {"keys saved before the first calibration": dict(calibration=None),
                 "no character.json": dict(current=False),
                 "character.json without a fingerprint": dict(fingerprint=None),
                 "both null": dict(calibration=None, fingerprint=None)}
        for name, c in cases.items():
            with self.subTest(name):
                shutil.rmtree(CK.keys_path(self.store.root).parent, ignore_errors=True)
                write_keys(self.store.root, calibration=c.get("calibration", "fp-old"))
                if c.get("current", True):
                    write_calibration(self.store.root, fingerprint=c.get("fingerprint", "fp-new"))
                rep = self.advised()
                self.assertIsNone(item(rep, "keys")["advisory"])
                self.assertFalse(self.page_says())
                self.assertEqual(rep, self.report(development()))

    def test_no_keys_file_no_advisory(self):
        write_calibration(self.store.root)
        self.assertFalse(CK.exists(self.store.root))
        rep = self.advised()
        self.assertEqual((item(rep, "keys")["status"], item(rep, "keys")["advisory"]), (RD.READY, None))
        self.assertEqual(rep, self.report(development()))

    def test_an_unreadable_keys_file_no_advisory_the_existing_pattern(self):
        """The Keys item reads as it does today: FarmPanel._sp_resolve raises on the file, so readiness gets no
        resolved configuration (not verified; the Start chain refuses with the user text). No advisory: the page
        shows its own unreadable state, and an unreadable file's stamp is not trusted. Its reason names the file
        (review M3, TestKeysUnreadableReason); nothing else differs."""
        write_calibration(self.store.root)
        for raw in (b"not json", b'{"schema": 2, "rev": 1}', b'{"schema": 1, "rev": "two", "attack_key": "z"}'):
            with self.subTest(raw=raw):
                write_keys(self.store.root, raw=raw)
                rep = self.advised(resolved=None)
                k = item(rep, "keys")
                self.assertEqual((k["status"], k["advisory"], k["reason"]), (RD.NOT_VERIFIED, None, RD.KEYS_UNREADABLE))
                self.assertTrue(rep["start_ok"])
                self.assertEqual(as_unchecked(rep), as_unchecked(self.report(development(), resolved=None)))
        # review NIT 4 (spec 4.1): readable roles with another malformed page-only field keep the advisory; only a
        # malformed calibration stamp drops it - the page and readiness say the same
        write_keys(self.store.root, items=["not", "a", "map"])
        self.assertEqual(self.advisory(), advised_text())
        self.assertTrue(self.page_says())
        write_keys(self.store.root, calibration=["not", "a", "stamp"])
        self.assertIsNone(self.advisory())
        self.assertFalse(self.page_says())

    def test_a_failing_stamp_read_is_no_refusal(self):
        write_keys(self.store.root); write_calibration(self.store.root)
        with mock.patch.object(CK, "stored_set", side_effect=RuntimeError("disk")), \
                self.assertLogs("msbot.readiness", "ERROR"):
            rep = self.advised()
        self.assertIsNone(item(rep, "keys")["advisory"])
        self.assertEqual(rep, self.report(development()))


class TestKeysUnreadableReason(_Store):
    """Review M3: with a map with Smart Patrol data chosen and the character's keys file unreadable (no configuration
    resolved, FarmPanel._sp_resolve raised), the Keys item's REASON says so. Text only: every status, start_ok,
    "blocking", the Start refusal and the wizard's auto_open are unchanged."""

    UNREADABLE = (b"not json", b'{"schema": 1, "rev": 0}',
                  b'{"schema": 1, "rev": 3, "attack_key": "ctrl", "hp_potion_key": "", "hp_potion_pct": '
                  + b"9" * 400 + b"}")

    def test_the_reason_names_the_file_and_nothing_else_changes(self):
        from msbot.ui import onboarding_commands as OC
        self.assertIn("could not be read", RD.KEYS_UNREADABLE); self.assertIn("Keyboard Mapping", RD.KEYS_UNREADABLE)
        self.assertIn("save them again", RD.KEYS_UNREADABLE)
        for raw in self.UNREADABLE:
            for profile in (development(), installed()):                 # installed(): the feet item blocks
                with self.subTest(raw=raw[:40], feet=profile.character.feet_offset):
                    write_keys(self.store.root, raw=raw)
                    rep = self.report(profile, resolved=None, keys_root=self.store.root)
                    plain = self.report(profile, resolved=None)           # keys not checked: the existing text
                    self.assertEqual(item(rep, "keys")["reason"], RD.KEYS_UNREADABLE)
                    self.assertEqual(item(plain, "keys")["reason"], KEYS_UNCHECKED)
                    self.assertIn(RD.KEYS_UNREADABLE, json.dumps(rep))
                    self.assertNotIn(RD.KEYS_UNREADABLE, json.dumps(plain))
                    self.assertEqual(as_unchecked(rep), as_unchecked(plain))      # every other field and text
                    shape = [(i["id"], i["level"], i["status"], i["fix"], i.get("effective")) for i in rep["items"]]
                    self.assertEqual(shape, [(i["id"], i["level"], i["status"], i["fix"], i.get("effective"))
                                             for i in plain["items"]])
                    self.assertEqual((rep["start_ok"], rep["blocking"]), (plain["start_ok"], plain["blocking"]))
                    self.assertEqual(RD.refusal(rep), RD.refusal(plain))
                    for rec in (OC.empty_record(), dict(OC.empty_record(), done=list(RD.STEPS), completed=True,
                                                        completed_at=NOW)):
                        a = OC.build_state(dict(rep, scope="full"), rec, "main")
                        b = OC.build_state(dict(plain, scope="full"), rec, "main")
                        self.assertEqual(a["auto_open"], b["auto_open"])
                        self.assertEqual(as_unchecked(a), as_unchecked(b))   # the whole wizard state
        self.assertEqual(item(self.report(installed(), resolved=None), "keys")["status"], RD.NOT_VERIFIED)
        self.assertFalse(self.report(installed(), resolved=None)["start_ok"])   # the feet still block, unchanged

    def test_the_existing_text_everywhere_else(self):
        write_keys(self.store.root, raw=b"not json")
        for kw, why in ((dict(map_geometry=False), RD.KEYS_NO_MAP_DATA), (dict(map_id=None), KEYS_UNCHECKED)):
            with self.subTest(**kw):                                      # no map with Smart Patrol data chosen
                rep = self.report(development(), resolved=None, keys_root=self.store.root, **kw)
                self.assertEqual(item(rep, "keys")["reason"], why)        # W1 fix round item 7: a map without data
        write_keys(self.store.root)                                       # readable (the map's settings failed)
        rep = self.report(development(), resolved=None, keys_root=self.store.root)
        self.assertEqual(item(rep, "keys")["reason"], KEYS_UNCHECKED)
        shutil.rmtree(CK.keys_path(self.store.root).parent)               # no keys file
        rep = self.report(development(), resolved=None, keys_root=self.store.root)
        self.assertEqual(item(rep, "keys")["reason"], KEYS_UNCHECKED)
        write_keys(self.store.root, raw=b"not json")                      # a resolved configuration: its own item
        rep = self.report(development(), keys_root=self.store.root)       # (here app_config.resolve's refusal)
        self.assertEqual(item(rep, "keys"), item(self.report(development()), "keys"))
        self.assertNotEqual(item(rep, "keys")["reason"], RD.KEYS_UNREADABLE)

    def test_a_failing_check_keeps_the_existing_text(self):
        write_keys(self.store.root, raw=b"not json")
        with mock.patch.object(CK, "roles_in", side_effect=RuntimeError("disk")), \
                self.assertLogs("msbot.readiness", "ERROR"):
            rep = self.report(development(), resolved=None, keys_root=self.store.root)
        self.assertEqual(item(rep, "keys")["reason"], KEYS_UNCHECKED)


class TestKeysConfirmationAtThePanel(_Panel):
    """W1 fix round item 10 (M-1), through the panel's real writers on a new data folder (no map settings, no keys
    file): Save farm settings, the automatic map-scale save (FarmPanel._save_cfg, the scale code's own call) and the
    HP potion setting (save_sp_potion) each leave Keys NOT ready; the Start's readiness refuses on Keys."""

    def test_no_settings_write_confirms_the_keys(self):
        w = self.make(); f = w.farm
        f.cfg = replace(f.cfg, hp_potion_key="delete", hp_potion_pct=50.0)   # complete values: only Keys can block
        writers = (("Save farm settings", lambda: self.assertTrue(f.save())),
                   ("map-scale save", lambda: f._save_cfg(replace(f.cfg, screen_px_per_minimap_px=15.5,
                                                                   scale_samples=5))),
                   ("HP potion setting", lambda: self.assertTrue(f.save_sp_potion("delete", 50))))
        for name, write in writers:
            with self.subTest(name):
                shutil.rmtree(MS.folder(self.store, FSOE), ignore_errors=True)   # a new data folder: nothing saved
                self.assertFalse(MS.exists(self.store, FSOE)); self.assertFalse(CK.exists(self.store.root))
                write()
                self.assertTrue(MS.exists(self.store, FSOE)); self.assertFalse(MS.keys_confirmed(self.store, FSOE))
                k = item(f.sp_readiness(), "keys")
                self.assertEqual((k["status"], k["reason"]), (RD.ACTION, RD.KEYS_NOT_SAVED), name)
                self.assertIn(RD.KEYS_NOT_SAVED, f._sp_not_ready(None, None), name)   # the Start refuses on Keys


class TestKeysNeedASave(_Store):
    """W1 R-13 (owner decision 4): Keys is Ready only from SAVED keys - the character's keys file (Keyboard Mapping's
    verified keys.save) or the map's own saved settings (existing saved configurations stay valid). The defaults alone
    are action_required with the Keys step as the fix, so a new customer's Start is refused (fails closed)."""

    def defaults(self, **req):
        """app_config.resolve with NOTHING saved (no map settings, no keys file). HP potions off: with them on, resolve
        itself already refuses ("no potion key is set"), before and after R-13."""
        req.setdefault("hp_potions", False)
        r = AC.resolve(self.store, FSOE, AC.RunRequest(**req), "ctrl", sorted(SCAN))
        self.assertEqual((r.refusal, r.configuration["source"]), (None, "defaults"))
        return r

    def test_defaults_alone_are_not_ready_and_refuse_the_start_with_the_keys_step(self):
        for req in (dict(), dict(combat=False)):
            with self.subTest(**req):
                rep = self.report(development(), resolved=self.defaults(**req))
                k = item(rep, "keys")
                self.assertEqual((k["level"], k["status"], k["fix"], k["reason"]),
                                 (RD.MANDATORY, RD.ACTION, "keys", RD.KEYS_NOT_SAVED))
                self.assertIn("'defaults'", k["evidence"])
                self.assertFalse(rep["start_ok"]); self.assertEqual(rep["blocking"], ["keys"])
                self.assertEqual(RD.refusal(rep), ("Smart Patrol cannot start: Keys not saved yet - check your keys and "
                                                   "Save them - open Setup > Keys. No input is sent.", "keys"))

    def test_saved_keys_are_ready_the_keys_file_or_the_maps_saved_settings(self):
        write_keys(self.store.root)                                       # Keyboard Mapping's keys.save
        r = AC.resolve(self.store, FSOE, AC.RunRequest(hp_potions=False), "ctrl", sorted(SCAN))
        self.assertEqual((r.refusal, r.configuration["source"]), (None, CK.SOURCE))
        rep = self.report(development(), resolved=r)
        self.assertEqual((item(rep, "keys")["status"], item(rep, "keys")["reason"]), (RD.READY, "Keys set"))
        self.assertTrue(rep["start_ok"])
        shutil.rmtree(CK.keys_path(self.store.root).parent)
        r = self.resolved()                                               # an earlier version's saved map settings
        self.assertEqual((r.configuration["source"], r.configuration["keys_confirmed"]), ("map settings", True))
        rep = self.report(development(), resolved=r)
        self.assertEqual(item(rep, "keys")["status"], RD.READY); self.assertTrue(rep["start_ok"])
        MS.save(self.store, FSOE, replace(MS.load(self.store, FSOE)[0], scale_samples=7))   # rewritten: still valid
        rep = self.report(development(), resolved=AC.resolve(self.store, FSOE, AC.RunRequest(), "ctrl", sorted(SCAN)))
        self.assertEqual(item(rep, "keys")["status"], RD.READY)

    def test_map_settings_written_by_this_version_never_confirm_the_keys(self):
        """W1 fix round item 10 (M-1): a map-settings file this version created (keys_confirmed false) is not saved
        keys, whatever it holds; the character's keys file (Keyboard Mapping's Save) is, also with the defaults."""
        MS.save(self.store, FSOE, replace(FarmConfig(), key_attack="ctrl", hp_potion_key="delete", hp_potion_pct=50.0),
                source="Smart Patrol settings")
        r = AC.resolve(self.store, FSOE, AC.RunRequest(), "ctrl", sorted(SCAN))
        self.assertEqual((r.refusal, r.configuration["source"], r.configuration["keys_confirmed"]),
                         (None, "map settings", False))
        rep = self.report(development(), resolved=r)
        k = item(rep, "keys")
        self.assertEqual((k["level"], k["status"], k["fix"], k["reason"]), (RD.MANDATORY, RD.ACTION, "keys",
                                                                            RD.KEYS_NOT_SAVED))
        self.assertIn("keys_confirmed false", k["evidence"])
        self.assertFalse(rep["start_ok"]); self.assertEqual(rep["blocking"], ["keys"])
        self.assertEqual(RD.refusal(rep)[1], "keys")
        for conf in (dict(r.configuration, keys_confirmed=None), {k: v for k, v in r.configuration.items()
                                                                   if k != "keys_confirmed"}):
            k = item(self.report(development(), resolved=replace(r, configuration=conf)), "keys")
            self.assertEqual((k["status"], k["reason"]), (RD.ACTION, RD.KEYS_NOT_SAVED))   # fails closed
        write_keys(self.store.root, hp_potion_key="", hp_potion_pct=50.0)  # Keyboard Mapping's Save, the defaults
        r = AC.resolve(self.store, FSOE, AC.RunRequest(hp_potions=False), "ctrl", sorted(SCAN))
        self.assertEqual((r.configuration["source"], r.configuration["keys_confirmed"]), (CK.SOURCE, True))
        rep = self.report(development(), resolved=r)
        self.assertEqual((item(rep, "keys")["status"], item(rep, "keys")["reason"]), (RD.READY, "Keys set"))
        self.assertFalse(MS.keys_confirmed(self.store, FSOE))           # the map's file itself is unchanged

    def test_fails_closed_and_names_an_unreadable_source(self):
        r = self.defaults()
        cases = ((dict(r.configuration, source="unreadable (OSError: disk)"), RD.KEYS_MAP_UNREADABLE),
                 (dict(r.configuration, source="character keys unreadable (KeysError: x)"), RD.KEYS_UNREADABLE),
                 (dict(r.configuration, source="something new"), RD.KEYS_NOT_SAVED),
                 ({}, RD.KEYS_NOT_SAVED), (None, RD.KEYS_NOT_SAVED))
        for conf, why in cases:
            with self.subTest(conf=conf):
                k = item(self.report(development(), resolved=replace(r, configuration=conf)), "keys")
                self.assertEqual((k["status"], k["fix"], k["reason"]), (RD.ACTION, "keys", why))

    def test_the_existing_order_refusals_first_f12_then_the_save(self):
        r = self.defaults()
        k = item(self.report(development(), resolved=replace(r, refusal="x")), "keys")
        self.assertEqual(k["reason"], "Key or potion settings: x")
        k = item(self.report(development(), resolved=replace(r, session_keys=("f12", "left"))), "keys")
        self.assertEqual(k["reason"], "F12 is reserved for the emergency stop")
        self.assertEqual(item(self.report(development(), resolved=None), "keys")["reason"], RD.KEYS_UNCHECKED)

    def test_the_wizard_opens_at_keys_for_a_new_customer(self):
        from msbot.ui import onboarding_commands as OC
        rep = self.report(development(), resolved=self.defaults())
        st = OC.build_state(dict(rep, scope="full"), OC.empty_record(), "main")
        self.assertTrue(st["auto_open"])
        self.assertEqual(next(s for s in st["steps"] if s["id"] == "keys")["state"], "failing")
        self.assertFalse(st["can_finish"])


class TestMonsterCatalog(_Store):
    """Review M-1: monster data read-only from the R-B8 catalog's map index and cache (readiness.catalog_status)."""

    def setUp(self):
        super().setUp()
        self.root = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.root, True)

    def test_the_status_matches_the_real_catalog(self):
        from rb8 import catalog as RC
        src, cache = make_catalog(self.root)
        cat = RC.Catalog(src, cache).load()
        for m, want in ((FSOE, "ok"), (HHG1, "partial"), (HHG2, "no_usable_references"), ("103000000", "unknown_map"),
                        ("abc", "invalid_map_id")):
            with self.subTest(m=m):
                got, ev = RD.catalog_status(src, cache, m)
                self.assertEqual((got, cat.references_for_map(m)[0]), (want, want))
                self.assertTrue(ev)

    def test_without_a_current_cache_a_listed_map_is_not_verified_and_nothing_is_written(self):
        src, cache = make_catalog(self.root, built=False)
        self.assertEqual(RD.catalog_status(src, cache, FSOE)[0], "listed")
        self.assertEqual(RD.catalog_status(src, cache, "103000000")[0], "unknown_map")   # the index alone suffices
        self.assertFalse(cache.exists())                                  # read-only: no cache was built
        before = sorted((p.relative_to(src).as_posix(), p.stat().st_mtime_ns) for p in src.rglob("*"))
        from rb8 import catalog as RC
        RC.Catalog(src, cache).load()
        self.assertEqual(RD.catalog_status(src, cache, FSOE)[0], "ok")
        png = src / "100" / "a.png"; st = png.stat()
        os.utime(png, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))   # the catalog changed since the cache
        self.assertEqual(RD.catalog_status(src, cache, FSOE)[0], "listed")
        self.assertEqual(RD.catalog_status(src, cache, HHG2)[0], "no_usable_references")   # its files are unchanged
        self.assertEqual(len(before), len(list(src.rglob("*"))))
        with self.assertRaises(OSError):                                  # the catalog itself cannot be read
            RD.catalog_status(self.root / "missing", cache, FSOE)

    def test_readiness_and_the_combat_row(self):
        dirs = make_catalog(self.root)
        p = development()
        rep = self.report(p, monster_catalog=dirs)                        # FSOE: references
        md, c = item(rep, "monster_data"), item(rep, "cap_combat")
        self.assertEqual((md["status"], md["level"]), (RD.READY, RD.MANDATORY))
        self.assertIn("1 of 1 monster(s) listing map 100040000 have usable references", md["evidence"])
        self.assertEqual((c["status"], c["effective"]), (RD.READY, True)); self.assertTrue(rep["start_ok"])
        rep = self.report(p, monster_catalog=dirs, map_id=HHG1, resolved=self.resolved(mid=HHG1))   # partial
        self.assertEqual(item(rep, "monster_data")["status"], RD.READY)
        for m in (HHG2, "103000000"):                                     # no usable reference / not in the catalog
            with self.subTest(m=m):
                rep = self.report(p, monster_catalog=dirs, map_id=m, resolved=self.resolved(mid=m))
                self.assertEqual((item(rep, "monster_data")["status"], rep["blocking"]), (RD.ACTION, ["monster_data"]))
                self.assertEqual(RD.refusal(rep), (NO_DATA, None))
                self.assertEqual(item(rep, "cap_combat")["status"], RD.ACTION)
                rep = self.report(p, monster_catalog=dirs, map_id=m, resolved=self.resolved(mid=m, combat=False))
                self.assertEqual((item(rep, "monster_data")["status"], item(rep, "monster_data")["level"],
                                  rep["start_ok"]), (RD.UNAVAILABLE, RD.OPTIONAL, True))
        bare = make_catalog(self.root / "bare", built=False)              # never loaded on this computer
        rep = self.report(p, monster_catalog=bare)
        self.assertEqual((item(rep, "monster_data")["status"], rep["start_ok"]), (RD.NOT_VERIFIED, True))
        self.assertEqual(item(rep, "cap_combat")["status"], RD.NOT_VERIFIED)
        rep = self.report(p, monster_catalog=(self.root / "missing", self.root / "c"))   # unreadable catalog
        md = item(rep, "monster_data")
        self.assertEqual((md["status"], md["reason"], rep["start_ok"]),
                         (RD.NOT_VERIFIED, "The monster catalog could not be read", True))
        loaded = SimpleNamespace(cat=SimpleNamespace(references_for_map=lambda mid: ("unknown_map", [])), error=None)
        rep = self.report(p, monster_catalog=dirs, rb8=loaded)            # a loaded catalog answers first
        self.assertEqual(rep["blocking"], ["monster_data"])


class TestFeetNameDependency(unittest.TestCase):
    """The name offset is stored relative to the feet; when the feet change, the name keeps its place under the head."""
    CHAR = (640, 400, "left")

    def flow(self, p, frame):
        fl = CalibrationFlow(p, frame)
        fl.confirm = lambda title, text: True
        return fl

    def name_rect(self):
        return 612, 462, 690, 490                                         # around the drawn name (test_name_tag)

    def feet_point(self):
        return 640 + S.HEAD[0] + 7, 400 + S.HEAD[1] + S.CHAR_FEET         # where the synthetic feet touch the ground

    def name_y(self, p, head_top):
        return head_top + p.character.feet_offset + p.character.name_dy  # the name centre on the screen

    def test_feet_then_name_then_feet_again(self):
        """Feet first: with the feet still 0 the name check (0.1.3 W2a) refuses the name tag ('Set the feet point
        first', tests/test_calibration_checks). Then the name; a later feet change moves name_dy by the same amount, so
        the name keeps its place under the head (E3)."""
        frame = name_scene(self.CHAR)
        p0 = replace(S.profile(), character=replace(S.profile().character, feet_offset=0))
        fl = self.flow(p0, frame)
        head_top = 400 + S.HEAD[1]
        first_feet = 30                                                   # in FEET_RANGE, but 32 px above the feet
        fl.target = "char_feet"; fl.select_point(self.feet_point()[0], head_top + first_feet)
        self.assertFalse(fl.apply().error)
        fl.target = "char_name"; fl.select_rect(*self.name_rect())
        say = fl.apply()
        self.assertFalse(say.error, say.text)
        first = fl.profile.character
        self.assertEqual(first.feet_offset, first_feet)
        y0, dx0 = self.name_y(fl.profile, head_top), first.name_dx
        fl.target = "char_feet"; fl.select_point(*self.feet_point())
        say = fl.apply()
        self.assertFalse(say.error, say.text)
        c = fl.profile.character
        self.assertEqual(c.feet_offset, S.CHAR_FEET)
        self.assertEqual(c.name_dy, first.name_dy - (S.CHAR_FEET - first_feet))   # moved by the same 32 px
        self.assertEqual(self.name_y(fl.profile, head_top), y0)           # the same screen position
        self.assertEqual(c.name_dx, dx0)
        self.assertIn("name tag keeps its place", say.text)
        fl.undo()                                                         # Undo restores both together
        self.assertEqual((fl.profile.character.feet_offset, fl.profile.character.name_dy), (first_feet, first.name_dy))
        # the same result as the feet set right at once, then the name
        fl2 = self.flow(p0, frame)
        fl2.target = "char_feet"; fl2.select_point(*self.feet_point()); self.assertFalse(fl2.apply().error)
        fl2.target = "char_name"; fl2.select_rect(*self.name_rect()); self.assertFalse(fl2.apply().error)
        self.assertEqual((fl2.profile.character.feet_offset, fl2.profile.character.name_dy), (c.feet_offset, c.name_dy))

    def test_installed_shape_66_then_feet_60(self):
        """The plan's case: name_dy 66 calibrated with feet 0; the feet then set to 60 -> the name at the same place."""
        frame = name_scene(self.CHAR)
        p = installed()
        fl = self.flow(p, frame)
        head_top = 400 + S.HEAD[1]
        fl.target = "char_feet"; fl.select_point(self.feet_point()[0], head_top + 60)
        self.assertFalse(fl.apply().error)
        self.assertEqual((fl.profile.character.feet_offset, fl.profile.character.name_dy), (60, 6))
        self.assertEqual(self.name_y(fl.profile, head_top), self.name_y(p, head_top))
        self.assertEqual(fl.profile.character.name_dx, 10)
        fl.select_point(self.feet_point()[0], head_top + 62)              # set again: still the same place
        fl.apply()
        self.assertEqual((fl.profile.character.feet_offset, fl.profile.character.name_dy), (62, 4))
        self.assertEqual(self.name_y(fl.profile, head_top), self.name_y(p, head_top))

    def test_head_recrop_then_feet_needs_the_name_again(self):
        """Review minor 1: a new head crop moves the reference of the feet and name offsets. Re-clicking the feet puts
        the feet right again, but the stored name follows the feet change and ends up off by the crop shift: the rule
        (readiness.redo_after) tells the wizard to redo the feet and then the name tag. Documented, not corrected."""
        self.assertEqual(RD.redo_after("appearance"), ("feet", "name"))
        self.assertEqual((RD.redo_after("feet"), RD.redo_after("name"), RD.redo_after("bars")), ((), (), ()))
        frame = name_scene(self.CHAR)
        p0 = replace(S.profile(), character=replace(S.profile().character, feet_offset=0))
        fl = self.flow(p0, frame)
        fl.target = "char_feet"; fl.select_point(*self.feet_point()); self.assertFalse(fl.apply().error)
        fl.target = "char_name"; fl.select_rect(*self.name_rect()); self.assertFalse(fl.apply().error)
        hx, hy = 640 + S.HEAD[0], 400 + S.HEAD[1]
        feet_y0, name_y0 = hy + fl.profile.character.feet_offset, self.name_y(fl.profile, hy)
        shift = 2                                                         # the new crop starts 2 px higher
        fl.target = "char_left"; fl.select_rect(hx, hy - shift, hx + 15, hy + 15 - shift)
        self.assertFalse(fl.apply().error)
        fl.target = "char_feet"; fl.select_point(*self.feet_point())
        say = fl.apply()
        self.assertFalse(say.error, say.text)
        c, top = fl.profile.character, hy - shift                         # the new head top on the screen
        self.assertEqual(top + c.feet_offset, feet_y0)                    # the feet: right again
        self.assertEqual(self.name_y(fl.profile, top), name_y0 - shift)   # the name: off by the crop shift -> redo it

    def test_feet_calibration_uses_the_readiness_range(self):
        """Review minor 3: one range (auto_template.FEET_RANGE) for the calibration and readiness; stricter only."""
        from msbot.perception.auto_template import FEET_RANGE
        p = replace(S.profile(), character=replace(S.profile().character, feet_offset=60))
        head_top = 400 + S.HEAD[1]
        for off, ok in ((0, False), (3, False), (4, True), (62, True), (150, True), (151, False), (200, False)):
            with self.subTest(off=off):
                fl = self.flow(p, S.scene(char=self.CHAR))
                fl.target = "char_feet"; fl.select_point(self.feet_point()[0], head_top + off)
                say = fl.apply()
                if ok:
                    self.assertFalse(say.error); self.assertEqual(fl.profile.character.feet_offset, off)
                    self.assertTrue(RD.feet_ok(fl.profile))
                else:
                    self.assertEqual(say.text, f"Feet offset {off}px is implausible: click just under the character.")
                    self.assertEqual(fl.profile.character.feet_offset, 60)           # nothing changed
        self.assertEqual(FEET_RANGE, (4, 150))

    def test_without_a_name_tag_nothing_else_changes(self):
        p = replace(S.profile(), character=replace(S.profile().character, feet_offset=0))
        fl = self.flow(p, S.scene(char=self.CHAR))
        fl.target = "char_feet"; fl.select_point(*self.feet_point())
        say = fl.apply()
        self.assertEqual(say.text, f"Character feet offset = {S.CHAR_FEET}px below the head template.")
        self.assertEqual(fl.profile.character.name_dy, p.character.name_dy)    # the default, untouched
        self.assertEqual(fl.profile.character.feet_head, head_print(p))         # INV-78: the head it was measured on
        self.assertEqual(replace(fl.profile.character, feet_offset=0, feet_head=""), p.character)


class TestStartGate(_Panel):
    """The ONE readiness refusal in FarmPanel's Smart Patrol start chain (the real MainWindow / FarmPanel)."""

    def use(self, w, p):
        w.profile = p                                                     # the engine's profile the panel reads

    def shaped(self, w, **char):
        self.use(w, replace(w.profile, character=replace(w.profile.character, **char)))

    def test_installed_profile_is_refused_after_every_existing_check_and_before_the_guard(self):
        w = self.make(); f = w.farm
        self.shaped(w, feet_offset=0, name_dy=66)
        self.calls.clear()
        resolve0, room0, map0 = AC.resolve, AR.evidence_room, f.smart_patrol_map
        f.smart_patrol_map = lambda: (self.calls.append("map"), map0())[1]
        with mock.patch.object(AC, "resolve", lambda *a, **k: (self.calls.append("resolve"), resolve0(*a, **k))[1]), \
                mock.patch.object(AR, "evidence_room", lambda root, **kw: (self.calls.append("evidence_room"),
                                                                           room0(root, **kw))[1]):
            f.start_farm()
        self.assertEqual(self.warned.call_args[0][0], FEET_REFUSAL)
        self.assertEqual(self.calls, ["lab.verify", "S1", "map", "resolve", "resolve", "evidence_room"])
        self.nothing_built()                                              # no guard, no confirmation, no keyboard
        self.assertNotIn("confirm", self.calls)
        self.shaped(w, feet_offset=S.CHAR_FEET, name_dy=11)               # calibrated: Start goes on unchanged
        run = self.started()
        self.assertEqual(run.map_id, FSOE); f.stop_farm()

    def test_every_existing_refusal_still_fires_first(self):
        w = self.make(); f = w.farm
        self.shaped(w, feet_offset=0, name_dy=66)                         # not ready: only the LAST refusal is ours
        f.lab.verify_why = "the game client is connected to a server that is not the private lab server on this PC"
        f.start_farm()
        self.assertEqual(self.warned.call_args[0][0], "Smart Patrol cannot send game input here: the game client is "
                         "connected to a server that is not the private lab server on this PC. No input is sent.")
        f.lab.verify_why = None
        f.input_blocked = lambda hwnd: "S1 says no"
        f.start_farm(); self.assertEqual(self.warned.call_args[0][0], "S1 says no")
        f.input_blocked = lambda hwnd: None
        f.watching.setChecked(False); f.start_farm()
        self.assertIn("watching", self.warned.call_args[0][0])
        f.watching.setChecked(True); f.estop.trigger("test"); f.start_farm()
        self.assertIn("Emergency stop is latched", self.warned.call_args[0][0])
        f.estop.reset()
        verified = w.live_map                       # the fixture's verified title (0.1.3 finding 6: an 800x600 Cosmic
        w.live_map = lambda: ("VERIFIED", HHG1, frozenset({FSOE, HHG1, HHG2}))   # window) / the map guard
        f.start_farm(); self.assertIn("The game shows Henesys Hunting Ground I", self.warned.call_args[0][0])
        w.live_map = verified                       # not `del`: the real title check would refuse the synthetic scene
        w.map_id = "999999999"; f.start_farm()
        self.assertEqual(self.warned.call_args[0][0], FarmPanel.SP_NO_MAP)
        w.map_id = FSOE
        self.save_map(FSOE, key_attack="x")                               # app_config.resolve's refusal
        f.start_farm()
        self.assertTrue(self.warned.call_args[0][0].startswith("Smart Patrol cannot start: combat cannot run: the "
                                                               "map's saved attack key 'x'"), self.warned.call_args)
        self.save_map(FSOE)
        with mock.patch.object(AR, "RUNS_TOTAL_CAP", AR.SESSION_MAX_BYTES):   # the evidence room
            d = self.store.root / "smart_patrol_runs" / "session_old"; d.mkdir(parents=True)
            (d / "session.jsonl").write_text("x", encoding="utf-8")
            f.start_farm()
            self.assertIn("evidence folder is full", self.warned.call_args[0][0])
            shutil.rmtree(d)
        self.nothing_built()
        f.start_farm()                                                    # everything else passes: readiness
        self.assertEqual(self.warned.call_args[0][0], FEET_REFUSAL)
        self.nothing_built()

    def test_w1_r13_a_new_customer_is_refused_until_the_keys_are_saved(self):
        """R-13: nothing saved (no map settings, no keys file; HP potions off, so app_config.resolve does not refuse):
        the Start is refused by readiness with the Keys step and builds nothing. A keys file (keys.save) starts."""
        w = self.make(); f = w.farm
        shutil.rmtree(MS.folder(self.store, FSOE))
        w.settings_model.set("sp_hp_potions", False)
        f.start_farm()
        self.assertEqual(self.warned.call_args[0][0], "Smart Patrol cannot start: Keys not saved yet - check your keys "
                                                      "and Save them - open Setup > Keys. No input is sent.")
        self.nothing_built()
        rep = f.sp_readiness()
        self.assertEqual((rep["blocking"], RD.refusal(rep)[1]), (["keys"], "keys"))
        write_keys(self.store.root, attack_key=w.settings_model.attack_key)
        self.assertEqual(item(f.sp_readiness(), "keys")["status"], RD.READY)
        run = self.started()
        self.assertEqual(run.map_id, FSOE); f.stop_farm()

    def test_missing_head_and_missing_hp(self):
        w = self.make(); f = w.farm
        self.use(w, w.profile.without_template(character_key("left")).without_template(character_key("right")))
        f.start_farm()
        self.assertTrue(self.warned.call_args[0][0].startswith(
            "Smart Patrol cannot start: Character head not calibrated - open Setup > Character head"))
        self.nothing_built()
        self.use(w, S.profile().with_template(character_key("name"), name_template()))   # INV-78: name tag set
        self.use(w, replace(w.profile, vitals=replace(w.profile.vitals, hp_rect=None)))
        f.start_farm()
        self.assertEqual(self.warned.call_args[0][0], "Smart Patrol cannot start: HP bar not calibrated - open Setup > "
                                                      "HP and MP bars. No input is sent.")
        self.nothing_built()

    def test_a_failing_readiness_check_refuses(self):
        w = self.make(); f = w.farm
        with mock.patch.object(RD, "evaluate", side_effect=RuntimeError("boom")):
            f.start_farm()
        self.assertEqual(self.warned.call_args[0][0], "Smart Patrol could not check its readiness (RuntimeError). No "
                                                      "input is sent.")
        self.nothing_built()

    def catalog(self, f, **kw):
        """The panel's R-B8 folders -> a synthetic catalog (the real one is the lab's or the bundled copy)."""
        root = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, root, True)
        dirs = make_catalog(root, **kw)
        f._rb8_dirs = lambda: dirs
        return dirs

    def test_the_panel_report_for_the_wizard(self):
        w = self.make(); f = w.farm
        self.catalog(f, built=False)                                      # never loaded: references not checked
        rep = f.sp_readiness()                                            # no argument: everything found here
        json.loads(json.dumps(rep))
        self.assertTrue(rep["start_ok"], rep["blocking"])
        self.assertEqual(item(rep, "connection")["status"], RD.READY)
        self.assertEqual(item(rep, "hp_bar")["status"], RD.READY)        # read on the capture's latest picture
        self.assertEqual(item(rep, "keys")["status"], RD.READY)
        self.assertEqual(item(rep, "monster_data")["status"], RD.NOT_VERIFIED)   # nothing loaded for readiness
        self.catalog(f)                                                   # a cache from an earlier load
        self.assertEqual(item(f.sp_readiness(), "monster_data")["status"], RD.READY)
        self.shaped(w, feet_offset=0, name_dy=66)
        rep = f.sp_readiness()
        self.assertEqual(rep["blocking"], ["character_feet"])
        self.assertEqual(item(rep, "cap_combat")["reason"], "On - NOT READY: Character feet not calibrated")

    def test_combat_on_a_map_without_monster_references_is_refused(self):
        """Review M-1 (a): the customer configuration has no loaded R-B8; the catalog's index decides at Start."""
        w = self.make(); f = w.farm
        src, cache = self.catalog(f, spec={"300": ([HHG2], {"a": True})})   # FSOE is in no monster's map list
        self.calls.clear()
        f.start_farm()
        self.assertEqual(self.warned.call_args[0][0], NO_DATA)
        self.nothing_built()
        self.assertFalse(any(c.startswith("rb8") for c in self.calls), self.calls)   # nothing loaded for it
        self.catalog(f)                                                   # FSOE has references: Start goes on
        run = self.started()
        self.assertEqual(run.map_id, FSOE); f.stop_farm()

    def test_a_map_identity_error_is_shown_not_hidden(self):
        """Review minor 4: an exception reading the map identity is the map item's error, not a silent 'no map'."""
        w = self.make(); f = w.farm
        with mock.patch.object(FarmPanel, "sp_identity", side_effect=RuntimeError("title check broke")):
            rep = f.sp_readiness()
        m = item(rep, "map")
        self.assertEqual((m["status"], m["fix"]), (RD.NOT_VERIFIED, "map"))
        self.assertEqual(m["reason"], "The map could not be checked (error)")
        self.assertEqual(m["evidence"], "map identity failed: RuntimeError: title check broke")
        self.assertTrue(rep["start_ok"])                                  # the chain's own map checks own the Start

    def test_legacy_farm_loop_modes_are_unchanged(self):
        w = self.make(); f = w.farm
        self.shaped(w, feet_offset=0, name_dy=66)                         # not ready for Smart Patrol
        f.mode.setCurrentIndex(f.mode.findData("movement_only"))
        f.start_farm()
        self.assertIsInstance(f.loop, FarmLoop)
        self.assertTrue(f.loop.snapshot().running)
        for c in self.warned.call_args_list:
            self.assertNotIn("Setup >", c[0][0])
        f.stop_farm()


class TestKeysAdvisoryOnThePanel(_Panel):
    """The panel's report (Start gate and wizard) reads the advisory from the data folder keys.state reads."""

    def test_the_panel_report_carries_the_advisory_and_keeps_its_verdict(self):
        w = self.make(); f = w.farm
        root = w.store.root
        write_keys(root, calibration="fp-same"); write_calibration(root, fingerprint="fp-same")
        before = f.sp_readiness()
        self.assertIsNone(item(before, "keys")["advisory"])
        self.assertEqual(item(before, "keys")["status"], RD.READY)
        write_keys(root, calibration="fp-old")                            # calibrated again after the save
        rep = f.sp_readiness()
        self.assertEqual(item(rep, "keys")["advisory"], advised_text())
        self.assertEqual((rep["start_ok"], rep["blocking"]), (before["start_ok"], before["blocking"]))
        self.assertEqual(item(rep, "keys")["status"], RD.READY)
        write_keys(root, raw=b"not json")                                 # unreadable: the existing pattern
        with self.assertLogs("msbot.ui", "ERROR"):
            rep = f.sp_readiness()
        self.assertEqual((item(rep, "keys")["status"], item(rep, "keys")["advisory"]), (RD.NOT_VERIFIED, None))
        self.assertEqual(item(rep, "keys")["reason"], RD.KEYS_UNREADABLE)  # review M3: the reason names the file
        self.assertEqual(rep["blocking"], before["blocking"])


# ------------------------------------------------------------------------------ review M-3 (release blocker, 2026-12-10)
# "Customer-facing availability and readiness must be truthful before release. Do not change or bypass any authorization
# or input restrictions." (owner). Texts the Start chain itself shows (FarmPanel._lab_precheck around the REAL
# lab_verification.verify): an account whose trial has expired (owner decision 2026-12-14: an ACTIVE trial is
# entitled), and no game window yet for an entitled account.
CUSTOMER = ("Smart Patrol cannot send game input here: the account is not entitled to game input (trial expired). "
            "No input is sent.")
NO_WINDOW = "Smart Patrol cannot send game input here: no game window is selected: no input is sent. No input is sent."
OFF = "Not available in this version: Smart Patrol presses game keys only in authorized testing"
# Review R-m1: the REAL lab verification's window-check refusals (V3 / V4) as the Start chain shows them: a transient
# window state in the lab (minimized; the 800x591 client area seen 2026-12-09; no ESTABLISHED connection).
MINIMIZED = ("Smart Patrol cannot send game input here: the game window is minimized: restore it, then start again. No "
             "input is sent.")
SIZE_591 = ("Smart Patrol cannot send game input here: the game window's client area is 800x591, not the Cosmic lab "
            "client's 800x600. No input is sent.")
NO_SERVER = ("Smart Patrol cannot send game input here: the game client has no established server connection: the "
             "private lab server cannot be verified. No input is sent.")
LOADED = SimpleNamespace(cat=SimpleNamespace(references_for_map=lambda mid: ("ok", [{}] * 3)), error=None)


def ids(rep):
    return [i["id"] for i in rep["items"]]


class TestGameInput(_Store):
    """The readiness core: game_input (evaluate's argument, FarmPanel.sp_game_input's answer) and the native row."""

    def test_the_lab_reads_exactly_as_before(self):
        """Game input available (the lab verification passes): NO item, every row and the verdict exactly as the report
        without the check - ready, not ready and not verified alike."""
        for prof, rb8 in ((development(), LOADED), (development(), None), (installed(), LOADED)):
            with self.subTest(feet=prof.character.feet_offset, rb8=rb8 is not None):
                base = self.report(prof, rb8=rb8, native_test=ACTIVE)
                self.assertEqual(self.report(prof, rb8=rb8, native_test=ACTIVE, game_input=(True, None)), base)
                self.assertEqual(ids(base), IDS)
        rep = self.report(development(), rb8=LOADED, native_test=ACTIVE, game_input=(True, None))
        self.assertEqual((rep["start_ok"], rep["blocking"]), (True, []))
        for iid in RD.CAP_IDS.values():
            r = item(rep, iid)
            self.assertEqual((r["status"], r["reason"], r["effective"], r["fix"]), (RD.READY, "On - ready", True, None))

    def test_not_available_one_blocking_item_without_a_fix_and_no_capability_reads_ready(self):
        rep = self.report(development(), rb8=LOADED, native_test=ACTIVE, game_input=(False, CUSTOMER))
        json.loads(json.dumps(rep))
        self.assertEqual(ids(rep), IDS[:1] + ["game_input"] + IDS[1:])         # after the capture, as the Start chain
        self.assertEqual(item(rep, "game_input"), {"id": "game_input", "label": "Game input", "level": RD.MANDATORY,
                                                   "status": RD.UNAVAILABLE, "reason": OFF, "evidence": CUSTOMER,
                                                   "fix": None})
        self.assertEqual((rep["start_ok"], rep["blocking"]), (False, ["game_input"]))
        for iid in RD.CAP_IDS.values():
            r = item(rep, iid)
            self.assertEqual((r["status"], r["reason"], r["effective"], r["fix"], r["requested"], r["approved"]),
                             (RD.UNAVAILABLE, "On - not available in this version", False, None, True, True), iid)
            self.assertIn(CUSTOMER, r["evidence"])
        self.assertEqual(RD.refusal(rep), (f"Smart Patrol cannot start: {OFF}. No input is sent.", None))
        from msbot.ui import dashboard_commands as DC
        got = json.loads(DC.readiness_reply(rep))                             # the Dashboard and the Farming switches
        self.assertEqual(got["line"], f"Not ready to start: Game input — {OFF}")
        self.assertIsNone(got["fix"])                                         # no Fix this
        self.assertEqual(got["caps"], {c: {"status": RD.UNAVAILABLE, "reason": "On - not available in this version"}
                                       for c in RD.CAP_IDS})
        # the user's own Off and a latched native fault keep their words; the setup items keep theirs (feet first fix)
        rep = self.report(installed(), resolved=self.resolved(located_walk=False), rb8=LOADED,
                          native_fault="fault inside native code: test", game_input=(False, CUSTOMER))
        self.assertEqual(rep["blocking"], ["game_input", "character_feet"])
        self.assertEqual(item(rep, "cap_located_walk")["reason"], "Off (your setting)")
        self.assertEqual(item(rep, "cap_native")["reason"], RD.NATIVE_FAULT)
        self.assertEqual(item(rep, "cap_combat")["reason"], "On - not available in this version")
        self.assertEqual(item(rep, "character_feet")["fix"], "feet")

    def test_r_m1_a_window_check_refusal_blocks_with_its_own_text(self):
        """Review R-m1: refused by the game WINDOW checks (sp_game_input's GAME_INPUT_WINDOW): the item still blocks
        (no Fix step), but its reason is that refusal's own text, never "Not available in this version"; the
        capabilities read the generic "NOT READY: <it>", never CAP_NO_INPUT."""
        for text in (MINIMIZED, SIZE_591, NO_SERVER):
            with self.subTest(text=text):
                rep = self.report(development(), rb8=LOADED, native_test=ACTIVE, game_input=(RD.GAME_INPUT_WINDOW, text))
                json.loads(json.dumps(rep))
                self.assertEqual(ids(rep), IDS[:1] + ["game_input"] + IDS[1:])
                self.assertEqual(item(rep, "game_input"), {"id": "game_input", "label": "Game input",
                                                           "level": RD.MANDATORY, "status": RD.UNAVAILABLE,
                                                           "reason": text, "evidence": text, "fix": None})
                self.assertEqual((rep["start_ok"], rep["blocking"]), (False, ["game_input"]))
                for iid in RD.CAP_IDS.values():
                    r = item(rep, iid)
                    self.assertEqual((r["status"], r["reason"], r["effective"], r["fix"]),
                                     (RD.ACTION, f"On - NOT READY: {text}", False, None), iid)
                self.assertNotIn(OFF, json.dumps(rep))
                self.assertNotIn(RD.CAP_NO_INPUT, json.dumps(rep))
                from msbot.ui import dashboard_commands as DC
                got = json.loads(DC.readiness_reply(rep))
                self.assertEqual((got["line"], got["fix"]), (f"Not ready to start: Game input — {text}", None))
        g = item(self.report(development(), game_input=(RD.GAME_INPUT_WINDOW, None)), "game_input")
        self.assertEqual((g["status"], g["fix"]), (RD.UNAVAILABLE, None))     # no text given: still blocks, never OFF
        self.assertNotEqual(g["reason"], OFF)

    def test_before_connect_only_the_window_checks_are_left(self):
        rep = self.report(development(), rb8=LOADED, native_test=ACTIVE, game_input=(None, NO_WINDOW))
        g = item(rep, "game_input")
        self.assertEqual((g["status"], g["reason"], g["fix"], g["level"]),
                         (RD.NOT_VERIFIED, "Checked once you connect to the game", None, RD.MANDATORY))
        self.assertIn(NO_WINDOW, g["evidence"])
        self.assertEqual((rep["start_ok"], rep["blocking"]), (True, []))     # not_verified never blocks (module rule)
        for iid in RD.CAP_IDS.values():
            r = item(rep, iid)
            self.assertEqual((r["status"], r["reason"], r["effective"]), (RD.NOT_VERIFIED, "On - not verified yet", None))
            self.assertIn("needs Game input: Checked once you connect to the game", r["evidence"])

    def test_the_native_row_reads_ready_only_after_its_self_test(self):
        base = self.report(development(), rb8=LOADED, native_test=ACTIVE)
        cases = ((None, RD.NOT_VERIFIED, "On - checked at Start", None),
                 ({"state": "active", "reason": "loaded"}, RD.READY, "On - ready", True),
                 ({"state": "disabled", "reason": "x"}, RD.UNAVAILABLE, RD.NATIVE_NOT_USED, False),
                 ({"state": "unavailable", "reason": "binary not readable"}, RD.UNAVAILABLE, RD.NATIVE_NOT_USED, False),
                 ({"state": "fault", "reason": "y"}, RD.UNAVAILABLE, RD.NATIVE_FAULT, False),
                 ({"no": "state"}, RD.NOT_VERIFIED, "On - checked at Start", None))
        for test, status, reason, effective in cases:
            with self.subTest(test=test):
                rep = self.report(development(), rb8=LOADED, native_test=test)
                r = item(rep, "cap_native")
                self.assertEqual((r["status"], r["reason"], r["effective"], r["fix"]), (status, reason, effective, None))
                self.assertEqual([i for i in rep["items"] if i["id"] != "cap_native"],
                                 [i for i in base["items"] if i["id"] != "cap_native"])   # an optional row only
                self.assertEqual((rep["start_ok"], rep["blocking"]), (True, []))
        self.assertIn("self-test runs at Start", item(self.report(development()), "cap_native")["evidence"])

    def test_the_self_test_result_is_read_never_created(self):
        import sys
        from msbot.perception import native_match as NM
        with mock.patch.object(NM, "_instance", None), \
                mock.patch.object(NM, "get", side_effect=AssertionError("readiness never creates the matcher")):
            self.assertIsNone(RD.native_selftest())
        with mock.patch.object(NM, "_instance", SimpleNamespace(status=lambda: {"state": "active", "reason": "loaded"})):
            self.assertEqual(RD.native_selftest(), {"state": "active", "reason": "loaded"})
        with mock.patch.object(NM, "_instance", SimpleNamespace(status=lambda: 1 / 0)), \
                self.assertLogs("msbot.readiness", "ERROR"):
            self.assertIsNone(RD.native_selftest())
        with mock.patch.dict(sys.modules, {"msbot.perception.native_match": None}):    # never imported: never tested
            self.assertIsNone(RD.native_selftest())


class TestGameInputOnThePanel(_Panel):
    """The REAL MainWindow / FarmPanel (development configuration): the UI's report (sp_readiness(check_input=True))
    reads game input from the Start chain's OWN pre-checks - the REAL lab verification with its Windows values and the
    account injected (tests.test_lab_verification.good), S1 the fixture's - and the Start chain is unchanged."""

    def test_the_lab_reads_exactly_as_the_start_chains_report_and_starts(self):
        w = self.make(lab=InjectedLab(self.calls, **good())); f = w.farm
        self.calls.clear()
        self.assertEqual(f.sp_game_input(), (True, None))
        self.assertEqual(self.calls, ["lab.verify", "S1"])               # the Start chain's pre-checks, in its order
        shown, own = f.sp_readiness(check_input=True), f.sp_readiness()
        self.assertNotIn("game_input", ids(shown))
        self.assertEqual([(i["id"], i["status"], i["reason"]) for i in shown["items"]],
                         [(i["id"], i["status"], i["reason"]) for i in own["items"]])
        self.assertEqual((shown["start_ok"], shown["blocking"]), (own["start_ok"], own["blocking"]))
        run = self.started()                                              # the Start: as before
        self.assertEqual(run.map_id, FSOE); f.stop_farm()

    def test_a_customer_is_told_and_the_start_refusal_is_unchanged(self):
        w = self.make(lab=InjectedLab(self.calls, **good(account=lambda: expired()))); f = w.farm
        self.assertEqual(f.sp_game_input(), (RD.GAME_INPUT_ACCOUNT, CUSTOMER))
        rep = f.sp_readiness(check_input=True)
        g = item(rep, "game_input")
        self.assertEqual((g["status"], g["reason"], g["evidence"], g["fix"]), (RD.UNAVAILABLE, CUSTOMER, CUSTOMER, None))
        self.assertEqual((rep["start_ok"], rep["blocking"][0]), (False, "game_input"))
        for iid in RD.CAP_IDS.values():
            r = item(rep, iid)
            if r["requested"]:
                self.assertEqual((r["status"], r["reason"]), (RD.ACTION, f"On - NOT READY: {CUSTOMER}"))
        self.assertNotIn("game_input", ids(f.sp_readiness()))            # the Start chain's own report: unchanged
        self.calls.clear()
        f.start_farm()                                                   # the Start refuses at its pre-check, as before
        self.assertEqual(self.warned.call_args[0][0], CUSTOMER)         # - the text readiness shows as evidence
        self.assertEqual(self.calls, ["lab.verify"])
        self.nothing_built()

    def test_before_connect_what_needs_no_window_is_decided(self):
        w = self.make(lab=InjectedLab(self.calls, **good())); f = w.farm
        w.stop()                                                         # no capture: no game window
        self.assertEqual(f.sp_game_input(), (None, NO_WINDOW))          # the administrator: the window checks wait
        g = item(f.sp_readiness(check_input=True), "game_input")
        self.assertEqual((g["status"], g["reason"]), (RD.NOT_VERIFIED, "Checked once you connect to the game"))
        f.lab = InjectedLab(self.calls, **good(account=lambda: expired()))
        self.assertEqual(f.sp_game_input(), (RD.GAME_INPUT_ACCOUNT, CUSTOMER))          # V2-E: an expired trial, known before Connect
        f.lab = InjectedLab(self.calls, **good())
        f.input_blocked = inp.input_blocked_reason                       # the REAL S1 (development: the lab launcher)
        with mock.patch("msbot.maplib.lab_mode", return_value=False):
            avail, why = f.sp_game_input()
        self.assertIs(avail, False)                                      # development outside the lab launcher
        self.assertIn("only the Cosmic lab launcher", why)
        with mock.patch("msbot.maplib.lab_mode", return_value=True):
            self.assertEqual(f.sp_game_input(), (None, NO_WINDOW))

    def test_r_m1_a_window_check_refusal_reads_the_gates_own_text_and_the_start_says_the_same(self):
        """Review R-m1: with a game window, V3 / V4 refuse for the window's CURRENT state (the REAL lab verification):
        minimized, a client area of 800x591, no ESTABLISHED connection. The item blocks with the Start chain's own
        text - the text the Start then shows - never the customer text "Not available in this version"."""
        w = self.make(lab=InjectedLab(self.calls, **good())); f = w.farm
        for over, text in ((dict(minimized=lambda h: True), MINIMIZED), (dict(client_size=lambda h: (800, 591)), SIZE_591),
                           (dict(tcp_rows=lambda: []), NO_SERVER)):
            with self.subTest(text=text):
                f.lab = InjectedLab(self.calls, **good(**over))
                self.assertEqual(f.sp_game_input(), (RD.GAME_INPUT_WINDOW, text))
                rep = f.sp_readiness(check_input=True)
                g = item(rep, "game_input")
                self.assertEqual((g["status"], g["reason"], g["evidence"], g["fix"]), (RD.UNAVAILABLE, text, text, None))
                self.assertEqual((rep["start_ok"], rep["blocking"][0]), (False, "game_input"))
                self.assertNotIn(OFF, json.dumps(rep))
                self.assertNotIn(RD.CAP_NO_INPUT, json.dumps(rep))
                self.assertNotIn("game_input", ids(f.sp_readiness()))        # the Start chain's own report: unchanged
                self.calls.clear()
                f.start_farm()                                               # the Start refuses with the same text
                self.assertEqual((self.warned.call_args[0][0], self.calls), (text, ["lab.verify"]))
                self.nothing_built()

    def test_r_m1_only_what_is_decided_without_the_window_reads_not_available_in_this_version(self):
        """Review R-m1, the other side: with a game window present, a refusal decided WITHOUT it reads its own
        kind - V2, the account (V2-E: an expired trial), reads the account's own text (GAME_INPUT_ACCOUNT); S1's
        environment (development outside the lab launcher) still reads GAME_INPUT_OFF. A refusal by S1's own window
        checks reads S1's text."""
        w = self.make(lab=InjectedLab(self.calls, **good(account=lambda: expired()))); f = w.farm
        self.assertEqual(f.sp_game_input(), (RD.GAME_INPUT_ACCOUNT, CUSTOMER))
        f.lab = InjectedLab(self.calls, **good(minimized=lambda h: True, account=lambda: expired()))
        self.assertEqual(f.sp_game_input(), (RD.GAME_INPUT_ACCOUNT, CUSTOMER))              # V2 decides first, window or not
        self.assertEqual(item(f.sp_readiness(check_input=True), "game_input")["reason"], CUSTOMER)
        f.lab = InjectedLab(self.calls, **good(minimized=lambda h: True))
        f.input_blocked = inp.input_blocked_reason                           # the REAL S1, its environment refusing
        with mock.patch("msbot.maplib.lab_mode", return_value=False):
            avail, why = f.sp_game_input()
            self.assertEqual((avail, item(f.sp_readiness(check_input=True), "game_input")["reason"]), (False, OFF))
        self.assertIn("only the Cosmic lab launcher", why)
        f.lab = InjectedLab(self.calls, **good())
        s1 = "the target process x.exe is not the authorized Cosmic lab client (y.exe): no input is sent"
        f.input_blocked = lambda hwnd: s1 if hwnd else "no game window is selected: no input is sent"
        self.assertEqual(f.sp_game_input(), (RD.GAME_INPUT_WINDOW, s1))      # S1's window check: its own text
        self.assertEqual(item(f.sp_readiness(check_input=True), "game_input")["reason"], s1)

    def test_the_no_window_refusal_is_the_gates_own_text(self):
        """FarmPanel.NO_GAME_WINDOW is how sp_game_input tells 'only the window checks are left': both gates' own text
        for no window (lab_verification V3, S1)."""
        self.assertIn(FarmPanel.NO_GAME_WINDOW, LV.verify(None, **good()))
        self.assertNotIn(FarmPanel.NO_GAME_WINDOW, LV.verify(None, **good(account=lambda: expired())))
        with mock.patch("msbot.maplib.lab_mode", return_value=True), mock.patch.object(inp.sys, "platform", "win32"):
            self.assertIn(FarmPanel.NO_GAME_WINDOW, inp.input_blocked_reason(None))


class TestGameInputInRelease(_Panel):
    """The release configuration (the release switch from source, as tests.test_f13_app_wiring.TestReleaseStart): S1
    opens only after lab_verification.begin, so readiness asks the pre-check only - exactly the Start chain's early
    checks there."""

    def setUp(self):
        super().setUp()
        c = configuration(**{R: "1"}); c.start(); self.addCleanup(c.stop)
        self.assertTrue(release.is_release())

    def test_the_pre_check_only(self):
        w = self.make(lab=InjectedLab(self.calls, **good())); f = w.farm
        self.calls.clear()
        self.assertEqual(f.sp_game_input(), (True, None))
        self.assertEqual(self.calls, ["lab.verify"])                     # no S1 here (the Start's S1 runs after begin)
        self.assertNotIn("game_input", ids(f.sp_readiness(check_input=True)))
        f.lab = InjectedLab(self.calls, **good(account=lambda: expired()))
        rep = f.sp_readiness(check_input=True)
        self.assertEqual((item(rep, "game_input")["status"], rep["blocking"][0]), (RD.UNAVAILABLE, "game_input"))
        self.calls.clear(); f.start_farm()
        self.assertEqual((self.warned.call_args[0][0], self.calls), (CUSTOMER, ["lab.verify"]))
        self.nothing_built()

    def test_r_m1_a_window_check_refusal_in_release(self):
        """Review R-m1 in release: the administrator's minimized window reads the gate's own text (V3, decided with the
        window); an expired trial reads the account's own text (V2-E, GAME_INPUT_ACCOUNT). Only the pre-check is asked,
        never S1."""
        w = self.make(lab=InjectedLab(self.calls, **good(minimized=lambda h: True))); f = w.farm
        self.calls.clear()
        self.assertEqual(f.sp_game_input(), (RD.GAME_INPUT_WINDOW, MINIMIZED))
        self.assertEqual(self.calls, ["lab.verify", "lab.verify"])           # with the window, then without it
        self.assertEqual(item(f.sp_readiness(check_input=True), "game_input")["reason"], MINIMIZED)
        f.lab = InjectedLab(self.calls, **good(minimized=lambda h: True, account=lambda: expired()))
        self.assertEqual(f.sp_game_input(), (RD.GAME_INPUT_ACCOUNT, CUSTOMER))
        self.assertEqual(item(f.sp_readiness(check_input=True), "game_input")["reason"], CUSTOMER)
        self.assertNotIn("S1", self.calls)


if __name__ == "__main__":
    unittest.main()
