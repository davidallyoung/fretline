import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np
import soundfile as sf

from fretline.audio import SR
from fretline.benchmark.scoring.auxiliary import analyze, mix_metrics, sources, timing
from fretline.benchmark.datasets.fixtures import generate


class MixTests(unittest.TestCase):
    def test_late_and_missing_clicks(self):
        metrics = timing("clicks", [0, .5, 1], [.035, .535, 1.1, 1.2])
        self.assertAlmostEqual(metrics["clicks_bias_ms"], 35)
        self.assertAlmostEqual(metrics["clicks_p95_ms"], 35)
        self.assertEqual(metrics["clicks_missing"], 1)
        self.assertEqual(metrics["clicks_extra"], 2)
        self.assertAlmostEqual(metrics["clicks_f1"], 4/7)

    def test_octave_tempos_wrong_meter_and_shifted_downbeat(self):
        case = dict(start=2, beats=[2, 2.5, 3, 3.5, 4], downbeats=[2, 4],
                    bpm=120, signature="4/4")
        for tempo, metric in [(60, "half_tempo"), (240, "double_tempo")]:
            observed = dict(beats=[0, .5, 1, 1.5, 2], bpm=tempo, signature="3/4", downbeat=2)
            result = mix_metrics(case, observed, None)
            self.assertEqual(result[metric], 1)
            self.assertEqual(result["bpm_error"], abs(tempo-120))
            self.assertEqual(result["meter_accuracy"], 0)
            self.assertEqual(result["beats_f1"], 1)
            self.assertEqual(result["downbeats_f1"], 0)
        absent = mix_metrics(case, None, None)
        self.assertEqual(absent["rhythm_abstained"], 1)
        self.assertEqual(absent["beats_missing"], 5)
        self.assertIsNone(absent["beats_p95_ms"])
        self.assertIsNone(absent["bpm_error"])

    def test_wrong_mode_relative_keys_and_abstentions(self):
        for reference, relative in [(0, 21), (21, 0), (16, 7)]:
            case = dict(key=reference)
            wrong = mix_metrics(case, None, dict(key=relative, tentative=False))
            self.assertEqual(wrong["key_accuracy"], 0)
            self.assertEqual(wrong["relative_key_error"], 1)
            self.assertEqual(wrong["confident_key_error"], 1)
            parallel = mix_metrics(case, None, dict(key=(reference+12) % 24, tentative=True))
            self.assertEqual(parallel["key_accuracy"], 0)
            self.assertEqual(parallel["relative_key_error"], 0)
            self.assertEqual(parallel["confident_key_error"], 0)
            self.assertEqual(mix_metrics(case, None, None)["key_accuracy"], 0)
        ambiguous = mix_metrics(dict(key=None), None, None)
        self.assertEqual(ambiguous["key_abstained"], 1)
        self.assertEqual(ambiguous["key_accuracy"], 1)
        self.assertEqual(mix_metrics({}, None, None), {})


class GeneratedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.folder = Path(tmp.name)
        cls.cases = json.loads(generate(cls.folder).read_text())["cases"]

    def test_recipe_reconstructs_aligned_mix(self):
        for case in self.cases:
            with self.subTest(case=case["id"]):
                mix, rate = sf.read(self.folder / case["mix"])
                self.assertEqual(rate, SR)
                self.assertEqual(len(mix), round(case["end"] * SR))
                rebuilt = np.zeros_like(mix)
                for name, settings in case["recipe"].items():
                    source, sr = sf.read(self.folder / case["isolated"][name])
                    self.assertEqual(sr, SR)
                    pan = settings["pan"]
                    rebuilt += source * settings["gain"] * np.clip([1-pan, 1+pan], 0, 1)
                np.testing.assert_allclose(rebuilt, mix, atol=3e-7)

    def test_production_mix_analysis(self):
        case = next(c for c in self.cases if c["id"] == "changes")
        result = analyze(case, self.folder / case["mix"])
        self.assertEqual(result["metrics"]["beats_matched"], len(case["beats"]))
        self.assertEqual(result["metrics"]["key_accuracy"], 1)
        json.dumps(result, allow_nan=False)

    def test_source_scale_independence_and_bleed(self):
        case = self.cases[0]
        direct, mix = self.folder / case["audio"], self.folder / case["mix"]
        drum = self.folder / case["isolated"]["drums"]
        scaled = self.folder / "quiet.wav"
        sf.write(scaled, .1 * sf.read(direct)[0], SR, subtype="FLOAT")
        output = sources(case, direct, mix,
                         {"guitar": mix, "electric-guitar": scaled, "drums": drum, "kick": drum})
        metrics = output["metrics"]
        self.assertEqual(metrics["missing_stems"], 0)
        self.assertEqual(metrics["spurious_stems"], 0)
        self.assertGreater(metrics["target_si_sdr_db"], 90)
        self.assertGreater(metrics["drums_si_sdr_db"], 80)
        self.assertLess(metrics["target_bleed_pct"], .001)
        self.assertLess(metrics["guitar_si_sdr_db"], metrics["target_si_sdr_db"])
        self.assertGreater(metrics["guitar_bleed_pct"], 1)
        missing = sources(case, direct, mix, {"guitar": direct, "drums": drum, "flute": drum})
        self.assertEqual(missing["metrics"]["target_missing"], 1)
        self.assertEqual(missing["missing"], ["electric-guitar"])
        self.assertEqual(missing["spurious"], ["flute"])
