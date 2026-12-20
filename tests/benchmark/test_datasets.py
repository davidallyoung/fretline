import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

import numpy as np
import soundfile as sf

from fretline.audio import SR
from fretline.benchmark.datasets import moises, real
from fretline.benchmark.passages import runner


class RealRecordings(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_missing_and_corrupt_inputs_are_not_used(self):
        with self.assertRaises(FileNotFoundError):
            real.acquire(self.root, download=False)
        (self.root / "01.wav").write_bytes(b"wrong recording")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            real.acquire(self.root, download=False)

    def test_mix_preserves_jams_time_and_levels(self):
        guitar = np.zeros((6 * 48000, 2))
        guitar[48000] = .5
        sf.write(self.root / "01.wav", guitar, 48000)
        for hit in ("snare", "bass"):
            sf.write(self.root / f"{hit}.wav", np.ones((10, 2)), SR)
        (self.root / "01.jams").write_text(json.dumps(dict(annotations=[
            dict(namespace="pitch_contour", data={}),
            dict(namespace="tempo", data=[dict(value=80)]),
            dict(namespace="note_midi", data=[dict(time=1., value=43), dict(time=6., value=48)]),
        ])))
        case, = json.loads(real.prepare(self.root).read_text())["cases"]
        self.assertEqual(case["notes"], [dict(start=1., pitch=43)])
        direct, rate = sf.read(self.root / case["audio"])
        mix, _ = sf.read(self.root / case["mix"])
        drums, _ = sf.read(self.root / "drums.wav")
        self.assertEqual(rate, SR)
        self.assertEqual(np.argmax(direct[:, 0]), SR)
        levels = case["recipe"]
        np.testing.assert_allclose(mix, levels["guitar"]["gain"] * direct +
                                   levels["drums"]["gain"] * drums, atol=1e-7)

    def test_idmt_strum_groups_and_techs_pair(self):
        for tempo in (110, 150):
            (self.root / f"country_1_{tempo}BPM.csv").write_text(
                "1.0,New Point\n6.58,New Point\n6.60,New Point\n6.7,New Point\n")
        slow, fast, di, amp = real.additional_cases(self.root)
        self.assertEqual(slow["attacks"], [dict(start=6.58), dict(start=6.7)])
        self.assertEqual(slow["song"], fast["song"])
        self.assertNotIn("notes", slow)
        self.assertEqual(di["performance"], amp["performance"])
        self.assertEqual(di["complete"], [])

    def test_sounding_unisons_and_fractional_midi(self):
        labels = [
            dict(namespace="note_midi", data=[dict(time=.25, value=64), dict(time=.375, value=64.03)]),
            dict(namespace="note_midi", data=[dict(time=.25, value=63.99), dict(time=.25, value=59.2),
                                             dict(time=8, value=60)]),
        ]
        self.assertEqual(real.note_labels(labels, 8),
                         [dict(start=.25, pitch=59), dict(start=.25, pitch=64), dict(start=.375, pitch=64)])
        with self.assertRaisesRegex(ValueError, "No note_midi"):
            real.note_labels([], 8)

    def test_acoustic_selection_balances_players_and_groups_chart_versions(self):
        labels = dict(annotations=[dict(namespace="note_midi", data=[dict(time=1.2, value=53.01)])])
        with (ZipFile(self.root / "annotation.zip", "w") as jams,
              ZipFile(self.root / "audio_mono-mic.zip", "w") as audio):
            for style in ("BN", "Funk", "Jazz", "Rock", "SS"):
                for i in range(6):
                    chart = f"{style}{1+i//2}-{100+i}-C"
                    for player in range(6):
                        for role in ("comp", "solo"):
                            take = f"{player:02d}_{chart}_{role}"
                            jams.writestr(take + ".jams", json.dumps(labels))
                            audio.writestr(take + "_mic.wav", take.encode())
        cases = list(real.acoustic_cases(self.root))
        manifest = dict(version=1, cases=cases)
        self.assertEqual(len(runner.select(manifest, "all")), 30)
        self.assertEqual(len(runner.select(manifest, "holdout")), 10)
        self.assertEqual(len(runner.select(manifest, "quick")), 2)
        self.assertEqual(sum(c["technique"] == "solo" for c in cases), 15)
        self.assertEqual(len({c["song"] for c in cases}), 15)
        for c in cases:
            take = c["id"].removeprefix("guitarset-")
            self.assertEqual((self.root / c["audio"]).read_bytes(), take.encode())
            self.assertEqual(c["notes"], [dict(start=1.2, pitch=53)])
            self.assertEqual(c["complete"], [[0, 8]])
            self.assertEqual(c["split"] == "holdout", int(take[:2]) >= 4)

    def test_variations_keep_target_on_same_clock(self):
        take = np.zeros((round(real.END * SR), 2))
        take[100] = .5
        drums = np.zeros_like(take)
        drums[50] = .25
        sf.write(self.root / "01.wav", np.full((48000 * 30, 2), .1), 48000)
        cases = real.variations(self.root, dict(id="test", performance="same"), take, drums)
        for case in cases:
            self.assertEqual(case["performance"], "same")
            audio, _ = sf.read(self.root / case["mix"])
            recipe = case["recipe"]
            mix = take * recipe["guitar"]["gain"] + .35 * np.roll(drums, recipe["drums"]["delay_frames"], axis=0)
            if "second" in recipe:
                mix += .5 * sf.read(self.root / "second.wav")[0] * [.35, 1]
            np.testing.assert_allclose(audio, mix, atol=1e-7)

    def test_local_multitrack_and_verified_labels(self):
        stems = []
        for name, pitches in [("guitar", [1, 2]), ("bass", [4])]:
            (self.root / name).mkdir()
            tracks = []
            for i in pitches:
                tracks.append(dict(id=str(i), extension="wav"))
                sf.write(self.root / name / f"{i}.wav", np.full(SR, i/8), SR)
            stems.append(dict(stemName=name, tracks=tracks))
        (self.root / "data.json").write_text(json.dumps(dict(stems=stems, artist="private")))
        raw = moises.prepare(self.root, self.root / "unverified", 0, 1)
        self.assertNotIn("private", raw.read_text())
        case, = json.loads(raw.read_text())["cases"]
        self.assertNotIn("attacks", case)
        self.assertNotIn("notes", case)
        direct, _ = sf.read(raw.parent / case["audio"])
        mix, _ = sf.read(raw.parent / case["mix"])
        np.testing.assert_allclose(direct, mix * 3/7)
        labels = dict(precision_ms=50, attacks=[dict(start=.5)])
        with self.assertRaises(ValueError):
            moises.prepare(self.root, self.root / "check", 0, 1, labels)
        labels["verified"] = True
        verified = moises.prepare(self.root, self.root / "check", 0, 1, labels)
        self.assertEqual(json.loads(verified.read_text())["cases"][0]["attacks"], labels["attacks"])
