"""Guard training targets and the split from benchmark performances."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

import numpy as np

from fretline.transcription import chords
from tools.train_guitar import examples, training_data


class StringTargetTests(unittest.TestCase):
    def test_octaves_get_distinct_string_targets_and_shared_onset_times(self):
        audio = np.zeros(chords.RATE // 2, dtype="f")
        start = 10 * chords.FRAME_SECONDS
        notes = [(start, 45, .1, 1), (start, 57, .1, 3)]
        data = training_data(audio, notes, strings=True)
        targets = data[10, [45 - 28, 57 - 28], 64:]
        np.testing.assert_array_equal(targets, [[1, 1, 0, 1, 0, 0, 0, 0],
                                                [1, 1, 0, 0, 0, 1, 0, 0]])
        self.assertTrue(np.isfinite(data).all())


class TrainingSplitTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.cases = [dict(song="guitarset-BN1", performance="guitarset-00_BN1-129-Eb_comp",
                           split="dev", end=8)]
        with ZipFile(self.root / "audio_mono-mic.zip", "w") as audio, \
                ZipFile(self.root / "annotation.zip", "w") as labels:
            for take in ["00_BN1-129-Eb_comp", "01_BN1-129-Eb_solo",
                         "03_BN3-119-G_solo", "04_BN1-129-Eb_comp"]:
                audio.writestr(take + "_mic.wav", take)
                labels.writestr(take + ".jams", "{}")
        for number in range(1, 10):
            name = f"egset12-{number:02d}"
            self.cases.append(dict(song=name, performance=name, split="dev", end=8))
            (self.root / f"{number:02d}.jams").write_text("{}")

    def selected(self):
        (self.root / "extended.json").write_text(json.dumps(dict(cases=self.cases)))
        return list(examples(self.root))

    def test_excludes_benchmark_takes_holdout_players_and_holdout_charts(self):
        selected = self.selected()
        self.assertEqual([s.read() for s, _, start in selected if not start], [b"01_BN1-129-Eb_solo"])
        self.assertEqual([start for _, _, start in selected if start], [10] * 9)

    def test_refuses_overlap_if_an_electric_excerpt_is_extended_or_held_out(self):
        self.cases[1]["end"] = 12
        with self.assertRaises(ValueError):
            self.selected()
        self.cases[1].update(end=8, split="holdout")
        with self.assertRaises(ValueError):
            self.selected()
