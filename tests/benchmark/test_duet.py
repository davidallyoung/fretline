import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import soundfile as sf

from fretline.audio import SR
from fretline.benchmark.multiguitar.duet import render, split


class GuitarDuetTests(unittest.TestCase):
    def test_two_guitars_on_the_left_keep_chord_and_timeline(self):
        t = np.arange(SR + 71) / SR
        chord = .1 * (np.sin(2*np.pi*220*t) + np.sin(2*np.pi*330*t))
        line = .2 * np.sin(2*np.pi*494*t)
        stereo = np.column_stack((chord + line, .15*chord + .55*line))
        with TemporaryDirectory() as tmp:
            paths = render(stereo, Path(tmp))
            a, b = [sf.read(path)[0] for path in paths]
            self.assertTrue(all(sf.info(path).samplerate == SR for path in paths))
        np.testing.assert_allclose(a + b, stereo.mean(axis=1), atol=1e-6)
        for estimate, target in ((a, .575*chord), (b, .775*line)):
            self.assertLess(np.linalg.norm(estimate - target), .05 * np.linalg.norm(target))

    def test_abstain_when_two_positions_do_not_overlap(self):
        tone = np.sin(2 * np.pi * 220 * np.arange(SR) / SR)
        moving = np.column_stack((tone, .25*tone))
        moving[SR//2:] = moving[SR//2:, ::-1].copy()
        self.assertIsNone(split(moving))

    def test_no_split_for_silence_or_a_shared_position(self):
        mono = np.sin(2 * np.pi * 220 * np.arange(SR) / SR)
        self.assertIsNone(split(np.zeros((SR, 2))))
        self.assertIsNone(split(mono))
        for gain in (0, .25, 1):
            self.assertIsNone(split(np.column_stack((mono, gain * mono))))
