"""Synthetic reticle and muzzle pulses. No game recordings or user state."""

from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

import cv2
import numpy as np

from autoclip import analyze
from combatintel import Crossfire
from media import _command, _HIDDEN


def picture(kind="", size=(960, 540)):
    w, h = size
    frame = np.full((h, w, 3), 45, np.uint8)
    center = w//2, h//2
    if kind in ("red", "white"):
        color = (12, 12, 255) if kind == "red" else (255, 255, 255)
        cv2.drawMarker(frame, center, color, cv2.MARKER_TILTED_CROSS,
                       round(h*20/540), max(1, round(h/270)))
    elif kind == "muzzle":
        cv2.circle(frame, (w//2+4, h//2+3), round(h*9/540), (10, 153, 250), -1)
    elif kind == "score":
        cv2.circle(frame, (w*2//3, h//2), 10, (9, 180, 255), -1)
    elif kind == "bloom":
        frame[:] = (10, 150, 250)
    elif kind == "dot":
        cv2.circle(frame, center, 3, (10, 50, 240), -1)
    elif kind == "panel":
        frame[200:350, 390:570] = (10, 170, 230)
    return frame


def sequence(kind="red", times=(2, 4, 6), size=(960, 540), length=9):
    base, flash = picture(size=size), picture(kind, size)
    for i in range(length):
        yield flash if i in times else base


def detector(frames, game="apex", start=0):
    result = Crossfire(game)
    for i, frame in enumerate(frames):
        result.feed(start+i/4, frame)
    return result


DAMAGE = dict(kind="damage", score=.82, t=1.6)
KILL = dict(kind="kill", score=.96, t=1.8)


class CrossfireTests(unittest.TestCase):
    def test_repeated_markers_and_muzzle_pulses_across_aspects(self):
        for game in ("apex", "r6"):
            for size in ((960, 540), (640, 480), (720, 540), (1920, 1080), (1280, 540)):
                for kind in ("red", "white", "muzzle"):
                    with self.subTest(game=game, size=size, kind=kind):
                        track = detector(sequence(kind, size=size), game)
                        cue, = track.evidence([KILL if game == "r6" else DAMAGE], 3)
                        self.assertEqual((cue["kind"], cue["t"], cue["end"]), ("crossfire", .5, 1.5))
                        self.assertTrue(.82 <= cue["score"] <= .90)
                        self.assertTrue(cue["reason"])

    def test_contact_must_be_independent_nearby_and_credible(self):
        track = detector(sequence())
        for events in ([], [dict(DAMAGE, t=.1)], [dict(KILL, t=3.1)], [dict(DAMAGE, score=.58)],
                       [dict(KILL, score=.86)], [dict(KILL, score=.75, origin="recorder")],
                       [dict(KILL, origin="audio")], [dict(KILL, origin="intel")],
                       [dict(KILL, kind="assist")], [dict(KILL, kind="push")],
                       [dict(KILL, kind="burst")], [dict(KILL, kind="low_health")]):
            with self.subTest(events=events):
                self.assertEqual(track.evidence(events, 5), [])
        for event in (DAMAGE, KILL, dict(DAMAGE, kind="armor_break"), dict(DAMAGE, kind="knockdown"),
                      dict(t=1.5, kind="kill", origin="manual"), dict(t=1.5, kind="kill", origin="both")):
            self.assertEqual(len(track.evidence([event], 5)), 1)

    def test_one_flash_static_dot_large_panel_and_global_changes_do_not_count(self):
        for frames in (sequence(times=(4,)), sequence(times=(3, 4, 5)), sequence(times=range(9)),
                       sequence("dot"), sequence("score"), sequence("bloom"), sequence("panel"),
                       sequence(times=(1, 7))):
            self.assertEqual(detector(frames).evidence([KILL], 3), [])
        # Even a crisp X is untrustworthy during large camera or scene changes.
        frames = list(sequence())
        for i in (2, 4, 6):
            frames[i] = frames[i].copy()
            frames[i][:, :400] = (33, 140, 82)
        self.assertEqual(detector(frames).evidence([KILL], 3), [])

    def test_game_panels_missing_samples_and_round_boundaries_split_runs(self):
        shots = list(sequence(times=(2, 6)))
        # One-frame Apex map: below the main detector's persistent-menu rule.
        panel = shots[4].copy()
        for x, y, w, h in ((32, 518, 15, 12), (248, 518, 14, 12)):
            panel[y:y+h, x:x+w] = 226
            panel[y+3:y+h-3, x+3:x+w-3:2] = 80
        shots[4] = panel
        self.assertEqual(detector(shots).evidence([KILL], 3), [])
        gap = detector(sequence(times=(2,), length=4))
        for i, frame in enumerate(sequence(times=(1,), length=4)):
            gap.feed(1.4+i/4, frame)
        self.assertEqual(gap.evidence([KILL], 3), [])
        track = detector(sequence())
        for kind in ("menu", "death", "victory", "round_end"):
            for stamp in (1., 1.65):
                self.assertEqual(track.evidence([KILL, dict(kind=kind, t=stamp)], 3), [])
        cut = detector([*sequence(), picture("bloom")])
        self.assertEqual(cut.evidence([dict(KILL, t=2.5)], 3), [])

    def test_motion_can_coexist_with_concentrated_flashes_but_never_substitutes_for_them(self):
        texture = np.random.default_rng(41).integers(20, 160, (90, 160), dtype=np.uint8)
        scene = cv2.resize(texture, (960, 540), interpolation=cv2.INTER_NEAREST)
        scene = cv2.cvtColor(scene, cv2.COLOR_GRAY2BGR)
        for effect in ("none", "flicker", "localized"):
            track = Crossfire("r6")
            for i in range(9):
                frame = np.roll(scene, 33*i, axis=1)
                if i in (2, 4, 6) and effect != "none":
                    cv2.circle(frame, (484, 273), 8, (15, 155, 250), -1)
                    if effect == "flicker":
                        frame[::2, ::2] = (15, 155, 250)
                track.feed(i/4, frame)
            self.assertEqual(bool(track.evidence([KILL], 3)), effect == "localized", effect)

    def test_long_runs_are_split_and_each_still_needs_an_anchor(self):
        track = detector(sequence(times=range(1, 48, 2), length=50))
        cues = track.evidence([DAMAGE, dict(KILL, t=11)], 13)
        self.assertEqual(len(cues), 2)
        self.assertTrue(all(0 <= c["t"] < c["end"] <= c["t"]+6 for c in cues))
        self.assertEqual(track.evidence([DAMAGE], 13), cues[:1])

    def test_real_demux_and_reconciliation_add_context_only_for_both_games(self):
        with TemporaryDirectory() as folder:
            for game, size in (("apex", (720, 540)), ("r6", (960, 540))):
                with self.subTest(game=game):
                    path = Path(folder) / (game + ".mp4")
                    source = ("color=c=0x303030:s=%dx%d:r=4:d=2.25," % size
                              + "drawbox=x=iw/2-8:y=ih/2-8:w=16:h=16:color=orange:t=fill:"
                                "enable='eq(n,2)+eq(n,4)+eq(n,6)'")
                    subprocess.run(_command() + [
                        "-f", "lavfi", "-i", source, "-c:v", "libx264", "-threads", "1",
                        "-bf", "0", "-pix_fmt", "yuv420p", str(path)],
                        check=True, timeout=20, creationflags=_HIDDEN)
                    clip = dict(game=game, source="Outplayed", path=str(path), duration=2.25,
                                kills=None, events=[dict(kind="kill", t=1.6)])
                    recognizer = Mock()
                    recognizer.predict.side_effect = lambda *_: {}
                    for current, expect in ((clip, True), (dict(clip, eventEdits=[]), False)):
                        result = analyze(current, recognizer, lambda _: None)
                        self.assertEqual(any(e["kind"] == "crossfire" for e in result["intel"]), expect)
                        self.assertNotIn("kills", result["labels"])
                        self.assertFalse(any(e["kind"] in ("crossfire", "kill") for e in result["events"]))
