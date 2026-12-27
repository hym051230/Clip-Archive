"""Prove that saved boxes affect matching, not just the profile editor."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np

from calibration import Profiles, boxes, validate_boxes
from hudlayout import HudNormalizer, Layout
from recognition import _key, _references
from timeline import clean_events, evidence


class HudProfileTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.store = Profiles(self.base)
        self.clip = dict(id="1", game="apex", source="Medal", duration=30)
        self.raw = np.full((720, 960, 3), 38, np.uint8)
        self.raw[270:360, 240:480] = [120, 178, 225]

    def request(self, **body):
        with patch("calibration.read_frame", return_value=self.raw):
            return self.store.handle(self.clip, body)

    def test_4_3_original_and_stretched_presets(self):
        response = self.request()
        self.assertEqual(response["detected"], "4:3")
        self.assertEqual(response["presets"]["auto"], response["presets"]["4:3"])
        natural = boxes("apex", Layout((0,0,960,720), 720), 960,720)
        wide = boxes("apex", Layout((0,0,1920,1080), 720), 1920,1080)
        self.assertEqual(natural, wide)
        self.assertAlmostEqual(wide["portrait"][0],46/720)
        padded = boxes("apex",Layout((240,0,1680,1080),720),1920,1080)
        self.assertAlmostEqual(padded["portrait"][0],(240+92)/1920)
        siege = boxes("r6",Layout((0,0,720,540),720),720,540)
        self.assertAlmostEqual(siege["portrait"][0], (372-120)/720)

    def test_reference_layout_and_native_damage(self):
        layout = self.request()["presets"]["4:3"]
        layout["portrait"] = [.25,.375,.5,.5]
        layout["damage"] = [.25,.375,.5,.5]
        record = self.request(action="save", name="4:3 测试", boxes=layout, scope="format")
        self.assertEqual(record["default"], record["active"])
        self.store = Profiles(self.base)
        second = self.store.attach(dict(self.clip,id="2"))
        self.assertNotEqual(_key(second), _key(dict(self.clip,id="2")))
        engine = HudNormalizer("apex",second["_hud"])
        old = self.raw.copy()
        output = engine.normalize(self.raw)
        self.assertTrue(np.all(output[494:517,47:74] == [120,178,225]))
        self.assertEqual(engine.layout.damage,(240,270,480,360))
        self.assertTrue(np.array_equal(self.raw,old))
        engine.normalize(np.full((540,960,3),45,np.uint8))
        self.assertIsNone(engine.layout.damage)
        self.assertNotIn("_hud",self.store.attach(dict(self.clip,source="Outplayed")))
        self.assertNotIn("_hud",self.store.attach(dict(self.clip,game="r6")))
        self.request(action="reset",scope="clip")
        self.assertNotIn("_hud",self.store.attach(dict(self.clip)))
        self.request(action="inherit")
        self.assertIn("_hud",self.store.attach(dict(self.clip)))
        self.request(action="delete",profile=record["active"])
        self.assertNotIn("_hud",self.store.attach(dict(self.clip)))

    def test_single_clip_edits_do_not_change_shared_layout(self):
        regions = self.request()["presets"]["4:3"]
        shared = self.request(action="save", name="HUD", boxes=regions, scope="format")
        edited = dict(regions, portrait=[.1,.2,.4,.5])
        saved = self.request(action="save", name="HUD", boxes=edited, scope="clip", profile=shared["active"])
        self.assertNotEqual(saved["active"], shared["active"])
        self.assertEqual(self.store.attach(dict(self.clip))["_hud"]["*"], edited)
        self.assertEqual(self.store.attach(dict(self.clip,id="2"))["_hud"]["4:3"], regions)

    def test_profile_validation_and_clip_only(self):
        layout = self.request()["presets"]["auto"]
        self.request(action="save",name="A",scope="clip",boxes=layout)
        self.assertIn("_hud",self.store.attach(dict(self.clip)))
        self.assertNotIn("_hud",self.store.attach(dict(self.clip,id="other")))
        for bad in ([],[-1,0,.3,.8],[0,0,0,1],[True,0,1,1],[0,0,1,float("nan")],[0,0,.5,2]):
            with self.assertRaises(ValueError):
                validate_boxes("apex",dict(layout,health=bad))
        with self.assertRaises(ValueError):
            self.request(action="apply",profile="../file",scope="format")

    def test_corrections_enter_reference_sample_first(self):
        bank = [dict(self.clip,id=str(i),character="Loba") for i in range(10)]
        self.assertIn(bank[9],list(_references(bank,priority={"9"})))
        self.assertNotIn(bank[9],list(_references(bank)))

    def test_old_labels_have_no_invented_time_and_manual_marks_no_score(self):
        data = dict(labels={"map": {"value":"Chalet","score":.95}},
                    events=[{"kind":"kill","t":2,"score":1,"origin":"manual"}])
        rows = evidence(self.clip,data,None)
        self.assertIsNone(rows[0]["t"])
        self.assertIsNone(rows[1]["score"])
        for invalid in ([dict(kind="kill",t=True)], [dict(kind="kill",t=30)], [dict(kind="wrong",t=1)]):
            with self.assertRaises(ValueError):
                clean_events(invalid,30)
