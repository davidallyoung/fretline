"""Offline tests for separation, independent of model downloads or GPU access."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import soundfile as sf

import mega
from app import Track, app, tracks
from demo import SR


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

    def test_model_specific_audio_and_notes(self):
        with tempfile.TemporaryDirectory() as tmp:
            song = Track("test-stems", Path(tmp))
            tracks[song.key] = song
            self.addCleanup(tracks.pop, song.key)
            client = app.test_client()
            for i, name in enumerate(("sw", "mega", "demucs")):
                song.directory(name).mkdir(exist_ok=True)
                path = song.part_path("guitar", name)
                sf.write(path, np.full((SR,2), 0.1+i/10), SR)
                song.collect(name)
                with client.get(f"/audio/{song.key}/{name}/guitar", follow_redirects=True) as response:
                    self.assertEqual(response.data, path.read_bytes())
                event = dict(start=.2, end=.45, pitch=45+i, confidence=.85)
                with patch("engine.detect", return_value=[event]) as detect:
                    tab = song.make_tab("guitar","both",[40,45,50,55,59,64],0,lambda *args: None,0,name)
                    self.assertEqual(detect.call_args.args[0], path)
                    self.assertEqual(tab["groups"][0]["notes"][0]["pitch"], 45+i)
            self.assertEqual(client.get(f"/audio/{song.key}/mega/kick").status_code, 404)
