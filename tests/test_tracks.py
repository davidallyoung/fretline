import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import soundfile as sf

from fretline.audio import SR
from fretline.tracks import Track, standard
from fretline.web.app import app, tracks


class TrackTests(unittest.TestCase):
    def test_model_specific_audio_and_notes(self):
        with tempfile.TemporaryDirectory() as tmp:
            song = Track("test-stems", Path(tmp))
            tracks[song.key] = song
            self.addCleanup(tracks.pop, song.key)
            client = app.test_client()
            for i, name in enumerate(("sw", "mega", "demucs")):
                song.directory(name).mkdir(exist_ok=True)
                path = song.part_path("guitar", name)
                sf.write(path, np.full((SR, 2), 0.1 + i / 10), SR)
                song.collect(name)
                with client.get(f"/audio/{song.key}/{name}/guitar", follow_redirects=True) as response:
                    self.assertEqual(response.data, path.read_bytes())
                event = dict(start=.2, end=.45, pitch=45 + i, confidence=.85)
                with patch("fretline.tracks.detect", return_value=[event]) as detect:
                    tab = song.make_tab("guitar", "both", standard, 0, lambda *args: None, 0, name)
                    self.assertEqual(detect.call_args.args[0], path)
                    self.assertEqual(tab["groups"][0]["notes"][0]["pitch"], 45 + i)
            self.assertEqual(client.get(f"/audio/{song.key}/mega/kick").status_code, 404)

    def test_timed_notes_preserve_strum_and_report_range(self):
        events = [dict(start=start, end=1., pitch=pitch, confidence=.9)
                  for start, pitch in [(0, 36), (.20, 45), (.227, 52)]]
        song = Track("test", Path("."))

        def generate(detector, tuning):
            return song.make_tab("left", "both", tuning, 0, lambda *args: None, .5, "mega", detector)

        with patch("fretline.tracks.detect", return_value=events) as detect:
            tab = generate("chords", standard)
            self.assertEqual(tab["below"], 1)
            self.assertEqual(tab["lowest"], 36)
            self.assertEqual(sorted(n["start"] for n in tab["groups"][0]["notes"]), [.20, .227])
            self.assertEqual(generate("chords", [36, 43, 48, 53, 57, 62])["below"], 0)
            generate("melody", standard)
            self.assertEqual(detect.call_count, 2)
