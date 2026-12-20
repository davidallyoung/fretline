from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np
import soundfile as sf

from fretline.audio import SR
from fretline.benchmark.multiguitar import guidance, harmonic, runner
from fretline.separation.parts import phrases, templates


class ExampleTests(unittest.TestCase):
    def test_partition_preserves_the_clock_and_ignores_simple_volume_changes(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        t = np.arange(32 * SR + 1) / SR
        tone = np.sin(2 * np.pi * 220 * t).astype("float32")
        self.assertIsNone(phrases.transition(tone, tone * np.where(t < 16, .4, 1)))
        paths = []
        for side, frequency in (("left", 880), ("right", 1320)):
            x = np.where(t < 16, tone, np.sin(2 * np.pi * frequency * t))
            paths.append(root / f"{side}-high.wav")
            sf.write(paths[-1], x, SR, subtype="FLOAT")
        variants = phrases.split(paths, root / "phrases", {p: dict(prior=p) for p in paths})
        outputs = variants["phrases"]
        self.assertEqual(len(outputs), 4)
        for a, b in zip(outputs, variants["partition"], strict=True):
            np.testing.assert_array_equal(sf.read(a)[0], sf.read(b)[0])
        for path in paths:
            a, b = [sf.read(p)[0] for p in outputs if p.stem.startswith(path.stem)]
            np.testing.assert_allclose(a+b, sf.read(path)[0], atol=1e-6)
            self.assertLess(min(abs(a[SR:2*SR]).max(), abs(b[SR:2*SR]).max()), .01)

    def test_prominent_sustained_phrase_beats_loud_overlapping_burst(self):
        t = np.arange(16 * SR) / SR
        tone = np.sin(2 * np.pi * 220 * t)
        lead = np.where(t < 2, 2 * tone, np.where(t >= 6, tone, 0))
        rhythm = np.where(t < 6, tone, 0)
        query = templates.choose({"lead": lead, "rhythm": rhythm, "empty": tone * 0})
        self.assertNotIn("empty", query)
        self.assertGreaterEqual(query["lead"]["start"], 6)
        self.assertLessEqual(query["rhythm"]["end"], 6)
        self.assertAlmostEqual(query["lead"]["end"] - query["lead"]["start"], 1.5)

    def test_swapping_examples_changes_the_mix_without_moving_the_clock(self):
        t = np.arange(3 * SR + 71) / SR
        mono = (.25 * np.sin(2*np.pi*330*t) + .12 * np.sin(2*np.pi*660*t)
                + .04 * np.sin(2*np.pi*196*t))
        queries = []
        a, b = harmonic.split(mono, SR, queries=queries)
        swapped, _ = harmonic.split(mono, SR, queries=[], swap=True)
        self.assertEqual({q["source"] for q in queries}, {"foreground", "background"})
        self.assertTrue(all(0 <= q["start"] < q["end"] <= len(t)/SR for q in queries))
        self.assertGreater(np.max(abs(a - swapped)), .001)
        np.testing.assert_allclose(a + b, mono, atol=1e-6)
        silent = np.zeros_like(t)
        queries.clear()
        a, b = harmonic.split(silent, SR, queries=queries)
        self.assertFalse(queries)
        self.assertFalse(np.any(a) or np.any(b))

    def test_other_audio_keeps_the_initial_assignment_and_excludes_the_guard(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        t = np.arange(6 * SR) / SR
        target = np.sin(2 * np.pi * 220 * t)
        other = np.sin(2 * np.pi * 330 * t)
        # Only the excluded second, spanning the read boundary, matches the target.
        predicted = np.where((t >= 4.5) & (t < 5.5), target, other)
        prior, guided, control, neutral = [root / (k + ".wav") for k in ("a", "b", "c", "d")]
        for path, signal in zip((prior, guided, control, neutral), (target, predicted, other, target)):
            sf.write(path, signal, SR, subtype="FLOAT")
        ref = dict(path=str(prior.resolve()))
        route = dict(rows=[dict(output=ref)], unused=[])
        result = dict(mix=ref, direct=[dict(audio=ref)], routes=dict(continuity=route))
        guides = {guided: dict(prior=prior, source=prior, control=control, neutral=neutral,
                               examples=[dict(start=4.75, end=5.25)])}
        guidance.audit(result, guides, "continuity", runner.digest)
        item, = result["guidance"]
        self.assertEqual(item["reference"], 0)
        self.assertAlmostEqual(item["outside_seconds"], 5)
        self.assertGreater(item["examples"][0]["sdr"], 50)
        self.assertLess(item["outside_db"]["guided"], -50)
        self.assertGreater(item["outside_db"]["neutral"], 50)
        self.assertEqual(guidance.outside([prior, guided], [(0, len(t))]), (0, [None]))
