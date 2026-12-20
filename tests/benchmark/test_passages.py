"""Exercise capture through reporting, including failed and mismatched cases."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
import soundfile as sf

from fretline.audio import SR
from fretline.benchmark.passages import compare, report, runner
from fretline.benchmark.scoring import auxiliary


class Benchmark(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.case = dict(
            id="private-case", song="private-song", performance="take", split="dev", quick=True,
            audio="personal.wav", stem="electric-guitar", target="one", start=1, end=2,
            tuning=[40, 45, 50, 55, 59, 64], capo=0, channel="both", filter=0,
            detectors=["chords"], precision_ms=10, complete=[[1, 2]],
            notes=[dict(start=1.25, pitch=64), dict(start=1.375, pitch=64)],
            provenance="private-person", description="private-description",
        )
        sf.write(self.root / self.case["audio"], np.sin(np.arange(SR * 2) * .05), SR)
        self.manifest = self.root / "manifest.json"
        self.inputs = dict(version=1, cases=[self.case])

    def capture(self, name, events, threshold=None):
        self.manifest.write_text(json.dumps(self.inputs))
        with patch("fretline.tracks.detect", side_effect=lambda *_, part: deepcopy(events)):
            return runner.run(self.manifest, self.root / name, "quick", True, threshold)

    def test_real_decode_threshold_and_replay_report(self):
        events = [dict(start=t, end=t+.1, pitch=64, confidence=c)
                  for t, c in [(.25, .95), (.375, .54)]]
        base = self.capture("a", events)
        self.capture("b", events, .6)
        self.capture("repeat", events)
        with self.assertRaises(FileExistsError):
            self.capture("a", [])
        result = report.write([self.root / name for name in ("a", "b", "repeat")], self.root / "out")
        row = base["cases"][0]["rows"]["direct/chords"]
        self.assertEqual(row["raw"][0]["start"], 1.25)
        self.assertEqual(row["tab"]["groups"][0]["time"], 1.25)
        worst = result["largest_regressions"]["notes_50ms_f1"]
        self.assertEqual(worst["before"], 1)
        self.assertAlmostEqual(worst["after"], 2/3)
        case = next(c for c in result["passages"] if c["route"] == "direct/chords")
        miss = case["errors"][0]
        self.assertEqual((miss["time"], miss["stage"], miss["change"]), (1.375, "filtering", "new"))
        self.assertTrue(miss["repeat"])
        html = (self.root / "out/index.html").read_text(encoding="utf-8")
        self.assertIn("1.375s", html)
        self.assertIn("Same app and recordings. Only the note filter changed.", html)
        self.assertIn("Strong only (0.6) tab", html)
        self.assertIn("All detections tab", html)
        self.assertNotIn("Candidate", html)
        single = (self.root / "out/run-2.html").read_text(encoding="utf-8")
        self.assertIn("1 of 2 labeled notes found", single)
        self.assertIn("Generated tab", single)
        self.assertNotIn("Candidate", single)
        self.assertNotIn("Baseline", single)
        self.assertIn("../b/0/electric-guitar.wav", html)
        export = (self.root / "out/aggregate.json").read_text()
        for value in ("private", "personal", "1.375", str(self.root)):
            self.assertNotIn(value, export)

    def test_missing_stem_is_failed_even_without_tab(self):
        self.case["mix"] = self.case["audio"]
        with patch("fretline.benchmark.passages.runner.mega.separate", return_value=[]):
            base = self.capture("a", [])
        rows = base["cases"][0]["rows"]
        self.assertEqual(rows["sources"]["status"], "failed")
        self.assertEqual(rows["separated/chords"]["reason"], "missing_target")
        result = compare.compare(base, base, [])
        self.assertEqual(result["issues"]["candidate/sources/failed/missing_target"], 1)
        self.assertNotIn("separated/chords", result["overall"])

    def test_report_flags_injected_errors_individually(self):
        def event(t, pitch=64):
            return dict(start=t, end=t+.08, pitch=pitch, confidence=.95)

        self.case["notes"] += [event(1.5), event(1.75)]
        base = self.capture("clean", [event(.25), event(.375), event(.5), event(.75)])
        # Merge the second pick, shift the third by 35 ms and move the last up an octave.
        candidate = self.capture("broken", [event(.25), event(.535), event(.75, 76)])
        for run, key, delay, bleed in [(base, 0, 0, 0), (candidate, 21, .035, 25)]:
            rows = run["cases"][0]["rows"]
            rows["mix"]["metrics"] = auxiliary.mix_metrics(dict(key=0), None, dict(key=key, tentative=False))
            rows["sources"] = dict(status="ok", metrics=dict(target_bleed_pct=bleed))
            run["clicks"] = dict(status="ok", metrics=auxiliary.timing("clicks", [1], [1+delay]))
        result = compare.compare(base, candidate, [base])
        flags = result["largest_regressions"]
        for metric in ("notes_50ms_missing", "notes_50ms_extra", "attacks_50ms_missing",
                       "notes_50ms_p95_ms", "key_accuracy", "relative_key_error",
                       "target_bleed_pct", "clicks_bias_ms"):
            self.assertIn(metric, flags)
        row = next(r for r in result["passages"] if r["route"] == "direct/chords")
        missed = [e for e in row["errors"] if e["view"] == "notes" and e["kind"] == "missing"]
        self.assertEqual(missed[0]["time"], 1.375)
        self.assertTrue(missed[0]["repeat"])
        self.assertEqual(missed[1]["observed"]["pitch"], 76)
        self.assertTrue(any(e["kind"] == "shifted" and e["time"] == 1.5 for e in row["errors"]))

    def test_missing_data_and_changed_coverage(self):
        base = self.capture("a", [])
        self.case["audio"] = "missing.wav"
        missing = self.capture("missing", [])
        self.assertEqual(missing["cases"][0]["rows"]["direct/chords"]["status"], "skipped")
        self.assertFalse(compare.compare(base, missing, [])["overall"])
        for key in ("identity", "hashes", "id"):
            changed = deepcopy(base)
            changed["cases"][0][key] = "different"
            result = compare.compare(base, changed, [])
            self.assertFalse(result["overall"])
            self.assertTrue(result["coverage"])

    def test_note_summary_explains_partial_and_rhythm_only_recordings(self):
        self.inputs["cases"].append(dict(self.case, id="partial", complete=[], stem="acoustic-guitar"))
        self.case["technique"] = "solo"
        rhythm = dict(self.case, id="rhythm", attacks=[dict(start=1.25)])
        del rhythm["notes"]
        self.inputs["cases"].append(rhythm)
        run = self.capture("mixed", [dict(start=.25, end=.35, confidence=.9, pitch=64)])
        page = report.single(run, self.root / "mixed", self.root)
        self.assertIn("1 with fully labeled intervals", page)
        self.assertIn("1 with partial pitch labels", page)
        self.assertIn("1 with rhythm labels only", page)
        self.assertIn("Note scores by instrument", page)
        self.assertIn("Solos · 1 passage", page)
        self.assertIn("1 of 2</td><td>1</td><td>0</td><td>100.0%</td><td>50.0%", page)
        self.assertIn("2 of 3</td>", page)

    def test_no_verdict_without_valid_variation(self):
        self.assertIsNone(compare.delta("notes_50ms_f1", 1, .9, [])["verdict"])
        self.assertEqual(compare.delta("notes_50ms_f1", 1, .9, [.89])["verdict"], "within range")
        self.assertEqual(compare.delta("clicks_bias_ms", -12, 2, [10])["verdict"], "improved")
        base = self.capture("a", [])
        repeat = deepcopy(base)
        self.assertEqual(report.comparison_context(base, repeat)[0], "Repeatability check")
        repeat["environment"]["revision"] = "different"
        self.assertEqual(report.comparison_context(base, repeat)[0], "Run comparison")
        repeat["environment"]["pipeline"] = "changed"
        self.assertEqual(report.comparison_context(base, repeat)[2], ("Baseline", "Candidate"))
        with self.assertRaises(ValueError):
            compare.compare(base, base, [repeat])
        repeat["environment"]["scoring"] = "changed"
        with self.assertRaises(ValueError):
            compare.compare(base, repeat, [])

    def test_split_integrity_before_selection(self):
        for field in ("performance", "song"):
            other = dict(self.case, id="another", song="else", performance="else", split="holdout")
            other[field] = self.case[field]
            with self.assertRaisesRegex(ValueError, "crosses"):
                runner.select(dict(version=1, cases=[self.case, other]), "quick")
        self.case.update(split="holdout")
        with self.assertRaisesRegex(ValueError, "No cases"):
            runner.select(self.inputs, "quick")
        self.assertEqual(runner.select(self.inputs, "all"), [self.case])
        self.case["notes"][0]["start"] = .25
        with self.assertRaisesRegex(ValueError, "absolute"):
            runner.select(self.inputs, "all")
