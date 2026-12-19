import unittest

import numpy as np

from fretline.transcription import riff


RATE = 44_100


def tone(pitch, partials=(1,), decay=1):
    t = np.arange(RATE // 4) / RATE
    phase = t * 2 * np.pi * 440 * 2 ** ((pitch - 69) / 12)
    return np.exp(-decay * t) * sum(np.sin(h * phase) for h in partials) / len(partials)


class RiffTests(unittest.TestCase):
    def test_missing_fundamentals_across_batches(self):
        # Keep the first attack well after t=0, and include a down-tuned note.
        pitches = [36, 43, 45, 48, 50, 45, 43, 40, 62, 64, 67, 69] * 2
        quiet = .003 * tone(76)
        audio = np.concatenate([quiet, *(tone(n, (2, 3, 4, 5)) for n in pitches), quiet])
        progress = []
        events = riff.detect(audio, RATE, progress.append)
        self.assertEqual([e["pitch"] for e in events], pitches)
        for i, event in enumerate(events, start=1):
            self.assertAlmostEqual(event["start"], i / 4, delta=.03)
            self.assertTrue(.5 <= event["confidence"] <= 1)
            self.assertGreater(event["end"], event["start"])
        self.assertEqual(progress, sorted(progress))
        self.assertEqual((progress[0], progress[-1]), (0, 1))

    def test_repicks_and_rest(self):
        note = tone(47, decay=9)
        audio = np.concatenate([note, note, note, np.zeros_like(note), note])
        events = riff.detect(audio, RATE, lambda _: None)
        self.assertEqual([e["pitch"] for e in events], [47] * 4)
        np.testing.assert_allclose([e["start"] for e in events], [0, .25, .5, 1], atol=.03)
        self.assertLess(events[2]["end"], .8)
        self.assertLessEqual(events[-1]["end"], len(audio) / RATE)

    def test_silence(self):
        for samples in ([], np.zeros(RATE)):
            self.assertEqual(riff.detect(samples, RATE, lambda _: None), [])
