import unittest
from unittest.mock import patch

import numpy as np

from fretline.tablature.fingering import assign
from fretline.transcription import chords, detection, guitar


class GuitarTests(unittest.TestCase):
    def test_overtone_vs_independently_tuned_octave(self):
        y = np.zeros((2, 24, 66), dtype="f")
        y[0, 0, [57 - 28, 69 - 28]] = .9
        frames = np.zeros((24, 88), dtype="f")
        t = np.arange(round(.27 * chords.RATE)) / chords.RATE

        def pitches(upper):
            samples = np.sin(2 * np.pi * 220 * t) + .3 * np.sin(2 * np.pi * upper * t)
            notes = guitar.events(y, frames, frames, .27, samples)
            return [n["pitch"] for n in notes]

        self.assertEqual(pitches(440), [57])
        self.assertEqual(pitches(442), [57, 69])

    def test_only_guitar_parts_use_the_guitar_model(self):
        signal = np.ones((4096, 2), dtype="f")
        with patch.object(detection.sf, "read", return_value=(signal, 44100)), \
                patch.object(guitar, "predict", return_value=np.zeros((2, 8, 66))) as predict:
            for part in ("keys", "bass"):
                detection.detect("clip.wav", "both", lambda _: None, part=part)
            predict.assert_not_called()
            for part in ("guitar", "electric-guitar", "acoustic-guitar", "left", "center", "right"):
                detection.detect("clip.wav", "both", lambda _: None, part=part)
            self.assertEqual(predict.call_count, 6)

    def test_repeated_strum_recovers_quiet_voice_only_with_a_transient(self):
        # Three strings sound together. A second strum has two clear attacks
        # plus a weak transient on the lowest string, which is still ringing.
        y = np.zeros((2, 40, 66), dtype="f")
        frames = np.zeros((40, 88), dtype="f")
        attacks = np.zeros_like(frames)
        pitches = [45, 52, 57]
        y[0, 2, np.array(pitches) - 28] = .9
        y[0, 14, [52 - 28, 57 - 28]] = .9
        y[1, :, np.array(pitches) - 28] = .8
        frames[:, 45 - 21] = .7
        samples = np.zeros(round(.46 * chords.RATE))
        self.assertEqual(len(guitar.events(y, frames, attacks, .46, samples)), 5)
        attacks[14, 45 - 21] = .53
        notes = guitar.events(y, frames, attacks, .46, samples)
        low = [n for n in notes if n["pitch"] == 45]
        self.assertEqual(len(low), 2)
        self.assertEqual(low[0]["end"], low[1]["start"])
        self.assertAlmostEqual(low[1]["start"], 14 * chords.FRAME_SECONDS)
        self.assertLess(low[1]["confidence"], .5)
        self.assertEqual(low[1]["end"], .46)
        self.assertEqual(assign(notes, [40, 45, 50, 55, 59, 64])["dropped"], 0)

    def test_strum_support_keeps_timing_and_does_not_promote_an_isolated_partial(self):
        y = np.zeros((2, 40, 66), dtype="f")
        frames = np.zeros((40, 88), dtype="f")
        y[0, [0, 20], 64 - 28] = .18
        y[0, 19, 52 - 28] = .95
        y[0, 21, 59 - 28] = .95
        attacks = np.zeros_like(frames)
        attacks[[0, 20], 64 - 21] = .6
        notes = guitar.events(y, frames, attacks, .46, np.zeros(round(.46 * chords.RATE)))
        self.assertEqual([n["pitch"] for n in notes], [52, 64, 59])
        self.assertEqual([n["start"] for n in notes], [i * chords.FRAME_SECONDS for i in (19, 20, 21)])
        self.assertAlmostEqual(notes[1]["confidence"], .18)

    def test_real_guitar_detector_spans_blocks_and_stops_at_the_clip_end(self):
        # Repick a note either side of the context overlap, then play a chord.
        rate = 44100
        boundary = guitar.BLOCK * chords.FRAME_SECONDS
        audio = np.zeros(round((boundary + .61) * rate), dtype="f")
        expected = [(boundary - .15, 50), (boundary + .03, 50),
                    (boundary + .30, 45), (boundary + .31, 52)]
        for start, pitch in expected:
            pos = round(start * rate)
            t = np.arange(round(.15 * rate)) / rate
            phase = 2 * np.pi * 440 * 2 ** ((pitch - 69) / 12) * t
            audio[pos:pos+len(t)] += sum(np.sin(h * phase) / h for h in range(1, 7)) * np.exp(-10*t)
        progress = []
        notes = chords.transcribe(audio / max(abs(audio)), rate, progress.append, refine=True)
        for start, pitch in expected:
            hits = [n for n in notes if n["pitch"] == pitch and abs(n["start"] - start) <= .05]
            self.assertEqual(len(hits), 1, notes)
        self.assertTrue(all(0 <= n["start"] < n["end"] <= len(audio) / rate for n in notes))
        self.assertEqual(progress, sorted(progress))
        self.assertEqual((progress[0], progress[-1]), (0, 1))

    def test_tiny_clip_and_silence(self):
        for count in (1, chords.HOP, chords.HOP + 1):
            signal = np.zeros(count, dtype="f")
            self.assertEqual(chords.transcribe(signal, chords.RATE, lambda _: None, refine=True), [])
            self.assertEqual(len(guitar.spectrum(signal)), (count + chords.HOP - 1) // chords.HOP)
