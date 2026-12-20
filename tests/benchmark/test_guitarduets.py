"""Verify separation without stereo cues and keep the development split explicit."""
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
import soundfile as sf

from fretline.audio import SR
from fretline.benchmark.datasets import guitarduets
from fretline.benchmark.multiguitar import harmonic, report, runner


class GuitarDuetsTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))

    def test_prepare_separates_the_two_groups_and_rejects_corrupt_audio(self):
        files = json.loads(guitarduets.INDEX.read_text())
        for name, entry in files.items():
            path = self.root / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(name.encode())
            entry["sha256"] = sha256(path.read_bytes()).hexdigest()
        index = self.root / "index.json"
        index.write_text(json.dumps(files))
        with patch.object(guitarduets, "INDEX", index):
            manifest = guitarduets.prepare(self.root)
            songs = json.loads(manifest.read_text())["songs"]
            self.assertEqual([s["split"] for s in songs], ["dev"] * 4 + ["holdout"] * 4)
            self.assertEqual(len({s["mix"] for s in songs}), 8)
            self.assertEqual(len({g["audio"] for s in songs for g in s["guitars"]}), 16)
            (self.root / songs[-1]["mix"]).write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                guitarduets.prepare(self.root)

    def test_harmonic_split_reconstructs_odd_length_duet_and_follows_relative_strength(self):
        t = np.arange(2 * SR + 71) / SR
        foreground = .25 * np.sin(2*np.pi*330*t) + .12 * np.sin(2*np.pi*660*t)
        background = .025 * np.sin(2*np.pi*196*t)
        mono = foreground + background
        a, b = harmonic.split(mono, SR)
        np.testing.assert_allclose(a + b, mono, atol=1e-6)
        self.assertGreater(abs(a @ foreground / (foreground @ foreground)),
                           abs(a @ background / (background @ background)))
        self.assertTrue(np.all(np.isfinite(b)))

    def test_original_mix_is_the_baseline_for_both_sources(self):
        t = np.arange(SR) / SR
        a = .2 * np.sin(2*np.pi*220*t)
        b = .1 * np.sin(2*np.pi*440*t)
        for name, data in (("a", a), ("b", b), ("mix", a+b)):
            sf.write(self.root / f"{name}.wav", np.column_stack([data, data]), SR, subtype="FLOAT")
        song = dict(id="test", split="dev", provenance="test", mix="mix.wav",
                    guitars=[dict(id=k, audio=f"{k}.wav") for k in ("a", "b")])
        manifest = self.root / "manifest.json"
        manifest.write_text(json.dumps(dict(version=1, songs=[song])))
        with patch.object(runner, "detect", return_value=[]):
            run = runner.run(manifest, self.root / "run", mono_duet=True, guided=True)
        routes = run["songs"][0]["routes"]
        report.write(run, self.root / "run")
        html = (self.root / "run/index.html").read_text(encoding="utf-8")
        self.assertIn("Original mix SI-SDR", html)
        self.assertIn("Other guitar", html)
        self.assertIn("Automatically selected examples", html)
        self.assertIn("Swapped", html)
        self.assertEqual(len(run["songs"][0]["guidance"]), 2)
        self.assertIn("guided", routes)
        self.assertEqual(routes["mixture"]["summary"]["assigned"], 1)
        self.assertEqual(routes["harmonic"]["summary"]["verified_notes"], 0)
        for route in routes.values():
            for row, expected in zip(route["rows"], (6.02, -6.02)):
                self.assertAlmostEqual(row["mix_sdr"], expected, places=2)
                if row["output"]:
                    self.assertAlmostEqual(row["improvement_db"], row["sdr"] - row["mix_sdr"])
                else:
                    self.assertIsNone(row["improvement_db"])

    def test_reject_actual_stereo_mix(self):
        mix = self.root / "mix.wav"
        sf.write(mix, np.column_stack([np.zeros(SR), np.ones(SR)]), SR)
        with self.assertRaisesRegex(ValueError, "identical"):
            harmonic.outputs(mix, self.root)
