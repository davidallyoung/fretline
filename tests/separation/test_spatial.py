import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
import soundfile as sf

from fretline.separation import spatial


RATE = 44100


def tones(*hz, size=RATE):
    t = np.arange(size) / RATE
    return np.array([np.sin(2 * np.pi * f * t) * .2 for f in hz])


class SpatialTests(unittest.TestCase):
    def split(self, samples):
        with TemporaryDirectory() as folder:
            directory = Path(folder)
            path = directory / "input.wav"
            sf.write(path, samples, RATE)
            progress = []
            parts = spatial.split_spatial(path, directory, progress.append)
            self.assertEqual(progress[0], 0)
            self.assertEqual(progress[-1], 1)
            self.assertEqual(progress, sorted(progress))
            outputs = {}
            for key in parts:
                audio, sr = sf.read(directory / f"{key}.wav")
                self.assertEqual(sr, RATE)
                self.assertEqual(audio.shape, (len(samples), 2))
                np.testing.assert_array_equal(audio[:, 0], audio[:, 1])
                outputs[key] = audio[:, 0]
            return outputs

    def test_reject_silence_mono_and_scaled_copies(self):
        (a,) = tones(220)
        for track in [a, np.zeros((RATE, 2)), np.column_stack((a, 0 * a)),
                      np.column_stack((a, .7 * a)), np.column_stack((a, -a))]:
            self.assertEqual(self.split(track), {})

    def test_suppress_other_parts_not_just_solo_channels(self):
        left, mid, right = tones(220, 330, 440)
        stereo = np.column_stack((left + mid + .3 * right, .3 * left + mid + right))
        outputs = self.split(stereo)
        self.assertEqual(list(outputs), ["left", "center", "right"])
        for key, reference in zip(outputs, (left, mid, right)):
            # Each original channel contains two equally loud tones plus bleed.
            # After masking, reconstruction error should be at least 20 dB down.
            error = outputs[key] - reference
            self.assertLess(error @ error, .01 * (reference @ reference))

    def test_matches_single_pass_across_chunk_boundaries(self):
        left, mid, right = tones(125, 440, 554, size=RATE + 71)
        stereo = np.column_stack((left + mid, mid + right))
        expected = self.split(stereo)
        with patch.object(spatial, "BLOCK", spatial.HOP * 10):
            actual = self.split(stereo)
        for key in spatial.PARTS:
            np.testing.assert_allclose(actual[key], expected[key], atol=1/32768)

    def test_no_phantom_center_when_two_parts_are_hard_panned(self):
        outputs = self.split(tones(110, 440).T)
        self.assertEqual(list(outputs), ["left", "right"])
