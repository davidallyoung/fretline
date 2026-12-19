import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np
import soundfile as sf

from fretline.audio import SR
from fretline.tracks import Track, prepare_tracks, standard
from fretline.web.app import app, tracks


class TrackTests(unittest.TestCase):
    def test_restore_only_supported_stems_and_reuse_cached_demo(self):
        cache = Path(self.enterContext(tempfile.TemporaryDirectory()))
        saved, demo = cache / "current", cache / "demo"
        for folder in (saved, demo):
            (folder / "mega").mkdir(parents=True)
            sf.write(folder / "mix.wav", np.zeros((SR, 2)), SR)
            sf.write(folder / "guitar.wav", np.zeros((SR, 2)), SR)
        (saved / "guitar.json").write_text("[]")
        sf.write(saved / "mega/electric-guitar.wav", np.zeros((SR, 2)), SR)
        sf.write(demo / "mega/keys.wav", np.zeros((SR, 2)), SR)
        worker = Mock()
        restored = prepare_tracks(cache, worker)
        self.assertEqual(list(restored["current"].versions), ["mega"])
        self.assertFalse(restored["current"].events)
        self.assertTrue((saved / "guitar.wav").exists())
        worker.submit.assert_called_once_with(restored["demo"].run, "tab", "both", standard, 0, part="keys")

    def test_unplaced_notes_retain_filtered_pitches_and_individual_times(self):
        song = Track("test", Path("."))
        # E2 and F2 compete for the same string. The repeated E2 is a separate detection.
        song.events["sw", "guitar", "both", "chords"] = [
            dict(pitch=40, start=.1, end=.5, confidence=.95),
            dict(pitch=41, start=.11, end=.6, confidence=.8),
            dict(pitch=40, start=.12, end=.4, confidence=.7),
            dict(pitch=36, start=.8, end=1., confidence=.5),
            dict(pitch=64, start=.9, end=1., confidence=.4),
        ]

        def generate(capo):
            return song.make_tab("guitar", "both", standard, capo, lambda *args: None, .5, "sw")

        tab = generate(0)
        self.assertEqual(tab["unplaced"], [
            dict(pitch=41, start=.11, end=.6),
            dict(pitch=40, start=.12, end=.4),
            dict(pitch=36, start=.8, end=1.),
        ])
        raised = generate(2)
        self.assertFalse(raised["groups"])
        self.assertEqual([n["pitch"] for n in raised["unplaced"]], [40, 41, 40, 36])

    def test_model_specific_audio_and_notes(self):
        with tempfile.TemporaryDirectory() as tmp:
            song = Track("test-stems", Path(tmp))
            tracks[song.key] = song
            self.addCleanup(tracks.pop, song.key)
            client = app.test_client()
            for i, name in enumerate(("sw", "mega")):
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
            self.assertEqual(client.get(f"/audio/{song.key}/guitar").status_code, 404)
            self.assertEqual(client.get(f"/audio/{song.key}/unknown/mix").status_code, 404)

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
