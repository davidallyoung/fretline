"""Exercise external estimates on a song clock with a short final window."""

from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
import soundfile as sf

from fretline.audio import SR
from fretline.benchmark import cli
from fretline.benchmark.multiguitar import runner


class ExternalGuitarTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        self.external = self.base / "estimates" / "song"
        self.external.mkdir(parents=True)
        t = np.arange(SR * 6) / SR
        envelope = .25 * ((t >= .5) & (t < 1.4) | (t >= 5.2) & (t < 5.8))
        self.a = envelope * np.sin(2 * np.pi * 220 * t)
        self.b = envelope * np.sin(2 * np.pi * 330 * t)
        sf.write(self.base / "a.wav", self.a, SR)
        sf.write(self.base / "b.wav", self.b, SR)
        sf.write(self.base / "mix.wav", np.column_stack((self.a, self.b)), SR)
        labels = dict(verified=True, precision_ms=50, provenance="Synthesized A3 attacks",
                      notes=[dict(start=.5, pitch=57), dict(start=5.2, pitch=57)],
                      complete=[[0, 6]])
        self.song = dict(id="song", mix="mix.wav", provenance="Generated test tones",
                         split="holdout", guitars=[dict(id="a", audio="a.wav", labels=labels),
                                                   dict(id="b", audio="b.wav")])

    def test_external_cli_follows_permuted_estimates_through_the_final_second(self):
        sf.write(self.external / "first.wav", self.b, SR)
        sf.write(self.external / "second.wav", self.a, SR)
        sf.write(self.external / "silent.wav", np.zeros_like(self.a), SR)
        manifest = self.base / "manifest.json"
        manifest.write_text(json.dumps(dict(version=1, songs=[self.song])), encoding="utf-8")
        out = self.base / "run"
        command = ["multiguitar", str(manifest), str(out), "--external", str(self.external.parent),
                   "--subset", "holdout", "--filter", "0.5"]
        self.assertEqual(cli.main(command), 0)
        run = json.loads((out / "run.json").read_text(encoding="utf-8"))
        self.assertEqual(run["source"], "external")
        self.assertEqual(run["manifest_sha256"], sha256(manifest.read_bytes()).hexdigest())
        saved = json.loads((out / "song/results.json").read_text(encoding="utf-8"))
        self.assertEqual(run["songs"][0], saved)
        route = run["songs"][0]["routes"]["external"]
        a, b = route["rows"]
        self.assertEqual(Path(a["output"]["path"]).name, "second.wav")
        self.assertEqual(Path(b["output"]["path"]).name, "first.wav")
        self.assertEqual(Path(route["unused"][0]["path"]).name, "silent.wav")
        self.assertEqual(a["verified"]["windows"][-1]["hits"], 1)
        self.assertEqual(a["windows"][-1]["end"], 6)
        self.assertEqual(route["summary"]["verified_notes"], 2)
        self.assertIsNone(b["verified"])
        self.assertEqual(b["agreement"]["f1"], 1)
        self.assertIn("Unlabeled", (out / "index.html").read_text(encoding="utf-8"))

    def test_repeated_combined_estimate_cannot_fill_both_guitar_slots(self):
        sf.write(self.external / "combined.wav", self.a + self.b, SR)
        sf.write(self.external / "copy.wav", -.5 * (self.a + self.b), SR)
        with patch.object(runner, "detect", return_value=[]):
            result = runner.evaluate(self.song, self.base,
                                          {"external": sorted(self.external.glob("*.wav"))}, .5)
        route = result["routes"]["external"]
        self.assertEqual(route["summary"]["assigned"], 1)
        self.assertEqual(len(route["unused"]), 1)

    def test_swapped_last_window_is_flagged_without_changing_song_assignment(self):
        a, b = self.a.copy(), self.b.copy()
        a[5*SR:], b[5*SR:] = self.b[5*SR:], self.a[5*SR:]
        first, second = self.external / "first.wav", self.external / "second.wav"
        sf.write(first, a, SR)
        sf.write(second, b, SR)
        with patch.object(runner, "detect", return_value=[]):
            result = runner.evaluate(self.song, self.base, {"external": [first, second]}, .5)
        row = result["routes"]["external"]["rows"][0]
        self.assertEqual(Path(row["output"]["path"]), first.resolve())
        self.assertEqual(row["switches"], 1)
        last = row["windows"][-1]
        self.assertLess(last["sdr"], 0)
        self.assertEqual(Path(last["alternative"]["audio"]["path"]), second.resolve())

    def test_wrong_sample_rate_is_rejected_even_at_equal_frame_count(self):
        path = self.external / "resampled.wav"
        sf.write(path, self.a, 48000)
        with self.assertRaisesRegex(ValueError, "44.1"):
            runner.evaluate(self.song, self.base, {"external": [path]}, .5)

    def test_previous_run_is_preserved(self):
        manifest = self.base / "manifest.json"
        manifest.write_text(json.dumps(dict(version=1, songs=[self.song])), encoding="utf-8")
        out = self.base / "run"
        out.mkdir()
        result = out / "run.json"
        result.write_text("prior result")
        with self.assertRaises(FileExistsError):
            runner.run(manifest, out, external=self.external.parent, subset="holdout")
        self.assertEqual(result.read_text(), "prior result")
