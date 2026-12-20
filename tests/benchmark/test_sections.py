"""Section separation uses stereo estimates only, never the reference takes."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np
import soundfile as sf

from fretline.audio import SR
from fretline.benchmark import cli
from fretline.benchmark.multiguitar import guidance
from fretline.separation.parts import continuity
from fretline.separation.spatial import split_spatial


class SectionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.mega = self.root / "cached" / "song" / "mega"
        self.mega.mkdir(parents=True)
        self.output = self.root / "estimates"
        t = np.arange(18 * SR + 33) / SR
        self.soft = .04 * np.sin(2*np.pi*t[:, None] * [220, 330])
        self.loud = .15 * np.sin(2*np.pi*t[:, None] * [880, 1100])
        self.change = slice(6 * SR, 12 * SR)

    def render(self, stereo, *, spatial=True):
        path = self.mega / "electric-guitar.wav"
        sf.write(path, stereo, SR, subtype="FLOAT")
        if spatial:
            split_spatial(path, self.mega, lambda _: None)
        with redirect_stdout(StringIO()):
            self.assertEqual(cli.main(["sections", str(self.root / "cached"), str(self.output)]), 0)
        return {path.stem: sf.read(path)[0] for path in (self.output / "song").glob("*.wav")}

    def test_recurring_section_stays_on_one_track_with_its_original_clock(self):
        stereo = self.soft.copy()
        stereo[self.change] = self.loud[self.change]
        estimates = self.render(stereo)
        self.assertEqual(set(estimates), {"left-low", "right-low", "left-high", "right-high"})
        for column, side in enumerate(("left", "right")):
            low, high = estimates[side + "-low"], estimates[side + "-high"]
            self.assertEqual(low.shape, stereo.shape)
            for second in (2, 9, 15):
                interval = slice(second * SR, (second + 1) * SR)
                expected = stereo[interval, column]
                part, other = (high, low) if second == 9 else (low, high)
                self.assertGreater(np.corrcoef(part[interval, 0], expected)[0, 1], .99)
                self.assertLess(np.linalg.norm(other[interval]), .01 * np.linalg.norm(part[interval]))

    def test_same_take_at_different_volumes_does_not_qualify(self):
        self.soft[self.change] *= 5
        self.assertEqual(self.render(self.soft), {})
        self.assertTrue((self.output / "song").is_dir())

    def test_guided_outputs_and_controls_use_only_the_estimated_parts(self):
        self.soft[self.change] = self.loud[self.change]
        original = self.render(self.soft)
        guides = {}
        routes = guidance.rock(self.mega, self.root, guides)
        self.assertEqual(set(routes["guided"]), set(guides))
        self.assertEqual(set(original), {p.stem for p in guides})
        for path, item in guides.items():
            self.assertEqual(item["source"], item["prior"])
            prior = sf.read(item["prior"])[0]
            np.testing.assert_allclose(prior, original[path.stem][:, 0], atol=1e-6)
            clip, = item["examples"]
            self.assertAlmostEqual(clip["end"] - clip["start"], 1.5)
            for variant in (path, item["control"], item["neutral"]):
                self.assertEqual(sf.info(variant).frames, len(self.soft))
        low = next(p for p in guides if p.stem == "left-low")
        self.assertGreater(np.linalg.norm(sf.read(low)[0]), np.linalg.norm(sf.read(guides[low]["control"])[0]))

    def test_mono_mix_with_two_sections_has_no_stereo_evidence(self):
        self.soft[self.change] = self.loud[self.change]
        self.assertEqual(self.render(np.repeat(self.soft[:, :1], 2, axis=1)), {})

    def test_centered_phrase_does_not_repeat_on_both_sides(self):
        self.soft[self.change] = self.loud[self.change]
        self.soft[:4 * SR, 1] = self.soft[:4 * SR, 0]
        parts = self.render(self.soft)
        middle = slice(SR, 3 * SR)
        np.testing.assert_allclose(parts["center-solo"][middle], self.soft[middle], atol=.0001)
        for name, samples in parts.items():
            if name.startswith(("left", "right")):
                self.assertLess(abs(samples[middle]).max(), .0001)

    def test_silent_stem_leaves_empty_folder_for_scoring(self):
        self.assertEqual(self.render(np.zeros_like(self.soft)), {})
        self.assertTrue((self.output / "song").is_dir())

    def test_incompatible_center_rejected(self):
        sf.write(self.mega / "center.wav", self.soft[:-1], SR)
        with self.assertRaisesRegex(ValueError, "center"):
            self.render(self.soft, spatial=False)

    def test_repeated_guitar_continues_under_changing_chord_tones(self):
        t = np.arange(4 * SR) / SR
        melody = np.sin(2*np.pi*294*t) + .5 * np.sin(2*np.pi*588*t)
        chords = np.sin(2*np.pi*(170 + 15*np.floor(t))*t)
        part = continuity.persistent(melody + chords)
        self.assertGreater(np.corrcoef(melody, part)[0, 1], .98)
        self.assertLess(abs(np.corrcoef(chords, part)[0, 1]), .1)
        self.assertIsNone(continuity.persistent(np.zeros_like(t)))

    def test_transition_requires_an_exposed_phrase_before_the_louder_section(self):
        high = np.zeros(len(self.soft))
        high[self.change] = 1
        mid = self.soft.mean(axis=1)
        solo = np.zeros_like(mid)
        self.assertIsNone(continuity.separate(self.soft, mid, high, solo, SR // 10))
        t = np.arange(3 * SR) / SR
        phrase = .04 * (np.sin(2*np.pi*294*t) + .5*np.sin(2*np.pi*588*t))
        self.soft[3*SR:6*SR] = phrase[:, None]
        mid = self.soft.mean(axis=1)
        gate, backing, remainder = continuity.separate(self.soft, mid, high, solo, SR // 10)
        self.assertEqual(backing.shape, mid.shape)
        self.assertGreater(gate[4 * SR], .99)
        before = slice(0, 6 * SR)
        np.testing.assert_allclose((backing + remainder)[before], (mid * gate)[before], atol=1e-6)
