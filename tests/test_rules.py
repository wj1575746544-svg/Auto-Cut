"""Synthetic regression cases for the version 1.4 automatic draft profile."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import wave

from auto_cut import narration, presentation, shot_rules, speech_tracks, workflow


def scores(value):
    return dict.fromkeys(("semantic", "subject", "action", "quality"), value)


class RulesTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        self.selected = {}
        for i, sid in enumerate("ABCD"):
            source = self.base / (sid + ".mp4")
            source.write_bytes(bytes([i]))
            self.selected[sid] = (str(source), {"in": 0, "out": 4, "scores": scores(90)})

    def pick(self, options, frames=90, usage=None, **fields):
        return shot_rules.choose_shots({"id": "S1", "shots": options, **fields}, self.selected,
                                       frames, 30, usage or shot_rules.Usage(), cuts=[80])

    def test_weights_evidence_and_gaps(self):
        row = dict(shot_id="A", scores=dict(semantic=100, subject=80, action=90, quality=60))
        self.assertEqual(self.pick([row])[0][3]["score"], 87)
        for n, tier in ((85, "priority"), (80, "normal"), (60, "alternative")):
            self.assertEqual(self.pick([dict(shot_id="A", scores=scores(n),
                                             difference="angle")])[0][3]["match"], tier)
        for n, reason in ((50, "below 60"), (60, "difference")):
            with self.assertRaisesRegex(ValueError, reason):
                self.pick([dict(shot_id="A", scores=scores(n))])
        with self.assertRaisesRegex(ValueError, "verified direct evidence"):
            self.pick([row], spoken="Rated for high pressure.")
        row.update(evidence="synthetic record", evidence_verified=True)
        self.assertTrue(self.pick([row], claim_type="test")[0][3]["requires_evidence"])
        with self.assertRaisesRegex(ValueError, "scores.semantic"):
            self.pick([dict(shot_id="A", scores={})])

    def test_cut_preferences_and_history(self):
        self.assertEqual(self.pick(["A", "B"], 150)[0][2], 80)
        chosen = self.pick([dict(shot_id="A", action_end=2), "B"], 150)
        self.assertEqual([c[2] for c in chosen], [60, 90])
        usage = shot_rules.Usage()
        usage.recent.add(chosen[0][3]["shot_key"])
        self.assertEqual(self.pick(["A", "B"], usage=usage)[0][0], "B")
        usage = shot_rules.Usage()
        usage.anticipate([{"segments": [{"shots": ["A", "C"]}, {"shots": ["A"]}]}])
        usage.video = 1
        self.assertEqual(self.pick(["A", "C"], usage=usage)[0][0], "C")
        self.assertEqual(self.pick(["A"], usage=usage)[0][0], "A")

    def test_phrases_and_word_timing(self):
        line = "The background stays the same while the narrator speaks."
        slices = list(speech_tracks.phrases(line, {}))
        self.assertGreater(len(slices), 1)
        words = [{"text": line[a:b].split()[0], "offset": 10_000_000*i}
                 for i, (a, b) in enumerate(slices)]
        chunks = list(speech_tracks.caption_cuts(line, {}, None, 150, 30, words))
        self.assertEqual(chunks[0][1], 30)
        self.assertEqual(chunks[-1][1], 150)
        self.assertEqual("".join(c["text"] + c["suffix"] for _, _, c in chunks), line)
        self.assertTrue(all("\n" not in c["text"] for _, _, c in chunks))

    def test_sound_levels(self):
        import numpy as np
        source = self.base / "sound.wav"
        with wave.open(str(source), "wb") as stream:
            stream.setparams((1, 2, 48000, 0, "NONE", "NONE"))
            stream.writeframes(np.full(48000, 10000, dtype="<i2").tobytes())
        voice = np.zeros(48000)
        voice[:24000] = 12000
        voice[5000] = 32000
        for level, expected in (("normal", 2000), ("key", 3500)):
            clip = dict(path=str(source), start=0, source_start=0, duration=1, sound_duty="机加工",
                        sound_level=level, shot_id="S1")
            target = self.base / (level + ".wav")
            speech_tracks.mix_scene(clip, voice, 0, target)
            sound = speech_tracks.read_pcm(target)
            self.assertEqual(list(sound[[0, 12000, 34000, -1]]), [0, expected, 5000, 0])
            self.assertLessEqual(abs(voice + sound).max(), 32112)
        self.assertEqual(shot_rules.sound_settings({}, {"sound_duty": "背景音乐"})["volume"], 0)

    def test_marketing_is_independent_and_opt_in(self):
        parts = [{"kind": kind, "spoken": text} for kind, text in [
            ("question", "Which one?"), ("fact", "Blue."), ("fact", "Red."), ("cta", "Contact us.")]]
        keys = ("hook", "selling_points", "cta")
        self.assertEqual(presentation.marketing_options({}), dict.fromkeys(keys, False))
        for mask in range(8):
            enabled = {k: True for i, k in enumerate(keys) if mask & (1 << i)}
            plan = {"marketing": enabled}
            job = {"marketing": presentation.marketing_options(plan), "warnings": [],
                   "script": {"hook": "Colors"}, "voice": [{"start": i * 2, "duration": 2} for i in range(4)]}
            presentation.marketing(job, plan, parts, 240, 30, narration.span)
            self.assertEqual({k for k in keys if job.get(k)}, set(enabled))
            self.assertEqual(job["warnings"], [])
            if "selling_points" in enabled:
                self.assertEqual(len(job["selling_points"]), 2)
        for value in (True, {"hook": "false"}, {"unknown": True}):
            with self.assertRaisesRegex(ValueError, "marketing"):
                presentation.marketing_options({"marketing": value})

    def test_identity_and_lock(self):
        self.assertEqual(presentation.audience({"audience": "C端"}, {}), "C")
        plan = {"client": "Sample", "number": "B03", "topic": "Color"}
        name = presentation.project_name(plan, {}, "B", 1)
        self.assertTrue(name.endswith("_Sample_B_03_Color_V01"))
        (self.base / name.replace("V01", "V03")).mkdir()
        self.assertEqual(presentation.next_version(name, self.base), name.replace("V01", "V04"))
        workflow.write(self.base / "script.json", {"schema": "auto-cut.customer-scripts/v1",
                       "scripts": [{"id": "V01", "audience": "B", "hook": "Look!",
                                    "segments": [{"id": "X", "kind": "fact", "spoken": "A fact."}]}]})
        lock = workflow.lock_script({"file": "script.json", "video_id": "V01"}, self.base)
        self.assertEqual(lock["hook"], "Look!")
        self.assertEqual(lock["segments"][0]["kind"], "fact")
