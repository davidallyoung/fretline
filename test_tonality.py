import unittest
from unittest.mock import patch
from pathlib import Path

import numpy as np

from app import Track, standard
from tonality import chroma, estimate


class TonalityTests(unittest.TestCase):
    def test_major_and_minor_transpositions(self):
        sr = 22050
        t = np.arange(sr // 2) / sr
        for minor in [False, True]:
            third = 3 if minor else 4
            sixth = 8 if minor else 9
            seventh = 10 if minor else 11
            for root in range(12):
                notes = [0, third, 7, 12, 5, sixth, 12, 7, seventh, 2, 7, third, 0, 0]
                audio = np.concatenate([
                    np.sin(2*np.pi*440*2**((48+root+n-69)/12)*t)
                    for n in notes
                ])
                result = estimate(chroma(audio, sr))
                self.assertEqual(result["key"], root + 12*minor)

    def test_ambiguous_inputs_do_not_force_a_key(self):
        self.assertIsNone(estimate(chroma(np.zeros(44100), 44100)))
        self.assertIsNone(estimate(chroma(np.sin(2*np.pi*440*np.arange(44100)/44100), 44100)))
        self.assertIsNone(estimate(np.ones((400, 12))/12))

    def test_timed_notes_preserve_strum_and_report_range(self):
        events = [dict(start=start, end=1., pitch=pitch, confidence=.9)
                  for start, pitch in [(0,36),(.20,45),(.227,52)]]
        song = Track("test", Path("."))
        def generate(detector, tuning):
            return song.make_tab("left","both",tuning,0,lambda *args: None,.5,"mega",detector)
        with patch("engine.detect", return_value=events) as detect:
            tab = generate("chords", standard)
            self.assertEqual(tab["below"], 1)
            self.assertEqual(tab["lowest"], 36)
            self.assertEqual(sorted(n["start"] for n in tab["groups"][0]["notes"]), [.20,.227])
            self.assertEqual(generate("chords", [36,43,48,53,57,62])["below"], 0)
            generate("melody", standard)
            self.assertEqual(detect.call_count, 2)
