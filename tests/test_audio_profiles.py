"""Recorder defaults, strict audio selection and persistence without any real media."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from audio_profiles import AudioProfiles


def profile(mode, *levels):
    return dict(mode=mode, levels=list(levels) or [100, 0])


def options(*roles, preferred=None):
    return [dict(index=i, role=role, label=f"音轨 {i+1} · {role}", recommended=i == preferred)
            for i, role in enumerate(roles)]


class AudioProfileTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.audio = AudioProfiles(self.base)
        self.tracks = options("疑似混音", "疑似游戏", "采样近静音", "疑似语音", "疑似语音", preferred=1)

    def save(self, **profiles):
        return self.audio.configure({"profiles": profiles})

    def test_fresh_profile_preserves_recommendation_and_unrecognized_source_fallback(self):
        self.assertEqual(self.audio.status(), {s: profile("auto") for s in ("Medal", "Outplayed", "NVIDIA")})
        for source in ("Medal", "Outplayed", "NVIDIA", "本地"):
            self.assertEqual(self.audio.resolve(source, self.tracks),
                             dict(mode="auto", reason="recommended", audio=1, mix=None))
            self.assertEqual(self.audio.resolve(source, options("未识别", "未识别")),
                             dict(mode="auto", reason="first", audio=0, mix=None))
        self.assertFalse(self.audio.path.exists())

    def test_source_specific_track_one_and_partial_saves(self):
        self.save(Medal=profile("first"))
        self.save(Outplayed=profile("mute"), NVIDIA=profile("custom", 0, 81, 35))
        audio = AudioProfiles(self.base)
        self.assertEqual(audio.resolve("Medal", self.tracks),
                         dict(mode="first", reason="first", audio=0, mix=None))
        self.assertEqual(audio.resolve("Outplayed", self.tracks),
                         dict(mode="mute", reason="mute", audio=-1, mix=None))
        self.assertEqual(audio.resolve("NVIDIA", self.tracks)["mix"], [0, 81, 35, 0, 0])
        self.assertEqual(json.loads(audio.path.read_text("utf-8")), audio.status())
        self.assertEqual(len(list(self.base.iterdir())), 1)

    def test_only_game_never_uses_mic_mix_system_or_ambiguous_recommendations(self):
        self.save(NVIDIA=profile("game"))
        for role in ("混音", "疑似混音", "系统声音", "麦克风 / 语音", "采样近静音", "未识别", "游戏 + 语音"):
            found = self.audio.resolve("NVIDIA", options(role, "疑似语音", preferred=0))
            self.assertEqual(found, dict(mode="game", reason="noGame", audio=-1, mix=None))
        tracks = options("麦克风 / 语音", "疑似游戏", "游戏", preferred=0)
        self.assertEqual(self.audio.resolve("NVIDIA", tracks),
                         dict(mode="game", reason="game", audio=2, mix=None))
        self.assertEqual(self.audio.resolve("NVIDIA", self.tracks),
                         dict(mode="game", reason="likelyGame", audio=1, mix=None))

    def test_legacy_labels_need_exact_match_and_explicit_role_takes_precedence(self):
        self.save(Medal=profile("game"))
        old = dict(index=0, label="音轨 1 · 疑似游戏")
        self.assertEqual(self.audio.resolve("Medal", [old])["audio"], 0)
        self.assertEqual(self.audio.resolve("Medal", [dict(old, role="混音")])["audio"], -1)
        self.assertEqual(self.audio.resolve("Medal", [dict(old, label="音轨 1 · 混音 · 游戏")])["audio"], -1)

    def test_custom_handles_short_long_and_silent_sources(self):
        self.save(Outplayed=profile("custom", 0, 100, 150))
        for n, reason in ((1, "silentMix"), (13, "tooMany")):
            self.assertEqual(self.audio.resolve("Outplayed", options(*(["未识别"] * n))),
                             dict(mode="custom", reason=reason, audio=-1, mix=None))
        self.assertEqual(self.audio.resolve("Outplayed", self.tracks[:2]),
                         dict(mode="custom", reason="custom", audio=1, mix=[0, 100]))
        self.assertEqual(self.audio.resolve("Outplayed", self.tracks)["mix"], [0, 100, 150, 0, 0])
        self.save(Outplayed=profile("custom", 65, 40))
        self.assertEqual(self.audio.resolve("Outplayed", self.tracks[:1])["mix"], [65])
        self.save(Outplayed=profile("custom", *([0] * 12)))
        self.assertEqual(self.audio.resolve("Outplayed", self.tracks)["audio"], -1)

    def test_empty_track_list_never_requests_audio(self):
        for mode in ("game", "auto", "first", "custom", "mute"):
            self.save(Medal=profile(mode))
            self.assertEqual(self.audio.resolve("Medal", []),
                             dict(mode=mode, reason="noAudio", audio=-1, mix=None))

    def test_configuration_is_not_aliased_to_any_input_or_result(self):
        value = profile("custom", 14, 58)
        result = self.save(Medal=value)
        value["levels"][0] = 99
        result["Medal"]["levels"][0] = 100
        self.audio.resolve("Medal", self.tracks)["mix"][0] = 0
        self.assertEqual(self.audio.status()["Medal"], profile("custom", 14, 58))

    def test_invalid_patch_cannot_replace_existing_settings(self):
        old = self.save(Medal=profile("game"))
        for body in (None, {}, [], {"profiles": []}, {"profiles": {}},
                     {"profiles": {"Other": profile("auto")}},
                     {"profiles": {"NVIDIA": profile("auto")}, "token": "bad"}):
            with self.assertRaises(ValueError):
                self.audio.configure(body)
        for bad in (None, [], profile("unknown"), profile(["auto"]), {"mode": "game"},
                    dict(profile("auto"), path="invalid"), dict(mode="mute", levels=""),
                    profile("custom", 0), profile("first", 0, True), profile("auto", 0, -1),
                    profile("custom", 0, 151), profile("game", 0, 1.0), profile("auto", *([0] * 13))):
            with self.assertRaises(ValueError):
                self.save(Medal=profile("first"), NVIDIA=bad)
        self.assertEqual(old, self.audio.status())
        self.assertEqual(old, AudioProfiles(self.base).status())

    def test_failed_disk_write_preserves_old_choices_and_removes_temporary_file(self):
        old = self.save(Medal=profile("mute"))
        with patch("pathlib.Path.replace", side_effect=OSError):
            with self.assertRaises(OSError):
                self.save(Medal=profile("first"))
        self.assertEqual(old, self.audio.status())
        self.assertEqual(old, AudioProfiles(self.base).status())
        self.assertEqual(list(self.base.iterdir()), [self.audio.path])

    def test_malformed_file_does_not_unmute_or_overwrite_original(self):
        for raw in (b"\xff", b"{", b"[]", b" " * 17000, b"[" * 2000 + b"]" * 2000):
            self.audio.path.write_bytes(raw)
            restored = AudioProfiles(self.base)
            self.assertEqual(restored.resolve("Medal", self.tracks)["audio"], -1)
            self.assertEqual(self.audio.path.read_bytes(), raw)
        self.audio.path.write_text(json.dumps(dict(Medal=profile("first"), NVIDIA={"mode":"bad"})), "utf-8")
        restored = AudioProfiles(self.base)
        self.assertEqual(restored.resolve("Medal", self.tracks)["audio"], 0)
        self.assertEqual(restored.resolve("NVIDIA", self.tracks)["audio"], -1)

    def test_parallel_patches_do_not_lose_other_sources(self):
        updates = dict(Medal=profile("first"), NVIDIA=profile("game"), Outplayed=profile("custom", 70, 0))
        with ThreadPoolExecutor(max_workers=3) as executor:
            jobs = [executor.submit(self.save, **{k:v}) for k, v in updates.items()]
            for job in jobs:
                job.result(timeout=10)
        self.assertEqual(updates, self.audio.status())
        self.assertEqual(updates, AudioProfiles(self.base).status())
