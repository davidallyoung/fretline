"""Offline tests for separation, independent of model downloads or GPU access."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import soundfile as sf

from fretline.audio import SR
from fretline.separation import mega


class StemTests(unittest.TestCase):
    def test_detailed_overlap_and_clipping(self):
        rng = np.random.default_rng(123)
        expected = rng.uniform(-.8, .8, (SR*6+19, 2)).astype("float32")

        def predict(model, audio):
            raw = audio.numpy()
            yield 0, np.stack([raw, np.zeros_like(raw), 2*raw])

        with tempfile.TemporaryDirectory() as tmp, patch.object(mega, "load_model", return_value=None), \
                patch.object(mega, "estimates", predict), patch.object(mega.torch.cuda, "is_available", return_value=False), \
                patch.object(mega, "STEMS", ("guitar", "bass", "drums")):
            path = Path(tmp)
            sf.write(path/"mix.wav", expected, SR, subtype="FLOAT")
            progress = []
            self.assertEqual(mega.separate(path/"mix.wav", path, progress.append), ["guitar", "drums"])
            self.assertFalse((path/"bass.wav").exists())
            np.testing.assert_allclose(sf.read(path/"guitar.wav")[0], expected, atol=1.e-6)
            self.assertAlmostEqual(np.max(abs(sf.read(path/"drums.wav")[0])), .98, places=5)
            self.assertEqual(progress, sorted(progress))
            self.assertEqual(progress[-1], 1.)
