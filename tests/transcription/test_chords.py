import json
import unittest

import numpy as np

from fretline.transcription.chords import FRAME_SECONDS, _events, transcribe


class TranscriptionTests(unittest.TestCase):
    def test_real_model_low_string_chord_and_window_edges(self):
        # A decaying plucked tone, followed by an A5 chord spanning an
        # inference window boundary, then a new attack of the same A2.
        sr = 44100
        audio = np.zeros(3 * sr, dtype=np.float32)
        t = np.arange(sr // 2) / sr
        for start, pitches in [(0, [37]), (1.4, [45, 52, 57]), (2.0, [45])]:
            offset = round(start * sr)
            for pitch in pitches:
                frequency = 440 * 2 ** ((pitch - 69) / 12)
                for harmonic in range(1, 7):
                    wave = np.sin(2 * np.pi * frequency * harmonic * t)
                    wave *= np.exp(-(harmonic + 3) * t) * 0.15 / harmonic
                    audio[offset:offset + len(t)] += wave

        for refine in (False, True):
            with self.subTest(refine=refine):
                progress = []
                notes = transcribe(audio, sr, progress.append, refine=refine)
                json.dumps(notes, allow_nan=False)
                self.assertEqual(progress[0], 0.0)
                self.assertEqual(progress[-1], 1.0)
                self.assertEqual(progress, sorted(progress))
                for pitch, start in [(37, 0), (45, 1.4), (52, 1.4), (57, 1.4), (45, 2.0)]:
                    matches = [n for n in notes if n["pitch"] == pitch and abs(n["start"] - start) < 0.05]
                    self.assertEqual(len(matches), 1, notes)
                    self.assertGreater(matches[0]["end"], start + 0.3)
                self.assertEqual(len([n for n in notes if n["pitch"] == 45]), 2)

    def test_repeated_attack_and_sustain_dropout(self):
        frames = np.zeros((40, 88), dtype=np.float32)
        onsets = np.zeros_like(frames)
        frames[:, 40 - 21] = 0.8
        frames[8:10, 40 - 21] = 0.0
        onsets[[2, 23], 40 - 21] = 0.9
        events = _events(frames, onsets, 0.46)
        self.assertEqual([n["pitch"] for n in events], [40, 40])
        self.assertAlmostEqual(events[0]["end"], 23 * FRAME_SECONDS)
        self.assertEqual(events[1]["start"], events[0]["end"])
        self.assertEqual(events[1]["end"], 0.46)

    def test_short_echo_vs_real_repicking(self):
        frames = np.zeros((32, 88), dtype=np.float32)
        onsets = np.zeros_like(frames)
        frames[:, 52 - 21] = np.linspace(0.55, 0.75, len(frames))
        onsets[[1, 12], 52 - 21] = 0.9
        self.assertEqual(len(_events(frames, onsets, 0.37)), 1)
        frames[9:12, 52 - 21] = 0.36
        self.assertEqual(len(_events(frames, onsets, 0.37)), 2)
        frames[:, 52 - 21] = 0.65
        onsets[23, 52 - 21] = 0.9
        self.assertEqual(len(_events(frames, onsets, 0.37)), 3)

    def test_silence(self):
        for count in [0, 44100]:
            progress = []
            self.assertEqual(transcribe(np.zeros(count), 44100, progress.append), [])
            self.assertEqual(progress[-1], 1.0)


if __name__ == "__main__":
    unittest.main()
