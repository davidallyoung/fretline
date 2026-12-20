from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
import soundfile as sf

from fretline.audio import SR
from fretline.separation.parts import studio
from fretline.tracks import Track, standard


class StudioGuitarTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.t = np.arange(18 * SR) / SR

    def save(self, name, samples):
        sf.write(self.folder / (name + ".wav"), samples, SR, subtype="FLOAT")

    def test_distinct_versions_share_a_name_and_pick_their_own_passage(self):
        lead = np.sin(2*np.pi*440*self.t)
        rhythm = np.sin(2*np.pi*140*self.t)
        self.save("electric-guitar", np.column_stack([lead, rhythm]))
        self.save("guitar-left-high", lead * (self.t > 12))
        self.save("guided-left-high", lead * (self.t < 6))
        self.save("guitar-right-low", rhythm)
        self.save("guided-right-low", rhythm)
        self.save("guitar-left-low", rhythm * 0)
        self.save("guitar-left-high-1", rhythm[:-1])
        self.save("guitar-unknown", rhythm)
        estimates = studio.catalog(self.folder)
        self.assertEqual(set(estimates), {"guitar-left-high", "guided-left-high", "guitar-right-low"})
        left, other = estimates["guitar-left-high"], estimates["guided-left-high"]
        self.assertEqual(left["label"], "Lead guitar · Left")
        self.assertEqual(left["label"], other["label"])
        self.assertEqual(other["primary"], "guitar-left-high")
        self.assertEqual(estimates["guitar-right-low"]["label"], "Rhythm guitar · Right")
        self.assertGreater(left["cue"], 11)
        self.assertLess(other["cue"], 6)

    def test_new_split_survives_restore_and_transcribes_each_render_as_electric(self):
        def separate(mix, work, update):
            t = self.t[:, None]
            soft = .04 * np.sin(2*np.pi*t * [220, 330])
            loud = .15 * np.sin(2*np.pi*t * [880, 1100])
            signal = np.where((t >= 6) & (t < 12), loud, soft)
            sf.write(work / "electric-guitar.wav", signal, SR, subtype="FLOAT")
            for i, name in enumerate(("left", "right")):
                sf.write(work / (name + ".wav"), signal[:, i] * .8, SR, subtype="FLOAT")

        track = Track("session", self.folder)
        with patch("fretline.tracks.separate", separate):
            track.split(lambda *_: None)
        restored = Track("current", self.folder)
        restored.collect()
        self.assertEqual(restored.stems, track.stems)
        for stem in restored.stems.values():
            self.assertEqual(stem["codexSessions"], 2)
        self.assertEqual(sum(k == v.get("primary") for k, v in track.stems.items()), 4)
        with patch("fretline.tracks.detect", return_value=[]) as detect:
            for part in ("guitar-left-high", "guided-left-high", "guitar-left-high"):
                self.assertIn(part, track.stems)
                tab = track.make_tab(part, "both", standard, 0, lambda *_: None, .5)
                self.assertEqual(tab["settings"][3], part)
            self.assertEqual(detect.call_count, 2)
            for call in detect.call_args_list:
                self.assertEqual(call.kwargs["part"], "electric-guitar")
