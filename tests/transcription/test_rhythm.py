import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import soundfile as sf

from fretline.audio import SR
from fretline.audio.demo import synthesize
from fretline.transcription.rhythm import analyze


class RhythmTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.mix = Path(folder.name) / "mix.wav"

    def clicks(self, times, meter=None):
        samples = np.zeros(round((times[-1] + .25) * SR))
        t = np.arange(SR // 20) / SR
        tone = np.sin(2*np.pi*880*t) * np.exp(-80*t)
        for index, start in enumerate(times):
            i = round(start * SR)
            samples[i:i+len(tone)] = tone * (.9 if meter and index % meter == 1 else .28)
        sf.write(self.mix, samples, SR)
        return analyze(self.mix)

    def test_demo_tracks_quarters_not_eighth_note_riff(self):
        synthesize(self.mix)
        result = analyze(self.mix)
        self.assertEqual((result["bpm"], result["signature"], result["downbeat"]), (120, "4/4", 0))
        np.testing.assert_allclose(result["beats"], np.arange(32) * .5, atol=.02)

    def test_leading_silence_and_pickup_before_first_downbeat(self):
        for bpm, meter in [(96, 3), (150, 4), (110, 5), (120, 7)]:
            with self.subTest(bpm=bpm, meter=meter):
                times = .37 + np.arange(24)*60/bpm
                result = self.clicks(times, meter)
                self.assertAlmostEqual(result["bpm"], bpm, delta=.2)
                self.assertEqual(result["signature"], f"{meter}/4")
                self.assertEqual(result["downbeat"], 1)
                np.testing.assert_allclose(result["beats"], times, atol=.02)

    def test_follow_tempo_drift_without_inventing_accents(self):
        times = np.cumsum(np.linspace(.49, .53, 24))
        result = self.clicks(times)
        self.assertIsNone(result["signature"])
        np.testing.assert_allclose(result["beats"], times, atol=.02)

    def test_steady_song_does_not_chase_late_attacks(self):
        pulse = .09 + np.arange(240) * 60 / 144
        attacks = pulse.copy()
        attacks[11::21] -= .035
        attacks[-10:] += .05
        result = self.clicks(attacks, 4)
        self.assertEqual(result["bpm"], 144)
        np.testing.assert_allclose(result["beats"], pulse, atol=.015)
        np.testing.assert_allclose(np.diff(result["beats"]), 60/144)

    def test_no_pulse(self):
        t = np.arange(SR * 8) / SR
        tone = np.sin(2*np.pi*440*t) * np.minimum(5*t, 1)
        for samples in (np.zeros_like(t), tone, tone[:SR], np.random.default_rng(1).normal(0, .1, len(t))):
            sf.write(self.mix, samples, SR)
            self.assertIsNone(analyze(self.mix))
