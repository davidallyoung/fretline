from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
import soundfile as sf

from fretline.audio import SR
from fretline.benchmark.datasets import albumdb
from fretline.benchmark.multiguitar import metrics, report, runner


class GuitarScoringTests(unittest.TestCase):
    def test_assignment_handles_swapped_order_missing_duplicate_and_weak_outputs(self):
        scores = np.array([[.1, .96, .94], [.9, .12, .1], [.001, .002, .003]])
        self.assertEqual(metrics.assign_outputs(scores), {0: 1, 1: 0})
        self.assertEqual(metrics.assign_outputs(scores[:, :1]), {1: 0})
        self.assertEqual(metrics.assign_outputs(scores[:, :0]), {})

    def test_switch_does_not_reassign_the_output_or_hide_rest_notes(self):
        local = np.array([[[1], [0]], [[0], [1]], [[0], [1]]])
        power = np.array([[1, 1, 1], [1, 1, 1], [0, 1, 1]])
        result = metrics.diagnose(0, 0, np.array([[.6], [.4]]), local, power, 12,
                                  [{"start": 4}, {"start": 11}])
        self.assertEqual(result["switches"], 1)
        self.assertEqual(result["rest_attacks"], 1)
        self.assertEqual(result["overlap_windows"], 2)
        self.assertEqual(result["windows"][1]["sdr"], -100)
        self.assertEqual(result["windows"][2]["end"], 12)

    def test_silent_output_and_zero_variance_are_not_perfect(self):
        self.assertEqual(metrics.assign_outputs(np.zeros((2, 2))), {})
        local = np.array([[[.8], [.1]], [[0], [0]], [[0], [0]]])
        power = np.array([[1, 1, 1], [1, 1, 0], [1, 1, 0]])
        result = metrics.diagnose(0, 0, np.array([[.3], [.1]]), local, power, 15, [])
        self.assertEqual(result["audible_overlap_windows"], 1)
        self.assertEqual(result["overlap_median_db"], -100)

    def test_global_note_matching_preserves_boundaries_and_sparse_labels(self):
        reference = [dict(start=4.99, pitch=64, string=1, fret=0), dict(start=7, pitch=63)]
        observed = [dict(start=5.01, pitch=64, string=2, fret=5), dict(start=5.03, pitch=64)]
        sparse = metrics.compare_notes(reference, observed, 10, [])
        self.assertEqual((sparse["hits"], sparse["missed"]), (1, 1))
        self.assertEqual(sparse["windows"][0]["hits"], 1)
        self.assertIsNone(sparse["extra"])
        self.assertIsNone(sparse["f1"])
        self.assertEqual((sparse["matched_positions"], sparse["exact_positions"]), (1, 0))
        scored = metrics.compare_notes(reference, observed, 10, [[0, 6]])
        self.assertEqual(scored["extra"], 1)
        self.assertAlmostEqual(scored["f1"], 2/3)
        missing = metrics.compare_notes(reference, [], 10, [[0, 10]])
        self.assertEqual(missing["f1"], 0)


class GuitarRunTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        self.source = self.base / "stems_mixed" / "01 Example"
        self.source.mkdir(parents=True)
        self.entries = {}
        t = np.arange(SR) / SR
        for name, freq in (("guitar_electric_a", 220), ("guitar_electric_b", 330), ("bass", 80)):
            path = self.source / (name + ".wav")
            sf.write(path, np.repeat((.4 * np.sin(2*np.pi*t*freq))[:, None], 2, axis=1), SR)
            self.entries[path.name] = {"sha256": sha256(path.read_bytes()).hexdigest()}
        self.record = dict(directory=self.source.name, id="example", files=self.entries)
        self.manifest = albumdb.prepare(self.base, [self.record])
        self.song = json.loads(self.manifest.read_text())["songs"][0]

    def test_full_mix_uses_all_stems_and_preserves_separate_references(self):
        self.assertEqual([g["id"] for g in self.song["guitars"]], ["a", "b"])
        expected = sum(sf.read(p)[0] for p in self.source.glob("*.wav")) * self.song["gain"]
        np.testing.assert_allclose(sf.read(self.base / self.song["mix"])[0], expected, atol=2e-7)
        (self.source / "bass.wav").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            albumdb.prepare(self.base, [self.record])

    def test_misaligned_estimate_is_rejected(self):
        bad = self.base / "bad.wav"
        sf.write(bad, np.ones(SR-1), SR)
        with self.assertRaisesRegex(ValueError, "aligned"):
            runner.evaluate(self.song, self.base, {"external": [bad]}, .5)

    def test_holdout_uses_a_separate_index_without_dev_annotations(self):
        index = self.base / "albumdb.json"
        index.with_name("albumdb_holdout.json").write_text(json.dumps([self.record]))
        with patch.object(albumdb, "INDEX", index):
            manifest = albumdb.prepare_album(self.base, holdout=True)
        song, = json.loads(manifest.read_text())["songs"]
        self.assertEqual(song["split"], "holdout")
        self.assertFalse(any("labels" in g for g in song["guitars"]))

    def test_guidance_refuses_stale_mixes_and_reports_abstention(self):
        cache = self.base / "cache" / "example" / "mega"
        cache.mkdir(parents=True)
        stamp = cache / "mix.sha256"
        stamp.write_text("wrong")
        with self.assertRaisesRegex(ValueError, "different mix"):
            runner.run(self.manifest, self.base / "bad", cached=self.base / "cache", guided=True)
        stamp.write_text(runner.digest(self.base / self.song["mix"]))
        with patch.object(runner, "detect", return_value=[]):
            run = runner.run(self.manifest, self.base / "ok", cached=self.base / "cache", guided=True)
        song, = run["songs"]
        self.assertEqual(song["guidance"], [])
        self.assertEqual(song["routes"]["guided"]["summary"]["assigned"], 0)

    def test_unverified_labels_and_wrong_positions_are_rejected(self):
        labels = dict(verified=False, precision_ms=50, provenance="test",
                      notes=[dict(pitch=64, start=.2, string=2, fret=0)])
        self.song["guitars"][0]["labels"] = labels
        with self.assertRaisesRegex(ValueError, "verified"):
            runner.validate(self.song, 1)
        labels["verified"] = True
        with self.assertRaisesRegex(ValueError, "fingering"):
            runner.validate(self.song, 1)

    def test_missing_part_is_scored_and_replay_works_without_labels(self):
        paths = [self.base / g["audio"] for g in self.song["guitars"]]
        self.song["guitars"][1]["labels"] = dict(verified=True, precision_ms=50,
                                                 notes=[dict(start=.2, pitch=64)], provenance="test")
        with patch.object(runner, "detect", return_value=[
                dict(start=.2, end=.7, pitch=64, confidence=.9)]):
            result = runner.evaluate(self.song, self.base,
                                          {"external": paths[:1], "empty": []}, .5)
        a, b = result["routes"]["external"]["rows"]
        self.assertIsNone(a["verified"])
        self.assertEqual(a["agreement"]["f1"], 1)
        self.assertIsNone(b["output"])
        self.assertEqual(b["verified"]["missed"], 1)
        self.assertEqual(b["agreement"]["f1"], 0)
        self.assertTrue(all(not r["output"] for r in result["routes"]["empty"]["rows"]))
        report.write(dict(songs=[result], subset="dev", source="external", filter=.5), self.base)
        page = (self.base / "index.html").read_text(encoding="utf-8")
        for value in ("Unlabeled", "Missing", "data-tab=", "data-audio="):
            self.assertIn(value, page)
