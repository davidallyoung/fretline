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
        (saved / "sw").mkdir()
        sf.write(saved / "sw/guitar.wav", np.zeros((SR, 2)), SR)
        (saved / "guitar.json").write_text("[]")
        sf.write(saved / "mega/electric-guitar.wav", np.zeros((SR, 2)), SR)
        sf.write(demo / "mega/keys.wav", np.zeros((SR, 2)), SR)
        worker = Mock()
        restored = prepare_tracks(cache, worker)
        self.assertEqual(list(restored["current"].status["versions"]), ["mega"])
        self.assertTrue((saved / "sw/guitar.wav").exists())
        self.assertFalse(restored["current"].events)
        self.assertTrue((saved / "guitar.wav").exists())
        worker.submit.assert_called_once_with(restored["demo"].run, "tab", "both", standard, 0, part="keys")

    def test_neck_changes_reuse_detection_and_reject_invalid_ranges(self):
        song = Track("test-neck", Path("."))
        tracks[song.key] = song
        self.addCleanup(tracks.pop, song.key)
        song.stems["electric-guitar"] = {}
        song.ready()
        client = app.test_client()

        def request(positions):
            return client.post("/run/test-neck", headers={"X-Fretline": "local"},
                               json=dict(mode="tab", model="mega", part="electric-guitar",
                                         positions=positions))

        for invalid in (None, [1], [[0, True]], [[0, 22]], [[1, 5], [0, 8]], [[-1, 0]]):
            with self.subTest(invalid=invalid):
                self.assertEqual(request(invalid).status_code, 400)
        events = [dict(start=i, end=i + .2, pitch=64, confidence=.9) for i in range(3)]
        with patch("fretline.tracks.detect", return_value=events) as detect, \
                patch("fretline.web.app.worker.submit", side_effect=lambda f, *args: f(*args)):
            self.assertEqual(request([]).status_code, 202)
            changes = [[1, 0], [2, None]]
            self.assertEqual(request(changes).status_code, 202)
            detect.assert_called_once()
        tab = client.get("/status/test-neck").json["tab"]
        self.assertEqual(tab["settings"][-1], changes)
        self.assertEqual([g["notes"][0]["fret"] for g in tab["groups"]], [9, 0, 9])

    def test_unplaced_notes_retain_filtered_pitches_and_individual_times(self):
        song = Track("test", Path("."))
        # E2 and F2 compete for the same string. The repeated E2 is a separate detection.
        song.events["guitar", "both", "chords"] = [
            dict(pitch=40, start=.1, end=.5, confidence=.95),
            dict(pitch=41, start=.11, end=.6, confidence=.8),
            dict(pitch=40, start=.12, end=.4, confidence=.7),
            dict(pitch=36, start=.8, end=1., confidence=.5),
            dict(pitch=64, start=.9, end=1., confidence=.4),
        ]

        def generate(capo):
            return song.make_tab("guitar", "both", standard, capo, lambda *args: None, .5)

        tab = generate(0)
        self.assertEqual(tab["unplaced"], [
            dict(pitch=41, start=.11, end=.6),
            dict(pitch=40, start=.12, end=.4),
            dict(pitch=36, start=.8, end=1.),
        ])
        raised = generate(2)
        self.assertFalse(raised["groups"])
        self.assertEqual([n["pitch"] for n in raised["unplaced"]], [40, 41, 40, 36])

    def test_removed_separator_is_unavailable(self):
        song = Track("old-model", Path("."))
        song.ready()
        tracks[song.key] = song
        self.addCleanup(tracks.pop, song.key)
        client = app.test_client()
        response = client.post(f"/run/{song.key}", json={"mode": "split", "model": "sw"},
                               headers={"X-Fretline": "local"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(client.get(f"/audio/{song.key}/sw/guitar").status_code, 404)
        self.assertTrue(song.status["ready"])

    def test_stem_specific_audio_and_notes(self):
        with tempfile.TemporaryDirectory() as tmp:
            song = Track("test-stems", Path(tmp))
            tracks[song.key] = song
            self.addCleanup(tracks.pop, song.key)
            client = app.test_client()
            song.directory.mkdir()
            for i, name in enumerate(("electric-guitar", "keys")):
                path = song.part_path(name)
                sf.write(path, np.full((SR, 2), 0.1 + i / 10), SR)
                song.collect()
                with client.get(f"/audio/{song.key}/mega/{name}", follow_redirects=True) as response:
                    self.assertEqual(response.data, path.read_bytes())
                event = dict(start=.2, end=.45, pitch=45 + i, confidence=.85)
                with patch("fretline.tracks.detect", return_value=[event]) as detect:
                    tab = song.make_tab(name, "both", standard, 0, lambda *args: None, 0)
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
            return song.make_tab("left", "both", tuning, 0, lambda *args: None, .5, detector)

        with patch("fretline.tracks.detect", return_value=events) as detect:
            tab = generate("chords", standard)
            self.assertEqual(tab["below"], 1)
            self.assertEqual(tab["lowest"], 36)
            self.assertEqual(sorted(n["start"] for n in tab["groups"][0]["notes"]), [.20, .227])
            self.assertEqual(generate("chords", [36, 43, 48, 53, 57, 62])["below"], 0)
            generate("melody", standard)
            self.assertEqual(detect.call_count, 2)
