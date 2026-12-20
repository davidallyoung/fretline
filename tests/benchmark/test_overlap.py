import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np
import soundfile as sf

from fretline.audio import SR
from fretline.benchmark.multiguitar import overlap


def note(start, pitch):
    return dict(start=start, pitch=pitch)


class OverlapTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.time = np.arange(round(.95 * SR)) / SR

    def write(self, name, value):
        path = self.root / f"{name}.json"
        path.write_text(json.dumps(value), encoding="utf-8")
        return path

    def audio(self, name, levels, frequency):
        path = self.root / f"{name}.wav"
        x = np.sin(2 * np.pi * frequency * self.time) * levels
        sf.write(path, np.column_stack((x, x/2)), SR, subtype="FLOAT")
        return dict(path=str(path))

    def run_data(self):
        a = self.audio("a", .5, 220)
        b = self.audio("b", (self.time >= .2) & (self.time < .8), 330)
        c = self.audio("c", self.time >= .4, 440)
        guitars = [dict(id="a", labels=dict(verified=True, notes=[note(.21, 60)])),
                   dict(id="b"), dict(id="c")]
        direct = [dict(audio=a, notes=[note(.21, 60), note(.47, 61)]),
                  dict(audio=b, notes=[note(.25, 65)]),
                  dict(audio=c, notes=[note(.6, 71), note(.82, 72)])]
        rows = [dict(output=a, notes=[note(.18, 60), note(.25, 60), note(.29, 65),
                                      note(.45, 61), note(.53, 61), note(.61, 71)]),
                dict(output=b, notes=[note(.28, 65), note(.83, 72)]),
                dict(output=None, notes=[])]
        song = dict(song=dict(id="piece", split="validation", guitars=guitars), duration=.95,
                    direct=direct, routes=dict(fixed=dict(rows=rows)))
        return dict(songs=[song])

    def test_fixed_route_keeps_unassigned_misses_and_rest_predictions(self):
        data = self.run_data()
        path = self.write("run", data)
        direct = data["songs"][0]["direct"]
        clean = self.write("clean", {"piece-a": direct[0]["notes"], "piece-b": direct[1]["notes"]})
        empty = self.write("empty", {"piece-a": [], "piece-b": [], "piece-c": []})
        out = self.root / "reports" / "result.json"
        overlap.main(["--route", "fixed", "--out", str(out), str(path), "--candidate", str(clean), str(empty)])
        report = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(report["clock"], dict(duration=.95, overlap=.75, solo=.2, two=.35, three_plus=.4))
        self.assertEqual(report["overlap_si_sdr_parts"], 2)
        self.assertGreater(report["overlap_si_sdr_median_db"], 90)
        baseline = report["methods"]["baseline"]
        self.assertEqual(baseline["all_tracks_overlap"]["f1"], 6/13)
        self.assertEqual(baseline["overlap"]["f1"], 6/12)
        self.assertEqual(baseline["all_tracks_two"]["other_only"], 2)
        self.assertEqual(baseline["all_tracks_three_plus"]["other_only"], 1)
        self.assertEqual(baseline["rest"]["predicted"], 1)
        self.assertEqual(baseline["solo"]["predicted"], 0)
        self.assertEqual(baseline["two"]["manual_hits"], 1)
        self.assertEqual(baseline["three_plus"]["manual"], 0)
        self.assertEqual(report["methods"]["clean"]["whole"]["f1"], 6/8)
        self.assertEqual(report["methods"]["empty"]["whole"]["f1"], 0)
        self.assertEqual(report["methods"]["empty"]["whole"]["manual"], 1)
        self.assertFalse(report["songs"]["piece"]["tracks"]["piece-c"]["assigned"])

    def test_gate_bridges_one_gap_ignores_isolated_bursts_and_counts_tail_once(self):
        data = self.run_data()
        song = data["songs"][0]
        levels = np.array([1, 0, .02, .02, 0, .05, .05, .009, .009, 0])
        song["direct"][0]["audio"] = self.audio("gaps", levels[(10*self.time).astype(int)], 110)
        song["direct"][1]["audio"] = self.audio("late", self.time >= .8, 330)
        song["direct"][2]["audio"] = self.audio("early", self.time < .2, 220)
        path = self.write("gated", data)
        result = overlap.evaluate([path], "fixed")
        self.assertEqual(result["clock"]["overlap"], 0)
        self.assertEqual(result["clock"]["solo"], .85)
        self.assertIsNone(result["overlap_si_sdr_median_db"])
        self.assertIsNone(result["methods"]["baseline"]["overlap"]["song_mean_f1"])
        self.assertEqual(overlap.evaluate([path], "fixed", threshold=-30)["clock"]["solo"], .55)

    def test_aggregation_pools_counts_and_reports_unweighted_song_mean(self):
        data = self.run_data()
        first = self.write("first", data)
        song = data["songs"][0]
        song["song"]["id"] = "second"
        for row in song["routes"]["fixed"]["rows"]:
            row["notes"] = []
        second = self.write("second", data)
        report = overlap.evaluate([first, second], "fixed")
        whole = report["methods"]["baseline"]["whole"]
        self.assertEqual(whole["f1"], 6/18)
        self.assertEqual(whole["song_mean_f1"], 3/13)
        self.assertEqual(whole["songs_with_events"], 2)
        with self.assertRaisesRegex(ValueError, "Duplicate song"):
            overlap.evaluate([first, first], "fixed")

    def test_candidates_cannot_omit_outputs_fill_unassigned_parts_or_shift_the_clock(self):
        path = self.write("run", self.run_data())
        for values, error in [
            ({"piece-a": []}, "Missing candidate"),
            ({"piece-a": [], "piece-b": [], "piece-c": [note(.82, 72)]}, "no assigned output"),
            ({"piece-a": [note(.96, 60)], "piece-b": []}, "Invalid notes"),
        ]:
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                overlap.evaluate([path], "fixed", [self.write("candidate", values)])

    def test_changed_or_misaligned_audio_is_rejected(self):
        data = self.run_data()
        data["songs"][0]["direct"][0]["audio"]["sha256"] = "stale"
        with self.assertRaisesRegex(ValueError, "changed"):
            overlap.evaluate([self.write("stale", data)], "fixed")
        sf.write(self.root / "b.wav", np.zeros(SR), SR)
        data["songs"][0]["direct"][0]["audio"].pop("sha256")
        with self.assertRaisesRegex(ValueError, "aligned"):
            overlap.evaluate([self.write("unaligned", data)], "fixed")
