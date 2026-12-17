"""Synthetic coverage of speech timing, shot allocation and local delivery."""

import os
import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import wave

from auto_cut import draft_defaults, media, narration, workflow


SCORES = dict(semantic=90, subject=90, action=90, quality=90)


class NarrationTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.selected = {}
        for sid in ("A", "B", "C", "D"):
            path = self.root / (sid + ".mp4")
            path.write_bytes(sid.encode())
            self.selected[sid] = (str(path), {"in": 0.5, "out": 4.5, "scores": SCORES})

    def pick(self, frames, shots="ABCD", usage=None):
        return narration.choose_shots({"id": "S1", "shots": list(shots)}, self.selected,
                                      frames, 30, usage or narration.Usage())

    def test_boundaries_and_batch_reuse(self):
        for frames, count in [(1, 1), (120, 1), (121, 2), (240, 2), (241, 3)]:
            chosen = self.pick(frames)
            self.assertEqual(len(chosen), count)
            self.assertEqual(sum(c[2] for c in chosen), frames)
            self.assertTrue(all(0 < c[2] <= 120 for c in chosen))
        usage = narration.Usage()
        self.assertEqual([c[0] for c in self.pick(170, usage=usage)], ["A", "B"])
        self.assertEqual([c[0] for c in self.pick(170, usage=usage)], ["C", "D"])
        for i in range(4):
            usage.video = i
            with self.assertRaisesRegex(ValueError, "reuse limit"):
                self.pick(30, usage=usage)
        usage.video = 4
        self.assertEqual(self.pick(30, usage=usage)[0][4], 1)
        usage.video = 8
        with self.assertRaisesRegex(ValueError, "reuse limit"):
            self.pick(30, "A", usage)

    def test_windows_and_duplicates(self):
        self.selected["A"][1]["out"] = 1
        with self.assertRaisesRegex(ValueError, "short window"):
            self.pick(135, "AB")
        self.assertEqual([c[0] for c in self.pick(180, "ABC")], ["B", "C"])
        Path(self.selected["C"][0]).write_bytes(b"B")
        with self.assertRaisesRegex(ValueError, "different approved sources"):
            self.pick(121, "BC")

    def test_decoded_voice_and_sound(self):
        with wave.open(str(self.root / "tone.wav"), "wb") as stream:
            stream.setparams((1, 2, 48000, 0, "NONE", "NONE"))
            stream.writeframes(b"\x12\x00" * 192001)

        plan = {"segments": [{"spoken": "Water.", "audio": "tone.wav", "shots": ["A", "B"]}]}
        job = {"visuals": [], "titles": []}
        narration.arrange(job, plan, self.selected, self.root, self.root, narration.Usage())
        self.assertEqual(job["voice"][0]["pad_samples"], 1599)
        self.assertEqual(job["captions"][0]["duration"], 4.033333)
        self.assertEqual([c["volume"] for c in job["visuals"]], [0, 0])
        metadata = {self.selected["A"][0]: {"has_audio": True}}
        narration.check_timing(job, metadata)
        job["visuals"][1]["start"] += .01
        with self.assertRaisesRegex(ValueError, "cover each narration"):
            narration.check_timing(job, metadata)

    def test_edge_settings(self):
        self.assertEqual(narration.speaker("male"), "en-US-BrianNeural")
        self.assertEqual(narration.speaker("Jenny"), "en-US-JennyNeural")
        self.assertEqual(draft_defaults.RATE, "+20%")

    @unittest.skipUnless(importlib.util.find_spec("pyJianYingDraft"), "draft dependencies not installed")
    def test_batch_to_detected_folder(self):
        folder = self.root / "剪映"
        folder.mkdir()
        config = self.root / "JianyingPro" / "User Data" / "Config" / "globalSetting"
        config.parent.mkdir(parents=True)
        config.write_text("currentCustomDraftPath=" + str(folder), encoding="utf-8")
        media.run("ffmpeg", ["-nostdin", "-v", "error", "-f", "lavfi", "-i",
                             "sine=frequency=300:duration=4.1", self.root / "speech.wav"])
        library = []
        for sid, color in zip("ABCD", ("red", "green", "blue", "yellow")):
            path = self.root / (color + ".mp4")
            media.run("ffmpeg", ["-nostdin", "-v", "error", "-f", "lavfi", "-i",
                                 f"color={color}:s=180x320:r=30:d=4", "-f", "lavfi", "-i",
                                 "sine=frequency=500:duration=4", "-c:v", "mpeg4", "-c:a", "aac", path])
            window = {"scores": SCORES, "product_complete": sid == "B", "in": 0, "out": 4, "shot_id": sid, "sound_duty": "test tone" if sid == "A" else ""}
            library.append({"library": "official", "review_status": "approved", "grade": "B",
                            "source_path": str(path), "windows": [window]})
        shots, plans = self.root / "shots.json", self.root / "plans.json"
        workflow.write(shots, library)
        segment = {"spoken": "Look.", "audio": "speech.wav", "shots": list("ABCD")}
        workflow.write(plans, [
            {"draft_name": "One", "segments": [segment], "hook": "Look.", "cta": "Contact us."},
            {"draft_name": "Two", "segments": [segment], "marketing": {"hook": True}},
        ])
        with patch.dict(os.environ, LOCALAPPDATA=str(self.root)):
            batch = workflow.batch(shots, plans, self.root / "work")
            plain, titled = batch["projects"]
            for project in (plain, titled):
                self.assertEqual(project["track_counts"]["captions"], 1)
                self.assertNotIn("selling_points", project["track_counts"])
                self.assertNotIn("cta", project["track_counts"])
                self.assertFalse(any("卖点" in w or "行动引导" in w for w in project["warnings"]))
            self.assertNotIn("hook", plain["track_counts"])
            self.assertEqual(titled["track_counts"]["hook"], 1)
            second = workflow.draft(Path(batch["projects"][0]["job"]))
            self.assertTrue(second["draft_name"].endswith("_V02"))
            self.assertEqual(second["track_counts"]["scene"], 1)
            self.assertEqual(workflow.read(Path(second["manifest"]))["cover_frame"]["shot_id"], "B")
            history = narration.Usage()
            history.load_history(folder)
            self.assertEqual(len(history.recent), 4)
        used = []
        for item in batch["projects"]:
            self.assertTrue(item["offline_verified"])
            self.assertEqual(Path(item["draft_dir"]).parent, folder)
            self.assertEqual(item["duration_us"], 4_100_000)
            used.extend(workflow.read(Path(item["job"]))["visuals"])
        self.assertEqual([v["shot_id"] for v in used], list("ABCD"))
        self.assertEqual([v["volume"] for v in used], [0, 0, 0, 0])

    def test_local_folder(self):
        data = self.root / "JianyingPro" / "User Data"
        config = data / "Config" / "globalSetting"
        config.parent.mkdir(parents=True)
        folder = self.root / "草稿目录"
        folder.mkdir()
        with patch.dict(os.environ, LOCALAPPDATA=str(self.root)):
            config.write_text("currentCustomDraftPath=" + str(folder).replace("\\", "\\\\"), encoding="utf-8")
            self.assertEqual(draft_defaults.draft_root(), folder)
            config.write_text("currentCustomDraftPath=" + str(folder / "missing"), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unavailable"):
                draft_defaults.draft_root()
            config.write_text("currentCustomDraftPath=" + str(Path(workflow.__file__).parent), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "outside the repository"):
                draft_defaults.draft_root()
